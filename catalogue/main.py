"""Part 2 catalogue service: store and fetch, as a FastAPI app.

Every response carries `X-Catalogue-Tide: ebb` (brief requirement, implemented as
middleware so no response path -- success, empty, or error -- can skip it).
"""
import asyncio
import logging
import os
import pathlib
import secrets
from contextlib import asynccontextmanager

import groq
import httpx
import tenacity
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from catalogue import db, fetch as fetch_mod, pull as pull_mod, resolve, service

load_dotenv()
log = logging.getLogger("catalogue")
INDEX_PAGE = pathlib.Path(__file__).resolve().parent / "static" / "index.html"


class PullRequest(BaseModel):
    fact_id: int
    reason: str


class IngestFact(BaseModel):
    text: str
    check_results: dict
    model_generated: str
    model_verified: str
    evidence_source_url: str | None = None
    evidence_snippet: str | None = None
    cost_usd: float = 0
    rank_score: float = 0
    age_band_min: int = 6
    age_band_max: int = 12
    safety_sensitivity: list[str] = []
    pipeline_run_id: str | None = None


class IngestRequest(BaseModel):
    topic_canonical_name: str
    wikipedia_qid: str | None = None
    wikipedia_title: str | None = None
    typed_topic: str | None = None
    facts: list[IngestFact]


class GenerateRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=80)


def require_admin(x_admin_token: str = Header(default="")) -> None:
    """Writes that bypass the pipeline or remove facts need a token. No token set = closed."""
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected or not secrets.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="admin token required")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.get_pool()
    worker = asyncio.create_task(service.backfill_worker())
    yield
    worker.cancel()
    await db.close_pool()


app = FastAPI(title="Adiiva Fun Facts Catalogue", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def tide_header(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error")
        response = JSONResponse({"detail": "internal error"}, status_code=500)
    response.headers["X-Catalogue-Tide"] = "ebb"
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(INDEX_PAGE)


@app.post("/generate")
async def generate_endpoint(req: GenerateRequest, request: Request):
    """Part 1 on demand: topic in, checked facts out, kept ones stored."""
    topic = req.topic.strip()
    if not topic:
        raise HTTPException(status_code=422, detail="topic is empty")
    forwarded = request.headers.get("x-forwarded-for", "")
    client_id = forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")
    if not service.allow_generate(client_id):
        raise HTTPException(status_code=429, detail="generation limit reached, try again shortly")
    try:
        return await service.generate_and_store(await db.get_pool(), topic)
    except groq.RateLimitError:
        raise HTTPException(
            status_code=503,
            detail="the model provider's free-tier quota is used up for now; fetch still works, try generating later",
        )
    except (tenacity.RetryError, httpx.HTTPError):
        log.exception("source fetch failed")
        raise HTTPException(status_code=503, detail="Wikipedia is not answering right now; try again in a minute")


@app.get("/fetch")
async def fetch_endpoint(
    topic: str,
    reader_id: str,
    age: int = 9,
    strictness: str = "standard",
    limit: int = Query(default=10, ge=1, le=10),
    topic_id: int | None = None,
):
    pool = await db.get_pool()
    result = await fetch_mod.fetch_facts(
        pool, topic_text=topic, reader_id=reader_id, age=age, strictness=strictness, limit=limit, topic_id=topic_id
    )
    return result


@app.get("/disambiguate")
async def disambiguate(topic: str):
    pool = await db.get_pool()
    candidates = await resolve.resolve_topic(pool, topic)
    return {"topic_text": topic, "candidates": candidates}


@app.post("/ingest", dependencies=[Depends(require_admin)])
async def ingest_endpoint(req: IngestRequest):
    from catalogue import ingest  # lazy: keeps the embedding model off the read path

    pool = await db.get_pool()
    topic_id = await ingest.get_or_create_topic(
        pool, req.topic_canonical_name, req.wikipedia_qid, req.wikipedia_title
    )
    if req.typed_topic:
        await ingest.add_alias(pool, topic_id, req.typed_topic, "typed")
    results = []
    for f in req.facts:
        res = await ingest.insert_fact(pool, topic_id, f.model_dump())
        results.append(res)
    return {"topic_id": topic_id, "results": results}


@app.post("/admin/pull", dependencies=[Depends(require_admin)])
async def pull_endpoint(req: PullRequest):
    pool = await db.get_pool()
    result = await pull_mod.pull_fact(pool, req.fact_id, req.reason)
    if not result["pulled"]:
        raise HTTPException(status_code=404, detail=result["reason"])
    return result


@app.get("/audit/{fact_id}")
async def audit_endpoint(fact_id: int):
    pool = await db.get_pool()
    async with pool.acquire() as conn:
        fact = await conn.fetchrow(
            """
            SELECT fact_id, topic_id, text, char_len, status, rank_score, age_band_min,
                   age_band_max, safety_sensitivity, evidence_source_url, evidence_snippet,
                   check_results, model_generated, model_verified, cost_usd,
                   pipeline_run_id, created_at, pulled_at, pulled_reason
            FROM facts WHERE fact_id = $1
            """,
            fact_id,
        )
        if not fact:
            raise HTTPException(status_code=404, detail="fact not found")
        events = await conn.fetch(
            "SELECT * FROM audit_log WHERE fact_id = $1 ORDER BY created_at", fact_id
        )
    return {"fact": dict(fact), "audit_events": [dict(e) for e in events]}

"""Part 2 catalogue service: store and fetch, as a FastAPI app.

Every response carries `X-Catalogue-Tide: ebb` (brief requirement, implemented as
middleware so no response path -- success, empty, or error -- can skip it).
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from catalogue import db, fetch as fetch_mod, pull as pull_mod, resolve

# `ingest` pulls in shared.embeddings -> sentence-transformers -> torch at import
# time. The read path (/fetch, /disambiguate, /audit) never needs it, so it's
# imported lazily inside ingest_endpoint() rather than here, to keep torch out of
# the process entirely unless /ingest is actually called.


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
    facts: list[IngestFact]


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.get_pool()
    yield
    await db.close_pool()


app = FastAPI(title="Adiiva Fun Facts Catalogue", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def tide_header(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Catalogue-Tide"] = "ebb"
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/fetch")
async def fetch_endpoint(
    topic: str,
    reader_id: str,
    age: int = 9,
    strictness: str = "standard",
    limit: int = 10,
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


@app.post("/ingest")
async def ingest_endpoint(req: IngestRequest):
    from catalogue import ingest  # lazy: see import comment above

    pool = await db.get_pool()
    topic_id = await ingest.get_or_create_topic(
        pool, req.topic_canonical_name, req.wikipedia_qid, req.wikipedia_title
    )
    results = []
    for f in req.facts:
        res = await ingest.insert_fact(pool, topic_id, f.model_dump())
        results.append(res)
    return {"topic_id": topic_id, "results": results}


@app.post("/admin/pull")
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

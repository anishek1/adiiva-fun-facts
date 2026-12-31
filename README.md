# Adiiva take-home: verified fun facts at scale

A pipeline that takes a topic and returns short, checked, child-safe fun facts, plus a
catalogue that stores and serves them at scale.

See `design_note/design_note.md` for the full design writeup (diagram, trade-offs,
"Ballast and Drift"), `plan.md` for the detailed design decisions, and `state.md` for
current build status.

**Live demo:** https://adiiva-facts.onrender.com

## What's here

- `pipeline/` — Part 1: generate + verify. Topic in, checked facts out with evidence.
- `catalogue/` — Part 2: store + fetch. FastAPI service over Postgres.
- `benchmark/` — Part 3: compares available models against the pipeline.
- `eval/` — measured precision/recall (oracle-graded) and fetch-latency load testing.
- `shared/` — code used by both Part 1 and Part 2 (embeddings, evaluation oracle).
- `sample_output/` — the 10-topic JSON Lines deliverable.
- `scripts/` — one-off ops scripts (DB migration).

## Providers and tools used (disclosed per the brief's rules)

- **Language/framework**: Python, FastAPI.
- **Database**: PostgreSQL (provisioned via Neon's claimable-database service),
  extensions `pg_trgm` (fuzzy topic matching) and `pgvector` (dedup embeddings).
- **LLM provider**: Groq, models `openai/gpt-oss-20b` (Part 1 default),
  `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` (Part 3 benchmark candidates).
- **Evaluation oracle**: `qwen/qwen3.8-27b` via Groq (see `shared/oracle.py` for why —
  OpenAI was the original plan but the available `OPENAI_API_KEY` had no billing
  credits; the oracle is a different model family than the product's default, so it
  stays an independent judge, just not a third provider).
- **Embeddings**: `sentence-transformers/all-MiniLM-L6-v2` through ONNX (`fastembed`), run
  in-process (no API cost), for the "New"/dedup check.
- **Grounding/evidence source**: Wikipedia REST + Action API (free), fetched once per
  topic.
- **Deployment**: Render (free web service, see `render.yaml`).
- **Other libraries**: asyncpg, psycopg, pydantic, httpx, tenacity, the Groq and OpenAI SDKs.

## AI-assistant disclosure

This repository was built with **Claude Code** (Anthropic) as a coding assistant
throughout — architecture, implementation, debugging, and this documentation. Git
commit authorship is the human author's own; Claude Code was never used as the commit
identity.

## Running it locally

```bash
python -m venv .venv
source .venv/Scripts/activate  # Windows git-bash; use .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env   # fill in GROQ_API_KEY and DATABASE_URL (see below)
python scripts/migrate.py       # applies catalogue/schema.sql
uvicorn catalogue.main:app --port 8000
# then open http://127.0.0.1:8000/ to generate a topic and fetch facts

# Part 1 from the command line (--ingest needs the server running and ADMIN_TOKEN set)
python -m pipeline.run "octopus"
python -m pipeline.run "octopus" --ingest

# Sample output and catalogue seed, Part 3 benchmark, evaluation
python -m scripts.build_samples
python -m benchmark.harness
python -m eval.precision_recall
python -m eval.load_test --rps 200 --duration 10
```

## HTTP API

| Route | What it does |
|---|---|
| `GET /` | Web page: give the pipeline a topic, make fetches |
| `POST /generate` `{"topic": "cow"}` | Runs Part 1, returns kept and rejected candidates, stores the kept ones (rate limited) |
| `GET /fetch?topic=&reader_id=&age=&strictness=` | Part 2 fetch; every response has `X-Catalogue-Tide: ebb` |
| `GET /disambiguate?topic=` | Candidate senses; pass `topic_id` to `/fetch` to pick one |
| `GET /audit/{fact_id}` | Evidence, check results and pull history |
| `POST /ingest`, `POST /admin/pull` | Need the `X-Admin-Token` header |

## Limits of the live demo

The Groq key is on the free tier (about 8,000 tokens a minute and 100 requests a day per
model, plus 200,000 tokens a day), so a new topic can take from seconds to a few minutes and only a few dozen new
topics a day are possible. The free Render instance sleeps when idle, so the first request
after a quiet spell is slow.

### Database

Postgres on Neon. To use your own, set `DATABASE_URL` (pooled) and `DATABASE_URL_DIRECT`
(direct, for migrations) in `.env`.

## What doesn't work yet

See `design_note/failure_cases.md` for the full list of
failure cases found while building this, including: Fun-check calibration being more
lenient than the rubric's own bar in places, the grounding check's precision/recall
trade-off (favors rejecting paraphrased-but-true facts over risking hallucination), the
approximate Wikipedia-disambiguation-sense heuristic, and candidate-diversity limits
when several true facts are drawn from one dense source sentence.

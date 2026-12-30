# Adiiva take-home: verified fun facts at scale

A pipeline that takes a topic and returns short, checked, child-safe fun facts, plus a
catalogue that stores and serves them at scale.

See `design_note/design_note.md` for the full design writeup (diagram, trade-offs,
"Ballast and Drift"), `plan.md` for the detailed design decisions, and `state.md` for
current build status.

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
- **Embeddings**: `sentence-transformers/all-MiniLM-L6-v2`, run locally (no API cost) —
  used for the "New"/dedup check.
- **Grounding/evidence source**: Wikipedia REST + Action API (free), fetched once per
  topic.
- **Deployment**: Vercel.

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
uvicorn catalogue.main:app --port 8000 &

# Part 1: generate + verify a topic
python -m pipeline.run "octopus"
python -m pipeline.run "octopus" --ingest   # also writes kept facts into the catalogue

# Part 2: fetch from the catalogue
curl "http://127.0.0.1:8000/fetch?topic=octopus&reader_id=reader1"

# Part 3: benchmark available models
python -m benchmark.harness

# Evaluation: measured precision/recall and cost
python -m eval.precision_recall

# Evaluation: fetch latency under load (run against the local warm instance above,
# not the Vercel deployment -- see design note "Ballast and Drift")
python -m eval.load_test --rps 200 --duration 10
```

### Database

A temporary (72-hour) Postgres database was provisioned via `pg.new` for prototyping;
it has been claimed into a permanent Neon project so it stays live through the
follow-up. To point at your own Postgres instead, set `DATABASE_URL` (pooled) and
`DATABASE_URL_DIRECT` (direct, for migrations) in `.env`.

## What doesn't work yet

See `design_note/design_note.md` (section "What doesn't work yet") for the full list of
failure cases found while building this, including: Fun-check calibration being more
lenient than the rubric's own bar in places, the grounding check's precision/recall
trade-off (favors rejecting paraphrased-but-true facts over risking hallucination), the
approximate Wikipedia-disambiguation-sense heuristic, and candidate-diversity limits
when several true facts are drawn from one dense source sentence.

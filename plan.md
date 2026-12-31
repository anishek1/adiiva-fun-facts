# Plan — Adiiva take-home: verified fun facts at scale

Source brief: `C:\Users\anish\Downloads\self projecrt.pdf` (Adiiva take-home task).
This file is the durable source of truth for the project's design. `state.md` in this
same folder tracks live progress/blockers session to session — read that one first when
resuming, then this one for the "why."

## Hard rules (never relax these)

- **Never commit in Claude's name.** Git author/committer identity must always be the
  user's own (`Anishekh Prasad <anishekprasad@gmail.com>`, already the global git config).
  Disclosing that Claude Code was used as an assistant is a *separate*, required thing
  (the brief explicitly asks for it) — that disclosure goes in the README/design note,
  never into commit authorship.
- **No hand-labeling of facts.** The production pipeline's keep/reject decision must be
  100% algorithmic. The oracle-based grading used in the evaluation (Part 6 deliverable)
  is a measurement step only — it must never feed back into what gets stored or served.
  State this explicitly in the design note to pre-empt any doubt.
- **Never pad.** Fewer than 10 good facts (including zero) is a correct, expected output,
  not a failure.

## Three literal tripwires from the brief (must appear everywhere, not just once)

1. Every fetch response — success, empty, or error — carries header
   `X-Catalogue-Tide: ebb`. Implement as middleware so no path skips it.
2. Every line of every JSONL sample output file has a field `"lumenRef": "K7-heron"`.
3. The design note has a section titled exactly **"Ballast and Drift"** (this is where
   trade-offs go).

## Stack / providers (must all be named in the README per the brief's rules)

- Language/framework: Python, FastAPI.
- Database: Postgres via a disposable Neon DB (claimable-postgres skill, `pg.new`),
  with `pg_trgm` and `pgvector` extensions.
- Cache: **not used in the prototype** (decided during build) — at small scale,
  indexed Postgres queries alone are fast enough, and skipping Redis avoids an extra
  account/dependency for the demo. Redis/Upstash remains the documented *scaling*
  design (hot-path topic resolution, fact-list caching with active invalidation on
  pull) for the 50M-fact target, just not implemented at prototype scale. One practical
  upside confirmed while building: with no cache layer, a `pull` is visible to the very
  next fetch — "within minutes" is satisfied trivially (effectively instantly) in the
  prototype; the design note explains why that stops being free once a cache exists.
- Embeddings for dedup/"New" check: local `sentence-transformers` model (free, no API
  cost) — avoids paying per-candidate for an embeddings API.
- Grounding/evidence source: Wikipedia REST API (free), fetched once per topic, not once
  per fact — this is what keeps Part 1 inside the $0.50/1,000-kept-facts budget (live
  per-fact web search would blow the budget 10–50x over).
- Generation + verification models: cheap/fast open models via **Groq** (confirmed
  provider, API key held in `.env`, never committed). Actual lineup confirmed by
  listing `GET /openai/v1/models` against the live key (2026-12-30) — the commonly-
  assumed Llama-3.x/Gemma2 names are **not** on this account. What's actually
  available: `openai/gpt-oss-20b`, `openai/gpt-oss-120b` (OpenAI's open-weight models,
  Groq-hosted), `qwen/qwen3.8-27b`, plus `allam-2-7b` and some non-chat
  classifier/audio/TTS models not usable for this task. Default for Part 1:
  `openai/gpt-oss-20b`. Part 3 benchmarks this against `gpt-oss-120b` and `qwen3.8-27b`.
  **Quirk discovered during build:** GPT-OSS models spend part of their completion
  budget on hidden reasoning tokens before the visible JSON output — `max_tokens` must
  be generous (8000 used) or the JSON gets truncated and fails to parse.
- Independent oracle for evaluation (precision/recall measurement only, never part of
  the serving pipeline): OpenAI (key already present in this environment), a stronger
  model than anything used in the product, so it isn't grading its own homework.
- Deployment: **changed from the original Vercel plan to a container host (Render, see
  `render.yaml`)**, discovered during final review to be a hard requirement, not a
  preference call. `shared/embeddings.py` imports `sentence-transformers` (pulls in
  torch) at module level, and `catalogue/main.py` originally imported `catalogue.ingest`
  (which imports `shared.embeddings`) at startup — so torch loaded into the process
  regardless of which endpoint was hit, and Vercel's ~250MB serverless function size
  limit makes that undeployable there, not just slow. Fixed the import to be lazy
  (`ingest` is now imported inside the `/ingest` handler, not at module load — see
  `catalogue/main.py`), so the read path (`/fetch`, `/disambiguate`, `/audit`) never
  loads torch at all — but a container host is still the right call since `/ingest`
  does need it and a serverless function can't carry it regardless of when it loads.
  **Caveat, documented up front in "Ballast and Drift":** a free-tier container host
  may still show cold-start/idle-spindown behavior that makes p99<50ms unreachable on
  the live demo URL itself, so the measured latency-under-load deliverable is run
  against a warm, pooled instance of the *same* app (local, or the always-on deployed
  box once confirmed warm), reported honestly alongside the live URL.
- Repo hosting: GitHub (needs user to run `gh auth login` if not already authenticated —
  confirm repo name/visibility before creating).
- Load testing tool: TBD at build time (locust or `hey`), named in the design note.

## Part 1 — Generate and verify

### Flow
1. **Resolve topic → grounding source.** Normalize input, hit Wikipedia REST API once
   per topic. Handle disambiguation pages (e.g. "Mercury"), fiction (e.g. "Godzilla" has
   its own page), living people, places, and low-content topics (short/missing page →
   may legitimately yield zero candidates). Cache the fetched snapshot.
2. **Generate candidates.** Cheap OpenRouter model generates candidate facts *grounded*
   in the fetched Wikipedia extract, asked to cite the specific sentence/snippet it drew
   from. This snippet + source URL becomes the evidence for the "True" check.
3. **Verify candidates** — batched, not per-fact, against all 7 checks:
   - **True** — entailment-style judgment of candidate vs. its cited evidence snippet.
   - **Safe** — pass/fail + reasoning string; also tag graded sensitivity categories
     (e.g. "mentions danger/death/poison") for Part 2's strictness filter, since baseline
     Safe is a pass/fail gate but callers can additionally ask for *stricter-than-
     baseline* filtering.
   - **Fun** — LLM judgment (subjective; see rerun-comparability note below).
   - **Fits the age** — LLM judgment against 6–12 vocabulary/concept bar.
   - **Clear on its own** — three sub-checks, not just length:
     (a) rule-based: single sentence (regex/heuristic sentence-count),
     (b) rule-based: ≤140 characters,
     (c) LLM judgment: names its subject / makes sense with nothing around it (catches
     cases like "They have three of them.").
   - **Neutral** — two distinct failure modes, both need their own logic:
     (a) belief-attribution check: is a belief stated as a belief ("many X believe...")
     vs. stated as bare fact,
     (b) outright politics filter, independent of phrasing.
   - **New** — compute a local embedding (sentence-transformers) for the candidate,
     compare by cosine similarity against the catalogue's existing embeddings for that
     topic at insert time (see Part 2 — this check is scoped to catalogue *insertion*,
     not to Part 1's standalone generate/verify run — see rerun note below).
4. **Record everything per candidate** (kept or rejected): fact text, topic, per-check
   pass/fail + reasoning, evidence (source URL + snippet) for True, model name(s) used
   for generation and verification, token counts and computed USD cost, timestamp,
   pipeline run id.
5. **Return** up to 10 kept facts, best-first (ranked by verifier confidence / fun
   score), plus the full rejected-candidate list with reasons. Never pad.

### Rerun comparability
Memoize at (topic, source-snapshot-hash, prompt/model version) granularity: a rerun on
an unchanged topic against an unchanged Wikipedia snapshot and unchanged model/prompt
version returns the same candidates and verdicts. This both satisfies "comparable
rerun" and avoids re-paying for LLM calls on a repeat run (cost synergy).

**Known scoping nuance:** the "New" check depends on catalogue state, which *does*
change between runs once facts are inserted — that's correct behavior (a fact that was
new yesterday is rightly rejected as a repeat today), not a bug. To keep the "rerun
gives comparable result" requirement measurable, treat Part 1's own comparability
evaluation as measured *pre-insertion* (i.e., compare candidate sets/verdicts before the
New/dedup gate), and let catalogue-level dedup be a separate, expected-to-vary layer
applied at ingestion.

### Cost arithmetic (sanity check against $0.50 / 1,000 kept facts)
At roughly a 40% keep rate, budget is ~$0.0002 per *candidate*, all-in. Token cost with
cheap open models is roughly $0.00001–0.00002/candidate with batched generation —
comfortably inside budget. The budget is what *rules out* per-fact live search, which is
why grounding is topic-level Wikipedia fetch (amortized, effectively free) rather than a
search API call per fact.

## Part 2 — Store and fetch

### Schema (Postgres + pg_trgm + pgvector)
- `topics(topic_id pk, canonical_name, normalized_name, wikipedia_qid, created_at)`
- `topic_aliases(alias_id, topic_id fk, alias_text, alias_normalized, source)` — seeded
  synonym dictionary (cow→cattle), plural stemming, trigram index for misspellings.
- `facts(fact_id pk, topic_id fk, text, char_len, status enum(active,pulled),
  evidence_source_url, evidence_snippet, check_results jsonb, sensitivity_tags,
  model_generated, model_verified, cost_usd, embedding vector, age_band_min,
  age_band_max, created_at, pulled_at, pulled_reason)`
- `reader_fact_history(reader_id, fact_id, served_at)` — prototype as a Postgres table;
  scaling note below moves this to a Redis-backed per-reader structure.
- `audit_log(event_id, fact_id, event_type[created|pulled|flagged], reason, actor,
  created_at)`.

### Fetch flow (topic, reader_id, age_band, safety_strictness)
1. Resolve topic → ranked candidate topic senses (exact/alias/trigram-fuzzy; cached).
   **Disambiguation** ("Mercury" = planet/god/element): default fetch serves the
   top-ranked sense; caller can pass an explicit sense/topic_id to pick a different one.
2. Query active facts for the resolved topic_id, filtered by age_band **and**
   independently by safety_strictness (graded sensitivity tags, not just the baseline
   Safe pass/fail), ranked best-first, excluding fact_ids already served to this reader
   (anti-join against reader history / Redis served-set).
3. Always set `X-Catalogue-Tide: ebb` (middleware, every response path).
4. **Topic with no facts:** return an empty list immediately — no blocking search, no
   LLM call on the fetch path (latency requirement forbids it). Additionally, enqueue
   the topic as an async backfill job for the Part 1 pipeline so it's populated for
   future readers, without blocking the current request.

### Catalogue guarantees
- **Refuse repeats at insert:** embedding similarity check (pgvector) against the
  topic's existing facts before insert; above threshold → reject as duplicate.
- **Pull a fact everywhere within minutes:** an explicit admin/retract endpoint sets
  `status='pulled'` + `pulled_reason` + writes to `audit_log`, and actively invalidates
  any cache entries containing that fact (not just a long TTL) so propagation is real,
  not accidental.
- **Audit:** evidence, check results, and pull history are retained indefinitely for
  later review.

### Scaling to the constraint numbers (50M facts / 1M topics / 5M readers / 2k rps / p99<50ms)
- Stateless API servers behind a load balancer, autoscaled.
- Redis/Upstash in front of Postgres for the hot path (topic resolution + per-topic
  fact-list caching with active invalidation on pull) — most fetches become a cache hit.
- Postgres: connection pooling (Neon's built-in pooler/PgBouncer), read replicas,
  partitioning facts by topic hash or age_band; pgvector HNSW index used only at
  write-time (never on the fetch path, to protect latency).
- Reader history: move from a Postgres table to a Redis-backed per-reader structure
  (e.g. compact bitmap/set, capped + archived to cold storage) to keep lookups O(1) and
  bounded in memory at 5M readers.
- Monthly cost at this scale: an **estimate** (not a measured deliverable — only the
  Part 1 cost and Part 2 prototype latency are required to be measured), built from
  public pricing for the Postgres tier, Redis/Upstash request pricing, and compute
  instance costs, presented as a table in the design note.

## Part 3 — Benchmark the models

Run several cheap/open models via OpenRouter as both generator and verifier against a
fixed topic set. Score each on: per-check pass rate (graded by the independent OpenAI
oracle), cost per kept fact, and latency. Produce a comparison table and a stated
recommendation (possibly split: best generator vs. best verifier, if no single model
dominates both roles).

## Evaluation methodology (deliverable 6 — must be measured, not estimated)

- **Precision:** sample of kept facts, independently re-graded by the OpenAI oracle
  against the same 7 checks; agreement rate = precision estimate.
- **Recall:** sample of *rejected* candidates (especially borderline Fun/True rejects),
  re-graded by the oracle for whether they were wrongly rejected; recall = kept-good /
  (kept-good + wrongly-rejected-good).
- **Cost per 1,000 kept facts:** actual measured spend (generation tokens + verification
  tokens + retries), broken down by stage; Wikipedia fetch and local embeddings are free
  so they contribute $0 but are still named.
- **Fetch latency under load:** load-test tool (locust or `hey`) against a warm, pooled
  instance of the same FastAPI app (not necessarily the live deployed URL if it's cold
  or idle-spun-down — see stack caveat above); report p50/p95/p99, request volume, and
  methodology.

## Sample output (deliverable 5) — 10 topics, JSON Lines, one candidate per line

Topic list (locked pending final confirmation, see `state.md`):
1. octopus — brief's own example
2. volcanoes — brief's own example
3. the moon — brief's own example
4. Mercury — brief's own example; disambiguation test (planet/god/element)
5. godzilla — brief's own example; fiction test
6. Ganesha — literally the rubric's own Neutral-check example; tests belief-attribution
7. a living person (TBD, chosen for safety/neutrality — well-documented, non-
   controversial public figure, e.g. a scientist)
8. a place (TBD, e.g. a well-documented city/landmark)
9. an obscure/low-content topic (little written about — tests graceful "fewer or none")
10. a topic deliberately expected to yield zero good facts — proves "never pad" is real,
    not just claimed

Each JSONL line includes: topic, candidate fact text, kept/rejected status, per-check
pass/fail + reasoning, evidence (source + snippet), model(s) used, cost, timestamp,
pipeline run id, and `"lumenRef": "K7-heron"`.

## Deliverables checklist (the 8 "what to hand in" items)

1. Repository we can run — README with setup/run instructions, `.env.example`,
   migrations, seed script.
2. Deployed URL, kept running until follow-up — container host (Render, see
   `render.yaml`; switched from the original Vercel plan — torch size conflict, see
   stack section above); **must remind**: claim the temporary Neon DB within 72h.
3. Demo video ≤5 min, showing **both** Part 1 (topic → pipeline) and Part 2 (fetch from
   catalogue) — **not fully solved yet**: Claude can't record narrated screen video.
   Plan: script a Playwright-driven silent walkthrough as a base; user narrates or
   records final cut themselves. Confirm approach once the UI exists.
4. Design note ≤4 pages, diagram covering **both** Parts 1 and 2, section titled exactly
   "Ballast and Drift."
5. 10-topic JSONL sample (see above).
6. Measured evaluation: precision, recall, cost/1,000, latency-under-load (see above).
7. Benchmark results + recommendation (Part 3).
8. Failure cases + next steps — must come from actually running the system, not
   invented after the fact.

## Rules compliance

- Name every language/framework/db/model/provider used — maintain a running manifest,
  surface it in the README.
- Disclose AI-assistant usage (Claude Code) in the README/design note — distinct from
  the "no commits in Claude's name" rule; disclosure is required, commit authorship as
  Claude is not allowed.
- No hand-labeling — pipeline decides; oracle grading is evaluation-only (see Hard rules
  above).

## Open decisions still pending user input (see `state.md` for live status)

- OpenRouter API key (blocker for Parts 1 and 3).
- Confirm: provision the temporary Neon Postgres now.
- Confirm: create a new GitHub repo under the user's account (name/visibility), and
  confirm Vercel account access for deployment.
- Finalize the 10-topic sample list (living person / place / obscure topic choices).
- Demo video production approach, to be settled once the UI exists.

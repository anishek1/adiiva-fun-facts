# State — read this first when resuming this project

Last updated: 2026-12-30 (active build session — Parts 1 and 2 core are built and
verified working end-to-end against real data; Part 3 not started).

## Where things stand

**Phase: building.** Repo scaffolded, git initialized, Postgres schema live, Part 1
(generate+verify) and Part 2 (catalogue store+fetch) are both built and have been
smoke-tested together end-to-end with real Groq/Wikipedia calls — not just unit tests.
Part 3 (benchmark) has not been started. No deployment, no GitHub push yet.

Read `plan.md` next for the full design and the "why" behind each decision. This file
is the up-to-date "what's actually built and working" snapshot — trust this one over
`plan.md` wherever they'd disagree (plan.md has been patched in a few places to match
reality, but this file is the authoritative current status).

## What is built and confirmed working (verified by actually running it, not just reading the code)

**Repo**: `C:\Users\anish\projects\adiiva-fun-facts`, git initialized, author identity
confirmed correct (`Anishekh Prasad <anishekprasad@gmail.com>`), `.env` correctly
gitignored (never staged). Python venv at `.venv/`, all deps installed.

**Database**: temporary Neon Postgres provisioned and schema applied. **Expires
2027-01-02 unless claimed — claim URL: https://neon.new/claim/01a2c841-bb17-723b-9c6b-f8d76e2014aa
— not yet claimed, still needs the user to click this.** Schema: `topics`,
`topic_aliases`, `facts` (with pgvector embedding column + HNSW index, pg_trgm on name
columns), `reader_fact_history`, `audit_log`, `backfill_queue`. Connection strings in
`.env` as `DATABASE_URL` (pooled) / `DATABASE_URL_DIRECT` (direct, used by
`scripts/migrate.py`).

**Part 2 — catalogue service** (`catalogue/`): FastAPI app (`catalogue/main.py`),
running locally on port 8000 during this session. Confirmed working by hand:
- `/fetch` — resolves topic (exact/alias/trigram-fuzzy), filters by age+strictness,
  excludes already-served facts per reader, returns empty fast for unknown topics
  (and enqueues `backfill_queue`), always sets `X-Catalogue-Tide: ebb`.
- Plural/alias resolution confirmed (`octopus` / `octopuses` both resolve to the same
  topic).
- Anti-repeat confirmed (same reader gets empty on a second fetch of an already-served
  fact).
- `/ingest` — insert-time dedup confirmed: fed the brief's own rubric example
  ("Octopuses have three hearts." then "Octopus hearts: three of them.") and the
  second was correctly refused at 0.893 cosine similarity.
- `/admin/pull` + `/audit/{fact_id}` — confirmed: pulling a fact sets it inactive
  immediately (no cache layer in the prototype, so propagation is instant — see
  plan.md's Redis note), and the audit trail correctly shows both the `created` and
  `pulled` events with reasons.
- **Known rough edge**: `/audit/{fact_id}` originally dumped the raw 384-dim embedding
  vector in the response; trimmed the SELECT to exclude it. Done.
- **No Redis/cache layer in the prototype** — decided during build, see plan.md. Scaling
  story (Redis for hot path, active cache invalidation on pull) is design-note-only.

**Part 1 — generate/verify pipeline** (`pipeline/`): confirmed working end-to-end on
real topics via `python -m pipeline.run "<topic>"`:
- `octopus` → 6 kept, 0 rejected, $0.000663, grounded Wikipedia evidence on every fact.
- `Mercury` → correctly detected as a Wikipedia disambiguation page, resolved into 3
  senses (planet / Freddie Mercury / element), ran all 3 independently, 21 kept / 2
  rejected. One rejection was the rule-based grounding override (evidence snippet not
  verbatim in source — working as designed), the other was the within-run New/dedup
  check catching a near-duplicate at 0.881 similarity.
- `godzilla` (fiction) → 5 kept, grounded correctly, no special-casing needed.
- `Ganesha` (the rubric's own Neutral-check example topic) → 6 kept; belief-attribution
  check exercised, not yet manually spot-checked for correctness in depth.
- `Xyzzyplorpazoid` (nonsense) → 0 senses resolved, 0 kept, **$0 spent** — confirms
  "never pad" and that ungrounded topics never reach the LLM at all.
- Rerun comparability confirmed: rerunning `octopus` returns identical content from
  the file cache (`pipeline/.cache/`, gitignored) with `new_spend_usd=0.0`,
  `served_from_cache=True` — added these two fields to `TopicRunResult` specifically so
  "cost to produce" (original) and "spend this run" (possibly $0) are both visible and
  auditable, rather than conflated.
- `--ingest` flag confirmed working: ran `godzilla`, ingested into the live catalogue,
  then fetched it back via `/fetch?topic=godzilla` and got the same 5 facts.

**Design decisions made/confirmed during build (not just planned — actually true now):**
- Two LLM calls per topic-sense (one batched generation, one batched verification),
  not one call per candidate or per check — this is what makes the cost figures above
  possible and is well inside the $0.50/1,000-kept budget.
- `openai/gpt-oss-20b` is the actual default model (see below — NOT Llama/Gemma as
  originally assumed in early planning).
- Rule-based grounding cross-check (does the cited evidence snippet actually appear
  near-verbatim in the Wikipedia extract?) is implemented as a hard override on the
  "True" check, independent of the LLM's own judgment — confirmed catching at least one
  real case on Mercury.
- Within-run "New" dedup (Part 1, via local embeddings) is a separate mechanism from
  catalogue-level insert-time dedup (Part 2, `catalogue/ingest.py`) — both confirmed
  working, on different test cases.
- Disambiguation heuristic (treat non-first search hits off a Wikipedia disambiguation
  page as candidate senses, capped at 3) is approximate, not a structured parse of the
  disambig page — flagged as a "what doesn't work yet" candidate, see below.

## Groq provider facts (confirmed by querying the live API, don't trust prior assumptions)

- API key stored in `.env` as `GROQ_API_KEY` (was pasted directly in chat by the user —
  flagged to them that it's in conversation history, worth rotating if they want to be
  careful; stored safely since, never echoed again).
- **Actual available chat models** (via `GET /openai/v1/models`): `openai/gpt-oss-20b`,
  `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `allam-2-7b`. Also present but NOT usable
  for this task: `meta-llama/llama-prompt-guard-2-{22m,86m}` (classifiers, not chat),
  `whisper-large-v3*` (audio), `canopylabs/orpheus-*` (TTS).
- GPT-OSS models on Groq spend completion-token budget on hidden reasoning before the
  visible JSON output — `chat_json()` in `pipeline/groq_client.py` sets
  `max_tokens=8000` and passes `reasoning_effort="low"` via `extra_body` (the installed
  `groq` SDK version doesn't expose it as a typed kwarg) to control this.
- Pricing table in `pipeline/groq_client.py` is an approximate placeholder (converted
  from roughly-remembered per-million-token rates) — **must be double-checked against
  Groq's actual current pricing page before the cost deliverable is finalized**, since
  it currently drives the displayed cost-per-fact numbers.

## New finding not yet resolved: Vercel + torch is a real deployment blocker

`shared/embeddings.py` uses `sentence-transformers` (pulls in `torch`), which is far
over Vercel serverless functions' unzipped size limit (~250MB). Both `pipeline/` (New
check) and `catalogue/ingest.py` (insert-time dedup) depend on it. Needs a decision
before Vercel deployment: either (a) swap to a lightweight, dependency-free similarity
check (e.g. character-trigram Jaccard) specifically for the deployed instance, keeping
local-dev on the already-validated sentence-transformers path, or (b) deploy the
catalogue/pipeline somewhere other than Vercel that doesn't have this size limit and
use Vercel only for a thin frontend. Not yet decided or implemented — flag to the user
when we reach the deployment step, don't silently pick one.

## Blockers / things only the user can do

1. ~~OpenRouter key~~ resolved — using Groq instead (see above).
2. **Claim the Neon DB** before 2027-01-02: https://neon.new/claim/01a2c841-bb17-723b-9c6b-f8d76e2014aa
   — not yet done, still outstanding.
3. **GitHub repo + Vercel** — not yet asked again since the build-first detour; still
   need repo name/visibility preference, `gh auth login` if not already done, and
   `vercel login` (browser auth) before deployment.
4. **Final 10-topic sample list** — still need to pick: a specific living person, a
   specific place, a specific obscure/low-content topic, and confirm which topic
   deliberately proves the zero-facts case (the "Xyzzyplorpazoid"-style nonsense test
   worked well above — might just use a real-but-obscure topic instead for the final
   deliverable, a made-up word feels like cheating the test; needs a real decision).
5. **Demo video approach** — still unresolved, revisit once the UI/deploy exists.
6. **OpenAI oracle model choice** for Part 3 precision/recall grading — `OPENAI_API_KEY`
   confirmed present in the environment but not yet wired into any code.

## Known rough edges / "what doesn't work yet" candidates already surfaced while building
(real findings for deliverable 8, not guesses — keep adding to this list as more turn up)

- **Fun-check calibration is lenient.** Some kept octopus facts ("There are about 300
  different species of octopus") are true/safe/clear but arguably as mundane as the
  rubric's own Fun-check *failure* example ("A cat is a mammal"). The verifier isn't
  clearly rejecting boring-but-true facts as reliably as the rubric implies it should.
  Worth a targeted eval sample on this specific failure mode.
- **Grounding check may be too strict in places** (false-negative risk / recall loss):
  the Mercury rejection "Mercury has a very thin atmosphere" was refused purely because
  the model paraphrased instead of quoting verbatim, not because it's false. This is a
  deliberate conservative trade-off (favors precision over recall) but should be
  quantified, not just asserted, in the recall measurement.
- **Candidate diversity within a single source sentence**: several Godzilla facts were
  all drawn from one dense Wikipedia sentence ("33 Japanese films... five American
  films... video games, novels, comics...") — each sub-claim is individually true/new
  (similarity scores 0.64–0.77, under the 0.88 dedup threshold) but the kept set ends up
  narrower in substance than it looks like on paper. Not caught by any current check.
- **Disambiguation sense-detection is a heuristic**, not a structured parse of
  Wikipedia's actual disambiguation page content — it infers senses from top search
  results minus the first hit, capped at 3. Works on Mercury but likely has edge cases
  on messier disambiguation pages.
- Mojibake false alarm (not a real bug, noted so it isn't re-investigated): viewing
  JSONL output through this Windows git-bash console's `python -m json.tool` /
  `cat` can visually mangle non-ASCII characters (confirmed via raw bytes that the file
  itself is correctly UTF-8-encoded) — use the Read tool or `python -c "open(...,
  encoding='utf-8')"` to inspect output, not raw terminal cat/tool piping.

## Next steps, in order

1. Build Part 3 benchmark harness (`benchmark/`): run `gpt-oss-20b`, `gpt-oss-120b`,
   `qwen3.8-27b` as generator+verifier against a fixed topic set, grade with an OpenAI
   oracle model, compare cost/speed/check-pass-rate, pick a recommendation.
2. Confirm/correct the Groq pricing table against real billing or the current public
   pricing page.
3. Run the measured evaluation (precision/recall via oracle, cost rollup across a wider
   topic sample, latency load test against a warm local instance of the catalogue API).
4. Truncate the current test data in the DB (octopus/godzilla/mercury test runs already
   ingested) before generating the final, clean 10-topic JSONL sample deliverable.
5. Finalize the 10-topic list and generate the sample output.
6. Write the design note (≤4 pages, diagram, "Ballast and Drift" section) and the
   failure-cases writeup — the "known rough edges" list above is real raw material.
7. GitHub push + Vercel deploy (needs user action first — see Blockers).
8. Demo video last.

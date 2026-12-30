# State — read this first when resuming this project

Last updated: 2026-12-31 (deep build session — Parts 1, 2, 3 all built, tested, and
evaluated with real measured numbers. Remaining work is deployment + final writeup
polish, not further engineering.)

## Where things stand

**Phase: build and evaluation substantially complete.** All three parts work
end-to-end against real data (Groq, Wikipedia, Neon Postgres). The measured evaluation
(deliverable 6), the Part 3 benchmark (deliverable 7), the 10-topic sample output
(deliverable 5), the design note, and the failure-cases writeup are all done and
committed. What's left is deployment (GitHub push + Vercel, blocked on user account
actions), the demo video (needs a decision on approach), and light final polish.

Read `plan.md` for the full original design reasoning. This file is the current,
trustworthy "what's actually true right now" snapshot.

## What's built, tested, and committed (9 commits so far, all authored correctly as
Anishekh Prasad, never Claude)

- **Part 1** (`pipeline/`): Wikipedia-grounded generation + batched verification via
  Groq (`openai/gpt-oss-20b` default). Handles disambiguation (Mercury → 3 senses),
  fiction (Godzilla), zero-content topics ($0 spend, no LLM call), rerun-comparability
  caching. Measured cost: **$0.1116 per 1,000 kept facts** (~4.5x under the $0.50
  budget).
- **Part 2** (`catalogue/`): FastAPI + Postgres (Neon) + pg_trgm + pgvector. Fetch,
  disambiguation, insert-time dedup, pull/retract + audit trail, age/strictness
  filtering, anti-repeat, async backfill queue, `X-Catalogue-Tide: ebb` middleware --
  all individually verified working against real requests, not just unit-tested.
- **Part 3** (`benchmark/`): compared `gpt-oss-20b`, `gpt-oss-120b`, `qwen3.8-27b` as
  both generator+verifier. Recommendation: `gpt-oss-20b` (best keep rate/cost/latency;
  qwen hits a hard ~1000 OTPM account rate limit that alone disqualifies it from the
  100k-kept-facts/day target). Full writeup with an honestly-flagged cross-grader
  asymmetry confound in `benchmark/RESULTS.md`.
- **Evaluation** (`eval/`): precision 28.6% headline, but per-check breakdown shows the
  gap is concentrated in Fun (37% agreement) and Fits_age (61%) specifically, while
  True/Safe/Clear/Neutral all sit at 86-100% -- a quantitative, 10-topic confirmation
  of a calibration weakness, not a general quality problem. Recall 95.7% (flagged as
  not statistically meaningful at n=2). Latency root-caused to cross-region network RTT
  to Neon (measured directly: ~300-650ms per trivial query even unloaded) -- a property
  of this dev environment, not the design; full reasoning in `eval/RESULTS.md`.
- **10-topic sample output** (`sample_output/`): all 10 files generated and committed.
- **Design docs**: `design_note/design_note.md` (~1,339 words, diagram, "Ballast and
  Drift" section) and `design_note/failure_cases.md` (9 concrete, evidence-backed
  findings, not hypothetical) are both written. `README.md` has the provider manifest
  and AI-disclosure statement.
- **Catalogue is seeded** with a clean final dataset (all 10 sample topics ingested,
  test/dev data truncated first via `scripts/reset_demo_data.py`).

## Real bugs found and fixed while building (don't be surprised if you see these patterns elsewhere)

- Scripts invoked as `python -m X` need their own `load_dotenv()` call -- this bit
  `benchmark/harness.py` and `eval/precision_recall.py` both (crashed with
  `KeyError: 'GROQ_API_KEY'` partway through a run, after cached topics had already
  succeeded and masked the problem for a while).
- `pkill -f` does not reliably match `python -m package.module`-style processes in this
  environment on Windows/git-bash -- use `ps aux` to find the real PID and `kill -9
  <pid>` directly. Bit us twice (once thinking a stuck benchmark had restarted with new
  code when it hadn't; once thinking uvicorn had restarted with a config fix when the
  old process was still bound to the port).
- Groq's `qwen/qwen3.8-27b` has a hard ~1000 output-tokens-per-minute limit on this
  account's free tier -- any single request needing more gets a `429` outright, not a
  quality/cost tradeoff. `pipeline/groq_client.py` now has a per-model
  `MODEL_MAX_TOKENS_CAP` to defend against this.
- An oracle model asked to grade >5-6 candidates in one call can silently return fewer
  verdicts than requested (not an error -- just fewer JSON array entries). Fixed via
  chunking in `shared/oracle.py`; **not** retroactively fixed in `benchmark/harness.py`'s
  own separate `_grade_with` helper, so Part 3's own internal oracle-agreement numbers
  should be read as "N graded of M requested."
- A load test's own HTTP client can be the bottleneck, not the server: an early run
  showed p99=52s / 99.5% errors purely from httpx's default connection-pool limits,
  caught by comparing against a direct `curl` timing (sub-second) before it got
  reported as a real finding.
- The real, measured latency bottleneck turned out to be genuine cross-region network
  RTT from this dev machine to Neon's `us-east-2` database (confirmed via a direct
  `asyncpg.connect()` + `SELECT 1` benchmark: ~2s connect, ~300-650ms per trivial
  query, even fully unloaded) -- not application logic, not connection pooling. Two
  real design improvements were still made along the way regardless (fire-and-forget
  for fetch's non-critical writes, bigger connection pool), since they're correct
  production practice even though they didn't fix the root cause.

## Blockers / things only the user can do (unchanged in kind, still outstanding)

1. **Claim the Neon DB before 2027-01-02**: https://neon.new/claim/01a2c841-bb17-723b-9c6b-f8d76e2014aa
   -- still not done. This is now more urgent since the catalogue has real seeded data.
2. **GitHub repo + Vercel deployment** -- still need: repo name/visibility preference,
   confirmation to create it, `gh auth login` if not already authenticated, and
   `vercel login` (browser auth) run by the user before any deploy can happen.
3. **Demo video approach** -- still unresolved. Now that the UI/API exists (locally),
   this should actually be decided before more time passes.
4. **Vercel + sentence-transformers/torch size conflict** -- flagged earlier, still
   unresolved: `shared/embeddings.py` pulls in `torch`, which is far over Vercel
   serverless functions' size limit (~250MB). Needs a decision: lightweight
   dependency-free similarity fallback for the deployed instance vs. deploying the
   catalogue/pipeline somewhere else entirely and using Vercel only for a thin
   frontend. **Must be resolved before attempting the Vercel deploy step**, not
   discovered mid-deploy.
5. Local dev server state: uvicorn is currently running on `127.0.0.1:8000` against the
   live (claimed-pending) Neon database, seeded with the final 10-topic dataset. DB
   pool size was bumped to min=10/max=30 during latency testing.

## Next steps, in order

1. Resolve the Vercel/torch conflict (blocker #4) -- likely the lightweight fallback
   approach, to avoid standing up a second hosting provider.
2. Get GitHub/Vercel account actions from the user (blockers #1-2), then push + deploy.
3. Decide and execute the demo video approach (blocker #3).
4. Final pass: re-read all deliverables against the original PDF checklist one more
   time before calling this done (the audit done earlier in the conversation, now that
   everything referenced in it actually exists).

# State — read this first when resuming this project

## START HERE if resuming specifically for deployment (next session plan)

The user wants the **next session** to do the Render deploy fix and verification
**itself, via the Render MCP server**, rather than walking the user through the
dashboard by hand (what this session did, since the MCP server's tools weren't
loaded yet when the need came up mid-session).

**Do this first, in order:**
1. Run `claude mcp list` / `claude mcp get render`. The `render` MCP server was
   already added to this project's local config (`.claude.json`, scope: local) with
   API-key auth (`Authorization: Bearer <RENDER_API_KEY>` header) -- it showed
   **Connected** at the end of the prior session. If a fresh session doesn't see its
   tools yet, that's the same "added mid-session, not indexed until restart"
   limitation that blocked the prior session -- a clean new session should have it
   available from the start since the config is already saved. If `claude mcp get
   render` shows anything other than Connected, the API key may have been rotated
   or the header auth may need re-adding (see "Render MCP server setup" below).
2. Use the Render MCP tools (not manual dashboard instructions to the user, not raw
   `curl` against `api.render.com`) to:
   - Set env var **`PYTHON_VERSION=3.11.11`** on service `srv-dcqtvg942hec73cslka0`
     (workspace/owner `tea-d84tfkb7uimc7382al4g`). **Root cause, already diagnosed,
     do not re-diagnose**: the failed deploy (`dep-dcqtvgp42hec73cslm6g`, build
     `bld-dcqtvgp42hec73cslm70`) used Python 3.14.10 (Render's default) because the
     user created the service manually through the dashboard rather than via the
     `render.yaml` Blueprint flow, so the `PYTHON_VERSION` pin in `render.yaml` was
     never applied. Python 3.14 has no prebuilt wheel for `pydantic-core==2.27.2`
     (pinned, from late 2024), so pip tried to build it from source via
     Rust/maturin, which then failed separately because Render's build filesystem
     has a read-only cargo registry cache (`/usr/local/cargo/registry/...: Read-only
     file system (os error 30)`). Pinning Python to 3.11.11 avoids the source build
     entirely since that's a version these pinned package versions ship wheels for.
   - Also confirm the other `render.yaml` env vars (`DATABASE_URL`,
     `DATABASE_URL_DIRECT`, `GROQ_API_KEY`) are actually set on the service -- they
     were given to the user to paste manually during dashboard setup; verify via the
     MCP tool rather than assuming.
   - Trigger a new deploy, then poll the new deploy's status/logs via MCP tools
     (not the raw Logs API workaround used in this session) until it's live or
     fails again.
3. Once live, smoke-test the deployed URL directly (`/health`, `/fetch?topic=...`,
   confirm `X-Catalogue-Tide: ebb` header) -- same checks already done against the
   local uvicorn instance in this session, just against the real deployed URL now.
4. Update this file's "Blockers" section (below) once the deploy is confirmed live,
   and update the README with the live URL.

**Render MCP server setup (only if reconfiguring from scratch is actually needed):**
OAuth failed in this environment ("Incompatible auth server: does not support
dynamic client registration"), so this was set up with an API key instead:
`claude mcp add --transport http render https://mcp.render.com/mcp -H "Authorization:
Bearer <RENDER_API_KEY>"`. The key the user generated at
`dashboard.render.com/u/settings#api-keys` was used directly (it's stored in
`.claude.json`'s local MCP config, not in this repo -- never commit it). If it's
expired/rotated, the user will need to generate a new one.

**IDs for this service** (so they don't need to be rediscovered):
- Workspace/owner ID: `tea-d84tfkb7uimc7382al4g`
- Service ID: `srv-dcqtvg942hec73cslka0` (name: `adiiva-fun-facts`, service URL once
  live: `https://adiiva-fun-facts.onrender.com`, region: `virginia` -- same region
  family as Neon's `us-east-2`, good for latency)
- Failed deploy ID: `dep-dcqtvgp42hec73cslm6g` / build ID: `bld-dcqtvgp42hec73cslm70`
- GitHub repo (already created and pushed, public): `anishek1/adiiva-fun-facts`

---

Last updated: 2026-12-31 (second advisor review round, after the first one: caught and
fixed three more real issues before deployment — (1) the true+safe precision number
used an inconsistent denominator vs. the per-check table (now both use the same
both-present base: 89%, not 85%); (2) the Vercel deployment plan was architecturally
broken, not just a preference call — torch loaded at process startup regardless of
endpoint because `catalogue/main.py` imported `ingest` eagerly, and Vercel's serverless
size limit can't carry torch at all, so the deploy target changed to a container host
(Render, see `render.yaml`) and the import was also made lazy; (3) verified the live
Neon catalogue directly (12 topics incl. all 3 Mercury senses, 78 active facts, matches
sample_output exactly) instead of assuming the earlier chaotic seeding run left it
clean. Remaining work is the actual deploy/push/video steps, which need user actions.)

## Final, correct measured headline numbers (supersede anything said earlier in this
file or in chat before the advisor review round)

- **Cost**: $0.1116 per 1,000 kept facts (measured, ~4.5x under the $0.50 budget).
- **Precision** (brief's own definition: true + safe): **89%** (17/19, same
  both-present denominator as the true=90%/safe=100% per-check rows below -- an earlier
  number, 85%, used a different denominator and didn't reconcile with those rows; fixed
  in `eval/precision_recall.py` and `eval/RESULTS.md`, not just patched in this file).
  A separate, stricter "all 6 checks pass" metric is 10% -- not a contradiction, a
  different and narrower question; the gap is concentrated in Fun (11% agreement) and
  Fits_age (59%), while True/Safe/Clear/Neutral sit at 90-100%. One of the two
  remaining True-check misses is a genuine, if minor, factual error
  (octopuses/squids/cuttlefish share a class, not a family) -- flagged as the most
  important correctness finding, not buried.
- **Recall**: 98.5% estimate, explicitly not statistically meaningful at n=2 rejected
  candidates.
- **Latency**: cross-region (this dev machine to Neon's us-east-2) gives p99≈4s, fully
  root-caused (not hand-waved) to WAN RTT via a direct `asyncpg` benchmark. Co-located
  (local Postgres via conda, same mechanism the production design requires) gives
  **p99=11ms at 200rps, 0 errors** -- meets the brief's target with real headroom. 300rps
  shows tail degradation, 500rps collapses -- that's the honest single-instance ceiling,
  not the design's ceiling (2000rps needs horizontal scaling, already in the design
  note).
- Part 3 benchmark recommendation unchanged: `openai/gpt-oss-20b` for production.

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
2. **GitHub repo + Render deployment -- in progress, not done.** GitHub repo created
   and pushed (public, `anishek1/adiiva-fun-facts`). Render service created manually
   via dashboard (not the `render.yaml` Blueprint flow -- the user picked "New Web
   Service" and entered build/start commands by hand), which is *why* the first
   deploy failed: Render defaulted to Python 3.14, `render.yaml`'s `PYTHON_VERSION`
   pin never got applied since Blueprint wasn't used. Root cause fully diagnosed,
   fix identified (`PYTHON_VERSION=3.11.11` env var), not yet applied -- **see "START
   HERE if resuming specifically for deployment" at the top of this file** for the
   exact next-session plan (now via the Render MCP server, not manual dashboard
   instructions).
3. **Demo video approach** -- still unresolved. Now that the UI/API exists (locally),
   this should actually be decided before more time passes.
4. **Vercel + torch conflict -- resolved by changing the deploy target, not by removing
   torch.** Confirmed this was architectural, not cosmetic: `catalogue/main.py`
   imported `ingest` (which imports `shared.embeddings` -> `sentence_transformers` ->
   torch) at module load, so the process loaded torch on startup regardless of which
   endpoint was hit -- Vercel's ~250MB serverless size limit can't carry that at all.
   Fixed the import to be lazy (now inside the `/ingest` handler in
   `catalogue/main.py`, so `/fetch` et al. never touch torch), but still switched the
   deploy target to a container host (Render; config in `render.yaml` at repo root)
   since `/ingest` genuinely needs torch and no serverless function can carry it.
   **Still needs from the user**: a Render account (or equivalent container host) and
   linking the GitHub repo once it exists -- see blocker 2.
5. Local dev server state: uvicorn is currently running on `127.0.0.1:8000` against the
   live (claimed-pending) Neon database, seeded with the final 10-topic dataset. DB
   pool size was bumped to min=10/max=30 during latency testing.
6. A standalone conda environment `pgtest` (at the system conda install, not this
   project's venv) was created purely for the co-located latency test -- it has
   Postgres 17 + pgvector server binaries, data dir at `C:\Users\anish\pgtest_data`,
   currently **stopped** (not running). Harmless to leave in place (it's a separate
   conda env, doesn't touch this project's venv or dependencies) or remove later with
   `conda env remove -n pgtest` + deleting the data dir. Not part of the deliverable,
   just the evidence behind the latency finding in `eval/RESULTS.md`.

## Next steps, in order

1. Get GitHub + Render account actions from the user (blockers #1-2), then push +
   deploy (`render.yaml` is ready; just needs the repo created and env vars set in the
   Render dashboard).
2. Decide and execute the demo video approach (blocker #3).
3. Final pass: re-read all deliverables against the original PDF checklist one more
   time before calling this done (the audit done earlier in the conversation, now that
   everything referenced in it actually exists).

## Second advisor review round (this session) -- what was checked and fixed

- **Neon catalogue verified directly**, not assumed: queried `topics`/`facts` tables
  over `DATABASE_URL_DIRECT`. Result: 12 topics (10 sample topics + Mercury's 2 extra
  disambiguated senses = Freddie Mercury, Mercury (element)), 78 active facts total,
  zero orphaned/non-active rows -- matches `sample_output/` exactly. The earlier
  concern (transient Wikipedia failures / overlapping timed-out runs during seeding)
  did not leave any mess behind; confirmed, not hand-waved.
- **Precision denominator inconsistency fixed**: `eval/precision_recall.py`'s
  `true_and_safe` count was computed over all oracle-graded verdicts (`kept_graded`),
  while the per-check table's `true`/`safe` rows only count verdicts where that
  specific check's data was present in both pipeline and oracle output. This meant
  precision's denominator (25) didn't match true's (20) or safe's (19), and the
  resulting 85% didn't reconcile with 90%/100%. Fixed to use the same both-present
  filter (`true_safe_pairs`), recomputed directly from the already-saved
  `eval/precision_recall_detail.json` (no new API spend): **89% (17/19)**. Code fixed
  so a future rerun computes this correctly, not just this one number patched by hand.
- **Vercel/torch -- see blocker #4 above.** Lazy import fix in `catalogue/main.py` +
  deploy target changed to Render (`render.yaml` added).

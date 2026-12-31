# Measured evaluation (deliverable 6)

All numbers below are measured by actually running the system (`eval/precision_recall.py`,
`eval/load_test.py`), not estimated. Methodology for each is stated alongside the
number, per the brief's "and how you know."

## Precision: of the facts kept, how many are really true and safe

**Methodology**: ran the real default pipeline (`openai/gpt-oss-20b`) across 10 topics
(octopus, volcanoes, the moon, Mercury, godzilla, Ganesha, penguins, the Great Wall of
China, spiders, rainbows), producing 78 kept facts total. A random sample of 25 kept
facts was independently re-graded, check-by-check, by the oracle (`qwen/qwen3.8-27b`
via Groq — see `shared/oracle.py` and `design_note/failure_cases.md` #7 for why this is
the oracle instead of OpenAI).

**The brief's own definition of precision is "how many are really true and safe"** —
not "passes every one of the 6 LLM-judged checks." An earlier pass of this evaluation
conflated the two and reported a much stricter, misleading headline number; corrected
here.

**Precision (true + safe, per the brief's definition): 89%** (17/19 facts where the
oracle returned a usable verdict on *both* the true and safe checks — same
both-present denominator used in the per-check table below, so this number is
directly comparable to the true=90%/safe=100% rows rather than computed on a
different, inconsistent base). This is the number that answers the brief's actual
question, and it's strong.

**Two bugs were found and fixed while producing this number**, both the kind that
would have quietly corrupted the result if not caught by reading actual disagreements
rather than trusting the aggregate:
1. A chunking bug in `shared/oracle.py`: when the oracle under-returned verdicts for a
   batch, subsequent verdicts silently shifted position, pairing one candidate's text
   with a *different* candidate's verdict. Caught by finding a Ganesha fact whose
   "disagreement reason" was about octopus/cephalopod taxonomy. Fixed by placing each
   verdict at its self-reported index instead of positional concatenation.
2. The oracle was only ever told the bare typed topic ("Mercury"), never which
   disambiguated sense a fact belonged to — causing it to wrongly judge Freddie-Mercury
   and Mercury-the-element facts as off-topic against the planet. Fixed by passing the
   resolved sense.

**Separately, a stricter "quality calibration" metric — all 6 LLM-judged checks passing
at once — is only 10%.** This is not a contradiction with the 85% precision number; it's
a different, narrower question, and the per-check breakdown shows exactly where the gap
is:

| check | agreement with oracle | n |
|---|---|---|
| true | 90% | 20 |
| safe | 100% | 19 |
| **fun** | **11%** | 19 |
| **fits_age** | **59%** | 17 |
| clear | 94% | 16 |
| neutral | 100% | 15 |

**True, Safe, Clear, and Neutral are solid** (90-100% independent agreement). **Fun and
Fits_age are the real, confirmed problem** — the oracle rejects facts like "Mercury's
liquid range is the narrowest of any metal at normal conditions" and "Spiders are the
biggest group of arachnids in the world" specifically because they're dry/technical
rather than surprising to a child, exactly the failure mode already found by hand on
ISO 9001 and octopus (`design_note/failure_cases.md` #1), now confirmed quantitatively
and with correct data alignment. **This is the single most important correctness
finding in this evaluation**, and it's a Fun/Fits_age calibration issue, not a
true/safe reliability issue.

**On the two remaining "true" disagreements (post-fix), one is a genuine, if minor,
factual imprecision — not an oracle nitpick**: "Octopuses belong to the same family as
squids and cuttlefish" overstates the relationship (they share the same *class*,
Cephalopoda, but belong to different orders — family is a much more specific rank).
This is a real finding, not a false alarm: a technically-false claim passed the
pipeline's own True check and would have been served to a child as fact. It's noted in
`design_note/failure_cases.md` as a correctness gap, not dismissed as grader pickiness
the way the Fun-check disagreements can be. The second disagreement (a Freddie Mercury
fact framed with "In the story...") is closer to a phrasing critique than a factual
error, and is read as oracle pickiness rather than a real miss.

A structural caveat still applies regardless of the above: the same oracle model
showed much higher agreement when grading a *different* product model (`qwen` grading
`gpt-oss-120b`'s output got 1/4, 1/4, 0/2, 1/4, 1/4 across topics in Part 3's
benchmark, vs. `gpt-oss-120b` grading `qwen`'s own output getting 3/3, 3/3, 2/2, 4/4,
0/1) — see `benchmark/RESULTS.md`. The numbers above should be read as measured
against one capable but not infallible judge, not as absolute, provider-independent
ground truth.

## Recall: how many good facts were thrown away

**Methodology**: a random sample of the *rejected* candidates from the same 10-topic
run (2 of 2 available — Mercury was the only topic with any rejections in this sample)
was independently re-graded the same way. Recall = estimated true positives /
(estimated true positives + estimated false negatives), extrapolating the sampled
agreement rates to the full kept (78) and rejected (2) populations.

**Headline number: 98.5%.** With only 2 rejected candidates total across 10 topics (the
pipeline rejected very little in this run), this number is **not statistically
meaningful** — it is reported because it is what the methodology produced, not because
it should be trusted at face value with n=2. The low volume of rejections this round is
itself informative: on well-documented topics with a capable grounding source, this
pipeline's verification is not aggressively throwing away candidates.

**A related honesty note on the sample itself**: 8 of the 10 eval topics produced zero
rejected candidates at all; only Mercury rejected anything (2, out of 21 generated).
This is a symptom of the same Fun/Fits_age leniency documented above, not a separate
issue — the verifier is permissive enough that it rarely rejects anything on
well-documented topics, which is exactly why the rejected-candidate sample size is too
small for recall to be a confident number (next paragraph). The 10-topic sample
output deliverable (`sample_output/`) has the same shape for the same reason: most
files show 100% keep rates, and Mercury is the one file demonstrating the reject path
with real reasons attached.

**Explicit scope limitation** (stated plainly, not hidden): this measures *verifier*
recall — good candidates that were generated and then wrongly rejected. It cannot
measure *generation* recall (good facts the generator never proposed at all), since
there's no ground-truth set of "every good fact about octopuses" to check completeness
against.

## Cost per 1,000 kept facts, and where the money goes

**Measured, all-cached cost to produce the 78 kept facts above: $0.008702 total →
$0.1116 per 1,000 kept facts.** Comfortably inside the brief's $0.50/1,000 ceiling (about
4.5x headroom), with no retries triggered in this run.

Where it goes: 100% LLM tokens (one batched generation call + one batched verification
call per topic-sense, via `openai/gpt-oss-20b`). Wikipedia grounding fetches are free
(public API). The "New"/dedup embedding check runs locally (`sentence-transformers`, no
API cost). This cost figure does **not** include oracle-grading spend, since that is an
evaluation cost, never a production cost — the oracle never runs as part of what
actually gets kept or served (see "no hand-labeling" in `plan.md`).

## Fetch latency under load, and how it was tested

**Methodology**: `eval/load_test.py` fires concurrent `/fetch` requests at a target
rate against the locally-running catalogue API (`http://127.0.0.1:8000`, the same
FastAPI app code that would be deployed — not the Vercel serverless deployment, see
"Ballast and Drift" for why that distinction matters). Tested in two configurations to
separate the design's own latency from this environment's network geography.

**Configuration 1 — against the actual Neon database (cross-region from this dev
machine).** At 10 rps (clean, no errors): p50 = 3,087ms, p99 = 3,993ms — far above the
50ms target. Root-caused, not hand-waved: a direct benchmark of the database connection
itself (`asyncpg.connect()` + `SELECT 1`, bypassing the API) showed **~2s to open a
connection and ~300-650ms per trivial query**, even fully unloaded. The load-test client
and API server are both on `127.0.0.1` (`curl`'s `time_connect` = 0.0008s — not the
bottleneck), so this is entirely the server's own round trip to its database, which
turned out to be geographically distant (this dev machine's detected timezone is
`Asia/Calcutta`; Neon's database region is `us-east-2`, i.e. genuine cross-continent WAN
latency on every query).

**Configuration 2 — against a local Postgres instance (same host, same process, both
`pg_trgm` and `pgvector` enabled; reseeded from cache at $0 cost), isolating the
design's own per-request cost from that network distance.** Single `curl` request:
4.9ms total. Under sustained concurrent load:

| target rps | p50 | p95 | p99 | errors |
|---|---|---|---|---|
| 200 | 5.3ms | 8.9ms | **11.0ms** | 0 / 1999 |
| 300 | 8.0ms | 66.0ms | 214ms | 0 / 2996 |
| 500 | 28,179ms | 37,618ms | 40,232ms | 2 / 4380 |

**A single warm, co-located instance meets the brief's p99<50ms target comfortably at
200 rps**, with the full correctness guarantees intact (reader-history and popularity
writes are awaited, not fire-and-forget — see below). 300 rps shows real tail-latency
degradation (connection-pool contention under this instance's pool size), and 500 rps
is a genuine queueing collapse once arrival rate exceeds what one process can drain —
this is the actual, honest single-instance ceiling for this configuration, not a
reflection of the design's ceiling at the brief's target scale (2,000 rps), which the
design note's scaling section addresses with horizontal autoscaling and a cache layer
in front of Postgres, not a single process.

**Two real bugs were caught and fixed while getting this number, not glossed over**:
(1) the test harness's own HTTP client was briefly the bottleneck — an early run
against Neon showed p99=52s almost entirely from httpx's default connection-pool
limits, caught by comparing against a sub-second direct `curl` before being reported;
(2) an earlier version of this fix moved the fetch path's two non-critical writes
(mark-served, popularity bump) to a fire-and-forget background task to cut round
trips under the (at-the-time-unexplained) latency — this would have silently broken
"never the same fact twice to the same reader" on any write failure, since an
unawaited task's exception is never surfaced or retried. Once the real bottleneck
(network distance, not request shape) was correctly diagnosed, this was reverted back
to awaited writes (configuration 2's numbers above reflect the corrected, fully-correct
version), losing only a few milliseconds of headroom at 200 rps in exchange for the
guarantee actually holding.

**Honest summary**: the design itself, measured co-located, meets the brief's latency
target with real headroom at a single instance's practical capacity. The cross-region
number is a property of this specific dev environment (confirmed by direct
measurement, not assumed), and the fix is exactly what the design note's scaling
section already specifies: co-located compute and database, and a caching layer so
most fetches never make the database round trip at all.

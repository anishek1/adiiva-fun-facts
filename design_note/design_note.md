# Design note — verified fun facts at scale

## Architecture

```mermaid
flowchart TB
    subgraph Part1["Part 1 — Generate & Verify"]
        T["POST /generate or CLI\n(\"Mercury\", \"octopus\", ...)"] --> R["Wikipedia resolve\n(search, summary + article text,\ndisambiguation -> up to 3 senses)"]
        R -->|"0 senses /\nthin extract"| Z["return zero facts\n(no LLM call, $0)"]
        R --> G["Generate\n(1 batched LLM call per sense,\ngrounded in the Wikipedia extract,\nmodel cites evidence_snippet)"]
        G --> GC["grounding cross-check\n(rule-based: is evidence_snippet\nverbatim in the source text?)"]
        GC --> V["Verify\n(1 batched LLM call:\ntrue/safe/fun/fits_age/neutral,\n+ rule-based clear check)"]
        V --> D["within-run New check\n(local embeddings, cosine dedup)"]
        D --> K["kept (best-first, capped at 10)\n+ rejected, each with reason"]
        K --> CACHE[("rerun cache (Postgres)\nkeyed on topic+source hash+model+prompt")]
    end

    K --> ING["insert kept facts\n(dedup against the topic's stored facts,\ntyped words saved as an alias)"]
    BQ["backfill worker"] --> T

    subgraph Part2["Part 2 — Store & Fetch"]
        ING --> PG[("Postgres: topics, topic_aliases,\nfacts, reader_fact_history,\naudit_log, backfill_queue")]
        FQ["/fetch\n(topic, reader_id, age, strictness)"] --> RES["topic resolution\n(exact -> alias -> pg_trgm fuzzy,\nzero LLM calls)"]
        RES --> PG
        PG --> BQ
        PG --> FIL["filter: active status,\nage band, safety strictness,\nexclude reader's history"]
        FIL --> OUT["facts, best-first\n+ X-Catalogue-Tide: ebb"]
        PULL["/admin/pull"] --> PG
        AUD["/audit/:fact_id"] --> PG
    end
```

## Part 1 — reasons for the choices

**Grounding is a topic-level Wikipedia fetch, not a per-fact search call.** It reads the
article text (first 6,000 characters), not only the summary: summaries are mostly taxonomy
and dates, and with them "cow" kept no facts at all. The cost
ceiling ($0.50/1,000 kept facts, everything included) rules out per-fact live search —
search APIs run $0.001–0.005/query, 10–50x the entire per-candidate budget. A single
free Wikipedia fetch per topic, amortized across up to 10 kept facts, is what makes the
budget achievable at all, and it doubles as the citable evidence the brief requires for
auditability.

**Two LLM calls per topic-sense, not one per candidate or per check.** One batched
generation call proposes up to 15 candidates (each citing its own evidence snippet);
one batched verification call judges all of them against every subjective check at
once. Measured cost is $0.18 per 1,000 kept facts; the rubric's
own dedup example ("Octopus hearts: three of them.") was correctly refused at 0.893
cosine similarity to an already-kept fact in the same run.

**Grounding has a rule-based override, not just an LLM's own say-so.** Every cited
evidence snippet is checked programmatically against the source text (near-verbatim
match); if it doesn't appear, the True check fails regardless of what the verifier
model claims. This caught a real case on "Mercury (planet)" during testing — a
plausible-sounding but paraphrased (not quoted) claim was correctly rejected. This is a
deliberate precision-over-recall choice; see "Ballast and Drift."

**"Clear on its own" is split: rule-based length/sentence-count, LLM-judged
stands-alone-ness.** The two deterministic sub-conditions (≤140 chars, one sentence)
never flip-flop between runs; only the "names its subject" judgment needs a model.

**Rerun comparability is a cache, not a hope.** Candidates and verdicts are memoized by
(topic, Wikipedia-snapshot hash, model+prompt version) — a rerun with unchanged inputs
returns byte-identical content at $0 new spend, rather than relying on low temperature
to coincidentally reproduce the same answer. Catalogue-level "New" dedup is
deliberately a *separate*, later step (at insert) — it's expected to vary run to run as
the catalogue grows, which is correct behavior, not a break of comparability.

**Disambiguation resolves to up to 3 named senses, each run independently,** sharing the
limit of 10 facts per topic. "Mercury"
was detected as a Wikipedia disambiguation page and correctly split into the planet,
Freddie Mercury, and the element, each producing its own fact set under its own
canonical name. The sense-detection heuristic (top search hits minus the disambiguation
page itself) is approximate — see failure cases.

## Part 2 — reasons for the choices

**The fetch path makes zero LLM calls.** Topic resolution is exact-match → seeded alias
table → `pg_trgm` fuzzy match, all against indexed columns. This is the only way
p99<50ms is reachable at all; an LLM call on the hot path would make the latency target
structurally impossible regardless of infrastructure.

**Two independent filter axes, not one.** Baseline Safe is a hard gate at verification
time (an unsafe fact is never stored). "How strict the caller wants safety to be" is a
*second*, graded axis on top of that: facts carry sensitivity tags (danger, death,
predation, poison, disease, disaster, violence) and a caller's strictness level
(`relaxed`/`standard`/`strict`) maps to which tags get excluded — a true-and-safe fact
like "some mushrooms are poisonous to eat" can still be filtered out for a stricter
caller without it ever having failed the Safe check itself.

**Dedup refusal and the pull/audit trail are both real, not simulated.** Insert-time
dedup (pgvector cosine similarity, threshold 0.88) was tested against the brief's own
example pair and correctly refused the near-duplicate. Pulling a fact sets it inactive
and writes a reasoned audit-log entry; in the prototype (no cache layer yet — see
below) this is visible to the very next fetch, i.e. effectively instant.

**No cache layer in the prototype.** At small scale, indexed Postgres queries alone
comfortably clear the latency bar, and skipping Redis avoids an extra account/dependency
for a demo. This is a scale-dependent choice, not a permanent one — see below.

**Unknown topics get a fast empty response *and* an async backfill enqueue.** A fetch
for a topic with no facts never blocks waiting for generation; it returns immediately
and drops the topic into `backfill_queue` for Part 1 to pick up later.

**The model picks tags; a keyword rule backs it up.** The verifier almost never volunteered
sensitivity tags, so words such as war, prey or poison also tag a fact. It over-tags, which
only hides a fact from a stricter caller.

**Embeddings run in-process through ONNX.** Same MiniLM vectors as the PyTorch version, and
the service uses about 220 MB, so it fits a 512 MB instance.

**The public URL is guarded.** `/generate` is rate limited because each call spends quota;
`/ingest` and `/admin/pull` need a token, so nobody can insert unverified facts.

## Scaling to the brief's numbers

**100,000 kept facts a day.** A topic sense keeps about 9 facts, so this is about 11,000
senses and 22,000 model calls a day, roughly 15 a minute, at about $18 a day. That is within
Groq's paid Developer limits (250,000 tokens and 1,000 requests a minute for `gpt-oss-20b`)
and far beyond the free tier this prototype runs on (8,000 tokens a minute, about 100
requests a day). A queue with a few workers is enough; batch pricing could lower the bill.

**Serving (50M facts, 1M topics, 5M readers, 2,000 fetches/s, p99 < 50 ms).**

- One process was measured at 200 fetches/s with p99 9 ms, so plan 12 to 15 stateless
  instances behind a load balancer.
- Redis caches topic resolution and each topic's ranked fact list. A pull must then delete
  the affected cache entries as well as update Postgres.
- Reader history moves to a Redis set or bitmap per reader, capped, with old entries archived.
- Postgres holds about 3.5 KB per fact (mostly the embedding and check results), about
  300 GB with indexes: one primary with read replicas, `facts` partitioned by topic. The
  vector index is used only when inserting.

**Estimated monthly cost** (estimates from list prices, not measured):

| Item | USD per month |
|---|---|
| Generation and verification, 3M kept facts | about 550 |
| Managed Postgres, 300 GB plus one replica | 400 to 700 |
| Redis for cache and reader history (about 50 GB) | 200 to 500 |
| API instances, 12 to 15 small ones | 200 to 450 |
| **Total** | **about 1,350 to 2,200** |

## Ballast and Drift

Every design choice here trades something away. The grounding override (reject a
true-sounding fact if its evidence isn't quoted verbatim) is **ballast**: it anchors the
pipeline against hallucination at the cost of **drift** away from recall — a true,
well-paraphrased fact can be wrongly thrown out. The disambiguation heuristic (search
results minus the first hit) is light ballast for a real problem (Mercury, Godzilla-style
ambiguity) but will drift on messier disambiguation pages with more than three senses or
unusual link structures. Skipping a cache layer in the prototype is ballast against
scope creep and an extra account dependency, but it means the prototype's "pull is
instant" guarantee is itself a form of drift — it holds *only* because there's no cache
yet, and the design note's own scaling section is what keeps that honest rather than
accidentally overstating what the prototype proves. The two-call-per-topic batching is
ballast against cost and latency blowup, at the drift cost of coarser-grained retries:
if one candidate's JSON is malformed, the whole batch's parse can fail rather than just
that one candidate (mitigated by retries, not eliminated).

## AI-assistant and provider disclosure

Built with Claude Code (Anthropic) as the coding assistant throughout; git commit
authorship is the human author's own. Providers: Groq (`openai/gpt-oss-20b` default,
`openai/gpt-oss-120b` and `qwen/qwen3.8-27b` benchmarked), Neon Postgres (`pg_trgm`,
`pgvector`), local `all-MiniLM-L6-v2` embeddings via ONNX (`fastembed`), Wikipedia
REST/Action API, Render for deployment. Full detail in `README.md`.

# Measured evaluation (deliverable 6)

Measured on 2026-12-31 by `eval/precision_recall.py` and `eval/load_test.py`. Raw outputs:
`eval/summary.json` and `eval/precision_recall_detail.json`.

## Method

- **Topics:** honey bee, Saturn, giraffe, Eiffel Tower, lightning, penguin. None was looked
  at while the prompts were being tuned (the 11 sample topics were, so they are not used here).
- **Pipeline:** `openai/gpt-oss-20b` for generation and verification, prompt version v3.
- **Judge:** `qwen/qwen3.8-27b`, a different model family, grades a random sample check by
  check. No fact was labelled by hand. The judge never affects what is kept or served.

The pipeline kept 53 facts and rejected 14: 7 failed a check, and 7 passed every check but
ranked below the limit of 10 per topic.

## Precision: of the facts kept, how many are true and safe

**96% (23 of 24 sampled).** With a sample this small the 95% interval is roughly 80% to 99%.

The one miss is a safety call: "Royal jelly and bee venom are used in alternative medicine",
which the judge failed for implying a medical use of venom. No sampled fact was judged untrue.

A stricter question, whether the judge passes **all** checks, gives **54% (13 of 24)**:

| Check | Pipeline and judge agree |
|---|---|
| true | 100% |
| safe | 96% |
| clear | 100% |
| neutral | 100% |
| fits_age | 83% |
| **fun** | **58%** |

So the weak point is taste, not correctness: the pipeline calls a fact fun more readily than
the judge does.

## Recall: how many good facts were thrown away

**93% estimated.** All 7 facts that failed a check were re-graded; the judge thought 2 of them
were good. Estimated good facts kept = 53 x 13/24 = 28.7, lost = 2, recall = 28.7 / 30.7.

- n = 7 is small, so read this as "a few good facts are lost", not as a precise rate.
- Both lost facts failed only the True check. "Saturn radiates 2.5 times more energy than it
  gets from the Sun" was rejected because its evidence was not quoted word for word.
  "Lightning heats air to 30,000 °C, hotter than the Sun's surface" was rejected because the
  comparison with the Sun is not in the source, even though the judge accepted it. Both are
  the price of grounding every fact in the source.
- The 7 facts cut by the 10-per-topic limit are not counted as lost by the checks.
- This measures the checks only. It cannot count good facts the generator never proposed.

## Cost per 1,000 kept facts

**$0.18** ($0.0094 for 53 kept facts), against a limit of $0.50. Prices are Groq's published
list prices on 2026-12-31 ($0.17 per million input tokens, $0.36 per million output) applied
to each call's real token usage. All of it is model tokens: one generation call and one
verification call per topic sense. Candidates that are not kept are included in the cost.
Wikipedia is free and embeddings run in-process. Judge calls are an evaluation cost and are
not included.

This replaces an earlier $0.11 figure, which used wrong prices and shorter source text.

## Fetch latency under load

`eval/load_test.py` sends `/fetch` requests at a fixed rate for 10 seconds, from the same
machine as the server, with Postgres (pg_trgm and pgvector) also on that machine. Topics:
octopus, godzilla and one unknown topic. Latency is timed at the client, so it is an upper
bound on server time.

| Target rate | Requests | Errors | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 100/s | 1,000 | 0 | 3.7 ms | 5.7 ms | 13.3 ms |
| 200/s | 2,000 | 0 | 4.1 ms | 6.4 ms | **8.6 ms** |
| 300/s | 3,000 | 0 | 4.6 ms | 2,009 ms | 4,763 ms |

One process meets the p99 < 50 ms target at 200 requests a second and does not at 300.
2,000 a second needs roughly ten or more such processes plus a cache; that is argued in the
design note, not measured.

The database must sit next to the server. From this development machine to the Neon database
in `us-east-2`, a single fetch took seconds, almost all of it network round trips. The live
deployment's latency is a separate measurement.

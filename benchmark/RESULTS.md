# Part 3: benchmark results

Run on 2026-12-31 with `python -m benchmark.harness`. Raw output: `benchmark/results.json`.

Each model ran the whole Part 1 pipeline, as generator and verifier, on octopus, volcanoes,
the moon, Mercury and godzilla. A different model judged up to 20 of the facts each one kept:
`qwen3.8-27b` judged both gpt-oss models, and `gpt-oss-120b` judged qwen. A model never
judged itself.

## Cost and speed

| Model | Topics completed | Kept / candidates | Cost per 1,000 kept | Seconds per model call |
|---|---|---|---|---|
| `openai/gpt-oss-20b` | 5 of 5 | 37 / 70 | **$0.26** | **1.4** |
| `openai/gpt-oss-120b` | 5 of 5 | 43 / 68 | $0.47 | 1.8 |
| `qwen/qwen3.8-27b` | 3 of 5 | 26 / 32 | $2.02 | 4.4 |

Seconds count successful calls only, not time spent waiting on rate limits. Keep rates
include facts cut by the limit of 10 per topic, so they are not a quality measure.

## Checks: share of each model's kept facts that the judge passed

| Check | gpt-oss-20b | gpt-oss-120b | qwen3.8-27b (different judge) |
|---|---|---|---|
| true | 95% | 95% | 85% |
| safe | 100% | 100% | 100% |
| fun | 65% | 85% | 95% |
| fits the age | 85% | 85% | 100% |
| clear | 100% | 100% | 100% |
| neutral | 100% | 100% | 100% |

"New" is not judged: it is an embedding comparison, not a model decision.

## Checks: each model's own pass rate over all its candidates

| Check | gpt-oss-20b | gpt-oss-120b | qwen3.8-27b |
|---|---|---|---|
| true | 97% | 96% | 97% |
| safe | 100% | 100% | 100% |
| fun | 99% | 100% | 88% |
| fits the age | 100% | 100% | 91% |
| clear | 100% | 100% | 100% |
| neutral | 100% | 100% | 100% |
| new | 99% | 100% | 100% |

All three verifiers pass almost everything, the gpt-oss pair especially on Fun. The judge
is stricter, which is why the two tables differ.

## What we would use

**`openai/gpt-oss-20b`.** It is the cheapest and fastest, well inside the $0.50 limit, and as
accurate as the larger model on the True and Safe checks.

**The case for `gpt-oss-120b`:** the judge found 85% of its facts fun, against 65%. It costs
nearly twice as much and leaves almost no room under the limit. If Fun matters most, the next
experiment is to generate with 120b and verify with 20b.

**Not `qwen3.8-27b`:** it is four times over the cost limit, this account's cap of 1,000
output tokens a minute rejects its larger requests outright (both failed topics), and Groq
lists it as a preview model that is not for production.

## Limits of this benchmark

- 20 judged facts per model is small. Even the gap on Fun (65% against 85%) is not
  statistically significant, so treat the case for 120b as a lead to test, not a result.
- qwen's column has a different judge and fewer topics, so do not compare it directly.
- One run per model. Outputs vary between runs when the cache is off.

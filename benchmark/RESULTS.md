# Part 3 — benchmark results

Models compared: all chat-capable models actually available on this Groq account
(confirmed via `GET /openai/v1/models`, not assumed): `openai/gpt-oss-20b` (Part 1's
default), `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`. Each ran the real Part 1
pipeline (generation + verification) across the same 5 topics (octopus, volcanoes, the
moon, Mercury, godzilla). Oracle grading used a non-self-grading assignment: qwen
graded the two gpt-oss models' output, gpt-oss-120b graded qwen's.

## Raw numbers

| model | kept | rejected | keep rate | total cost | avg latency/topic | cost/1000 kept |
|---|---|---|---|---|---|---|
| `openai/gpt-oss-20b` | 49 | 2 | 96% | $0.00550 | 1.0s | $0.112 |
| `openai/gpt-oss-120b` | 32 | 1 | 97% | $0.00670 | 1.2s | $0.209 |
| `qwen/qwen3.8-27b` | 13 | 12 | 52% | $0.00467 | 76.6s | $0.359 |

(Cost/1000 figures are from this small 5-topic sample, not the full measured
evaluation — see `eval/precision_recall.py` output for the broader measured cost.)

## The result that actually matters most: qwen cannot meet the throughput constraint

`qwen/qwen3.8-27b` hit a hard, account-level output-tokens-per-minute limit (~1000
OTPM) on this Groq account's free/on-demand tier, observed directly as `429
rate_limit_exceeded` errors whose message named the limit explicitly. Average latency
per topic was **76.6 seconds** against gpt-oss's ~1 second — a 65-80x difference driven
entirely by rate-limit backoff, not model speed. At this throughput, qwen cannot
plausibly reach the brief's 100,000-kept-facts/day target on this tier regardless of
any quality consideration; Groq's own error message points at a paid "Dev Tier" as the
fix. This alone is close to disqualifying for production use as configured, independent
of fact quality.

## A confound that must be named, not glossed over: the two oracles disagree in temperament, not just in what they're grading

Oracle agreement rates look dramatically different depending on which model did the
grading:

- qwen grading gpt-oss-20b: 2/4, 1/4, 1/4, 1/5, 0/4 (consistently low)
- qwen grading gpt-oss-120b: 2/4, 1/4, 0/2, 1/4, 1/4 (consistently low)
- gpt-oss-120b grading qwen: 3/3, 3/3, 2/2, 4/4, 0/1 (consistently high)

Read naively, this would suggest qwen's own kept facts are much higher quality than
either gpt-oss model's. That conclusion does not survive scrutiny: qwen's raw keep rate
(52%) is far *worse* than both gpt-oss models' (96-97%), and manual spot-checking of
gpt-oss-20b's actual output (see `sample_output/`, `design_note/failure_cases.md`)
found generally sound, grounded facts with one specific, narrow calibration issue
(Fun-check leniency on dry topics), not wholesale bad quality. The far more likely
explanation is that **qwen is simply a stricter grader than gpt-oss-120b**, and the
benchmark's cross-model agreement numbers are measuring grader temperament at least as
much as they're measuring the graded model's quality. A fair comparison would need a
third, neutral judge not drawn from the same pool of models under test -- exactly the
role OpenAI was meant to play before its key turned out to have no billing credits (see
`design_note/failure_cases.md` #7). **This is reported as a limitation of this specific
benchmark, not papered over with a confident-sounding score.**

## What we'd use, and why

**`openai/gpt-oss-20b`** for production, for structural reasons that don't depend on
resolving the oracle-asymmetry question above: highest keep rate (96%), lowest cost,
fast and stable (no rate-limit issues observed), and independently spot-checked to
produce grounded, auditable facts. `openai/gpt-oss-120b` is a reasonable fallback if
20b's known Fun-check calibration gap (see failure cases) turns out to need a larger
model to fix -- it showed a similar keep rate at roughly 1.3x the cost, with no
rate-limiting problems either. `qwen/qwen3.8-27b` is not recommended for this product
on this account tier: its throughput ceiling alone rules it out regardless of any
quality question, though a paid tier could change that calculus and would be worth
revisiting if quality concerns about gpt-oss persist.

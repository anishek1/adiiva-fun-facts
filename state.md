# State: read this first when resuming

Last updated 2026-12-31. Original design reasoning is in `plan.md`.

## Deployed and working (2026-12-31)

https://adiiva-facts.onrender.com (service `srv-dcqvojmgekts738ad2vg`, workspace
`tea-d84tfkb7uimc7382al4g`, auto-deploys from `master`). Checked live: web page, `/health`,
`/generate` on a new topic (axolotl), `/fetch` with no repeats, the tide header, ambiguous,
misspelled and unknown topics, `/disambiguate`, `/admin/pull` with and without a token, and
`/audit`. `WIKIPEDIA_USER_AGENT` is set on Render; without a contact Wikipedia returns 403.

Live `/fetch`, 40 sequential requests from the user's machine: p50 578 ms, p95 1292 ms
(after TLS setup: 350 ms and 1106 ms; includes network to Ohio, so not comparable with the
local p99). Leave the old failed service `srv-dcqtvg942hec73cslka0` alone.

Facts stored before the opening-pronoun rule are still active: #37, #103, #164, #180-#185,
#187. Fact #188 was pulled on 2026-12-31 as the live test of `/admin/pull`.

Known bad evidence in the live catalogue: axolotl fact #179 quotes a sentence that does not
support it. Not pulled; the user has not decided.

## Measured (details in `eval/RESULTS.md` and `benchmark/RESULTS.md`)

- Precision 96% (23/24), recall about 93% (7 rejects), unseen topics.
- $0.18 per 1,000 kept facts.
- `/fetch` p99 8.6 ms at 200/s on one local process; fails the target at 300/s.
- Benchmark: keep `openai/gpt-oss-20b`.

## Only the user can do

The Neon database is claimed (confirmed by the user 2026-12-31; both connection strings
checked afterwards).

1. Record the demo video (five minutes at most).
2. Decide whether to pay for an always-on Render instance and a paid Groq tier.

## Open

- The demo catalogue holds some facts from earlier prompt versions. Resetting it
  (`python -m scripts.reset_demo_data --yes`, then `python -m scripts.build_samples`) needs
  the user's approval.
- Git history of this public repo still contains personal email addresses and an old
  database claim link.

## Rules

- Commits use the user's own git identity, with no Claude co-author line.
- Never commit `.env` or the claim link.
- Groq free tier: about 8,000 tokens a minute, 100 requests and 200,000 tokens a day per
  model. The daily token limit was used up on 2026-12-31; check before recording the demo.

# State: read this first when resuming

Last updated 2026-12-31. Original design reasoning is in `plan.md`.

## Next step: deploy to Render with the Render MCP server

The server is configured for this project folder, so start Claude Code **from this folder**
or its tools will not load. Use the MCP tools, not raw API calls.

1. Create a **new** web service from GitHub repo `anishek1/adiiva-fun-facts`, branch
   `master`, with the settings in `render.yaml`: name `adiiva-facts`, region `ohio` (next to
   Neon's `us-east-2`), free plan, its build and start commands, health check `/health`.
   Leave the old failed service `srv-dcqtvg942hec73cslka0` alone.
   Workspace: `tea-d84tfkb7uimc7382al4g`.
2. Set `DATABASE_URL`, `DATABASE_URL_DIRECT`, `GROQ_API_KEY`, `ADMIN_TOKEN` (all in the
   local `.env`) and `PYTHON_VERSION=3.11.11`.
3. Smoke-test the live URL: `/`, `/health`, `POST /generate`, `/fetch` twice with one reader
   (no repeats), the `X-Catalogue-Tide: ebb` header, `/admin/pull` without a token (403).
4. Put the live URL in `README.md`. Time `/fetch` on the live server.

## Measured (details in `eval/RESULTS.md` and `benchmark/RESULTS.md`)

- Precision 96% (23/24), recall about 93% (7 rejects), unseen topics.
- $0.18 per 1,000 kept facts.
- `/fetch` p99 8.6 ms at 200/s on one local process; fails the target at 300/s.
- Benchmark: keep `openai/gpt-oss-20b`.

## Only the user can do

1. **Claim the Neon database before 2027-01-02** (`NEON_CLAIM_URL` in `.env`). The live site
   depends on it.
2. Record the demo video (five minutes at most).
3. Decide whether to pay for an always-on Render instance and a paid Groq tier.

## Open

- The demo catalogue holds some facts from earlier prompt versions. Resetting it
  (`python -m scripts.reset_demo_data --yes`, then `python -m scripts.build_samples`) needs
  the user's approval.
- Git history of this public repo still contains personal email addresses and an old
  database claim link.

## Rules

- Commits use the user's own git identity, with no Claude co-author line.
- Never commit `.env` or the claim link.
- Groq free tier: about 8,000 tokens a minute and 100 requests a day per model.

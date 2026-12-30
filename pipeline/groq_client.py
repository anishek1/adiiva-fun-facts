"""Thin Groq wrapper with cost tracking.

Model lineup confirmed by listing GET /openai/v1/models against the live API key at
build time (2026-12-30) -- the commonly-cited Llama-3.x/Gemma2 model names are NOT on
this account; what's actually available is OpenAI's open-weight GPT-OSS models and
Qwen, hosted on Groq. Pricing table is approximate list pricing (USD per token,
converted from Groq's published per-million-token rates). Part 3's benchmark harness
re-derives actual cost from each call's real usage, so this table only affects the
*budget sanity-check* estimate, not the measured cost deliverable.
"""
import json
import os

from groq import AsyncGroq
from tenacity import retry, stop_after_attempt, wait_exponential

# (input $/token, output $/token)
MODEL_PRICING: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-20b": (0.10e-6, 0.50e-6),
    "openai/gpt-oss-120b": (0.15e-6, 0.75e-6),
    "qwen/qwen3.8-27b": (0.10e-6, 0.50e-6),
}
DEFAULT_MODEL = "openai/gpt-oss-20b"

# Per-model output-tokens-per-minute caps observed on this account's free/on-demand
# tier (2026-12-30): qwen3.8-27b rejects any single request whose expected output
# exceeds ~1000 OTPM outright (a hard account-level rate limit, not a cost/quality
# choice) -- gpt-oss models were not observed hitting this in testing. Capped
# defensively per model so a caller's max_tokens request is clamped to what the
# account can actually serve, rather than failing outright.
MODEL_MAX_TOKENS_CAP: dict[str, int] = {
    "qwen/qwen3.8-27b": 900,
}

_client: AsyncGroq | None = None


def client() -> AsyncGroq:
    global _client
    if _client is None:
        _client = AsyncGroq(api_key=os.environ["GROQ_API_KEY"])
    return _client


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_price, out_price = MODEL_PRICING.get(model, MODEL_PRICING[DEFAULT_MODEL])
    return prompt_tokens * in_price + completion_tokens * out_price


@retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=2, min=2, max=65))
async def chat_json(
    system: str,
    user: str,
    model: str = DEFAULT_MODEL,
    temperature: float = 0.2,
    max_tokens: int = 8000,
    reasoning_effort: str = "low",
) -> tuple[dict, float, dict]:
    """Calls the model with JSON-object response format, returns (parsed_json, cost_usd, usage).

    GPT-OSS models (this account's default) spend part of their completion budget on
    hidden reasoning tokens before the visible JSON -- max_tokens must be generous
    enough to cover reasoning + the full structured output, and reasoning_effort is
    kept low since this task needs throughput/cost more than deep reasoning.
    """
    kwargs = {}
    if "gpt-oss" in model:
        # installed groq SDK version doesn't expose reasoning_effort as a typed
        # parameter yet; pass it through the provider-agnostic extra_body escape hatch.
        kwargs["extra_body"] = {"reasoning_effort": reasoning_effort}
    capped_max_tokens = min(max_tokens, MODEL_MAX_TOKENS_CAP.get(model, max_tokens))
    resp = await client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=capped_max_tokens,
        response_format={"type": "json_object"},
        **kwargs,
    )
    content = resp.choices[0].message.content
    usage = resp.usage
    cost = estimate_cost(model, usage.prompt_tokens, usage.completion_tokens)
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        parsed = {"_raw": content, "_parse_error": True}
    return parsed, cost, {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens}

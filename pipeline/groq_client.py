"""Thin Groq wrapper with cost tracking.

Model lineup confirmed by listing GET /openai/v1/models against the live API key at
build time (2026-12-30) -- the commonly-cited Llama-3.x/Gemma2 model names are NOT on
this account; what's actually available is OpenAI's open-weight GPT-OSS models and
Qwen, hosted on Groq. Measured cost is each call's real token usage times the published list price below.
"""
import json
import os
import time

from groq import AsyncGroq
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

# (input $/token, output $/token), from https://console.groq.com/docs/models, checked 2026-12-31
MODEL_PRICING: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-20b": (0.17e-6, 0.36e-6),
    "openai/gpt-oss-120b": (0.33e-6, 0.71e-6),
    "qwen/qwen3.8-27b": (0.80e-6, 4.00e-6),
}
DEFAULT_MODEL = "openai/gpt-oss-20b"

# Per-model output-tokens-per-minute caps observed on this account's free/on-demand
# tier (2026-12-30): qwen3.8-27b rejects any single request whose expected output
# exceeds ~1000 OTPM outright (a hard account-level rate limit, not a cost/quality
# choice) -- gpt-oss models were not observed hitting this in testing. Capped
# defensively per model so a caller's max_tokens request is clamped to what the
# account can actually serve, rather than failing outright.
MODEL_MAX_TOKENS_CAP: dict[str, int] = {
    "qwen/qwen3.8-27b": 4000,
}

_client: AsyncGroq | None = None


def client() -> AsyncGroq:
    global _client
    if _client is None:
        _client = AsyncGroq(api_key=os.environ["GROQ_API_KEY"], max_retries=0)
    return _client


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_price, out_price = MODEL_PRICING.get(model, MODEL_PRICING[DEFAULT_MODEL])
    return prompt_tokens * in_price + completion_tokens * out_price


def quota_exhausted(exc: BaseException) -> bool:
    """A per-day limit will not clear by waiting a minute, so do not retry it."""
    return "per day" in str(exc).lower()


# (model, seconds) of every successful call; the benchmark reads this so that latency
# means model time, not time spent waiting out rate limits.
CALL_LOG: list[tuple[str, float]] = []


@retry(
    stop=stop_after_attempt(6),
    wait=wait_exponential(multiplier=2, min=2, max=65),
    retry=retry_if_exception(lambda e: not quota_exhausted(e)),
    reraise=True,
)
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
    started = time.monotonic()
    resp = await client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=capped_max_tokens,
        response_format={"type": "json_object"},
        **kwargs,
    )
    CALL_LOG.append((model, time.monotonic() - started))
    content = resp.choices[0].message.content
    usage = resp.usage
    cost = estimate_cost(model, usage.prompt_tokens, usage.completion_tokens)
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        parsed = {"_raw": content, "_parse_error": True}
    return parsed, cost, {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens}

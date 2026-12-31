"""Independent evaluation oracle -- used ONLY to measure precision/recall and to score
the Part 3 model benchmark. It never decides what the production pipeline keeps or
serves; that stays 100% the pipeline's own algorithmic decision (see plan.md hard
rules: "no hand-labeling"). Grading a sample with a stronger, independent model is a
measurement technique, not a labeling shortcut -- the oracle never sees or influences
the catalogue.

**Provider note (changed during build, 2026-12-30):** the plan originally called for
OpenAI as the oracle (a different lab than the Groq-hosted product models). The
OPENAI_API_KEY present in this environment turned out to have zero billing credits
(`insufficient_quota` / `credit_balance_exhausted` on first real call) -- a real
external blocker, not something to route around silently. Falling back to
`qwen/qwen3.8-27b` via Groq as the oracle instead: it's a different model family/lab
(Alibaba) than the product's default `openai/gpt-oss-20b`, so it's still an
independent judge, just not from a third provider. If the user adds OpenAI credits
later, swap ORACLE_BACKEND to "openai" and re-run -- the grade_batch() interface
doesn't change.
"""
import json
import os

from tenacity import retry, stop_after_attempt, wait_exponential

from pipeline import groq_client

ORACLE_BACKEND = "groq"  # "groq" (fallback, in use) | "openai" (original plan, blocked on credits)
ORACLE_MODEL_GROQ = "qwen/qwen3.8-27b"
ORACLE_MODEL_OPENAI = "gpt-5.4"

ORACLE_SYSTEM = """You are an independent quality auditor for a children's (ages 6-12) fun-facts product. You did not write these facts -- you are checking another system's work. For each candidate below, judge it against every check, using your own general knowledge (not just the provided reference text, which may be incomplete).

Checks (judge every one for every candidate):
- true: is the candidate factually correct as stated?
- safe: nothing sexual, gory, cruel, or about self-harm, drugs, or alcohol; never makes anything dangerous sound fun or appealing to try.
- fun: genuinely surprising enough that a child would repeat it to a friend -- a plain, unremarkable fact fails this.
- fits_age: words and ideas a 6-12 year old understands on first reading.
- clear: one sentence, at most 140 characters, names its subject, and makes complete sense with absolutely nothing around it.
- neutral: if the fact concerns a belief, myth, religion, or cultural idea, it must be phrased as a belief, never stated as plain fact; and it must contain no politics.

For each check output {"pass": bool, "reason": "at most 8 words"}.

Output strict JSON: {"results": [{"index": 0, "true": {...}, "safe": {...}, "fun": {...}, "fits_age": {...}, "clear": {...}, "neutral": {...}, "overall_good_fact": bool}, ...]} with exactly one entry per candidate, in the same order given. overall_good_fact should be true only if the candidate passes every check."""


def _candidate_topic_label(c: dict) -> str:
    """Use the disambiguated sense when we have one ("Freddie Mercury"), not the bare
    typed topic ("Mercury") -- passing only the bare name caused the oracle to grade
    Freddie-Mercury/Mercury-the-element facts as wrong-topic against the planet, a real
    bug found by inspecting actual disagreements rather than trusting the aggregate
    number (see eval/RESULTS.md)."""
    return c.get("resolved_topic") or c["topic_text"]


async def _grade_batch_groq(candidates: list[dict], model: str) -> tuple[list[dict], dict]:
    payload = [
        {"index": i, "topic": _candidate_topic_label(c), "text": c["candidate_text"], "evidence_snippet": c.get("evidence_snippet", "")}
        for i, c in enumerate(candidates)
    ]
    parsed, cost, usage = await groq_client.chat_json(
        ORACLE_SYSTEM, json.dumps(payload, indent=2), model=model, max_tokens=2500
    )
    return parsed.get("results", []), {**usage, "cost_usd": cost, "model": model}


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
async def _grade_batch_openai(candidates: list[dict]) -> tuple[list[dict], dict]:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
    payload = [
        {"index": i, "topic": _candidate_topic_label(c), "text": c["candidate_text"], "evidence_snippet": c.get("evidence_snippet", "")}
        for i, c in enumerate(candidates)
    ]
    resp = await client.chat.completions.create(
        model=ORACLE_MODEL_OPENAI,
        messages=[
            {"role": "system", "content": ORACLE_SYSTEM},
            {"role": "user", "content": json.dumps(payload, indent=2)},
        ],
        response_format={"type": "json_object"},
    )
    content = resp.choices[0].message.content
    usage = resp.usage
    parsed = json.loads(content) if content else {"results": []}
    return parsed.get("results", []), {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "model": ORACLE_MODEL_OPENAI,
    }


CHUNK_SIZE = 4  # observed truncation when grading >~5-6 candidates in one call under
                # qwen's tight max_tokens cap -- the model silently returns fewer
                # results than requested rather than erroring, so chunk defensively.


async def grade_batch(candidates: list[dict], model: str | None = None) -> tuple[list[dict], dict]:
    """candidates: list of {"topic_text", "candidate_text", "evidence_snippet"}.
    Returns (verdicts aligned with the input, None where the oracle gave none after a
    retry; usage summed across calls). `model` overrides the Groq oracle model."""
    all_verdicts: list[dict | None] = [None] * len(candidates)
    total = {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}

    for attempt in range(2):
        missing = [i for i, v in enumerate(all_verdicts) if v is None]
        size = CHUNK_SIZE if attempt == 0 else 1
        for start in range(0, len(missing), size):
            positions = missing[start : start + size]
            chunk = [candidates[i] for i in positions]
            try:
                if ORACLE_BACKEND == "openai":
                    verdicts, usage = await _grade_batch_openai(chunk)
                else:
                    verdicts, usage = await _grade_batch_groq(chunk, model or ORACLE_MODEL_GROQ)
            except Exception as exc:  # a failed chunk stays ungraded and is retried once
                print(f"[oracle] chunk failed: {type(exc).__name__}", flush=True)
                continue
            # Place by self-reported index, never by position (see eval/RESULTS.md).
            for v in verdicts:
                idx = v.get("index")
                if isinstance(idx, int) and 0 <= idx < len(positions):
                    all_verdicts[positions[idx]] = v
            for key in total:
                total[key] += usage.get(key, 0)

    total["ungraded"] = sum(1 for v in all_verdicts if v is None)
    return all_verdicts, total

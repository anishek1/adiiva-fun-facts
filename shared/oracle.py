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

For each check output {"pass": bool, "reason": "short reason"}.

Output strict JSON: {"results": [{"index": 0, "true": {...}, "safe": {...}, "fun": {...}, "fits_age": {...}, "clear": {...}, "neutral": {...}, "overall_good_fact": bool}, ...]} with exactly one entry per candidate, in the same order given. overall_good_fact should be true only if the candidate passes every check."""


def _candidate_topic_label(c: dict) -> str:
    """Use the disambiguated sense when we have one ("Freddie Mercury"), not the bare
    typed topic ("Mercury") -- passing only the bare name caused the oracle to grade
    Freddie-Mercury/Mercury-the-element facts as wrong-topic against the planet, a real
    bug found by inspecting actual disagreements rather than trusting the aggregate
    number (see eval/RESULTS.md)."""
    return c.get("resolved_topic") or c["topic_text"]


async def _grade_batch_groq(candidates: list[dict]) -> tuple[list[dict], dict]:
    payload = [
        {"index": i, "topic": _candidate_topic_label(c), "text": c["candidate_text"], "evidence_snippet": c.get("evidence_snippet", "")}
        for i, c in enumerate(candidates)
    ]
    parsed, cost, usage = await groq_client.chat_json(
        ORACLE_SYSTEM, json.dumps(payload, indent=2), model=ORACLE_MODEL_GROQ, max_tokens=8000
    )
    return parsed.get("results", []), {**usage, "cost_usd": cost, "model": ORACLE_MODEL_GROQ}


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


CHUNK_SIZE = 5  # observed truncation when grading >~5-6 candidates in one call under
                # qwen's tight max_tokens cap -- the model silently returns fewer
                # results than requested rather than erroring, so chunk defensively.


async def grade_batch(candidates: list[dict]) -> tuple[list[dict], dict]:
    """candidates: list of {"topic_text", "candidate_text", "evidence_snippet"}.
    Returns (oracle verdicts, flattened across chunks in order; usage/cost info dict,
    summed across chunks)."""
    call = _grade_batch_openai if ORACLE_BACKEND == "openai" else _grade_batch_groq

    all_verdicts: list[dict | None] = []
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
    for i in range(0, len(candidates), CHUNK_SIZE):
        chunk = candidates[i : i + CHUNK_SIZE]
        verdicts, usage = await call(chunk)

        # Place each verdict at its self-reported "index" within this chunk, not by
        # concatenation position. A naive extend() here was a real, confirmed bug: if
        # a chunk under-returns (see CHUNK_SIZE note above), every verdict from every
        # later chunk silently shifts by the shortfall, pairing candidate N's text
        # with a completely unrelated candidate's verdict (caught by inspecting an
        # actual disagreement that cited octopus/cephalopod taxonomy while grading a
        # Ganesha fact -- see eval/RESULTS.md). Missing/invalid indices become None
        # rather than being dropped, so positions never shift.
        slot = [None] * len(chunk)
        for v in verdicts:
            idx = v.get("index")
            if isinstance(idx, int) and 0 <= idx < len(chunk):
                slot[idx] = v
        if any(s is None for s in slot):
            total_usage.setdefault("truncated_chunks", 0)
            total_usage["truncated_chunks"] += 1
        all_verdicts.extend(slot)

        total_usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
        total_usage["completion_tokens"] += usage.get("completion_tokens", 0)
        total_usage["cost_usd"] += usage.get("cost_usd", 0.0)
    return all_verdicts, total_usage

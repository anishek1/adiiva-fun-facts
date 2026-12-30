"""Part 3: benchmark different available models against the Part 1 pipeline.

Runs the same generate+verify pipeline with each candidate model swapped in, across a
fixed topic set, and reports: kept/rejected counts, cost, latency, and an oracle-graded
pass-rate per check.

Non-self-grading rule: the oracle model used to grade a candidate model's output is
never that same model (methodologically, a model shouldn't grade its own homework).
Since the only models available on this Groq account are gpt-oss-20b, gpt-oss-120b,
and qwen3.8-27b, the oracle for a given model-under-test is picked from the *other*
two: qwen grades the gpt-oss models (different lab), and gpt-oss-120b grades qwen
(different model family, and larger than the 20b default).
"""
import asyncio
import json
import pathlib
import time

from dotenv import load_dotenv

load_dotenv()

from pipeline.generate_verify import run_pipeline
from shared import oracle

BENCHMARK_TOPICS = ["octopus", "volcanoes", "the moon", "Mercury", "godzilla"]
CANDIDATE_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
RESULTS_PATH = pathlib.Path(__file__).resolve().parent / "results.json"


def oracle_model_for(model_under_test: str) -> str:
    if model_under_test == "qwen/qwen3.8-27b":
        return "openai/gpt-oss-120b"
    return "qwen/qwen3.8-27b"


async def _grade_with(model: str, candidates: list[dict]) -> tuple[list[dict], dict]:
    """Same batched-grading call as shared.oracle, but with an explicit model override
    so we can pick the non-self oracle per model-under-test."""
    from pipeline import groq_client

    payload = [
        {"index": i, "topic": c["topic_text"], "text": c["candidate_text"], "evidence_snippet": c.get("evidence_snippet", "")}
        for i, c in enumerate(candidates)
    ]
    parsed, cost, usage = await groq_client.chat_json(
        oracle.ORACLE_SYSTEM, json.dumps(payload, indent=2), model=model, max_tokens=1200
    )
    return parsed.get("results", []), {**usage, "cost_usd": cost, "model": model}


async def run_benchmark() -> dict:
    all_results = {}

    for model in CANDIDATE_MODELS:
        print(f"[benchmark] starting model={model}", flush=True)
        model_result = {
            "topics": {},
            "total_kept": 0,
            "total_rejected": 0,
            "total_cost_usd": 0.0,
            "total_latency_s": 0.0,
        }

        for topic in BENCHMARK_TOPICS:
            print(f"[benchmark] model={model} topic={topic!r} generating+verifying...", flush=True)
            start = time.monotonic()
            run = await run_pipeline(topic, model=model)
            elapsed = time.monotonic() - start
            print(
                f"[benchmark] model={model} topic={topic!r} done in {elapsed:.1f}s "
                f"kept={len(run.kept)} rejected={len(run.rejected)} cost=${run.total_cost_usd:.6f}",
                flush=True,
            )

            model_result["topics"][topic] = {
                "kept": len(run.kept),
                "rejected": len(run.rejected),
                "cost_usd": run.total_cost_usd,
                "latency_s": round(elapsed, 3),
                "served_from_cache": run.served_from_cache,
            }
            model_result["total_kept"] += len(run.kept)
            model_result["total_rejected"] += len(run.rejected)
            model_result["total_cost_usd"] += run.total_cost_usd
            model_result["total_latency_s"] += elapsed

            # Oracle-grade every kept fact from this run (small topic set, affordable).
            if run.kept:
                print(f"[benchmark] model={model} topic={topic!r} oracle-grading {len(run.kept)} kept facts...", flush=True)
                oracle_candidates = [
                    {"topic_text": r.topic_text, "candidate_text": r.candidate_text, "evidence_snippet": r.evidence_snippet}
                    for r in run.kept
                ]
                verdicts, grading_usage = await _grade_with(oracle_model_for(model), oracle_candidates)
                agree = sum(1 for v in verdicts if v.get("overall_good_fact") is True)
                model_result["topics"][topic]["oracle_agreement"] = f"{agree}/{len(verdicts)}"
                model_result["topics"][topic]["oracle_model"] = oracle_model_for(model)
                print(f"[benchmark] model={model} topic={topic!r} oracle agreement: {agree}/{len(verdicts)}", flush=True)

            # Write incrementally so a long run's progress isn't lost if interrupted.
            all_results[model] = model_result
            RESULTS_PATH.write_text(json.dumps(all_results, indent=2), encoding="utf-8")

        all_results[model] = model_result

    RESULTS_PATH.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    return all_results


def summarize(results: dict) -> str:
    lines = ["model | kept | rejected | cost_usd | avg_latency_s | cost_per_1000_kept_usd"]
    lines.append("-" * 90)
    for model, r in results.items():
        kept = r["total_kept"]
        avg_latency = r["total_latency_s"] / max(len(BENCHMARK_TOPICS), 1)
        cost_per_1000 = (r["total_cost_usd"] / kept * 1000) if kept else float("nan")
        lines.append(
            f"{model} | {kept} | {r['total_rejected']} | ${r['total_cost_usd']:.6f} | "
            f"{avg_latency:.2f}s | ${cost_per_1000:.4f}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    results = asyncio.run(run_benchmark())
    print(summarize(results))

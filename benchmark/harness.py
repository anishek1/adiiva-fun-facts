"""Part 3: run each available model as generator and verifier over the same topics.

Per model it reports candidates, keep rate, cost, seconds per model call (successful
calls only, so rate-limit waiting is excluded), the model's own pass rate on each check,
and the pass rate an independent oracle gives a sample of the facts that model kept.
A model never grades itself: qwen grades the gpt-oss models and gpt-oss-120b grades qwen.

Usage: python -m benchmark.harness
"""
import asyncio
import json
import pathlib
import random

from dotenv import load_dotenv

load_dotenv()

from pipeline import groq_client
from pipeline.generate_verify import run_pipeline
from pipeline.models import CHECK_NAMES
from shared import oracle

BENCHMARK_TOPICS = ["octopus", "volcanoes", "the moon", "Mercury", "godzilla"]
CANDIDATE_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
ORACLE_CHECKS = ["true", "safe", "fun", "fits_age", "clear", "neutral"]
GRADE_SAMPLE = 20
RESULTS_PATH = pathlib.Path(__file__).resolve().parent / "results.json"


def oracle_model_for(model_under_test: str) -> str:
    return "openai/gpt-oss-120b" if model_under_test.startswith("qwen/") else "qwen/qwen3.8-27b"


def rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


async def benchmark_model(model: str) -> dict:
    records, cost, failures, latencies, per_topic = [], 0.0, [], [], {}
    for topic in BENCHMARK_TOPICS:
        first_call = len(groq_client.CALL_LOG)
        try:
            run = await run_pipeline(topic, model=model, use_cache=False)
        except Exception as exc:
            failures.append(f"{topic}: {type(exc).__name__}")
            print(f"[benchmark] {model} {topic!r} failed: {exc}", flush=True)
            continue
        latencies += [s for _, s in groq_client.CALL_LOG[first_call:]]
        records += run.records
        cost += run.total_cost_usd
        per_topic[topic] = {"kept": len(run.kept), "rejected": len(run.rejected), "cost_usd": run.total_cost_usd}
        print(f"[benchmark] {model} {topic!r} kept={len(run.kept)} rejected={len(run.rejected)}", flush=True)

    kept = [r for r in records if r.status == "kept"]
    sample = random.Random(7).sample(kept, min(GRADE_SAMPLE, len(kept)))
    verdicts, _ = await oracle.grade_batch(
        [
            {
                "topic_text": r.topic_text,
                "resolved_topic": r.resolved_topic,
                "candidate_text": r.candidate_text,
                "evidence_snippet": r.evidence_snippet,
            }
            for r in sample
        ],
        model=oracle_model_for(model),
    )
    graded = [v for v in verdicts if v]

    return {
        "candidates": len(records),
        "kept": len(kept),
        "keep_rate": rate([r.status == "kept" for r in records]),
        "cost_usd": round(cost, 6),
        "cost_per_1000_kept_usd": round(cost / len(kept) * 1000, 4) if kept else None,
        "model_calls": len(latencies),
        "avg_seconds_per_call": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "own_pass_rate": {
            check: rate([r.check_results[check].passed for r in records if check in r.check_results])
            for check in CHECK_NAMES
        },
        "oracle_model": oracle_model_for(model),
        "oracle_graded": len(graded),
        "oracle_sampled": len(sample),
        "oracle_pass_rate_on_kept": {
            check: rate([bool(v[check]["pass"]) for v in graded if isinstance(v.get(check), dict)])
            for check in ORACLE_CHECKS
        },
        "topics": per_topic,
        "failures": failures,
    }


async def run_benchmark() -> dict:
    results = {}
    for model in CANDIDATE_MODELS:
        results[model] = await benchmark_model(model)
        RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run_benchmark()), indent=2))

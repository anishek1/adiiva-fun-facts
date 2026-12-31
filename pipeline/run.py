"""CLI: run Part 1 end-to-end for one topic.

Usage:
  python -m pipeline.run "octopus"
  python -m pipeline.run "octopus" --out sample_output/octopus.jsonl
  python -m pipeline.run "octopus" --ingest   # also POST kept facts to the catalogue API
"""
import argparse
import asyncio
import os
import sys
from collections import defaultdict

import httpx
from dotenv import load_dotenv

from pipeline.generate_verify import run_pipeline

load_dotenv()

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

CATALOGUE_URL = os.environ.get("CATALOGUE_URL", "http://127.0.0.1:8000")


async def ingest_kept(result) -> None:
    by_sense = defaultdict(list)
    for r in result.kept:
        by_sense[r.resolved_topic].append(r)

    headers = {"X-Admin-Token": os.environ.get("ADMIN_TOKEN", "")}
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        for sense_title, records in by_sense.items():
            body = {
                "topic_canonical_name": sense_title,
                "wikipedia_title": sense_title,
                "typed_topic": result.topic_text,
                "facts": [
                    {
                        "text": r.candidate_text,
                        "check_results": {k: v.model_dump() for k, v in r.check_results.items()},
                        "model_generated": r.model_generated,
                        "model_verified": r.model_verified,
                        "evidence_source_url": r.evidence_source_url,
                        "evidence_snippet": r.evidence_snippet,
                        "cost_usd": r.cost_usd,
                        "rank_score": r.rank_score,
                        "age_band_min": r.age_band_min,
                        "safety_sensitivity": r.safety_sensitivity,
                        "pipeline_run_id": r.pipeline_run_id,
                    }
                    for r in records
                ],
            }
            resp = await client.post(f"{CATALOGUE_URL}/ingest", json=body)
            resp.raise_for_status()
            print(f"ingested sense '{sense_title}': {resp.json()}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("topic")
    parser.add_argument("--out", default=None, help="write JSONL to this path (default: stdout)")
    parser.add_argument("--ingest", action="store_true", help="POST kept facts to the catalogue API")
    parser.add_argument("--model", default=None)
    args = parser.parse_args()

    kwargs = {"model": args.model} if args.model else {}
    result = await run_pipeline(args.topic, **kwargs)

    lines = [r.model_dump_json() for r in result.records]
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
    else:
        for line in lines:
            print(line)

    print(
        f"\n--- topic='{args.topic}' senses={result.senses} "
        f"kept={len(result.kept)} rejected={len(result.rejected)} "
        f"cost_to_produce=${result.total_cost_usd:.6f} "
        f"new_spend_this_run=${result.new_spend_usd:.6f} "
        f"from_cache={result.served_from_cache} ---"
    )

    if args.ingest and result.kept:
        await ingest_kept(result)


if __name__ == "__main__":
    asyncio.run(main())

"""Run the pipeline once per sample topic, store the kept facts, and write the
sample_output JSON Lines from those same runs.

Usage: python -m scripts.build_samples
"""
import asyncio
import json
import pathlib

from dotenv import load_dotenv

load_dotenv()

from catalogue import db, service
from eval.precision_recall import DEFAULT_EVAL_TOPICS

OUT = pathlib.Path(__file__).resolve().parent.parent / "sample_output"


async def main() -> None:
    pool = await db.get_pool()
    for topic in DEFAULT_EVAL_TOPICS:
        for attempt in range(3):
            try:
                r = await service.generate_and_store(pool, topic)
                break
            except Exception as exc:  # transient network or rate-limit failure
                print(f"{topic}: attempt {attempt + 1} failed ({type(exc).__name__})", flush=True)
                await asyncio.sleep(60)
        else:
            continue
        if not r["senses"]:
            print(f"{topic}: no source found, keeping the existing file", flush=True)
            continue
        lines = [json.dumps(c, ensure_ascii=False) for c in r["kept"] + r["rejected"]]
        path = OUT / (topic.lower().replace(" ", "_") + ".jsonl")
        path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        added = sum(s["inserted"] for s in r["stored"])
        print(f"{topic}: senses={len(r['senses'])} kept={len(r['kept'])} rejected={len(r['rejected'])} stored={added}", flush=True)
    await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main())

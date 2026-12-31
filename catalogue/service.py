"""Glue between Part 1 and Part 2 inside the running service: run the pipeline for a
typed topic, store what it kept, and work through the backfill queue."""
import asyncio
import logging
import os
import time
from collections import defaultdict, deque

import asyncpg

from catalogue import db

log = logging.getLogger("catalogue")

# Each /generate call spends real money, and the deployed URL is public.
DAILY_GENERATE_CAP = int(os.environ.get("DAILY_GENERATE_CAP", "40"))
PER_CLIENT_PER_MINUTE = 6
BACKFILL_INTERVAL_S = 30

_all_runs: deque[float] = deque()
_client_runs: dict[str, deque[float]] = defaultdict(deque)
_generate_lock = asyncio.Lock()  # one pipeline run at a time on a small instance


def allow_generate(client_id: str) -> bool:
    now = time.monotonic()
    mine = _client_runs[client_id]
    for q, window in ((_all_runs, 86400), (mine, 60)):
        while q and now - q[0] > window:
            q.popleft()
    if len(_all_runs) >= DAILY_GENERATE_CAP or len(mine) >= PER_CLIENT_PER_MINUTE:
        return False
    _all_runs.append(now)
    mine.append(now)
    return True


async def generate_and_store(pool: asyncpg.Pool, topic_text: str) -> dict:
    """Run Part 1, insert the kept facts (insert-time dedup applies), and remember the
    typed string as an alias of every sense so the same words fetch them back."""
    from catalogue import ingest
    from pipeline.generate_verify import run_pipeline

    async with _generate_lock:
        result = await run_pipeline(topic_text)

        by_sense = defaultdict(list)
        for record in result.kept:
            by_sense[record.resolved_topic].append(record)

        stored = []
        for sense, records in by_sense.items():
            topic_id = await ingest.get_or_create_topic(pool, sense, wikipedia_title=sense)
            await ingest.add_alias(pool, topic_id, topic_text, "typed")
            for r in records:
                outcome = await ingest.insert_fact(
                    pool,
                    topic_id,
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
                    },
                )
                stored.append({"text": r.candidate_text, "topic_id": topic_id, **outcome})

    return {
        "topic_text": topic_text,
        "senses": result.senses,
        "served_from_cache": result.served_from_cache,
        "cost_to_produce_usd": result.total_cost_usd,
        "new_spend_usd": result.new_spend_usd,
        "kept": [r.model_dump() for r in result.kept],
        "rejected": [r.model_dump() for r in result.rejected],
        "stored": stored,
    }


async def backfill_worker() -> None:
    """Fills topics that readers asked for and the catalogue did not have."""
    while True:
        await asyncio.sleep(BACKFILL_INTERVAL_S)
        try:
            pool = await db.get_pool()
            async with pool.acquire() as conn:
                topic = await conn.fetchval(
                    "SELECT topic_text FROM backfill_queue WHERE processed_at IS NULL ORDER BY queue_id LIMIT 1"
                )
            if topic is None or not allow_generate("backfill"):
                continue
            try:
                await generate_and_store(pool, topic)
            finally:
                # Marked done even on failure, so one bad topic cannot block the queue.
                async with pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE backfill_queue SET processed_at = now() WHERE topic_text = $1 AND processed_at IS NULL",
                        topic,
                    )
        except Exception:
            log.exception("backfill failed")

"""Memoization keyed by (topic, Wikipedia source snapshot, model, prompt version).

This is what makes "a rerun on the same topic gives a comparable result" true by
construction (same inputs -> same cached output) rather than hoping a low temperature
happens to reproduce the same answer, and it also means a rerun costs $0, not a second
round of API calls.

Scoped deliberately to Part 1 alone: catalogue-level "New" dedup (against whatever is
already stored) is applied later at ingest time and is *expected* to vary run to run as
the catalogue grows -- that is correct behavior, not a cache-comparability bug. See
plan.md "Rerun comparability".
"""
import hashlib
import json
import pathlib

from catalogue import db

PROMPT_VERSION = "v3"
CACHE_DIR = pathlib.Path(__file__).resolve().parent / ".cache"


def cache_key(topic_text: str, snapshot_hashes: list[str], model: str) -> str:
    raw = json.dumps(
        {"topic": topic_text.strip().lower(), "snapshots": sorted(snapshot_hashes), "model": model, "prompt": PROMPT_VERSION},
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


async def load(key: str) -> dict | None:
    if db.pool_ready():
        pool = await db.get_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval("SELECT payload FROM pipeline_cache WHERE cache_key = $1", key)
    path = CACHE_DIR / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


async def save(key: str, data: dict) -> None:
    if db.pool_ready():
        pool = await db.get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO pipeline_cache (cache_key, payload) VALUES ($1, $2) ON CONFLICT (cache_key) DO NOTHING",
                key,
                data,
            )
        return
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / f"{key}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

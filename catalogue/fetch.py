"""The fetch path: topic + reader -> best facts, in milliseconds, no LLM calls.

Implements every requirement from the brief's "A fetch asks for facts for a topic, for
one reader" section:
  - matches the way people write the topic (via resolve.resolve_topic, see that module)
  - returns best-first, never repeats a fact to the same reader
  - filters by age band AND independently by safety strictness
  - copes with a topic it has no facts for without making the reader wait: returns
    immediately and enqueues an async backfill job instead of blocking
"""
import asyncpg

from catalogue import resolve
from catalogue.safety import forbidden_tags


async def fetch_facts(
    pool: asyncpg.Pool,
    topic_text: str,
    reader_id: str,
    age: int = 9,
    strictness: str = "standard",
    limit: int = 10,
    topic_id: int | None = None,
) -> dict:
    """Returns a dict: {topic_text, resolved_topic, facts: [...], no_match: bool}."""
    candidates = await resolve.resolve_topic(pool, topic_text)

    if not candidates:
        await _enqueue_backfill(pool, topic_text)
        return {"topic_text": topic_text, "resolved_topic": None, "facts": [], "no_match": True}

    # Default to the top-ranked (most popular) sense unless caller disambiguated explicitly.
    chosen = next((c for c in candidates if c["topic_id"] == topic_id), None) if topic_id else None
    chosen = chosen or candidates[0]

    forbidden = list(forbidden_tags(strictness))

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT f.fact_id, f.text, f.evidence_source_url, f.evidence_snippet,
                   f.rank_score, f.safety_sensitivity
            FROM facts f
            WHERE f.topic_id = $1
              AND f.status = 'active'
              AND f.age_band_min <= $2 AND f.age_band_max >= $2
              AND NOT (f.safety_sensitivity && $3::text[])
              AND NOT EXISTS (
                  SELECT 1 FROM reader_fact_history h
                  WHERE h.reader_id = $4 AND h.fact_id = f.fact_id
              )
            ORDER BY f.rank_score DESC, f.fact_id ASC
            LIMIT $5
            """,
            chosen["topic_id"],
            age,
            forbidden,
            reader_id,
            limit,
        )

    facts = [dict(r) for r in rows]

    if not facts:
        # Topic resolved, but nothing left for this reader (all served, or filtered out) --
        # still a legitimate "no facts" response, same fast path, no backfill needed since
        # the topic *does* have content, just not for this reader/filter combination.
        return {
            "topic_text": topic_text,
            "resolved_topic": chosen["canonical_name"],
            "facts": [],
            "no_match": False,
        }

    await _mark_served(pool, reader_id, [f["fact_id"] for f in facts])
    await resolve.bump_popularity(pool, chosen["topic_id"])

    return {
        "topic_text": topic_text,
        "resolved_topic": chosen["canonical_name"],
        "facts": facts,
        "no_match": False,
    }


async def _mark_served(pool: asyncpg.Pool, reader_id: str, fact_ids: list[int]) -> None:
    async with pool.acquire() as conn:
        await conn.executemany(
            """
            INSERT INTO reader_fact_history (reader_id, fact_id)
            VALUES ($1, $2)
            ON CONFLICT (reader_id, fact_id) DO NOTHING
            """,
            [(reader_id, fid) for fid in fact_ids],
        )


async def _enqueue_backfill(pool: asyncpg.Pool, topic_text: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO backfill_queue (topic_text) VALUES ($1)", topic_text
        )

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

    # Awaited, not fire-and-forget: an earlier version of this backgrounded these
    # writes to cut round trips, which looked like a latency win but actually just
    # papered over cross-region network RTT to the dev database (see
    # eval/RESULTS.md) -- and it silently broke "never the same fact twice to the
    # same reader" on any write failure, since an unawaited task's exception is never
    # seen or retried. With the real bottleneck (network distance) properly
    # diagnosed and a co-located instance measured at p99<10ms (see eval/RESULTS.md),
    # this correctness guarantee is restored; the two writes still share a single
    # connection acquire (one round trip, not two).
    await _record_fetch_side_effects(pool, reader_id, chosen["topic_id"], [f["fact_id"] for f in facts])

    return {
        "topic_text": topic_text,
        "resolved_topic": chosen["canonical_name"],
        "facts": facts,
        "no_match": False,
    }


async def _record_fetch_side_effects(
    pool: asyncpg.Pool, reader_id: str, topic_id: int, fact_ids: list[int]
) -> None:
    """Runs after the response has already been sent (see fetch_facts). Both
    writes share a single connection acquire -- one round trip pair instead of two."""
    async with pool.acquire() as conn:
        await conn.executemany(
            """
            INSERT INTO reader_fact_history (reader_id, fact_id)
            VALUES ($1, $2)
            ON CONFLICT (reader_id, fact_id) DO NOTHING
            """,
            [(reader_id, fid) for fid in fact_ids],
        )
        await conn.execute("UPDATE topics SET popularity = popularity + 1 WHERE topic_id = $1", topic_id)


async def _enqueue_backfill(pool: asyncpg.Pool, topic_text: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO backfill_queue (topic_text)
            SELECT $1::text
            WHERE NOT EXISTS (SELECT 1 FROM backfill_queue WHERE topic_text = $1::text AND processed_at IS NULL)
            """,
            topic_text[:80],
        )

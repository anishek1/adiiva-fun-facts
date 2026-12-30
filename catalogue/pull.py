"""Pulling a wrong fact: "let one fact be pulled everywhere within minutes ... and keep
a record of why."

Prototype note: at small scale the prototype has no cache layer in front of Postgres --
every fetch query hits the database directly, so a pull is visible to the very next
fetch (effectively instant, which satisfies "within minutes" trivially). At the brief's
target scale (2,000 req/s, p99<50ms) a hot-path cache in front of Postgres becomes
necessary (see design note), and at that point a pull must *actively* invalidate the
cache entries containing the fact -- not just rely on a short TTL -- for "within
minutes" to remain true under cache. That active-invalidation step is a scaling-story
design point, not implemented in this prototype since there is no cache to invalidate
yet.
"""
import asyncpg


async def pull_fact(pool: asyncpg.Pool, fact_id: int, reason: str, actor: str = "admin") -> dict:
    async with pool.acquire() as conn:
        async with conn.transaction():
            updated = await conn.fetchrow(
                """
                UPDATE facts
                SET status = 'pulled', pulled_at = now(), pulled_reason = $2
                WHERE fact_id = $1 AND status = 'active'
                RETURNING fact_id
                """,
                fact_id,
                reason,
            )
            if not updated:
                return {"pulled": False, "reason": "fact not found or already pulled"}

            await conn.execute(
                """
                INSERT INTO audit_log (fact_id, event_type, reason, actor)
                VALUES ($1, 'pulled', $2, $3)
                """,
                fact_id,
                reason,
                actor,
            )
    return {"pulled": True, "fact_id": fact_id}

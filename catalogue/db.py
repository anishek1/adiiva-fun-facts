import json

import asyncpg

from catalogue.config import get_settings

_pool: asyncpg.Pool | None = None


def pool_ready() -> bool:
    return _pool is not None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = await asyncpg.create_pool(
            dsn=settings.database_url,
            min_size=10,
            max_size=30,
            # pgvector + JSONB need these types registered per-connection.
            init=_register_codecs,
            statement_cache_size=0,  # Neon's pooled endpoint is pgbouncer transaction-mode; no prepared stmt cache
        )
    return _pool


async def _register_codecs(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "vector",
        encoder=lambda v: "[" + ",".join(str(x) for x in v) + "]",
        decoder=lambda v: [float(x) for x in v.strip("[]").split(",")] if v else [],
        schema="public",
        format="text",
    )
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
        format="text",
    )


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None

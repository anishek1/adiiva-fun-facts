"""Catalogue ingestion: takes a Part-1-verified fact and writes it into the catalogue,
applying the insert-time "New" / dedup refusal the brief requires ("refuse a new fact
that repeats one already stored").

This is deliberately separate from Part 1's own standalone generate/verify run so that
a Part-1 rerun stays comparable (see plan.md "Rerun comparability") -- dedup against
catalogue state is a property of *insertion*, not of generation, and catalogue state is
expected to change between runs.
"""
import asyncio

import asyncpg

from catalogue import resolve, synonyms
from catalogue.resolve import normalize
from shared import embeddings


async def get_or_create_topic(
    pool: asyncpg.Pool,
    canonical_name: str,
    wikipedia_qid: str | None = None,
    wikipedia_title: str | None = None,
) -> int:
    norm = normalize(canonical_name)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT topic_id FROM topics WHERE normalized_name = $1", norm
        )
        if row:
            return row["topic_id"]

        topic_id = await conn.fetchval(
            """
            INSERT INTO topics (canonical_name, normalized_name, wikipedia_qid, wikipedia_title)
            VALUES ($1, $2, $3, $4)
            RETURNING topic_id
            """,
            canonical_name,
            norm,
            wikipedia_qid,
            wikipedia_title,
        )

        alias_rows = [(topic_id, a, normalize(a), "plural") for a in synonyms.plural_variants(norm)]
        for canon, alts in synonyms.SYNONYM_SEEDS.items():
            if normalize(canon) == norm:
                alias_rows += [(topic_id, a, normalize(a), "seed") for a in alts]

        if alias_rows:
            await conn.executemany(
                """
                INSERT INTO topic_aliases (topic_id, alias_text, alias_normalized, source)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT DO NOTHING
                """,
                alias_rows,
            )
        return topic_id


async def add_alias(pool: asyncpg.Pool, topic_id: int, alias: str, source: str) -> None:
    norm = normalize(alias)
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO topic_aliases (topic_id, alias_text, alias_normalized, source)
            SELECT $1, $2, $3, $4
            WHERE NOT EXISTS (SELECT 1 FROM topic_aliases WHERE topic_id = $1 AND alias_normalized = $3)
              AND NOT EXISTS (SELECT 1 FROM topics WHERE topic_id = $1 AND normalized_name = $3)
            """,
            topic_id,
            alias,
            norm,
            source,
        )


async def insert_fact(pool: asyncpg.Pool, topic_id: int, candidate: dict) -> dict:
    """candidate is a Part-1 kept-fact record (see pipeline/models.py KeptFact).
    Returns {"inserted": bool, "fact_id": int|None, "reason": str|None, "similarity": float|None}.
    """
    text = candidate["text"]
    candidate_embedding = await asyncio.to_thread(embeddings.embed, text)

    async with pool.acquire() as conn:
        existing = await conn.fetch(
            "SELECT embedding FROM facts WHERE topic_id = $1",
            topic_id,
        )
        existing_embeddings = [list(r["embedding"]) for r in existing if r["embedding"]]

        is_dup, max_sim = embeddings.is_duplicate(candidate_embedding, existing_embeddings)
        if is_dup:
            return {
                "inserted": False,
                "fact_id": None,
                "reason": f"New check failed: {max_sim:.3f} cosine similarity to an existing stored fact",
                "similarity": max_sim,
            }

        fact_id = await conn.fetchval(
            """
            INSERT INTO facts (
                topic_id, text, char_len, rank_score, age_band_min, age_band_max,
                safety_sensitivity, evidence_source_url, evidence_snippet, check_results,
                model_generated, model_verified, cost_usd, pipeline_run_id, embedding
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
            RETURNING fact_id
            """,
            topic_id,
            text,
            len(text),
            candidate.get("rank_score", 0.0),
            candidate.get("age_band_min", 6),
            candidate.get("age_band_max", 12),
            candidate.get("safety_sensitivity", []),
            candidate.get("evidence_source_url"),
            candidate.get("evidence_snippet"),
            candidate["check_results"],
            candidate["model_generated"],
            candidate["model_verified"],
            candidate.get("cost_usd", 0),
            candidate.get("pipeline_run_id"),
            candidate_embedding,
        )
        await conn.execute(
            "INSERT INTO audit_log (fact_id, event_type, reason, actor) VALUES ($1, 'created', 'passed all checks', 'pipeline')",
            fact_id,
        )
        return {"inserted": True, "fact_id": fact_id, "reason": None, "similarity": max_sim}

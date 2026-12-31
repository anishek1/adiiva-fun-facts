"""Topic resolution: map what a person typed to one or more catalogue topic_ids.

Handles the brief's requirement: "Match the topic the way people write it: plurals,
synonyms and everyday names, misspellings, and the same name meaning different things."

Resolution order (cheapest/most-precise first):
  1. Exact normalized match against topics.normalized_name.
  2. Exact normalized match against topic_aliases.alias_normalized (seeded synonyms,
     plurals, "cow"->cattle style everyday names).
  3. Trigram fuzzy match (pg_trgm similarity) against both, for misspellings.

Disambiguation ("Mercury" = planet / god / element): when a normalized name or alias
matches more than one topic_id, all are returned ranked by `popularity` (servedcount).
The fetch layer defaults to the top-ranked sense unless the caller passes an explicit
topic_id.

This function makes zero LLM calls and zero external HTTP calls -- it is pure SQL
against indexed columns, which is what keeps it inside the fetch-path latency budget.
"""
import re

import asyncpg

_WS_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = text.strip().lower()
    text = _WS_RE.sub(" ", text)
    return text


async def resolve_topic(pool: asyncpg.Pool, topic_text: str, limit: int = 5) -> list[dict]:
    """Return ranked candidate topics for a typed string, best (most popular) sense first."""
    norm = normalize(topic_text)

    async with pool.acquire() as conn:
        # 1 & 2: exact match on topics or aliases (covers plurals/synonyms once seeded).
        rows = await conn.fetch(
            """
            SELECT t.topic_id, t.canonical_name, t.popularity, 1.0 AS score
            FROM topics t
            WHERE t.normalized_name = $1
            UNION
            SELECT t.topic_id, t.canonical_name, t.popularity, 0.95 AS score
            FROM topic_aliases a
            JOIN topics t ON t.topic_id = a.topic_id
            WHERE a.alias_normalized = $1
            ORDER BY score DESC, popularity DESC, topic_id ASC
            LIMIT $2
            """,
            norm,
            limit,
        )
        if rows:
            return [dict(r) for r in rows]

        # 3: trigram fuzzy fallback for misspellings, e.g. "octopuss" -> "octopus".
        # Trigrams only shortlist: on their own they also match "cat" to "cattle".
        rows = await conn.fetch(
            """
            SELECT t.topic_id, t.canonical_name, t.popularity,
                   GREATEST(similarity(t.normalized_name, $1),
                            COALESCE(MAX(similarity(a.alias_normalized, $1)), 0)) AS score,
                   array_remove(array_agg(a.alias_normalized), NULL) || t.normalized_name AS names
            FROM topics t
            LEFT JOIN topic_aliases a ON a.topic_id = t.topic_id
            WHERE t.topic_id IN (
                SELECT topic_id FROM topics WHERE normalized_name % $1
                UNION
                SELECT topic_id FROM topic_aliases WHERE alias_normalized % $1
            )
            GROUP BY t.topic_id
            ORDER BY score DESC, t.popularity DESC, t.topic_id ASC
            """,
            norm,
        )
        matches = [dict(r) for r in rows if any(plausible_match(norm, n) for n in r["names"])]
        for m in matches:
            del m["names"]
        return matches[:limit]


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance, counting a swap of neighbouring letters as one edit."""
    rows = [list(range(len(b) + 1))]
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            best = min(rows[-1][j] + 1, row[-1] + 1, rows[-1][j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, rows[-2][j - 2] + 1)
            row.append(best)
        rows.append(row)
    return rows[-1][-1]


def plausible_match(query: str, name: str) -> bool:
    """A typo of the whole name, or a distinctive word of it ("everest")."""
    words = name.split()
    if len(query) >= 5 and all(w in words for w in query.split()):
        return True
    # Short words get no slack: one letter apart is usually a different word.
    allowed = 0 if len(query) <= 4 else 1 if len(query) <= 5 else len(query) // 3
    return _edit_distance(query, name) <= allowed


async def bump_popularity(pool: asyncpg.Pool, topic_id: int) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE topics SET popularity = popularity + 1 WHERE topic_id = $1", topic_id
        )

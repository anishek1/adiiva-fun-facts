"""Local, free embeddings used for the "New" / dedup check (Part 1 verification and
Part 2 insert-time refusal of repeat facts). Runs on-device via sentence-transformers --
deliberately not an API call, since per-candidate embedding API costs would eat into the
$0.50/1,000-kept-facts budget for no real benefit at this scale.

Model: all-MiniLM-L6-v2 (384-dim), a standard small/fast sentence embedding model.
"""
from functools import lru_cache

import numpy as np
from sentence_transformers import SentenceTransformer

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DUPLICATE_SIMILARITY_THRESHOLD = 0.88


@lru_cache
def _model() -> SentenceTransformer:
    return SentenceTransformer(MODEL_NAME)


def embed(text: str) -> list[float]:
    vec = _model().encode(text, normalize_embeddings=True)
    return vec.tolist()


def embed_many(texts: list[str]) -> list[list[float]]:
    vecs = _model().encode(texts, normalize_embeddings=True)
    return [v.tolist() for v in vecs]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    av, bv = np.array(a), np.array(b)
    return float(np.dot(av, bv) / (np.linalg.norm(av) * np.linalg.norm(bv) + 1e-9))


def is_duplicate(candidate_embedding: list[float], existing_embeddings: list[list[float]]) -> tuple[bool, float]:
    """Returns (is_duplicate, max_similarity) against a topic's existing fact embeddings."""
    if not existing_embeddings:
        return False, 0.0
    sims = [cosine_similarity(candidate_embedding, e) for e in existing_embeddings]
    max_sim = max(sims)
    return max_sim >= DUPLICATE_SIMILARITY_THRESHOLD, max_sim

"""Local, free embeddings used for the "New" / dedup check (Part 1 verification and
Part 2 insert-time refusal of repeat facts). Runs on-device via sentence-transformers --
deliberately not an API call, since per-candidate embedding API costs would eat into the
$0.50/1,000-kept-facts budget for no real benefit at this scale.

Model: all-MiniLM-L6-v2 (384-dim), run through ONNX (fastembed) rather than torch, so the
service fits in a small container. Vectors match the sentence-transformers originals.
"""
import pathlib
from functools import lru_cache

import numpy as np
from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DUPLICATE_SIMILARITY_THRESHOLD = 0.88
CACHE_DIR = str(pathlib.Path(__file__).resolve().parent.parent / ".model_cache")


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(MODEL_NAME, cache_dir=CACHE_DIR, threads=1)


def embed(text: str) -> list[float]:
    return embed_many([text])[0]


def embed_many(texts: list[str]) -> list[list[float]]:
    return [(v / (np.linalg.norm(v) + 1e-9)).tolist() for v in _model().embed(texts)]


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

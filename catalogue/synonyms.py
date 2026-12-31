"""Small seed dictionary of everyday-name -> canonical-topic synonyms.

This is deliberately a short hand-seeded list for the prototype, not a general
thesaurus -- the design note calls this out as a known limitation: at 1M topics, alias
seeding should instead run through a one-time LLM pass per topic ("what else would a
6-12 year old call this?") or a WordNet/thesaurus lookup, not a hardcoded dict. Listed
here so the prototype can demonstrate the mechanism end-to-end (e.g. "cow" -> cattle).
"""

SYNONYM_SEEDS: dict[str, list[str]] = {
    "cattle": ["cow", "cows", "bull", "bulls"],
    "moon": ["the moon", "earth's moon", "luna"],
    "octopus": ["octopuses", "octopi"],
}


def plural_variants(normalized_name: str) -> list[str]:
    """Very small rule-based pluralizer -- good enough for common nouns, not a full
    morphological engine. Flagged in the design note as a simplification."""
    variants = []
    if normalized_name.endswith(("s", "x", "ch", "sh")):
        variants.append(normalized_name + "es")
    elif normalized_name.endswith("y") and not normalized_name.endswith(("ay", "ey", "oy", "uy")):
        variants.append(normalized_name[:-1] + "ies")
    else:
        variants.append(normalized_name + "s")
        if normalized_name.endswith("o"):
            variants.append(normalized_name + "es")
    return variants

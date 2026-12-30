"""Safety strictness levels for the fetch-path filter.

The brief asks for two *independent* filter axes: age band, and "how strict the caller
wants safety to be." Baseline "Safe" (nothing sexual/gory/cruel/self-harm/drugs/alcohol,
never makes danger sound fun) is already a hard gate at verification time -- a fact that
fails it is never stored at all. Strictness on top of that baseline is about graded
sensitivity: topics that are safe-as-written but still touch themes some callers would
rather exclude for younger or more cautious audiences (e.g. "some mushrooms are
poisonous to eat" is a true, safe, Safe-passing fact, but a caller requesting "strict"
can still choose to exclude it because it touches poison/danger).

Facts are tagged at verification time with zero or more sensitivity tags
(facts.safety_sensitivity text[]); the strictness level below maps to which tags get
excluded.
"""

STRICTNESS_LEVELS: dict[str, set[str]] = {
    "relaxed": set(),  # exclude nothing beyond the baseline Safe gate
    "standard": {"death", "predation", "violence"},
    "strict": {"death", "predation", "violence", "danger", "poison", "disease", "disaster"},
}

DEFAULT_STRICTNESS = "standard"


def forbidden_tags(strictness: str) -> set[str]:
    return STRICTNESS_LEVELS.get(strictness, STRICTNESS_LEVELS[DEFAULT_STRICTNESS])

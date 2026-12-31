"""Rule-based pieces of the 7 checks -- kept out of the LLM wherever a check can be
computed deterministically, both for cost and for the "rerun gives a comparable
result" requirement (rule-based checks never flip-flop)."""
import re

MAX_CHARS = 140
SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s|$)")


# The verifier model rarely volunteers sensitivity tags, so a keyword rule backs it up.
# Over-tagging only hides a fact from a stricter caller, which is the safer mistake.
_SENSITIVE_WORDS = {
    "danger": r"danger\w*|deadly|venom\w*|attacks?|attacked",
    "death": r"die[sd]?|dying|death\w*|dead|kill\w*|extinct\w*",
    "predation": r"prey\w*|predator\w*|hunt\w*|devour\w*|eats? (?:seals|fish|animals|other)",
    "violence": r"war|wars|warfare|fights?|fighting|battles?|weapons?|destroy\w*",
    "poison": r"poison\w*|toxic|venom\w*",
    "disease": r"disease\w*|virus\w*|infect\w*|plague|cancer",
    "disaster": r"erupt\w*|earthquake\w*|tsunami\w*|disaster\w*|hurricane\w*|avalanche\w*",
}


def keyword_tags(text: str) -> list[str]:
    return [tag for tag, words in _SENSITIVE_WORDS.items() if re.search(rf"\b(?:{words})\b", text, re.IGNORECASE)]


def sentence_count(text: str) -> int:
    text = text.strip()
    if not text:
        return 0
    parts = [p for p in SENTENCE_SPLIT_RE.split(text) if p.strip()]
    return len(parts)


def rule_based_clear_check(text: str) -> tuple[bool, str]:
    """Covers the two deterministic sub-conditions of 'Clear on its own':
    one sentence, and at most 140 characters. The third sub-condition (names its
    subject / stands alone with nothing around it) is judged by the LLM verifier
    and merged with this result afterwards."""
    length = len(text)
    sentences = sentence_count(text)

    if length > MAX_CHARS:
        return False, f"{length} characters, exceeds the 140-character limit"
    if sentences > 1:
        return False, f"{sentences} sentences, must be exactly one"
    if sentences == 0:
        return False, "no sentence detected"
    return True, f"{length} characters, one sentence"


def combine_clear_results(
    rule_passed: bool, rule_reason: str, llm_passed: bool, llm_reason: str
) -> tuple[bool, str]:
    if not rule_passed:
        return False, rule_reason
    if not llm_passed:
        return False, llm_reason
    return True, f"{rule_reason}; {llm_reason}"

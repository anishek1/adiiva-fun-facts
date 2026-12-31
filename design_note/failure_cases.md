# What doesn't work yet

Real findings from actually running the pipeline, not a hypothetical list. Each item
notes what we'd do next.

## 1. The Fun check is still too lenient

Few-shot examples and a stricter instruction helped, but on unseen topics the pipeline and
the independent judge agreed on Fun for only 58% of kept facts, against 96-100% for True,
Safe, Clear and Neutral (`eval/RESULTS.md`).

**Next:** a separate Fun pass that compares candidates against each other, not one at a time.

## 2. The True check rejects some good facts

A fact must be supported by the source, with evidence quoted from it. Of the two good facts
lost in the recall sample, one did not quote word for word and one added a comparison the
source does not make. This is deliberate, because it keeps every True decision auditable,
but it costs recall.

**Next:** accept close paraphrases with a lower rank and a visible "paraphrased" flag.

## 3. Rank and category words can slip through

An earlier run kept "Octopuses belong to the same family as squids and cuttlefish" (they
share a class, not a family). The prompt now requires the source to support such words
exactly, but that is still the model's judgement.

## 4. Safety tags depend on a keyword list

The verifier tagged almost nothing, so a word list backs it up. It misses themes described
in other words and tags some harmless sentences.

**Next:** a dedicated tagging pass with its own evaluation.

## 5. The free model tier caps the live demo

About 8,000 tokens a minute and 100 requests a day per model. Ambiguous topics can take
minutes, only a few dozen new topics a day are possible, and after that `/generate` returns
503. The 100,000-facts-a-day target needs a paid tier.

## 6. Wikipedia rate limits

While building the samples, Wikipedia answered searches with HTTP 429, and two topics came
back as "no source", which emptied their sample files until they were rerun. The client now
waits and retries, and a bad response raises an error instead of looking like an empty
topic. Shared hosting addresses may be limited sooner.

**Next:** cache source snapshots, and set `WIKIPEDIA_USER_AGENT` with a real contact.

## 7. Disambiguation and typed aliases are heuristics

Senses of an ambiguous name are the next search results after the disambiguation page,
capped at 3. The words a user typed are saved as an alias of whatever Wikipedia's search
returned first, so a poor search hit would be remembered.

**Next:** parse the disambiguation page's own list, and require a title or redirect match
before saving an alias.

## 8. The judge is one model on the same provider

The OpenAI key had no credit, so `qwen/qwen3.8-27b` on Groq judges. It is a different model
family, but it can be wrong too, and the samples are small (24 kept, 7 rejected).

## 9. Simplifications

- Synonyms are a short hand-written list, and plurals are suffix rules.
- There is no cache layer, so "a pull is visible at once" says nothing about the scaled
  design's cache invalidation.
- Reader IDs are not authenticated.
- The rate limiter and the backfill worker live in one process.
- The demo database still holds facts stored under earlier prompt versions until it is reset.

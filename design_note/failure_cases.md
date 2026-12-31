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

The check can also err the other way. On the live site, "Axolotls stay fully aquatic their
whole lives, keeping their external gills even as adults" passed with a quoted sentence that
does not say so (it is about telling axolotls apart from other salamander larvae). The quote
is in the source, but it does not support the fact.

The Clear check also passed facts opening "They" or "Their" (7 of 10 axolotl facts), although
the prompt forbids unexplained pronouns. A rule now rejects facts that open with a pronoun,
including in cached runs. It does not catch an unnamed subject later in a sentence.

## 3. Rank and category words can slip through

An earlier run kept "Octopuses belong to the same family as squids and cuttlefish" (they
share a class, not a family). The prompt now requires the source to support such words
exactly, but that is still the model's judgement.

## 4. Safety tags depend on a keyword list

The verifier tagged almost nothing, so a word list backs it up. It misses themes described
in other words and tags some harmless sentences.

**Next:** a dedicated tagging pass with its own evaluation.

## 5. The free model tier caps the live demo

About 8,000 tokens a minute, 100 requests a day and 200,000 tokens a day per model. Testing
the live site on 2026-12-31 ran into the daily token limit. Ambiguous topics can take
minutes, only a few dozen new topics a day are possible, and after that `/generate` returns
503. The 100,000-facts-a-day target needs a paid tier.

## 6. Wikipedia rate limits

While building the samples, Wikipedia answered searches with HTTP 429, and two topics came
back as "no source", which emptied their sample files until they were rerun. The client now
waits and retries, and a bad response raises an error instead of looking like an empty
topic. Shared hosting addresses may be limited sooner.

On the first Render deploy, Wikipedia refused every search with HTTP 403 under the default
User-Agent, so `/generate` returned 503. Setting `WIKIPEDIA_USER_AGENT` to one that includes a
contact URL fixed it. A new deployment must set this variable.

**Next:** cache source snapshots.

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

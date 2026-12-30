# What doesn't work yet

Real findings from actually running the pipeline, not a hypothetical list. Each item
notes what we'd do next.

## 1. Fun-check calibration is more lenient than the rubric's own bar

Running the pipeline on **ISO 9001** (a real, well-documented but inherently dry
topic) kept facts like "ISO 9000 was created in March 1987 by the International
Organization for Standardization" and "ISO 9002 is a helper guide that shows how to
use ISO 9001 in practice" — all marked `fun: pass` with justifications like "seven
rules is a neat detail." These are not meaningfully more surprising to a 6-12 year old
than the rubric's own *failing* Fun example ("A cat is a mammal."). A similar, milder
case showed up on **octopus** ("There are about 300 different species of octopus" was
kept). The verifier isn't holding the Fun bar as high as the rubric's worked examples
imply.

**Next step**: give the verifier the rubric's own pass/fail examples directly in the
prompt (few-shot), and/or raise the Fun check's bar explicitly ("would a specific child
actually interrupt a conversation to share this?") rather than "is this somewhat
interesting." Should be checked against the oracle-graded Fun agreement rate
specifically, not just overall precision, since this looks like a single-check
calibration issue rather than a general quality problem.

## 2. A genuine factual imprecision passed the True check (not just an oracle nitpick)

Independently re-grading a sample of kept facts (see `eval/RESULTS.md`) turned up one
real, if minor, factual error: "Octopuses belong to the same family as squids and
cuttlefish" overstates the relationship. Octopuses, squids, and cuttlefish share the
same *class* (Cephalopoda) but belong to different *orders* — family is a much more
specific taxonomic rank than either. The pipeline's own True check marked this
"exactly matches reference," and it would have been served to a child as a correct
fact. This is distinct from the Fun-check findings above: it is a genuine correctness
miss, not a subjective-calibration disagreement, and it is the most important finding
in this list for exactly that reason — a false fact is a worse failure than a boring
one.

**Next step**: the model appears to be generalizing/rounding a precise taxonomic
relationship into looser everyday language ("family" used colloquially rather than as
the technical rank). A targeted fix: when the source text contains taxonomic rank
words (phylum, class, order, family, genus, species), instruct the verifier to check
rank-word usage literally against the source rather than treating it as paraphrase-safe
language.

## 3. The grounding override trades recall for precision, by design — and it shows

The rule-based check (does the cited evidence snippet appear verbatim in the source
text?) rejected "Mercury has a very thin atmosphere" purely because the model
paraphrased instead of quoting, not because it's false. This is the correct
conservative choice for an auditable "true" check, but it is a real recall cost, and
the measured recall number (see evaluation) should be read with this scope in mind —
the pipeline will systematically under-count true facts that a model states accurately
but doesn't quote precisely.

**Next step**: allow a secondary, weaker grounding pass that accepts close paraphrases
(e.g. token-overlap threshold below exact-substring) but *downgrades* rank_score and
adds an explicit "paraphrased, not quoted" flag to the evidence record — keeps
auditability (the reviewer sees the caveat) while recovering some recall.

## 4. Disambiguation sense-detection is a heuristic, not a structured parse

Senses for an ambiguous name are inferred from top Wikipedia search results minus the
first hit, capped at 3. This worked cleanly on "Mercury" (planet / Freddie Mercury /
element) but has no guarantee of working on a disambiguation page with more entries, an
unusual link structure, or senses that don't rank highly in plain full-text search.

**Next step**: parse the actual disambiguation page's structured list (via the Action
API's wikitext or the page's internal links with description context) instead of
re-using the general search endpoint as a proxy.

## 5. Candidate diversity is limited when facts are drawn from one dense sentence

Several kept Godzilla facts ("33 Japanese films... five American films... video games,
novels, comics...") were all sub-claims of a single Wikipedia sentence. Each is
individually true and distinct enough to clear the 0.88 embedding-similarity dedup
threshold (observed similarities 0.64–0.77), but the kept set ends up narrower in
substance than a human curator would likely choose, especially once the topic has
fewer than 10 kept facts overall.

**Next step**: add a "source-sentence diversity" signal to ranking — penalize
candidates whose evidence snippet overlaps heavily with an already-kept candidate's
snippet, separate from the semantic-similarity New check.

## 6. The oracle-grading harness had two real bugs that would have corrupted results silently

Found by reading actual disagreement reasons rather than trusting the aggregate
number — a discipline worth naming explicitly, since both bugs would have passed
unnoticed otherwise:

1. **Silent under-returning.** When asked to grade more than ~5-6 candidates in a
   single call, the `qwen/qwen3.8-27b` oracle (constrained to a ~900-token completion
   cap by this account's rate limit — see #7) sometimes returned fewer verdicts than
   candidates submitted, without erroring. Caught during the Part 3 benchmark run
   (requested grading for 10 kept facts, got 4 verdicts back).
2. **Index misalignment from under-returning, compounding #1.** The initial fix for
   #1 (chunking requests to 5 candidates) still concatenated each chunk's verdicts
   positionally. If a chunk under-returned, every verdict after that point silently
   shifted by the shortfall, pairing one candidate's text with a *different*
   candidate's verdict. This was not a theoretical risk — it was caught directly: a
   Ganesha fact's recorded "disagreement reason" was about octopus/squid/cuttlefish
   taxonomy, which made no sense until the misalignment was traced. Fixed by placing
   each verdict at its own self-reported `index` within the chunk (the oracle was
   always asked to echo this; the bug was never using it), with missing slots left as
   `None` rather than silently shifting everything after them.

A third, related issue (not a bug, but a real gap) was also found this way: the oracle
was only ever told the bare typed topic ("Mercury"), never which disambiguated sense a
fact belonged to, causing it to wrongly judge Freddie-Mercury and Mercury-the-element
facts as off-topic against the planet. Fixed by passing the resolved sense.

The Part 3 benchmark harness's own separate oracle-calling code (`benchmark/harness.py`)
was **not** retroactively fixed for any of this, since it predates the discovery — its
agreement fractions should still be read with the original caveat ("N graded of M
requested"), and are not relied on for any headline number in `eval/RESULTS.md`.

**Next step**: consolidate all oracle-calling code paths onto the single, now-fixed
`shared/oracle.grade_batch`, so a future bug fix only needs to happen once.

## 7. Groq's free/on-demand tier has per-model rate limits that constrain throughput

`qwen/qwen3.8-27b` rejected any single request whose expected output exceeded roughly
1000 output-tokens-per-minute outright — a hard account-level limit, not a quality or
cost choice. `openai/gpt-oss-20b` and `gpt-oss-120b` were not observed hitting an
equivalent wall during testing, but this was not load-tested at the brief's
100,000-kept-facts/day throughput target. Reaching that target with a model gated this
tightly would require Groq's paid Dev Tier (named directly in the API's own error
message).

**Next step**: before committing to a production model choice, explicitly test
sustained throughput against each candidate model's real rate limits, not just
single-request cost and quality — Part 3's recommendation should be qualified by which
models are actually capable of 100k-kept-facts/day on an affordable tier, not just which
scores best per-request.

## 8. The evaluation oracle isn't from a third provider

The original plan was an OpenAI model as the independent oracle (a different lab than
the Groq-hosted product models). The `OPENAI_API_KEY` present in this environment had
zero billing credits (`insufficient_quota`) on the first real call — discovered during
the build, not assumed away. The fallback, `qwen/qwen3.8-27b` via Groq, is still a
different model family/lab than the product's default (`openai/gpt-oss-20b`), so it
remains an independent judge for grading purposes, but it is not the cross-provider
separation originally planned, and it shares an infrastructure provider (Groq) with the
models it's grading.

**Next step**: if OpenAI credits are added, swap `ORACLE_BACKEND` to `"openai"` in
`shared/oracle.py` (interface unchanged) and re-run the evaluation for a cleaner
provider separation.

## 9. Safety sensitivity tagging never actually fires

Checked across all 80 candidates in the final 10-topic sample output: **zero** carry
any `safety_sensitivity` tag, despite the verifier prompt explicitly asking for tags
from a fixed vocabulary (danger, death, predation, violence, poison, disease, disaster)
"where relevant." At least one kept fact plainly should have gotten one — "Goodall
proved chimpanzees engage in organized warfare" (`sample_output/jane_goodall.jsonl`)
passed Safe with no tags at all. This means the two-axis filter design (baseline Safe
gate + graded strictness on top) is currently **not load-bearing in practice**: the
`strict` and `standard` catalogue filter tiers behave identically to `relaxed` on this
data, because there is nothing tagged for them to exclude. The mechanism (schema,
filter query, strictness levels) all work correctly when a tag is present — this was
confirmed earlier by hand-crafted test data — the gap is that the live verifier model
never actually populates the field.

**Next step**: this needs its own targeted check, not a hope that the general
verification prompt handles it as a side effect. Likely fix: a dedicated tagging pass
(or at minimum a stronger, example-driven prompt instruction with a few-shot example
showing a tagged borderline case) rather than bundling it into the general Safe check's
output.

## 10. Known simplifications, not yet production-grade

- The seeded synonym dictionary (`catalogue/synonyms.py`) is a short hand-written list
  (e.g. cow→cattle), not a general thesaurus — fine to demonstrate the mechanism at
  prototype scale, not a real answer for 1M topics. At scale this should be a one-time
  LLM pass per topic ("what else would a 6-12 year old call this?") or a WordNet/
  thesaurus lookup.
- The rule-based pluralizer is a few suffix heuristics, not a morphological engine —
  works for common nouns, will miss irregular plurals.
- No cache layer exists in the prototype (see design note's scaling section) — this
  means the prototype's "pull propagates instantly" result is true *because* there's no
  cache to go stale, not evidence that the scaled design's active-invalidation approach
  works; that part of the design is argued, not measured.

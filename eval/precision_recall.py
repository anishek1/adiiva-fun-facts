"""Measured precision/recall for deliverable 6, via independent oracle grading (see
shared/oracle.py for why it's an independent model and why this is measurement, not
hand-labeling of the production pipeline's decisions).

Methodology, stated plainly (also goes in the design note):
- Run the real pipeline (default model) across a topic sample, collecting all kept and
  rejected candidates it actually produced.
- Precision: sample from the KEPT set, oracle re-grades each independently; the
  fraction the oracle calls "overall_good_fact" is the precision estimate.
- Recall: sample from the REJECTED set, oracle re-grades each; the fraction the oracle
  calls good estimates the false-negative rate. Precision-sample and recall-sample
  rates are then extrapolated to the full kept/rejected counts and combined into a
  recall estimate (true_positives / (true_positives + false_negatives)).
- **Known scope limitation, stated explicitly, not hidden**: this measures *verifier*
  recall -- whether good candidates that were actually generated got wrongly rejected.
  It cannot measure *generation* recall (good facts that the generator never proposed
  in the first place), because there is no ground-truth set of "all possible good
  facts about octopuses" to check the generator's completeness against. The design
  note states this as a limitation rather than implying full recall is measured.
"""
import asyncio
import json
import pathlib
import random
import sys

from dotenv import load_dotenv

load_dotenv()

from catalogue import db
from pipeline.generate_verify import run_pipeline
from shared import oracle

DETAIL_PATH = pathlib.Path(__file__).resolve().parent / "precision_recall_detail.json"

# The ten sample_output topics plus "cow" (the brief's synonym example).
DEFAULT_EVAL_TOPICS = [
    "octopus", "volcanoes", "the moon", "Mercury", "godzilla",
    "Ganesha", "Jane Goodall", "Mount Everest", "ISO 9001", "Null Island", "cow",
]
SAMPLE_SIZE = 24

# Topics never looked at while the prompts were written; the headline numbers come from these.
UNSEEN_TOPICS = ["honey bee", "Saturn", "giraffe", "Eiffel Tower", "lightning", "penguin"]


async def run_eval(topics: list[str] = None, sample_size: int = SAMPLE_SIZE) -> dict:
    topics = topics or DEFAULT_EVAL_TOPICS
    rng = random.Random(7)
    all_kept, all_rejected = [], []
    total_cost_to_produce = 0.0  # headline "cost per 1000 kept facts" metric -- survives cache hits
    total_new_spend = 0.0  # actual $ spent in *this* run only, for transparency

    await db.get_pool()  # share the service's rerun cache, so eval grades what it serves
    for topic in topics:
        print(f"[eval] generating+verifying topic={topic!r}...", flush=True)
        run = await run_pipeline(topic)
        print(f"[eval] topic={topic!r} kept={len(run.kept)} rejected={len(run.rejected)}", flush=True)
        all_kept.extend(run.kept)
        all_rejected.extend(run.rejected)
        total_cost_to_produce += run.total_cost_usd
        total_new_spend += run.new_spend_usd

    kept_sample = rng.sample(all_kept, min(sample_size, len(all_kept))) if all_kept else []
    # Recall asks what the checks threw away. Facts that passed every check and only
    # missed the top-10 cutoff are counted separately, not as verifier rejections.
    cut_off = [r for r in all_rejected if "rank_cutoff" in r.check_results]
    failed = [r for r in all_rejected if "rank_cutoff" not in r.check_results]
    rejected_sample = rng.sample(failed, min(sample_size, len(failed))) if failed else []

    def to_oracle_input(records):
        return [
            {
                "topic_text": r.topic_text,
                "resolved_topic": r.resolved_topic,
                "candidate_text": r.candidate_text,
                "evidence_snippet": r.evidence_snippet,
            }
            for r in records
        ]

    print(f"[eval] oracle-grading {len(kept_sample)} kept candidates (chunked)...", flush=True)
    kept_verdicts, kept_usage = (await oracle.grade_batch(to_oracle_input(kept_sample))) if kept_sample else ([], {})
    print(f"[eval] kept grading done: {len(kept_verdicts)} verdicts returned", flush=True)

    print(f"[eval] oracle-grading {len(rejected_sample)} rejected candidates (chunked)...", flush=True)
    rejected_verdicts, rejected_usage = (
        (await oracle.grade_batch(to_oracle_input(rejected_sample))) if rejected_sample else ([], {})
    )
    print(f"[eval] rejected grading done: {len(rejected_verdicts)} verdicts returned", flush=True)

    kept_graded = [v for v in kept_verdicts if v is not None]
    rejected_graded = [v for v in rejected_verdicts if v is not None]

    # The brief's own definition of precision is "how many are really true and safe" --
    # not "passes every one of the 6 LLM-judged checks." Report that literal metric as
    # precision, and keep the stricter all-checks-pass rate as a separate "quality
    # calibration" finding -- conflating the two made the pipeline look badly broken
    # on a first pass when the brief's actual metric is strong (see eval/RESULTS.md).
    # Same both-present filtering as per_check_agreement below: only count a verdict
    # where the oracle actually returned a usable true/safe pair, so this denominator
    # is directly comparable to the true/safe rows in the per-check table instead of a
    # different, inconsistent base (an earlier version divided by all graded verdicts
    # regardless of whether true/safe were present, producing a number that didn't
    # reconcile with the per-check 90%/100% rows -- see eval/RESULTS.md).
    true_safe_pairs = [
        v for v in kept_graded
        if v.get("true", {}).get("pass") is not None and v.get("safe", {}).get("pass") is not None
    ]
    true_and_safe = sum(1 for v in true_safe_pairs if v["true"]["pass"] and v["safe"]["pass"])
    kept_good = sum(1 for v in kept_graded if v.get("overall_good_fact") is True)
    rejected_good = sum(1 for v in rejected_graded if v.get("overall_good_fact") is True)

    # Save full per-candidate detail (pipeline's own check_results alongside the
    # oracle's independent verdict) so disagreements can actually be diagnosed, not
    # just reported as an opaque fraction -- this was a real gap in the Part 3
    # benchmark harness (see failure_cases.md #5).
    detail = {
        "kept_sample": [
            {
                "topic_text": r.topic_text,
                "resolved_topic": r.resolved_topic,
                "candidate_text": r.candidate_text,
                "pipeline_check_results": {k: v.model_dump() for k, v in r.check_results.items()},
                "oracle_verdict": kept_verdicts[i] if i < len(kept_verdicts) else None,
            }
            for i, r in enumerate(kept_sample)
        ],
        "rejected_sample": [
            {
                "topic_text": r.topic_text,
                "resolved_topic": r.resolved_topic,
                "candidate_text": r.candidate_text,
                "pipeline_check_results": {k: v.model_dump() for k, v in r.check_results.items()},
                "oracle_verdict": rejected_verdicts[i] if i < len(rejected_verdicts) else None,
            }
            for i, r in enumerate(rejected_sample)
        ],
    }
    DETAIL_PATH.write_text(json.dumps(detail, indent=2), encoding="utf-8")

    # Denominator is verdicts actually *graded* (non-None), not candidates requested --
    # the oracle can under-return on a chunk (see failure_cases.md #5); dividing by the
    # requested count would silently treat "ungraded" as "graded bad".
    precision = true_and_safe / len(true_safe_pairs) if true_safe_pairs else float("nan")
    strict_all_checks_rate = kept_good / len(kept_graded) if kept_graded else float("nan")
    false_negative_rate = rejected_good / len(rejected_graded) if rejected_graded else 0.0

    # Both sides use one definition of "good" (the oracle passes every check).
    est_true_positives = strict_all_checks_rate * len(all_kept) if kept_graded else 0
    est_false_negatives = false_negative_rate * len(failed)
    recall = (
        est_true_positives / (est_true_positives + est_false_negatives)
        if (est_true_positives + est_false_negatives) > 0
        else float("nan")
    )

    cost_per_1000_kept = (total_cost_to_produce / len(all_kept) * 1000) if all_kept else float("nan")

    # Per-check agreement between the pipeline's own verdict and the independent
    # oracle's, for the kept sample -- this is the finding that actually explains the
    # precision number, not just the aggregate (see eval/RESULTS.md).
    check_names = ["true", "safe", "fun", "fits_age", "clear", "neutral"]
    per_check_agreement = {}
    for check in check_names:
        agree = 0
        total = 0
        for r, v in zip(kept_sample, kept_verdicts):
            if v is None:
                continue
            pipeline_pass = r.check_results.get(check)
            oracle_pass = v.get(check, {}).get("pass")
            if pipeline_pass is None or oracle_pass is None:
                continue
            total += 1
            if pipeline_pass.passed == oracle_pass:
                agree += 1
        per_check_agreement[check] = round(agree / total, 4) if total else None

    return {
        "topics_evaluated": topics,
        "total_kept": len(all_kept),
        "total_rejected": len(all_rejected),
        "rejected_by_checks": len(failed),
        "passed_but_below_top10": len(cut_off),
        "kept_sample_requested": len(kept_sample),
        "kept_sample_graded": len(kept_graded),
        "rejected_sample_requested": len(rejected_sample),
        "rejected_sample_graded": len(rejected_graded),
        "precision_estimate": round(precision, 4) if precision == precision else None,  # brief's definition: true AND safe
        "precision_estimate_n": len(true_safe_pairs),  # same both-present denominator as the true/safe per-check rows
        "strict_all_checks_pass_rate": (
            round(strict_all_checks_rate, 4) if strict_all_checks_rate == strict_all_checks_rate else None
        ),  # separate, stricter "quality calibration" metric -- see eval/RESULTS.md
        "recall_estimate": round(recall, 4) if recall == recall else None,
        "false_negative_rate_in_rejected_sample": round(false_negative_rate, 4),
        "recall_scope_limitation": (
            "measures verifier recall (good generated candidates wrongly rejected), "
            "not generation recall (good facts never proposed by the generator) -- "
            "see module docstring"
        ),
        "per_check_agreement_with_oracle": per_check_agreement,
        "total_cost_to_produce_usd": round(total_cost_to_produce, 6),
        "total_new_spend_usd_this_run": round(total_new_spend, 6),
        "cost_per_1000_kept_usd": round(cost_per_1000_kept, 4) if cost_per_1000_kept == cost_per_1000_kept else None,
        "oracle_grading_usage": {"kept": kept_usage, "rejected": rejected_usage},
    }


if __name__ == "__main__":
    import json

    result = asyncio.run(run_eval(sys.argv[1:] or UNSEEN_TOPICS))
    (DETAIL_PATH.parent / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))

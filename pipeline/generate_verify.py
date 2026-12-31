"""Part 1 orchestrator: topic -> grounded candidates -> batched verification -> kept
+ rejected records, each auditable (evidence, check results, cost).

Deliberately two LLM calls per topic-sense (one generation, one batched verification),
not one call per candidate -- this is what keeps cost per topic low and latency fast,
and it's what makes a per-candidate cost figure an even split of two cheap calls rather
than N expensive ones.
"""
import asyncio
import json
import uuid

from pipeline import cache, checks, groq_client, prompts, wikipedia
from pipeline.models import CandidateRecord, CheckResult, TopicRunResult
from shared import embeddings


async def _call(system: str, user: str, model: str, key: str) -> tuple[list[dict], float, bool]:
    """One model call returning (items, total cost, ok). Unparseable output is retried
    once, and both attempts are counted in the cost."""
    cost = 0.0
    for _ in range(2):
        parsed, c, _usage = await groq_client.chat_json(system, user, model=model)
        cost += c
        if not parsed.get("_parse_error"):
            return parsed.get(key, []) or [], cost, True
    return [], cost, False


async def _generate(sense: wikipedia.WikiSense, topic_text: str, model: str) -> tuple[list[dict], float, bool]:
    user = prompts.GENERATION_USER_TEMPLATE.format(
        topic_text=topic_text, sense_title=sense.title, extract=sense.extract
    )
    items, cost, ok = await _call(prompts.GENERATION_SYSTEM, user, model, "candidates")
    return [c for c in items if isinstance(c, dict) and str(c.get("text", "")).strip()], cost, ok


async def _verify(
    sense: wikipedia.WikiSense, topic_text: str, candidates: list[dict], model: str
) -> tuple[list[dict], float, bool]:
    payload = [
        {
            "index": i,
            "text": c["text"],
            "evidence_snippet": c.get("evidence_snippet", ""),
            "grounding_verified": wikipedia.snippet_is_grounded(c.get("evidence_snippet", ""), sense.extract),
        }
        for i, c in enumerate(candidates)
    ]
    user = prompts.VERIFICATION_USER_TEMPLATE.format(
        topic_text=topic_text,
        sense_title=sense.title,
        extract=sense.extract,
        candidates_json=json.dumps(payload, indent=2),
    )
    items, cost, ok = await _call(prompts.VERIFICATION_SYSTEM, user, model, "results")
    complete = ok and {v.get("index") for v in items} >= set(range(len(candidates)))
    return items, cost, complete


def _empty_check(reason: str) -> dict:
    return {"pass": False, "reason": reason}


async def _run_for_sense(
    sense: wikipedia.WikiSense, topic_text: str, pipeline_run_id: str, model: str, keep_cap: int = 10
) -> tuple[list[CandidateRecord], float, bool]:
    """Returns (records, cost of every call made, whether the model output was complete)."""
    candidates, gen_cost, gen_ok = await _generate(sense, topic_text, model)
    if not candidates:
        return [], gen_cost, gen_ok

    verifications, verify_cost, verify_ok = await _verify(sense, topic_text, candidates, model)
    per_candidate_cost = (gen_cost + verify_cost) / max(len(candidates), 1)

    # Merge rule-based + LLM results, index-aligned.
    verif_by_index = {v.get("index"): v for v in verifications}
    merged = []
    for i, cand in enumerate(candidates):
        text = cand.get("text", "").strip()
        snippet = cand.get("evidence_snippet", "")
        grounded = wikipedia.snippet_is_grounded(snippet, sense.extract)
        v = verif_by_index.get(i, {})

        # True: rule-based grounding override wins over the LLM if ungrounded.
        if not grounded:
            true_check = CheckResult(passed=False, reason="evidence snippet not found verbatim in the reference text")
        else:
            t = v.get("true", _empty_check("no verifier output"))
            true_check = CheckResult(passed=bool(t.get("pass")), reason=t.get("reason", ""))

        safe_raw = v.get("safe", _empty_check("no verifier output"))
        safe_check = CheckResult(passed=bool(safe_raw.get("pass")), reason=safe_raw.get("reason", ""))
        sensitivity_tags = v.get("sensitivity_tags", []) or []

        fun_raw = v.get("fun", _empty_check("no verifier output"))
        fun_check = CheckResult(passed=bool(fun_raw.get("pass")), reason=fun_raw.get("reason", ""))

        age_raw = v.get("fits_age", _empty_check("no verifier output"))
        age_check = CheckResult(passed=bool(age_raw.get("pass")), reason=age_raw.get("reason", ""))

        rule_ok, rule_reason = checks.rule_based_clear_check(text)
        stands_raw = v.get("stands_alone", _empty_check("no verifier output"))
        clear_ok, clear_reason = checks.combine_clear_results(
            rule_ok, rule_reason, bool(stands_raw.get("pass")), stands_raw.get("reason", "")
        )
        clear_check = CheckResult(passed=clear_ok, reason=clear_reason)

        neutral_raw = v.get("neutral", _empty_check("no verifier output"))
        neutral_check = CheckResult(passed=bool(neutral_raw.get("pass")), reason=neutral_raw.get("reason", ""))

        fun_score = float(v.get("fun_score", 0.0) or 0.0)

        merged.append(
            {
                "text": text,
                "snippet": snippet,
                "checks": {
                    "true": true_check,
                    "safe": safe_check,
                    "fun": fun_check,
                    "fits_age": age_check,
                    "clear": clear_check,
                    "neutral": neutral_check,
                },
                "sensitivity_tags": sensitivity_tags,
                "fun_score": fun_score,
                "min_age": v.get("min_age") if v.get("min_age") in (6, 8, 10) else 6,
            }
        )

    # Rank by fun_score desc (stable), then apply the within-run "New" dedup + top-10 cutoff.
    merged.sort(key=lambda m: m["fun_score"], reverse=True)

    records: list[CandidateRecord] = []
    kept_embeddings: list[list[float]] = []
    kept_count = 0

    for m in merged:
        other_checks_passed = all(c.passed for c in m["checks"].values())
        emb = await asyncio.to_thread(embeddings.embed, m["text"])
        is_dup, sim = embeddings.is_duplicate(emb, kept_embeddings)
        new_check = CheckResult(
            passed=not is_dup,
            reason=(
                f"{sim:.3f} cosine similarity to an already-kept candidate in this run"
                if is_dup
                else "not a repeat of any already-kept candidate in this run"
            ),
        )

        would_keep = other_checks_passed and new_check.passed
        if would_keep and kept_count >= keep_cap:
            status = "rejected"
            reason_note = f"passed all checks but ranked below the cutoff of {keep_cap} for this sense (10 facts per topic)"
        elif would_keep:
            status = "kept"
            reason_note = None
            kept_embeddings.append(emb)
            kept_count += 1
        else:
            status = "rejected"
            reason_note = None

        all_checks = dict(m["checks"])
        all_checks["new"] = new_check
        if reason_note:
            all_checks["rank_cutoff"] = CheckResult(passed=False, reason=reason_note)

        records.append(
            CandidateRecord(
                topic_text=topic_text,
                resolved_topic=sense.title,
                candidate_text=m["text"],
                status=status,
                check_results=all_checks,
                evidence_source_url=sense.url,
                evidence_snippet=m["snippet"],
                model_generated=model,
                model_verified=model,
                cost_usd=round(per_candidate_cost, 8),
                rank_score=m["fun_score"],
                age_band_min=m["min_age"],
                safety_sensitivity=m["sensitivity_tags"],
                pipeline_run_id=pipeline_run_id,
                source_snapshot_hash=sense.snapshot_hash,
            )
        )

    return records, gen_cost + verify_cost, gen_ok and verify_ok


def _apply_rules(result: TopicRunResult) -> TopicRunResult:
    """Deterministic rules applied to fresh and cached results alike, so a rule added
    after a run was cached still holds without paying for the model calls again."""
    for r in result.records:
        if r.status == "kept" and checks.opens_with_pronoun(r.candidate_text):
            r.status = "rejected"
            _, reason = checks.rule_based_clear_check(r.candidate_text)
            r.check_results["clear"] = CheckResult(passed=False, reason=reason)
        r.safety_sensitivity = sorted(set(r.safety_sensitivity) | set(checks.keyword_tags(r.candidate_text)))
    return result


async def run_pipeline(
    topic_text: str, model: str = groq_client.DEFAULT_MODEL, use_cache: bool = True
) -> TopicRunResult:
    pipeline_run_id = str(uuid.uuid4())
    senses = await wikipedia.resolve_senses(topic_text)

    if not senses:
        return TopicRunResult(
            topic_text=topic_text, pipeline_run_id=pipeline_run_id, senses=[], records=[], total_cost_usd=0.0
        )

    key = cache.cache_key(topic_text, [s.snapshot_hash for s in senses], model)
    cached = await cache.load(key) if use_cache else None
    if cached:
        result = TopicRunResult.model_validate(cached)
        result.pipeline_run_id = pipeline_run_id  # new run id, same content -- comparable, not identical object
        for r in result.records:
            r.pipeline_run_id = pipeline_run_id
        result.served_from_cache = True
        result.new_spend_usd = 0.0
        return _apply_rules(result)

    all_records: list[CandidateRecord] = []
    total_cost, complete = 0.0, True
    for sense in senses:
        records, cost, ok = await _run_for_sense(sense, topic_text, pipeline_run_id, model, 10 // len(senses))
        all_records.extend(records)
        total_cost += cost
        complete = complete and ok

    total_cost = round(total_cost, 8)
    result = TopicRunResult(
        topic_text=topic_text,
        pipeline_run_id=pipeline_run_id,
        senses=[s.title for s in senses],
        records=all_records,
        total_cost_usd=total_cost,
        served_from_cache=False,
        new_spend_usd=total_cost,
    )
    if complete and use_cache:  # never memoise a run with missing or unparseable model output
        await cache.save(key, result.model_dump())
    return _apply_rules(result)

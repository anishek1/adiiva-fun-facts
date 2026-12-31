"""Shared data shapes for Part 1 (generate + verify) output."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

LUMEN_REF = "K7-heron"

CHECK_NAMES = ["true", "safe", "fun", "fits_age", "clear", "neutral", "new"]


class CheckResult(BaseModel):
    passed: bool
    reason: str


class CandidateRecord(BaseModel):
    """One line of the Part 1 JSONL output -- one candidate, kept or rejected."""

    lumenRef: str = LUMEN_REF
    topic_text: str  # as typed by the "user", e.g. "Mercury"
    resolved_topic: str | None = None  # the Wikipedia-disambiguated sense, e.g. "Mercury (planet)"
    candidate_text: str
    status: Literal["kept", "rejected"]
    check_results: dict[str, CheckResult]
    evidence_source_url: str | None = None
    evidence_snippet: str | None = None
    model_generated: str
    model_verified: str
    cost_usd: float
    rank_score: float = 0.0
    age_band_min: int = 6
    safety_sensitivity: list[str] = Field(default_factory=list)
    pipeline_run_id: str
    source_snapshot_hash: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TopicRunResult(BaseModel):
    topic_text: str
    pipeline_run_id: str
    senses: list[str]  # resolved Wikipedia sense(s) actually run, empty if no grounding found
    records: list[CandidateRecord]
    total_cost_usd: float  # cost to produce this content (original run, preserved across cache hits)
    served_from_cache: bool = False
    new_spend_usd: float = 0.0  # actual $ spent *this* run -- 0 on a cache hit

    @property
    def kept(self) -> list[CandidateRecord]:
        return [r for r in self.records if r.status == "kept"]

    @property
    def rejected(self) -> list[CandidateRecord]:
        return [r for r in self.records if r.status == "rejected"]

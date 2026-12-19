"""Pydantic v2 domain schemas shared across connectors, graph, storage, and API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SourceName = Literal["opentargets", "chembl", "pubmed", "clinicaltrials"]
JobStatus = Literal["pending", "running", "awaiting_approval", "completed", "needs_review", "failed"]


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class EvidencePassage(BaseModel):
    label: str
    text: str


class EvidenceItem(BaseModel):
    evidence_id: str = Field(
        ...,
        description="Canonical ID such as ENSG00000146648, CHEMBL203, PMID:12345678, or NCT01234567",
    )
    source: SourceName
    title: str
    summary: str
    url: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    passages: list[EvidencePassage] = Field(default_factory=list)


class TargetResolution(BaseModel):
    query_symbol: str
    ensembl_id: str = ""
    approved_symbol: str = ""
    approved_name: str = ""
    biotype: str = ""
    chembl_target_id: str = ""
    uniprot_ids: list[str] = Field(default_factory=list)
    tractability: list[str] = Field(default_factory=list)
    top_diseases: list[dict[str, Any]] = Field(default_factory=list)
    known_drugs: list[dict[str, Any]] = Field(default_factory=list)
    safety_liabilities: list[str] = Field(default_factory=list)


class ResearchPlan(BaseModel):
    target_symbol: str
    ensembl_id: str = ""
    focus_indications: list[str] = Field(default_factory=list)
    research_questions: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    search_terms: list[str] = Field(default_factory=list)
    reviewer_notes: str = ""


class RetrievalAttempt(BaseModel):
    source: Literal["pubmed", "clinicaltrials"]
    question: str
    query: str
    condition: str = ""
    stage: Literal["primary", "fallback"] = "primary"
    status: Literal["results", "empty", "timeout", "error", "budget_exhausted"]
    returned_count: int = 0
    reused: bool = False
    evidence_ids: list[str] = Field(default_factory=list)


class ClaimQuote(BaseModel):
    evidence_id: str
    source: SourceName
    label: str
    quote: str
    url: str = ""


class ClaimCheck(BaseModel):
    line_number: int
    claim: str
    citations: list[str] = Field(default_factory=list)
    status: Literal["supported", "contradicted", "insufficient", "unverified"]
    reason: str = ""
    quotes: list[ClaimQuote] = Field(default_factory=list)


class CitationAudit(BaseModel):
    total_citations: int = 0
    verified_citations: int = 0
    invalid_citations: list[str] = Field(default_factory=list)
    cited_ids: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    trial_fact_conflicts: list[str] = Field(default_factory=list)
    claim_checks: list[ClaimCheck] = Field(default_factory=list)
    total_claims: int = 0
    grounded_claims: int = 0
    citation_precision: float = 0.0
    claim_grounding_rate: float = 0.0
    passed: bool = False


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0

    def add(self, delta: dict[str, int]) -> None:
        self.prompt_tokens += int(delta.get("prompt_tokens", 0))
        self.completion_tokens += int(delta.get("completion_tokens", 0))
        self.total_tokens += int(delta.get("total_tokens", 0))
        self.llm_calls += 1


class JobCreateRequest(BaseModel):
    target_symbol: str = Field(..., min_length=1, max_length=64, examples=["EGFR"])
    indication: str = Field(default="", max_length=160, examples=["non-small cell lung cancer"])
    max_per_source: int = Field(default=6, ge=2, le=15)
    auto_approve: bool = Field(default=False)


class PlanApprovalRequest(BaseModel):
    focus_indications: list[str] = Field(default_factory=list)
    research_questions: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    search_terms: list[str] = Field(default_factory=list)
    reviewer_notes: str = ""


class JobRecord(BaseModel):
    job_id: str
    target_symbol: str
    indication: str = ""
    status: JobStatus = "pending"
    current_stage: str = "queued"
    target_info: TargetResolution | None = None
    plan: ResearchPlan | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    retrieval_log: list[RetrievalAttempt] = Field(default_factory=list)
    report_markdown: str = ""
    audit: CitationAudit | None = None
    revision_count: int = 0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    source_timings_ms: dict[str, float] = Field(default_factory=dict)
    source_errors: dict[str, str] = Field(default_factory=dict)
    latency_seconds: float = 0.0
    error: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

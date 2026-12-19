"""Deterministic citation auditor: catches fabricated IDs and ungrounded factual claims."""

from __future__ import annotations

import re

from biotarget.schemas import CitationAudit, EvidenceItem

# Supported canonical biomedical citation IDs
CITATION_PATTERN = re.compile(
    r"\b(?:PMID:\d+|NCT\d{8}|ENSG\d{11}|CHEMBL\d+)\b"
)

_NON_CLAIM_PREFIXES = (
    "note:",
    "disclaimer:",
    "this report",
    "generated",
    "data sources",
    "来源说明",
    "免责声明",
    "以上",
    "注：",
)


def extract_citations(text: str) -> list[str]:
    """Return unique canonical biomedical IDs found in `text` in order of appearance."""
    seen: set[str] = set()
    ordered: list[str] = []
    for m in CITATION_PATTERN.finditer(text):
        cid = m.group(0)
        if cid not in seen:
            seen.add(cid)
            ordered.append(cid)
    return ordered


def _is_substantive_claim(line: str) -> bool:
    s = line.strip()
    if not s or s.startswith("#") or s.startswith("```") or s.startswith("---"):
        return False
    if s.startswith("|") and set(s.replace("|", "").strip()) <= {"-", ":", " "}:
        return False
    # Check bullet items or table data rows containing meaningful prose
    if s.startswith(("- ", "* ", "• ")) or re.match(r"^\d+\.\s+", s):
        body = re.sub(r"^(?:[-*•]|\d+\.)\s+", "", s).strip()
        if len(body) < 18:
            return False
        low = body.lower()
        if any(low.startswith(p) for p in _NON_CLAIM_PREFIXES):
            return False
        return True
    return False


def audit_report(report_markdown: str, evidence_items: list[EvidenceItem]) -> CitationAudit:
    """Audit markdown report against fetched EvidenceItems.

    Checks:
    1. Every cited ID (`PMID:*`, `NCT*`, `ENSG*`, `CHEMBL*`) exists in `evidence_items`.
    2. Every substantive bullet claim contains at least one valid cited ID.
    """
    valid_ids = {item.evidence_id for item in evidence_items}
    all_mentions = CITATION_PATTERN.findall(report_markdown)
    unique_cited = extract_citations(report_markdown)

    invalid_ids = [cid for cid in unique_cited if cid not in valid_ids]
    verified_mentions = sum(1 for cid in all_mentions if cid in valid_ids)
    total_mentions = len(all_mentions)
    citation_precision = round(verified_mentions / total_mentions, 4) if total_mentions > 0 else 0.0

    total_claims = 0
    grounded_claims = 0
    unsupported: list[str] = []

    for line in report_markdown.splitlines():
        if not _is_substantive_claim(line):
            continue
        total_claims += 1
        line_cids = extract_citations(line)
        valid_line_cids = [cid for cid in line_cids if cid in valid_ids]
        if valid_line_cids:
            grounded_claims += 1
        else:
            unsupported.append(line.strip()[:160])

    claim_grounding_rate = round(grounded_claims / total_claims, 4) if total_claims > 0 else 0.0
    passed = (
        len(invalid_ids) == 0
        and verified_mentions > 0
        and total_claims > 0
        and claim_grounding_rate >= 0.85
    )

    return CitationAudit(
        total_citations=total_mentions,
        verified_citations=verified_mentions,
        invalid_citations=invalid_ids,
        cited_ids=unique_cited,
        unsupported_claims=unsupported,
        total_claims=total_claims,
        grounded_claims=grounded_claims,
        citation_precision=citation_precision,
        claim_grounding_rate=claim_grounding_rate,
        passed=passed,
    )

"""Deterministic checks for evidence IDs, citation coverage, and selected trial fields."""

from __future__ import annotations

import re
from collections.abc import Iterator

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
    "evidence gap:",
    "recommendation:",
    "证据缺口：",
    "建议：",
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


_TABLE_SEPARATOR = re.compile(r"\|\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|")
_PHASE = re.compile(
    r"\b(?P<early>early[ -]+)?phase[ :=-]*(?P<en>[1-4])(?:\s*/\s*(?P<combined>[1-4]))?(?!\d)"
    r"|(?P<zh>[一二三四1-4])\s*期",
    re.IGNORECASE,
)
_STATUS_VALUES = (
    "not yet recruiting", "active not recruiting", "enrolling by invitation",
    "recruiting", "completed", "suspended", "terminated", "withdrawn",
)
_STATUS_LABELS = "|".join(value.replace(" ", r"[ _,]+") for value in _STATUS_VALUES)
_EXPLICIT_STATUS = re.compile(
    rf"`(?P<code>{_STATUS_LABELS})`|\b(?:status\s*[:=]\s*|(?:is|currently)\s+)(?P<label>{_STATUS_LABELS})\b",
    re.IGNORECASE,
)


def iter_claim_lines(markdown: str) -> Iterator[tuple[int, str]]:
    lines = markdown.splitlines()
    fence = ""
    for idx, raw in enumerate(lines):
        line = raw.strip()
        marker = re.match(r"`{3,}|~{3,}", line)
        if marker and (not fence or marker[0].startswith(fence)):
            fence = "" if fence else marker[0]
            continue
        if fence or not line or line.startswith(("#", "---")):
            continue
        if line.startswith("|"):
            is_header = idx + 1 < len(lines) and _TABLE_SEPARATOR.fullmatch(lines[idx + 1].strip())
            if not is_header and not _TABLE_SEPARATOR.fullmatch(line):
                yield idx + 1, line
            continue
        body = re.sub(r"^(?:[-*•]|\d+\.)\s+", "", line).strip()
        if re.search(r"\w", body) and (extract_citations(body) or not body.lower().startswith(_NON_CLAIM_PREFIXES)):
            yield idx + 1, line


def _trial_fact_conflicts(line: str, citation_ids: list[str], trials: dict[str, EvidenceItem]) -> list[str]:
    # A line comparing several trials needs claim-to-source alignment before field checks.
    nct_ids = [cid for cid in citation_ids if cid.startswith("NCT")]
    if len(nct_ids) != 1 or nct_ids[0] not in trials:
        return []

    trial = trials[nct_ids[0]]
    conflicts = []
    recorded_phases = {
        value for value in trial.metadata.get("phases") or []
        if value in ("EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4")
    }
    for match in _PHASE.finditer(line):
        if match["zh"] and line[match.end():].startswith(("间", "限")):
            continue
        if re.search(r"(?:\bnot\s+|非)$", line[:match.start()], re.IGNORECASE):
            continue
        number = match["en"] or (match["zh"] or "").translate(str.maketrans("一二三四", "1234"))
        claimed = {f"{'EARLY_' if match['early'] else ''}PHASE{number}"}
        if match["combined"]:
            claimed.add(f"PHASE{match['combined']}")
        if recorded_phases and not claimed <= recorded_phases:
            conflicts.append(
                f"{trial.evidence_id}: phase {', '.join(sorted(claimed))} conflicts with "
                f"registry {', '.join(sorted(recorded_phases))}."
            )

    recorded_status = trial.metadata.get("status")
    if recorded_status not in {value.upper().replace(" ", "_") for value in _STATUS_VALUES}:
        return conflicts
    for match in _EXPLICIT_STATUS.finditer(line):
        value = match["code"] or match["label"]
        normalized = re.sub(r"[ _,]+", "_", value).upper()
        if normalized != recorded_status:
            conflicts.append(f"{trial.evidence_id}: status {normalized} conflicts with registry {recorded_status}.")
    return conflicts


def audit_report(report_markdown: str, evidence_items: list[EvidenceItem]) -> CitationAudit:
    """Audit markdown report against fetched EvidenceItems.

    Checks:
    1. Every displayed citation ID (`PMID:*`, `NCT*`, `ENSG*`, `CHEMBL*`) exists in `evidence_items`.
    2. Prose, bullets, and table rows contain valid citations at the configured coverage threshold.
    3. Explicit phase and status claims for single cited trials match the retrieved fields.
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
    conflicts: list[str] = []
    trials = {item.evidence_id: item for item in evidence_items if item.source == "clinicaltrials"}

    for _, line in iter_claim_lines(report_markdown):
        total_claims += 1
        line_cids = extract_citations(line)
        conflicts.extend(_trial_fact_conflicts(line, line_cids, trials))
        valid_line_cids = [cid for cid in line_cids if cid in valid_ids]
        if valid_line_cids:
            grounded_claims += 1
        else:
            unsupported.append(line.strip()[:160])

    claim_grounding_rate = round(grounded_claims / total_claims, 4) if total_claims > 0 else 0.0
    passed = (
        not invalid_ids
        and not conflicts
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
        trial_fact_conflicts=list(dict.fromkeys(conflicts)),
        total_claims=total_claims,
        grounded_claims=grounded_claims,
        citation_precision=citation_precision,
        claim_grounding_rate=claim_grounding_rate,
        passed=passed,
    )

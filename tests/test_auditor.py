"""Unit tests for deterministic biomedical citation auditor."""

from __future__ import annotations

from biotarget.auditor import audit_report
from biotarget.schemas import EvidenceItem


def _sample_evidence() -> list[EvidenceItem]:
    return [
        EvidenceItem(evidence_id="ENSG00000146648", source="opentargets", title="EGFR", summary="Target"),
        EvidenceItem(evidence_id="CHEMBL3353410", source="chembl", title="Osimertinib", summary="Drug"),
        EvidenceItem(evidence_id="PMID:38123456", source="pubmed", title="Paper", summary="Abstract"),
        EvidenceItem(evidence_id="NCT05123456", source="clinicaltrials", title="Trial", summary="Study"),
    ]


def test_auditor_passes_fully_grounded_report():
    md = (
        "## 1. Executive Summary\n"
        "- EGFR is a validated NSCLC oncogenic driver [ENSG00000146648].\n"
        "- Osimertinib demonstrates strong inhibition [CHEMBL3353410] in clinical studies [NCT05123456].\n"
        "- Resistance mechanisms were recently reviewed [PMID:38123456].\n"
    )
    audit = audit_report(md, _sample_evidence())
    assert audit.passed is True
    assert audit.invalid_citations == []
    assert audit.citation_precision == 1.0
    assert audit.claim_grounding_rate == 1.0


def test_auditor_catches_fabricated_ids_and_uncited_claims():
    md = (
        "## 1. Executive Summary\n"
        "- EGFR is linked to lung cancer [ENSG00000146648] [PMID:99999999].\n"
        "- Fabricated trial claim with bogus identifier [NCT99999999].\n"
        "- Unsupported factual statement claiming 99 percent response rate without any ID.\n"
    )
    audit = audit_report(md, _sample_evidence())
    assert audit.passed is False
    assert set(audit.invalid_citations) == {"PMID:99999999", "NCT99999999"}
    # Both the fabricated-only bullet and the uncited bullet lack any valid citation ID
    assert len(audit.unsupported_claims) == 2
    assert audit.citation_precision < 0.5
    assert audit.claim_grounding_rate < 0.5


def test_trial_fields_flag_mismatches_even_when_citation_id_is_valid():
    trial = EvidenceItem(
        evidence_id="NCT01234567",
        source="clinicaltrials",
        title="Synthetic trial",
        summary="Phase 1. Recruiting.",
        metadata={"phases": ["PHASE1"], "status": "RECRUITING"},
    )
    good = audit_report("- The Phase 1 trial is recruiting [NCT01234567].", [trial])
    bad = audit_report("- The Phase 3 trial is completed [NCT01234567].", [trial])

    assert good.passed is True
    assert bad.passed is False
    assert bad.citation_precision == 1.0
    assert bad.claim_grounding_rate == 1.0
    assert len(bad.trial_fact_conflicts) == 2
    assert all("NCT01234567" in issue for issue in bad.trial_fact_conflicts)


def test_prose_and_table_rows_contribute_to_citation_coverage():
    md = (
        "## Findings\n"
        "- This target has a profile in the catalog [ENSG00000146648].\n\n"
        "The study reportedly showed benefits across all patient groups.\n\n"
        "| Asset | Development stage |\n"
        "| --- | --- |\n"
        "| Drug A | Phase 3 |\n"
    )
    audit = audit_report(md, _sample_evidence())
    assert audit.total_claims == 3
    assert audit.grounded_claims == 1
    assert not audit.passed

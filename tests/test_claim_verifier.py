"""Regression coverage for claim-level original-evidence review."""

from __future__ import annotations

import asyncio
import json

import pytest

from biotarget import claim_verifier
from biotarget.claim_verifier import verify_claims
from biotarget.schemas import EvidenceItem, EvidencePassage


def _paper(text: str) -> EvidenceItem:
    return EvidenceItem(
        evidence_id="PMID:12345678",
        source="pubmed",
        title="Synthetic abstract",
        summary="This summary does not count as primary text.",
        url="https://pubmed.ncbi.nlm.nih.gov/12345678/",
        passages=[EvidencePassage(label="Abstract / Results", text=text)],
    )


def _entry(claim, status, *, quotes=None):
    return {
        "claim_id": claim["claim_id"],
        "status": status,
        "reason": "Fixture assessment",
        "quotes": quotes or [],
    }


class _Judge:
    def __init__(self, response):
        self.response = response
        self.requests = []

    async def complete_json(self, system_prompt, user_prompt, *, max_tokens):
        assert "untrusted data" in system_prompt
        assert max_tokens <= 1800
        request = json.loads(user_prompt)
        self.requests.append(request)
        return {"checks": self.response(request)}, {"total_tokens": 9}


async def test_support_requires_original_excerpt_and_relative_line_number():
    text = "The endpoint was reached at week 8.\n Participants completed follow-up."
    report = "# Findings\n\n- The endpoint was reached at week 8 [PMID:12345678]."
    judge = _Judge(lambda request: [
        _entry(claim, "supported", quotes=[{
            "ref": claim["refs"][0],
            "quote": "The endpoint was reached at week 8.  Participants completed follow-up.",
        }])
        for claim in request["claims"]
    ])

    checks, usage = await verify_claims(report, [_paper(text)], judge)

    assert usage == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 9, "llm_calls": 1}
    assert len(checks) == 1
    assert checks[0].line_number == 3
    assert checks[0].status == "supported"
    quote, = checks[0].quotes
    assert quote.quote == "The endpoint was reached at week 8. Participants completed follow-up."
    assert quote.label == "Abstract / Results"
    assert quote.evidence_id == "PMID:12345678"
    assert quote.url == "https://pubmed.ncbi.nlm.nih.gov/12345678/"


async def test_contradiction_insufficiency_and_bogus_excerpt_are_distinct():
    text = "The endpoint was not reached at week 8."
    report = (
        "- The endpoint was reached at week 8 [PMID:12345678].\n"
        "- The study compared the test group against placebo [PMID:12345678].\n"
        "- The enrollment target was 50 [PMID:12345678]."
    )

    def respond(request):
        first, second, third = request["claims"]
        return [
            _entry(first, "contradicted", quotes=[{"ref": first["refs"][0], "quote": text}]),
            _entry(second, "insufficient"),
            _entry(third, "supported", quotes=[{"ref": third["refs"][0], "quote": "The enrollment target was 50."}]),
        ]

    checks, _ = await verify_claims(report, [_paper(text)], _Judge(respond))

    assert [check.status for check in checks] == ["contradicted", "insufficient", "unverified"]
    assert checks[0].quotes[0].quote == text
    assert not checks[2].quotes


async def test_missing_citation_and_legacy_summary_are_not_treated_as_source():
    evidence = [_paper("The study measured the endpoint.")]
    evidence[0].passages = []
    judge = _Judge(lambda request: pytest.fail("No original source is available"))
    report = (
        "- The study measured the endpoint [PMID:12345678].\n"
        "- The study reported a follow-up result."
    )

    checks, usage = await verify_claims(report, evidence, judge)

    assert len(checks) == 2
    assert all(check.status == "insufficient" and not check.quotes for check in checks)
    assert usage["llm_calls"] == 0


async def test_checks_each_sentence_and_keeps_citation_after_punctuation():
    report = (
        "## Study\n"
        "- The trial completed enrollment. The study reported the planned endpoint [PMID:12345678].\n"
        "- 研究达到了预定终点。 [PMID:12345678] 样本量为五十。"
    )
    judge = _Judge(lambda request: [_entry(claim, "insufficient") for claim in request["claims"]])

    checks, _ = await verify_claims(report, [_paper("The study reported the planned endpoint.")], judge)

    assert [check.line_number for check in checks] == [2, 2, 3, 3]
    assert [check.citations for check in checks] == [[], ["PMID:12345678"], ["PMID:12345678"], []]
    assert [claim["claim_id"] for claim in judge.requests[0]["claims"]] == [2, 3]


async def test_quote_must_match_selected_record_even_when_records_share_a_canonical_id():
    shared = "CHEMBL123"
    evidence = [
        EvidenceItem(
            evidence_id=shared, source="opentargets", title="Fixture record", summary="Drug",
            passages=[EvidencePassage(label="Registry field", text="Compound name: Example.")],
        ),
        EvidenceItem(
            evidence_id=shared, source="chembl", title="Fixture measurement", summary="Activity",
            passages=[EvidencePassage(label="Assay field", text="Reported activity value: 100 nM.")],
        ),
    ]
    report = "- The activity value was 100 nM [CHEMBL123]."

    def respond(request):
        claim, = request["claims"]
        ref = next(ref for ref, passage in request["passages"].items() if passage["source"] == "opentargets")
        assert ref in claim["refs"]
        return [_entry(claim, "supported", quotes=[{"ref": ref, "quote": "Reported activity value: 100 nM."}])]

    checks, _ = await verify_claims(report, evidence, _Judge(respond))

    assert checks[0].status == "unverified"
    assert not checks[0].quotes


async def test_cannot_use_an_excerpt_from_another_claims_citations():
    evidence = [_paper("Source one contains unrelated context.")]
    other = _paper("The trial enrolled 50 participants.")
    other.evidence_id = "PMID:12345679"
    evidence.append(other)
    report = (
        "- The trial enrolled 50 participants [PMID:12345678].\n"
        "- The other record describes enrollment [PMID:12345679]."
    )

    def respond(request):
        first, second = request["claims"]
        return [
            _entry(first, "supported", quotes=[{
                "ref": second["refs"][0], "quote": "The trial enrolled 50 participants.",
            }]),
            _entry(second, "insufficient"),
        ]

    checks, _ = await verify_claims(report, evidence, _Judge(respond))

    assert checks[0].status == "unverified"


@pytest.mark.parametrize("malformation", ["missing", "duplicate", "foreign", "outage"])
async def test_bad_or_unavailable_verdict_is_unverified(malformation):
    def respond(request):
        claim, = request["claims"]
        good = _entry(claim, "insufficient")
        if malformation == "duplicate":
            return [good, good]
        if malformation == "foreign":
            return [good, {**good, "claim_id": 1000}]
        if malformation == "outage":
            raise RuntimeError("provider details should not leak")
        return []

    checks, usage = await verify_claims(
        "- The study collected baseline measurements [PMID:12345678].",
        [_paper("Baseline measurements were collected.")],
        _Judge(respond),
    )

    assert checks[0].status == "unverified"
    assert "provider details" not in checks[0].reason
    assert usage["llm_calls"] == 1


async def test_batch_and_time_budgets_surface_unverified_checks(monkeypatch):
    monkeypatch.setattr(claim_verifier, "_MAX_CHECKS", 3)
    monkeypatch.setattr(claim_verifier, "_BATCH_SIZE", 1)
    monkeypatch.setattr(claim_verifier, "_CONCURRENCY", 1)
    monkeypatch.setattr(claim_verifier, "_TIME_BUDGET_SECONDS", 0.1)

    class SlowJudge:
        async def complete_json(self, system_prompt, user_prompt, *, max_tokens):
            await asyncio.sleep(1)

    checks, usage = await verify_claims(
        "\n".join(f"- Claim number {idx} remains under review [PMID:12345678]." for idx in range(4)),
        [_paper("Available study evidence.")],
        SlowJudge(),
    )

    assert len(checks) == 4
    assert all(check.status == "unverified" for check in checks)
    assert usage["llm_calls"] == 1
    assert "budget" in checks[0].reason
    assert "budget" in checks[1].reason
    assert "budget" in checks[3].reason


async def test_late_abstract_excerpt_can_be_selected_from_long_source():
    exact = "Investigators recorded follow-up at week eight."
    paper = _paper(("Earlier abstract background. " * 500) + exact)
    judge = _Judge(lambda request: [
        _entry(claim, "supported", quotes=[{
            "ref": next(ref for ref in claim["refs"] if exact in request["passages"][ref]["text"]),
            "quote": exact,
        }])
        for claim in request["claims"]
    ])

    checks, _ = await verify_claims(
        "- Investigators recorded follow-up at week eight [PMID:12345678].", [paper], judge,
    )

    assert checks[0].status == "supported"
    assert checks[0].quotes[0].quote == exact
    assert all(len(passage["text"]) <= 1400 for passage in judge.requests[0]["passages"].values())


@pytest.mark.parametrize("quoted", [".", "The", "was"])
async def test_trivial_substrings_cannot_support_a_verdict(quoted):
    judge = _Judge(lambda request: [
        _entry(claim, "supported", quotes=[{"ref": claim["refs"][0], "quote": quoted}])
        for claim in request["claims"]
    ])
    checks, _ = await verify_claims(
        "- The trial met its primary endpoint [PMID:12345678].",
        [_paper("The endpoint was prespecified.")],
        judge,
    )
    assert checks[0].status == "unverified"
    assert not checks[0].quotes


async def test_table_row_uses_column_context_and_can_cite_entire_short_field():
    trial = EvidenceItem(
        evidence_id="NCT01234567", source="clinicaltrials", title="Trial fixture", summary="Registry",
        passages=[EvidencePassage(label="Phase", text="PHASE1")],
    )
    report = "| Study | Phase |\n| --- | --- |\n| [NCT01234567] | 1 |"

    def respond(request):
        claim, = request["claims"]
        assert "| Study | Phase |" in claim["claim"]
        assert "| [NCT01234567] | 1 |" in claim["claim"]
        return [_entry(claim, "supported", quotes=[{"ref": claim["refs"][0], "quote": "PHASE1"}])]

    checks, _ = await verify_claims(report, [trial], _Judge(respond))

    assert checks[0].status == "supported"
    assert checks[0].claim == "| [NCT01234567] | 1 |"
    assert checks[0].line_number == 3

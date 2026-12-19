"""Integration tests for LangGraph HITL interrupt/resume, critic self-repair, and FastAPI routes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from biotarget.api import create_app
from biotarget.config import Settings
from biotarget.connectors import aggregator, clinicaltrials, pubmed
from biotarget.schemas import EvidenceItem, EvidencePassage, TargetResolution


class FakeRepairLLM:
    def __init__(self, scenario: str = "repaired") -> None:
        self.scenario = scenario

    def is_configured(self) -> bool:
        return True

    async def complete_json(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 1200):
        if user_prompt.startswith("{"):
            if self.scenario == "unavailable":
                raise TimeoutError("Synthetic judge timeout")
            payload = json.loads(user_prompt)
            checks = []
            for claim in payload["claims"]:
                ref = claim["refs"][0]
                quote = payload["passages"][ref]["text"]
                status = {
                    "trial_conflict": "contradicted",
                    "unsupported": "insufficient",
                }.get(self.scenario, "supported")
                checks.append({
                    "claim_id": claim["claim_id"], "status": status, "reason": "Fixture judgment",
                    "quotes": [{"ref": ref, "quote": quote}] if status != "insufficient" else [],
                })
            return {"checks": checks}, {"total_tokens": 7}
        return (
            {
                "focus_indications": ["non-small cell lung cancer"],
                "research_questions": ["How do third-gen TKIs perform?"],
                "modalities": ["Small molecule"],
                "search_terms": ["EGFR NSCLC"],
            },
            {"prompt_tokens": 50, "completion_tokens": 40, "total_tokens": 90},
        )

    async def complete_text(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 2400):
        if self.scenario == "trial_conflict":
            return (
                "- The Phase 3 trial is completed [NCT05123456].\n",
                {"prompt_tokens": 80, "completion_tokens": 60, "total_tokens": 140},
            )
        if self.scenario == "unsupported":
            return "- The profile reported a tenfold drop in mortality [ENSG00000146648].", {}
        if self.scenario == "unavailable":
            return "- The EGFR profile lists a link to NSCLC [ENSG00000146648].", {}
        if "AUDIT FINDINGS:" in user_prompt:
            return (
                "## 1. Executive Summary\n"
                "- EGFR is strongly linked to NSCLC [ENSG00000146648].\n"
                "- Osimertinib is active against EGFR [CHEMBL3353410].\n"
                "- Ongoing clinical trial evaluates combination therapy [NCT05123456].\n",
                {"prompt_tokens": 80, "completion_tokens": 60, "total_tokens": 140},
            )
        # First draft intentionally includes a fabricated PMID to trigger self-repair!
        return (
            "## 1. Executive Summary\n"
            "- EGFR shows high druggability [ENSG00000146648] [PMID:99999999].\n"
            "- Unsupported bullet without citation that must be repaired during audit.\n",
            {"prompt_tokens": 90, "completion_tokens": 50, "total_tokens": 140},
        )


@pytest.mark.parametrize("scenario", ["repaired", "trial_conflict", "unsupported", "unavailable"])
def test_hitl_workflow_and_critic_self_repair(tmp_path, scenario):
    drug = EvidenceItem(
        evidence_id="CHEMBL3353410", source="opentargets", title="Osimertinib", summary="Drug profile",
    )
    async def fake_resolver(symbol, **kwargs):
        res = TargetResolution(query_symbol=symbol, ensembl_id="ENSG00000146648", approved_symbol="EGFR")
        items = [EvidenceItem(
            evidence_id="ENSG00000146648", source="opentargets", title="EGFR", summary="NSCLC target",
            passages=[EvidencePassage(label="Disease association", text="EGFR is strongly linked to NSCLC.")],
        )]
        return res, [*items, drug]

    async def fake_aggregator(target_info, plan, settings, **kwargs):
        return (
            [
                drug,
                EvidenceItem(
                    evidence_id="CHEMBL3353410", source="chembl", title="Osimertinib", summary="IC50 12 nM",
                    passages=[EvidencePassage(label="Activity", text="Osimertinib is active against EGFR.")],
                ),
                EvidenceItem(
                    evidence_id="NCT05123456",
                    source="clinicaltrials",
                    title="EGFR trial",
                    summary="Phase 2. Recruiting.",
                    passages=[EvidencePassage(label="Registry data", text="Phase 2. Recruiting. Combination therapy.")],
                    metadata={"phases": ["PHASE2"], "status": "RECRUITING"},
                ),
            ],
            {"opentargets": 10.0, "chembl": 15.0, "pubmed": 12.0, "clinicaltrials": 11.0},
            {"pubmed": "TimeoutError"},
        )

    settings = Settings(
        llm_api_key="test-key",
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        redis_url="",
    )
    app = create_app(
        settings,
        resolver_fn=fake_resolver,
        aggregator_fn=fake_aggregator,
        llm_client=FakeRepairLLM(scenario),
    )

    with TestClient(app) as client:
        r_ui = client.get("/")
        assert r_ui.status_code == 200
        assert "BioTarget DeepResearch" in r_ui.text

        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["llm_configured"] is True

        # Step 1: start job -> must pause at human_review HITL interrupt
        r_create = client.post("/api/jobs", json={"target_symbol": "EGFR", "indication": "NSCLC"})
        assert r_create.status_code == 200
        created = r_create.json()
        assert created["status"] == "awaiting_approval"
        assert created["current_stage"] == "human_review"
        job_id = created["job_id"]
        assert client.get(f"/api/jobs/{job_id}/export").status_code == 409

        # Step 2: approve with edited notes -> runs fanout, synthesis, catches bogus PMID, self-repairs!
        r_approve = client.post(
            f"/api/jobs/{job_id}/approve",
            json={"focus_indications": ["NSCLC"], "reviewer_notes": "Prioritize TKI resistance."},
        )
        assert r_approve.status_code == 200
        done = r_approve.json()
        assert done["revision_count"] == (0 if scenario == "unavailable" else 1)
        assert [e["source"] for e in done["evidence"] if e["evidence_id"] == drug.evidence_id] == [
            "opentargets", "chembl",
        ]
        r_export = client.get(f"/api/jobs/{job_id}/export")
        r_events = client.get(f"/api/jobs/{job_id}/events")
        assert r_events.status_code == 200
        saved = client.get(f"/api/jobs/{job_id}").json()
        assert saved["status"] == done["status"]
        assert saved["audit"]["claim_checks"] == done["audit"]["claim_checks"]
        if scenario == "trial_conflict":
            assert done["status"] == "needs_review"
            assert done["audit"]["passed"] is False
            assert len(done["audit"]["trial_fact_conflicts"]) == 2
            assert done["audit"]["claim_checks"][0]["status"] == "contradicted"
            assert r_export.status_code == 409
            assert '"stage": "done", "status": "needs_review"' in r_events.text
            # Older jobs could be saved as completed even if the audit failed.
            record = app.state.store.get(job_id)
            record.status = "completed"
            app.state.store.save(record)
            assert client.get(f"/api/jobs/{job_id}/export").status_code == 409
        elif scenario in ("unsupported", "unavailable"):
            assert done["status"] == "needs_review"
            assert done["audit"]["citation_precision"] == 1.0
            expected = "unverified" if scenario == "unavailable" else "insufficient"
            assert [check["status"] for check in done["audit"]["claim_checks"]] == [expected]
            assert r_export.status_code == 409
        else:
            assert done["status"] == "completed"
            assert done["audit"]["passed"] is True
            assert done["audit"]["invalid_citations"] == []
            assert "PMID:99999999" not in done["report_markdown"]
            assert r_export.status_code == 200
            assert "Verified Evidence Appendix" in r_export.text
            assert "## Claim Evidence Audit" in r_export.text
            assert "EGFR is strongly linked to NSCLC" in r_export.text
            assert all(check["status"] == "supported" for check in done["audit"]["claim_checks"])
            assert "opentargets: 2, chembl: 1, pubmed: 0 (retrieval error), clinicaltrials: 1" in r_export.text


def test_approved_questions_drive_http_queries_and_persist_evidence_trace(tmp_path, monkeypatch):
    query_calls = {"pubmed": [], "clinicaltrials": []}
    report_prompts = []

    async def fake_resolver(symbol, **kwargs):
        resolved = TargetResolution(query_symbol=symbol, approved_symbol=symbol, ensembl_id="ENSG00000146648")
        return resolved, [EvidenceItem(
            evidence_id=resolved.ensembl_id, source="opentargets", title=symbol, summary="Target profile",
            passages=[EvidencePassage(label="Target profile", text="The evidence catalog includes an EGFR target profile.")],
        )]

    async def fake_chembl(symbol, **kwargs):
        return "", []

    async def pubmed_request(client, method, url, *, params):
        if url == pubmed.ESEARCH_URL:
            query_calls["pubmed"].append(dict(params))
            pmid = "38000001" if "resist" in params["term"].lower() else "38000002"
            return SimpleNamespace(json=lambda: {"esearchresult": {"idlist": [pmid]}})
        xml = (
            "<PubmedArticleSet><PubmedArticle><MedlineCitation>"
            f"<PMID>{params['id']}</PMID><Article><ArticleTitle>Synthetic article</ArticleTitle></Article>"
            "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
        )
        return SimpleNamespace(text=xml)

    async def trials_request(client, method, url, *, params):
        query_calls["clinicaltrials"].append(dict(params))
        nct = "NCT01234561" if "resist" in params["query.term"].lower() else "NCT01234562"
        return SimpleNamespace(json=lambda: {"studies": [{"protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": "Synthetic registry record"},
        }}]})

    monkeypatch.setattr(aggregator, "resolve_opentargets_target", fake_resolver)
    monkeypatch.setattr(aggregator, "fetch_chembl_evidence", fake_chembl)
    monkeypatch.setattr(pubmed, "request_with_retry", pubmed_request)
    monkeypatch.setattr(clinicaltrials, "request_with_retry", trials_request)

    class ReportLLM(FakeRepairLLM):
        async def complete_text(self, system_prompt, user_prompt, *, max_tokens=2400):
            report_prompts.append(user_prompt)
            return "- The evidence catalog includes an EGFR target profile [ENSG00000146648].", {}

    settings = Settings(
        llm_api_key="test", ncbi_api_key="", ncbi_email="", redis_url="", _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'retrieval.db').as_posix()}",
    )
    app = create_app(settings, resolver_fn=fake_resolver, llm_client=ReportLLM())
    questions = ["Which EGFR resistance mechanisms are described?", "Which EGFR clinical trials are recruiting?"]
    approved_jobs = []
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        for index, question in enumerate(questions, start=1):
            created = client.post("/api/jobs", json={"target_symbol": "EGFR", "indication": "NSCLC"}).json()
            assert created["status"] == "awaiting_approval"
            assert created["retrieval_log"] == []
            response = client.post(f"/api/jobs/{created['job_id']}/approve", json={
                "focus_indications": ["NSCLC"], "research_questions": [question], "modalities": [], "search_terms": [],
            })
            assert response.status_code == 200
            completed = response.json()
            assert completed["plan"]["modalities"] == completed["plan"]["search_terms"] == []
            assert completed["status"] == "completed"
            assert {a["question"] for a in completed["retrieval_log"]} == {question}
            assert {a["status"] for a in completed["retrieval_log"]} == {"results"}
            ids = {f"PMID:3800000{index}", f"NCT0123456{index}"}
            assert {eid for a in completed["retrieval_log"] for eid in a["evidence_ids"]} == ids
            assert question in report_prompts[-1]
            for evidence_id in ids:
                assert evidence_id in report_prompts[-1]
            exported = client.get(f"/api/jobs/{created['job_id']}/export").text
            assert "## Retrieval Log" in exported and question in exported
            for evidence_id in ids:
                assert evidence_id in exported
            approved_jobs.append(completed)

    for source, key in [("pubmed", "term"), ("clinicaltrials", "query.term")]:
        first, second = [call[key].lower() for call in query_calls[source]]
        assert "resistance" in first and "described" not in first
        assert "recruiting" in second and "resist" not in second
        assert "egfr" in first and "egfr" in second
    assert all("nsclc" in call["query.cond"].lower() for call in query_calls["clinicaltrials"])
    with TestClient(create_app(settings, resolver_fn=fake_resolver, llm_client=ReportLLM())) as reopened:
        for job in approved_jobs:
            assert reopened.get(f"/api/jobs/{job['job_id']}").json()["retrieval_log"] == job["retrieval_log"]

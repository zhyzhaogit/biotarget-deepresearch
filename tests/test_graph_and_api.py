"""Integration tests for LangGraph HITL interrupt/resume, critic self-repair, and FastAPI routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from biotarget.api import create_app
from biotarget.config import Settings
from biotarget.schemas import EvidenceItem, TargetResolution


class FakeRepairLLM:
    def __init__(self, trial_conflict: bool = False) -> None:
        self.trial_conflict = trial_conflict

    def is_configured(self) -> bool:
        return True

    async def complete_json(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 1200):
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
        if self.trial_conflict:
            return (
                "- The Phase 3 trial is completed [NCT05123456].\n",
                {"prompt_tokens": 80, "completion_tokens": 60, "total_tokens": 140},
            )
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


@pytest.mark.parametrize("trial_conflict", [False, True], ids=["repaired", "requires_review"])
def test_hitl_workflow_and_critic_self_repair(tmp_path, trial_conflict):
    drug = EvidenceItem(
        evidence_id="CHEMBL3353410", source="opentargets", title="Osimertinib", summary="Drug profile",
    )
    async def fake_resolver(symbol, **kwargs):
        res = TargetResolution(query_symbol=symbol, ensembl_id="ENSG00000146648", approved_symbol="EGFR")
        items = [EvidenceItem(evidence_id="ENSG00000146648", source="opentargets", title="EGFR", summary="NSCLC target")]
        return res, [*items, drug]

    async def fake_aggregator(target_info, plan, settings, **kwargs):
        return (
            [
                drug,
                EvidenceItem(evidence_id="CHEMBL3353410", source="chembl", title="Osimertinib", summary="IC50 12 nM"),
                EvidenceItem(
                    evidence_id="NCT05123456",
                    source="clinicaltrials",
                    title="EGFR trial",
                    summary="Phase 2. Recruiting.",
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
        llm_client=FakeRepairLLM(trial_conflict),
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
        assert done["revision_count"] == 1
        assert [e["source"] for e in done["evidence"] if e["evidence_id"] == drug.evidence_id] == [
            "opentargets", "chembl",
        ]
        r_export = client.get(f"/api/jobs/{job_id}/export")
        r_events = client.get(f"/api/jobs/{job_id}/events")
        assert r_events.status_code == 200
        assert client.get(f"/api/jobs/{job_id}").json()["status"] == done["status"]
        if trial_conflict:
            assert done["status"] == "needs_review"
            assert done["audit"]["passed"] is False
            assert len(done["audit"]["trial_fact_conflicts"]) == 2
            assert r_export.status_code == 409
            assert '"stage": "done", "status": "needs_review"' in r_events.text
            # Older jobs could be saved as completed even if the audit failed.
            record = app.state.store.get(job_id)
            record.status = "completed"
            app.state.store.save(record)
            assert client.get(f"/api/jobs/{job_id}/export").status_code == 409
        else:
            assert done["status"] == "completed"
            assert done["audit"]["passed"] is True
            assert done["audit"]["invalid_citations"] == []
            assert "PMID:99999999" not in done["report_markdown"]
            assert r_export.status_code == 200
            assert "Verified Evidence Appendix" in r_export.text
            assert "opentargets: 2, chembl: 1, pubmed: 0 (retrieval error), clinicaltrials: 1" in r_export.text

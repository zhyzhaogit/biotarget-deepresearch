"""Offline unit tests for OpenTargets, ChEMBL, PubMed, and ClinicalTrials parsers & aggregator."""

from __future__ import annotations

import asyncio

import httpx

from biotarget.config import Settings
from biotarget.connectors.aggregator import gather_all_evidence
from biotarget.connectors.chembl import parse_chembl_activities, parse_chembl_target
from biotarget.connectors.clinicaltrials import parse_clinical_trials_json
from biotarget.connectors.opentargets import parse_opentargets_detail
from biotarget.connectors.pubmed import parse_pubmed_xml
from biotarget.schemas import EvidenceItem, ResearchPlan, TargetResolution


def test_parse_opentargets_detail():
    payload = {
        "data": {
            "target": {
                "id": "ENSG00000146648",
                "approvedSymbol": "EGFR",
                "approvedName": "epidermal growth factor receptor",
                "biotype": "protein_coding",
                "proteinIds": [{"id": "P00533", "source": "uniprot_swissprot"}],
                "tractability": [{"label": "Approved Drug", "modality": "SM", "value": True}],
                "safetyLiabilities": [{"event": "Skin toxicity", "effects": []}],
                "associatedDiseases": {
                    "rows": [{"score": 0.91, "disease": {"id": "EFO_0003060", "name": "non-small cell lung carcinoma"}}]
                },
                "drugAndClinicalCandidates": {
                    "count": 2,
                    "rows": [
                        {
                            "id": "cand-1",
                            "maxClinicalStage": "PHASE_3",
                            "drug": {"id": "CHEMBL3544983", "name": "TESEVATINIB", "drugType": "Small molecule"},
                            "diseases": [{"disease": {"name": "NSCLC"}}, {"disease": None}],
                        },
                        {
                            "id": "cand-2",
                            "maxClinicalStage": "APPROVAL",
                            "drug": {"id": "CHEMBL3353410", "name": "OSIMERTINIB", "drugType": "Small molecule"},
                            "diseases": [{"disease": {"name": "non-small cell lung carcinoma"}}],
                        },
                    ],
                },
            }
        }
    }
    res, items = parse_opentargets_detail("EGFR", payload)
    assert res.ensembl_id == "ENSG00000146648"
    assert res.uniprot_ids == ["P00533"]
    assert res.known_drugs[0]["drug_id"] == "CHEMBL3353410"
    assert res.known_drugs[0]["phase"] == "APPROVAL"
    assert {e.evidence_id for e in items} == {"ENSG00000146648", "CHEMBL3353410", "CHEMBL3544983"}


def test_parse_chembl_target_and_activities_normalization():
    target_payload = {
        "targets": [
            {
                "target_chembl_id": "CHEMBL203",
                "organism": "Homo sapiens",
                "target_type": "SINGLE PROTEIN",
                "pref_name": "Epidermal growth factor receptor",
                "target_components": [{"target_component_synonyms": [{"component_synonym": "EGFR"}]}],
            }
        ]
    }
    assert parse_chembl_target(target_payload, "EGFR") == "CHEMBL203"

    act_payload = {
        "activities": [
            {
                "molecule_chembl_id": "CHEMBL999",
                "molecule_pref_name": "COMP_UM",
                "standard_type": "IC50",
                "standard_relation": "=",
                "standard_value": "0.5",
                "standard_units": "uM",
            },
            {
                "molecule_chembl_id": "CHEMBL3353410",
                "molecule_pref_name": "OSIMERTINIB",
                "standard_type": "IC50",
                "standard_relation": "=",
                "standard_value": "12",
                "standard_units": "nM",
            },
        ]
    }
    items = parse_chembl_activities("CHEMBL203", "EGFR", act_payload)
    assert [i.evidence_id for i in items] == ["CHEMBL3353410", "CHEMBL999"]
    assert items[1].metadata["value_nm"] == 500.0


def test_parse_chembl_activities_retains_distinct_measurements():
    first = {
        "activity_id": 101,
        "molecule_chembl_id": "CHEMBL100",
        "standard_type": "IC50",
        "standard_value": "12",
        "standard_units": "nM",
    }
    second = {**first, "activity_id": 102}
    payload = {"activities": [first, first.copy(), second]}

    items = parse_chembl_activities("CHEMBL203", "EGFR", payload, max_results=2)

    assert [item.evidence_id for item in items] == ["CHEMBL100", "CHEMBL100"]
    assert [item.metadata["activity_id"] for item in items] == [101, 102]


def test_parse_chembl_activities_deduplicates_legacy_measurements_before_limit():
    first = {
        "molecule_chembl_id": "CHEMBL100",
        "standard_type": "IC50",
        "standard_value": "12",
        "standard_units": "nM",
    }
    second = {**first, "standard_value": "25"}
    payload = {"activities": [first, first.copy(), second]}

    items = parse_chembl_activities("CHEMBL203", "EGFR", payload, max_results=2)

    assert [item.metadata["value_nm"] for item in items] == [12, 25]


def test_parse_pubmed_and_clinicaltrials():
    xml = """<PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation><PMID>38123456</PMID>
          <Article>
            <ArticleTitle>EGFR resistance in NSCLC</ArticleTitle>
            <Journal><Title>Nature Medicine</Title><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue></Journal>
            <Abstract><AbstractText>Osimertinib resistance mechanisms analyzed.</AbstractText></Abstract>
          </Article>
        </MedlineCitation>
      </PubmedArticle>
    </PubmedArticleSet>"""
    pm = parse_pubmed_xml(xml)
    assert len(pm) == 1 and pm[0].evidence_id == "PMID:38123456"

    ct_payload = {
        "studies": [
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT05123456", "briefTitle": "EGFR ADC Study"},
                    "statusModule": {"overallStatus": "RECRUITING"},
                    "designModule": {"phases": ["PHASE2"]},
                    "conditionsModule": {"conditions": ["NSCLC"]},
                    "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "BL-B01D1"}]},
                    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Example Sponsor"}},
                }
            }
        ]
    }
    ct = parse_clinical_trials_json(ct_payload)
    assert len(ct) == 1 and ct[0].evidence_id == "NCT05123456"


async def test_aggregator_dedups_and_isolates_source_errors(monkeypatch):
    async def fake_ot(symbol, **kwargs):
        return TargetResolution(query_symbol=symbol, ensembl_id="ENSG00000146648"), [
            EvidenceItem(evidence_id="CHEMBL3353410", source="opentargets", title="OT drug", summary="summary")
        ]

    async def fake_chembl(symbol, **kwargs):
        first = EvidenceItem(
            evidence_id="CHEMBL3353410",
            source="chembl",
            title="Measurement",
            summary="12 nM",
            metadata={"activity_id": 101, "value_nm": 12},
        )
        return "CHEMBL203", [
            first,
            first.model_copy(update={"metadata": {"value_nm": 12, "activity_id": 101}}),
            first.model_copy(update={"metadata": {"activity_id": 102, "value_nm": 12}}),
            EvidenceItem(evidence_id="CHEMBL203", source="chembl", title="Target", summary="summary"),
        ]

    async def fake_pubmed(query, **kwargs):
        raise RuntimeError("PubMed rate limited")

    async def fake_ct(query, **kwargs):
        return [EvidenceItem(evidence_id="NCT05123456", source="clinicaltrials", title="Trial", summary="summary")]

    monkeypatch.setattr("biotarget.connectors.aggregator.resolve_opentargets_target", fake_ot)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_chembl_evidence", fake_chembl)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_pubmed_articles", fake_pubmed)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_clinical_trials", fake_ct)

    items, timings, errors = await gather_all_evidence(
        TargetResolution(query_symbol="EGFR", approved_symbol="EGFR"),
        ResearchPlan(target_symbol="EGFR", focus_indications=["NSCLC"]),
        Settings(llm_api_key="test"),
    )
    assert {e.evidence_id for e in items} == {"CHEMBL3353410", "CHEMBL203", "NCT05123456"}
    assert [(e.source, e.metadata.get("activity_id")) for e in items if e.evidence_id == "CHEMBL3353410"] == [
        ("opentargets", None),
        ("chembl", 101),
        ("chembl", 102),
    ]
    assert len(items) == 5
    assert "pubmed" in errors
    assert set(timings.keys()) == {"opentargets", "chembl", "pubmed", "clinicaltrials"}


def _stub_target_connectors(monkeypatch):
    async def no_target_data(symbol, **kwargs):
        return TargetResolution(query_symbol=symbol), []

    monkeypatch.setattr("biotarget.connectors.aggregator.resolve_opentargets_target", no_target_data)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_chembl_evidence", no_target_data)


async def test_approved_question_changes_queries_for_same_target(monkeypatch):
    _stub_target_connectors(monkeypatch)
    calls = []

    async def fake_pubmed(query, **kwargs):
        calls.append(("pubmed", query, ""))
        return [EvidenceItem(evidence_id="PMID:38123456", source="pubmed", title=query, summary="sample")]

    async def fake_trials(query, **kwargs):
        calls.append(("clinicaltrials", query, kwargs["condition"]))
        return [EvidenceItem(evidence_id="NCT05123456", source="clinicaltrials", title=query, summary="sample")]

    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_pubmed_articles", fake_pubmed)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_clinical_trials", fake_trials)
    for question, topic in [
        ("What drives drug resistance in EGFR?", "resistance"),
        ("Does afatinib resistance require follow-up?", "afatinib"),
        ("Which clinical trials are recruiting?", "recruit"),
        ("有哪些正在招募的临床试验？", "recruit"),
    ]:
        trace = []
        calls.clear()
        await gather_all_evidence(
            TargetResolution(query_symbol="EGFR", approved_symbol="EGFR"),
            ResearchPlan(
                target_symbol="EGFR",
                focus_indications=["NSCLC", "lung adenocarcinoma"],
                research_questions=[question],
                search_terms=["osimertinib"],
                modalities=["small molecule"],
            ),
            Settings(llm_api_key="test", _env_file=None),
            retrieval_log=trace,
        )
        assert len(calls) == 2
        for source, query, condition in calls:
            assert "EGFR" in query and topic in query.casefold()
            assert "NSCLC" in query + condition and "lung adenocarcinoma" in query + condition
            assert "osimertinib" in query and "small molecule" in query
            assert question not in query
            attempt = next(attempt for attempt in trace if attempt.source == source)
            assert attempt.query == query and attempt.condition == condition and attempt.question == question
            assert attempt.status == "results" and attempt.returned_count == 1
            assert len(attempt.evidence_ids) == 1


async def test_trajectory_distinguishes_empty_timeout_and_bounded_fallback(monkeypatch):
    _stub_target_connectors(monkeypatch)
    calls = []

    async def fake_pubmed(query, **kwargs):
        calls.append(query)
        if "recruit" in query.casefold():
            raise httpx.ReadTimeout("Secret URL should be redacted")
        return [
            EvidenceItem(evidence_id="PMID:38123456", source="pubmed", title="article", summary="sample")
        ] if "osimertinib" not in query else []

    async def fake_trials(query, **kwargs):
        return []

    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_pubmed_articles", fake_pubmed)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_clinical_trials", fake_trials)
    trace = []
    _, _, errors = await gather_all_evidence(
        TargetResolution(query_symbol="EGFR"),
        ResearchPlan(
            target_symbol="EGFR",
            focus_indications=["NSCLC"],
            research_questions=["What drives resistance?", "Which trials are recruiting?"],
            search_terms=["osimertinib"],
        ),
        Settings(llm_api_key="test", _env_file=None),
        retrieval_log=trace,
    )
    pubmed = [attempt for attempt in trace if attempt.source == "pubmed"]
    assert len(calls) == 3
    assert [(attempt.stage, attempt.status) for attempt in pubmed] == [
        ("primary", "empty"), ("primary", "timeout"), ("fallback", "results"),
    ]
    assert all("EGFR" in attempt.query and "NSCLC" in attempt.query for attempt in pubmed)
    assert "resistance" in pubmed[-1].query
    assert pubmed[-1].evidence_ids == ["PMID:38123456"]
    assert "Secret" not in errors["pubmed"]
    assert "clinicaltrials" not in errors


async def test_source_budget_and_round_robin_evidence_limit(monkeypatch):
    _stub_target_connectors(monkeypatch)
    async def fake_pubmed(query, **kwargs):
        await asyncio.sleep(1)
        return []

    async def fake_trials(query, **kwargs):
        ids = ["NCT05123456", "NCT05123457"] if "resistance" in query else ["NCT05123458", "NCT05123459"]
        return [EvidenceItem(evidence_id=i, source="clinicaltrials", title=query, summary="sample") for i in ids]

    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_pubmed_articles", fake_pubmed)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_clinical_trials", fake_trials)
    trace = []
    items, _, _ = await gather_all_evidence(
        TargetResolution(query_symbol="EGFR"),
        ResearchPlan(target_symbol="EGFR", research_questions=["resistance mechanisms", "recruiting trials"]),
        Settings(llm_api_key="test", http_timeout_seconds=0.05, _env_file=None),
        max_per_source=2,
        retrieval_log=trace,
    )
    assert [item.evidence_id for item in items] == ["NCT05123456", "NCT05123458"]
    assert [attempt.status for attempt in trace if attempt.source == "pubmed"] == ["timeout", "budget_exhausted"]
    trials = [attempt for attempt in trace if attempt.source == "clinicaltrials"]
    assert [attempt.returned_count for attempt in trials] == [2, 2]
    assert [attempt.evidence_ids for attempt in trials] == [["NCT05123456"], ["NCT05123458"]]


async def test_reuses_identical_queries_without_losing_question_links(monkeypatch):
    _stub_target_connectors(monkeypatch)
    calls = []

    async def empty_search(query, **kwargs):
        calls.append(query)
        return []

    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_pubmed_articles", empty_search)
    monkeypatch.setattr("biotarget.connectors.aggregator.fetch_clinical_trials", empty_search)
    trace = []
    await gather_all_evidence(
        TargetResolution(query_symbol="EGFR"),
        ResearchPlan(target_symbol="EGFR", research_questions=["Safety", "Safety studies"]),
        Settings(llm_api_key="test", _env_file=None),
        retrieval_log=trace,
    )

    assert len(calls) == 2
    assert all("safety" in query.lower() for query in calls)
    for source in ("pubmed", "clinicaltrials"):
        attempts = [attempt for attempt in trace if attempt.source == source]
        assert [attempt.question for attempt in attempts] == ["Safety", "Safety studies"]
        assert [attempt.reused for attempt in attempts] == [False, True]
        assert all(attempt.status == "empty" and attempt.stage == "primary" for attempt in attempts)

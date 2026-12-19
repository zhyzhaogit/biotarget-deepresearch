"""Biomedical API connectors (OpenTargets, ChEMBL, PubMed, ClinicalTrials.gov)."""

from biotarget.connectors.aggregator import gather_all_evidence
from biotarget.connectors.chembl import fetch_chembl_evidence
from biotarget.connectors.clinicaltrials import fetch_clinical_trials
from biotarget.connectors.opentargets import resolve_opentargets_target
from biotarget.connectors.pubmed import fetch_pubmed_articles

__all__ = [
    "fetch_chembl_evidence",
    "fetch_clinical_trials",
    "fetch_pubmed_articles",
    "gather_all_evidence",
    "resolve_opentargets_target",
]

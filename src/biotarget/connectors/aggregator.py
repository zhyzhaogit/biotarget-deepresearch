"""Concurrent 4-source biomedical evidence aggregator with per-source timing and fault tolerance."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Iterable

from biotarget.config import Settings
from biotarget.connectors.chembl import fetch_chembl_evidence
from biotarget.connectors.clinicaltrials import fetch_clinical_trials
from biotarget.connectors.http_client import create_async_client
from biotarget.connectors.opentargets import resolve_opentargets_target
from biotarget.connectors.pubmed import fetch_pubmed_articles
from biotarget.schemas import EvidenceItem, ResearchPlan, TargetResolution


async def _timed(name: str, coro: Awaitable, timeout_seconds: float = 18.0):
    t0 = time.perf_counter()
    try:
        res = await asyncio.wait_for(coro, timeout=timeout_seconds)
        return name, res, round((time.perf_counter() - t0) * 1000, 1), None
    except Exception as exc:
        return name, None, round((time.perf_counter() - t0) * 1000, 1), f"{type(exc).__name__}: {exc}"


def deduplicate_evidence(items: Iterable[EvidenceItem]) -> list[EvidenceItem]:
    """Remove identical snapshots while preserving distinct records for each cited entity."""
    unique: list[EvidenceItem] = []
    for item in items:
        if item not in unique:
            unique.append(item)
    return unique


async def gather_all_evidence(
    target_info: TargetResolution,
    plan: ResearchPlan,
    settings: Settings,
    *,
    max_per_source: int = 6,
) -> tuple[list[EvidenceItem], dict[str, float], dict[str, str]]:
    """Fetch OpenTargets, ChEMBL, PubMed, and ClinicalTrials evidence in parallel."""
    symbol = target_info.approved_symbol or plan.target_symbol or target_info.query_symbol
    primary_ind = plan.focus_indications[0] if plan.focus_indications else ""
    pubmed_query = f"{symbol} {primary_ind}".strip()
    if len(pubmed_query.split()) == 1:
        pubmed_query = f"{symbol} cancer targeted therapy"
    uniprot_id = target_info.uniprot_ids[0] if target_info.uniprot_ids else ""

    cap_s = min(settings.http_timeout_seconds, 18.0)

    async with create_async_client(settings.http_timeout_seconds) as client:
        tasks = [
            _timed(
                "opentargets",
                resolve_opentargets_target(symbol, client=client, timeout_seconds=settings.http_timeout_seconds),
                timeout_seconds=cap_s,
            ),
            _timed(
                "chembl",
                fetch_chembl_evidence(
                    symbol,
                    uniprot_id=uniprot_id,
                    max_results=max_per_source,
                    client=client,
                    timeout_seconds=settings.http_timeout_seconds,
                ),
                timeout_seconds=cap_s,
            ),
            _timed(
                "pubmed",
                fetch_pubmed_articles(
                    pubmed_query,
                    max_results=max_per_source,
                    ncbi_email=settings.ncbi_email,
                    ncbi_api_key=settings.ncbi_api_key,
                    client=client,
                    timeout_seconds=settings.http_timeout_seconds,
                ),
                timeout_seconds=cap_s,
            ),
            _timed(
                "clinicaltrials",
                fetch_clinical_trials(
                    symbol,
                    condition=primary_ind,
                    max_results=max_per_source,
                    client=client,
                    timeout_seconds=settings.http_timeout_seconds,
                ),
                timeout_seconds=cap_s,
            ),
        ]
        # Fallback if indication-filtered CT query returns nothing is handled smoothly
        results = await asyncio.gather(*tasks)

    timings: dict[str, float] = {}
    errors: dict[str, str] = {}
    collected: list[EvidenceItem] = []

    for name, res, ms, err in results:
        timings[name] = ms
        if err:
            errors[name] = err
            continue
        if name == "opentargets" and res is not None:
            _, ot_items = res
            collected.extend(ot_items)
        elif name == "chembl" and res is not None:
            _, chem_items = res
            collected.extend(chem_items)
        elif name in ("pubmed", "clinicaltrials") and isinstance(res, list):
            collected.extend(res)

    return deduplicate_evidence(collected), timings, errors

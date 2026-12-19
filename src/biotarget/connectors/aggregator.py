"""Concurrent 4-source biomedical evidence aggregator with per-source timing and fault tolerance."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from itertools import zip_longest
from typing import Literal

import httpx

from biotarget.config import Settings
from biotarget.connectors.chembl import fetch_chembl_evidence
from biotarget.connectors.clinicaltrials import fetch_clinical_trials
from biotarget.connectors.http_client import create_async_client
from biotarget.connectors.opentargets import resolve_opentargets_target
from biotarget.connectors.pubmed import fetch_pubmed_articles
from biotarget.connectors.search_plan import SearchQuery, SearchSource, build_search_queries
from biotarget.schemas import EvidenceItem, ResearchPlan, RetrievalAttempt, TargetResolution

SearchStatus = Literal["results", "empty", "timeout", "error", "budget_exhausted"]


def _error_description(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"{type(exc).__name__} (HTTP {exc.response.status_code})"
    return type(exc).__name__


async def _timed(name: str, coro: Awaitable, timeout_seconds: float = 18.0):
    t0 = time.perf_counter()
    try:
        res = await asyncio.wait_for(coro, timeout=timeout_seconds)
        return name, res, round((time.perf_counter() - t0) * 1000, 1), None
    except Exception as exc:
        return name, None, round((time.perf_counter() - t0) * 1000, 1), _error_description(exc)


def deduplicate_evidence(items: Iterable[EvidenceItem]) -> list[EvidenceItem]:
    """Remove identical snapshots while preserving distinct records for each cited entity."""
    unique: list[EvidenceItem] = []
    for item in items:
        if item not in unique:
            unique.append(item)
    return unique


async def _run_searches(
    source: SearchSource,
    queries: list[SearchQuery],
    fetch: Callable[[str, str], Awaitable[list[EvidenceItem]]],
    timeout_seconds: float,
    max_results: int,
) -> tuple[SearchSource, list[EvidenceItem], float, list[str], list[RetrievalAttempt]]:
    start = time.perf_counter()
    deadline = start + timeout_seconds
    failures: list[str] = []
    logged: list[tuple[RetrievalAttempt, list[EvidenceItem]]] = []
    # Keep identical queries from consuming the per-source budget again.
    cache: dict[tuple[str, str], tuple[SearchStatus, list[EvidenceItem]]] = {}

    async def run(request: SearchQuery, stage: Literal["primary", "fallback"]) -> RetrievalAttempt:
        query = request.query if stage == "primary" else request.fallback
        key = (query, request.condition)
        reused = key in cache
        if not reused:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                cache[key] = ("budget_exhausted", [])
                failures.append("Search budget exhausted")
            else:
                try:
                    items = await asyncio.wait_for(fetch(query, request.condition), timeout=remaining)
                    cache[key] = ("results" if items else "empty", items)
                except Exception as exc:
                    status = "timeout" if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else "error"
                    cache[key] = (status, [])
                    failures.append(_error_description(exc))
        status, items = cache[key]
        entry = RetrievalAttempt(
            source=source, question=request.question, query=query, condition=request.condition,
            stage=stage, status=status, returned_count=len(items), reused=reused and status != "budget_exhausted",
        )
        logged.append((entry, items))
        return entry

    primaries = []
    for query in queries:
        primaries.append(await run(query, "primary"))
    for query, entry in zip(queries, primaries, strict=True):
        if entry.status == "empty" and query.fallback:
            await run(query, "fallback")

    # Alternate across search results before imposing the catalog limit.
    by_query = [items for status, items in cache.values() if status == "results"]
    selected: list[EvidenceItem] = []
    for row in zip_longest(*by_query):
        for item in row:
            if item is not None and item not in selected and len(selected) < max_results:
                selected.append(item)
        if len(selected) == max_results:
            break
    for entry, items in logged:
        entry.evidence_ids = list(dict.fromkeys(item.evidence_id for item in items if item in selected))
    return source, selected, round((time.perf_counter() - start) * 1000, 1), failures, [entry for entry, _ in logged]


async def gather_all_evidence(
    target_info: TargetResolution,
    plan: ResearchPlan,
    settings: Settings,
    *,
    max_per_source: int = 6,
    retrieval_log: list[RetrievalAttempt] | None = None,
) -> tuple[list[EvidenceItem], dict[str, float], dict[str, str]]:
    """Gather target profiles and search evidence across four sources concurrently."""
    symbol = target_info.approved_symbol or plan.target_symbol or target_info.query_symbol
    uniprot_id = target_info.uniprot_ids[0] if target_info.uniprot_ids else ""
    cap_s = min(settings.http_timeout_seconds, 18.0)

    async with create_async_client(settings.http_timeout_seconds) as client:
        async def fetch_pubmed(query: str, _condition: str) -> list[EvidenceItem]:
            return await fetch_pubmed_articles(
                query,
                max_results=max_per_source,
                ncbi_email=settings.ncbi_email,
                ncbi_api_key=settings.ncbi_api_key,
                client=client,
                timeout_seconds=settings.http_timeout_seconds,
            )

        async def fetch_trials(query: str, condition: str) -> list[EvidenceItem]:
            return await fetch_clinical_trials(
                query,
                condition=condition,
                max_results=max_per_source,
                client=client,
                timeout_seconds=settings.http_timeout_seconds,
            )

        ot, chembl, pubmed, trials = await asyncio.gather(
            _timed("opentargets", resolve_opentargets_target(
                symbol, client=client, timeout_seconds=settings.http_timeout_seconds,
            ), timeout_seconds=cap_s),
            _timed("chembl", fetch_chembl_evidence(
                symbol, uniprot_id=uniprot_id, max_results=max_per_source,
                client=client, timeout_seconds=settings.http_timeout_seconds,
            ), timeout_seconds=cap_s),
            _run_searches(
                "pubmed", build_search_queries(symbol, plan, "pubmed"), fetch_pubmed, cap_s, max_per_source,
            ),
            _run_searches(
                "clinicaltrials", build_search_queries(symbol, plan, "clinicaltrials"), fetch_trials, cap_s, max_per_source,
            ),
        )

    timings: dict[str, float] = {}
    errors: dict[str, str] = {}
    collected: list[EvidenceItem] = []
    for name, result, milliseconds, error in (ot, chembl):
        timings[name] = milliseconds
        if error:
            errors[name] = error
        if result is not None:
            collected.extend(result[1])
    for name, items, milliseconds, failures, attempts in (pubmed, trials):
        timings[name] = milliseconds
        if failures:
            errors[name] = ", ".join(dict.fromkeys(failures))
        collected.extend(items)
        if retrieval_log is not None:
            retrieval_log.extend(attempts)

    return deduplicate_evidence(collected), timings, errors

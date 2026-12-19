"""ChEMBL REST API connector for human target bioactivities (IC50/Ki normalized to nM) & mechanisms."""

from __future__ import annotations

import json
from typing import Any

import httpx

from biotarget.connectors.http_client import create_async_client, request_with_retry
from biotarget.schemas import EvidenceItem, EvidencePassage

CHEMBL_API_BASE = "https://www.ebi.ac.uk/chembl/api/data"


def _normalize_to_nm(value: float | str | None, units: str | None) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    u = (units or "").strip()
    factors = {
        "nM": 1.0,
        "uM": 1000.0,
        "µM": 1000.0,
        "μM": 1000.0,
        "mM": 1_000_000.0,
        "pM": 0.001,
        "M": 1_000_000_000.0,
    }
    factor = factors.get(u)
    if factor is None:
        return None
    return round(num * factor, 3)


def parse_chembl_target(payload: dict[str, Any], preferred_symbol: str) -> str:
    targets = payload.get("targets") or []
    sym_upper = preferred_symbol.strip().upper()
    for t in targets:
        if t.get("organism") == "Homo sapiens" and t.get("target_type") == "SINGLE PROTEIN":
            syns = [
                str(s.get("component_synonym", "")).upper()
                for c in (t.get("target_components") or [])
                for s in (c.get("target_component_synonyms") or [])
            ]
            if sym_upper in syns or sym_upper in str(t.get("pref_name", "")).upper():
                return str(t.get("target_chembl_id", ""))
    for t in targets:
        if t.get("organism") == "Homo sapiens" and t.get("target_type") == "SINGLE PROTEIN":
            return str(t.get("target_chembl_id", ""))
    return str(targets[0].get("target_chembl_id", "")) if targets else ""


def parse_chembl_activities(
    target_chembl_id: str,
    target_symbol: str,
    payload: dict[str, Any],
    *,
    max_results: int = 6,
) -> list[EvidenceItem]:
    activities = payload.get("activities") or []
    parsed: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    seen_activity_ids: set[int | str] = set()

    for act in activities:
        mol_id = act.get("molecule_chembl_id") or ""
        activity_id = act.get("activity_id")
        if not mol_id or activity_id in seen_activity_ids:
            continue
        std_type = act.get("standard_type") or ""
        nm_val = _normalize_to_nm(act.get("standard_value"), act.get("standard_units"))
        if nm_val is None or nm_val <= 0:
            continue
        metadata = {
            "activity_id": activity_id,
            "molecule_chembl_id": mol_id,
            "pref_name": act.get("molecule_pref_name") or mol_id,
            "standard_type": std_type,
            "standard_relation": act.get("standard_relation") or "=",
            "value_nm": nm_val,
            "assay_description": (act.get("assay_description") or "")[:180],
            "pchembl_value": act.get("pchembl_value"),
            "document_year": act.get("document_year"),
        }
        fields = {
            key: act[key]
            for key in (
                "activity_id", "molecule_chembl_id", "molecule_pref_name", "target_chembl_id", "assay_chembl_id",
                "standard_type", "standard_relation", "standard_value", "standard_units", "pchembl_value",
                "document_chembl_id", "document_year",
            )
            if act.get(key) not in (None, "")
        }
        description = " ".join((act.get("assay_description") or "").split())[:1600]
        if description:
            fields["assay_description"] = description
        measurement = (nm_val, metadata, fields)
        if activity_id is None and measurement in parsed:
            continue
        if activity_id is not None:
            seen_activity_ids.add(activity_id)
        parsed.append(measurement)

    parsed.sort(key=lambda pair: pair[0])
    items: list[EvidenceItem] = []
    for nm_val, meta, fields in parsed[:max_results]:
        mol_id = meta["molecule_chembl_id"]
        name = meta["pref_name"]
        year_part = f" ({meta['document_year']})" if meta.get("document_year") else ""
        items.append(
            EvidenceItem(
                evidence_id=mol_id,
                source="chembl",
                title=f"ChEMBL Bioactivity: {name} vs {target_symbol} ({meta['standard_type']} {meta['standard_relation']} {nm_val} nM)",
                summary=(
                    f"Target {target_chembl_id}. Potency: {meta['standard_type']} "
                    f"{meta['standard_relation']} {nm_val} nM (pChEMBL={meta.get('pchembl_value') or 'N/A'}){year_part}. "
                    f"Assay: {meta['assay_description'] or 'Standard biochemical assay'}."
                ),
                url=f"https://www.ebi.ac.uk/chembl/compound_report_card/{mol_id}/",
                metadata=meta,
                passages=[EvidencePassage(label="ChEMBL activity fields", text=json.dumps(fields, ensure_ascii=False))],
            )
        )
    return items


async def fetch_chembl_evidence(
    symbol: str,
    *,
    uniprot_id: str = "",
    max_results: int = 6,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 25.0,
) -> tuple[str, list[EvidenceItem]]:
    """Resolve human target in ChEMBL and fetch top potent IC50/Ki compounds."""
    aliases = {
        "CLDN18.2": "CLDN18",
        "HER2": "ERBB2",
        "PD-1": "PDCD1",
        "PD-L1": "CD274",
        "TROP2": "TACSTD2",
    }
    search_sym = aliases.get(symbol.strip().upper(), symbol.strip().upper())

    owns_client = client is None
    if owns_client:
        client = create_async_client(timeout_seconds)
    assert client is not None
    try:
        # Use target/search.json directly (avoid slow target_components__accession join on EBI ChEMBL)
        resp_q = await request_with_retry(
            client,
            "GET",
            f"{CHEMBL_API_BASE}/target/search.json",
            params={"q": search_sym, "limit": 8},
        )
        target_payload = resp_q.json()
        target_chembl_id = parse_chembl_target(target_payload, search_sym)

        if not target_chembl_id:
            return "", []

        resp_act = await request_with_retry(
            client,
            "GET",
            f"{CHEMBL_API_BASE}/activity.json",
            params={
                "target_chembl_id": target_chembl_id,
                "standard_type": "IC50",
                "standard_relation": "=",
                "limit": 20,
            },
        )
        items = parse_chembl_activities(
            target_chembl_id,
            search_sym,
            resp_act.json(),
            max_results=max_results,
        )
        if not items:
            resp_ki = await request_with_retry(
                client,
                "GET",
                f"{CHEMBL_API_BASE}/activity.json",
                params={
                    "target_chembl_id": target_chembl_id,
                    "standard_type": "Ki",
                    "standard_relation": "=",
                    "limit": 15,
                },
            )
            items = parse_chembl_activities(
                target_chembl_id,
                search_sym,
                resp_ki.json(),
                max_results=max_results,
            )
        # Keep the directly observed fields from the selected record separate from the generated overview.
        raw_target = next(
            (row for row in target_payload.get("targets") or [] if row.get("target_chembl_id") == target_chembl_id),
            {},
        )
        target_fields = {
            key: raw_target[key] for key in ("target_chembl_id", "pref_name", "organism", "target_type") if raw_target.get(key)
        }
        target_item = EvidenceItem(
            evidence_id=target_chembl_id,
            source="chembl",
            title=f"ChEMBL Target Record: {search_sym} ({target_chembl_id})",
            summary=f"Human protein target entry in ChEMBL ({target_chembl_id}) with {len(items)} top-ranked IC50/Ki compound records retrieved.",
            url=f"https://www.ebi.ac.uk/chembl/target_report_card/{target_chembl_id}/",
            metadata={"target_chembl_id": target_chembl_id, "symbol": search_sym},
            passages=[EvidencePassage(
                label="ChEMBL target fields", text=json.dumps(target_fields, ensure_ascii=False),
            )] if target_fields else [],
        )
        return target_chembl_id, [target_item, *items]
    finally:
        if owns_client:
            await client.aclose()

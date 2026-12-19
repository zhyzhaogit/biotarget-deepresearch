"""OpenTargets Platform GraphQL API connector (target resolution, tractability, diseases, drugs, safety)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from biotarget.connectors.http_client import create_async_client, request_with_retry
from biotarget.schemas import EvidenceItem, EvidencePassage, TargetResolution

OPENTARGETS_GRAPHQL_URL = "https://api.platform.opentargets.org/api/v4/graphql"

SEARCH_TARGET_QUERY = """
query SearchTarget($queryString: String!) {
  search(queryString: $queryString, entityNames: ["target"], page: {index: 0, size: 5}) {
    hits {
      id
      name
      entity
    }
  }
}
"""

TARGET_DETAIL_QUERY = """
query TargetDetail($ensemblId: String!) {
  target(ensemblId: $ensemblId) {
    id
    approvedSymbol
    approvedName
    biotype
    proteinIds {
      id
      source
    }
    tractability {
      label
      modality
      value
    }
    safetyLiabilities {
      event
      effects {
        direction
      }
    }
    associatedDiseases(page: {index: 0, size: 8}) {
      rows {
        score
        disease {
          id
          name
        }
      }
    }
    drugAndClinicalCandidates {
      count
      rows {
        id
        maxClinicalStage
        drug {
          id
          name
          drugType
        }
        diseases {
          disease {
            name
          }
        }
      }
    }
  }
}
"""


def _normalize_target_symbol(symbol: str) -> str:
    cleaned = symbol.strip().upper()
    aliases = {
        "CLDN18.2": "CLDN18",
        "HER2": "ERBB2",
        "PD-1": "PDCD1",
        "PD1": "PDCD1",
        "PD-L1": "CD274",
        "PDL1": "CD274",
        "TROP2": "TACSTD2",
        "TROP-2": "TACSTD2",
    }
    return aliases.get(cleaned, cleaned)


def _source_fields(record: dict[str, Any], *keys: str) -> dict[str, Any]:
    fields = {}
    for key in keys:
        value = record.get(key)
        if isinstance(value, str):
            value = " ".join(value.split())[:400]
        if value is not None and value != "":
            fields[key] = value
    return fields


def parse_opentargets_detail(query_symbol: str, payload: dict[str, Any]) -> tuple[TargetResolution, list[EvidenceItem]]:
    """Parse OpenTargets GraphQL `target` response into structured metadata + EvidenceItems."""
    target = (payload.get("data") or {}).get("target") or {}
    ensembl_id = target.get("id", "")
    approved_symbol = target.get("approvedSymbol", query_symbol.upper())
    approved_name = target.get("approvedName", "")
    biotype = target.get("biotype", "")

    uniprot_ids = [
        p["id"]
        for p in (target.get("proteinIds") or [])
        if p.get("source") in ("uniprot_swissprot", "uniprot_trembl") and p.get("id")
    ][:3]

    tractability = [
        f"{t['modality']}:{t['label']}"
        for t in (target.get("tractability") or [])
        if t.get("value") is True
    ]

    top_diseases = [
        {
            "disease_id": row["disease"]["id"],
            "name": row["disease"]["name"],
            "score": round(float(row.get("score") or 0.0), 3),
        }
        for row in ((target.get("associatedDiseases") or {}).get("rows") or [])
        if row.get("disease")
    ]

    _STAGE_RANK = {
        "APPROVAL": 5,
        "PHASE_4": 4,
        "PHASE_3": 3,
        "PHASE_2_3": 2.5,
        "PHASE_2": 2,
        "PHASE_1_2": 1.5,
        "PHASE_1": 1,
        "EARLY_PHASE_1": 0.5,
        "PRECLINICAL": 0.2,
    }

    known_drugs = []
    seen_drugs: set[str] = set()
    source_drug_rows: dict[str, dict[str, Any]] = {}
    dc_rows = ((target.get("drugAndClinicalCandidates") or {}).get("rows") or [])
    if dc_rows:
        candidates = []
        for row in dc_rows:
            drug_obj = row.get("drug") or {}
            drug_id = drug_obj.get("id") or ""
            if not drug_id or drug_id in seen_drugs:
                continue
            seen_drugs.add(drug_id)
            source_drug_rows[drug_id] = row
            stage = str(row.get("maxClinicalStage") or "UNKNOWN")
            disease_names: list[str] = []
            for d_entry in (row.get("diseases") or []):
                d_name = ((d_entry or {}).get("disease") or {}).get("name")
                if d_name and d_name not in disease_names:
                    disease_names.append(d_name)
                if len(disease_names) >= 3:
                    break
            candidates.append(
                (
                    _STAGE_RANK.get(stage.upper(), 0.0),
                    {
                        "drug_id": drug_id,
                        "name": drug_obj.get("name") or drug_id,
                        "phase": stage,
                        "status": stage,
                        "mechanism": drug_obj.get("drugType") or "",
                        "disease": ", ".join(disease_names),
                    },
                )
            )
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        known_drugs = [item for _, item in candidates]
    else:
        # Backward compatibility for legacy `knownDrugs` fixtures
        for row in ((target.get("knownDrugs") or {}).get("rows") or []):
            drug_id = row.get("drugId") or ""
            if not drug_id or drug_id in seen_drugs:
                continue
            seen_drugs.add(drug_id)
            source_drug_rows[drug_id] = row
            known_drugs.append(
                {
                    "drug_id": drug_id,
                    "name": row.get("prefName") or drug_id,
                    "phase": row.get("phase"),
                    "status": row.get("status") or "",
                    "mechanism": row.get("mechanismOfAction") or "",
                    "disease": (row.get("disease") or {}).get("name") or "",
                }
            )

    safety_liabilities = []
    for item in (target.get("safetyLiabilities") or [])[:6]:
        ev = item.get("event")
        if ev and ev not in safety_liabilities:
            safety_liabilities.append(ev)

    resolution = TargetResolution(
        query_symbol=query_symbol,
        ensembl_id=ensembl_id,
        approved_symbol=approved_symbol,
        approved_name=approved_name,
        biotype=biotype,
        uniprot_ids=uniprot_ids,
        tractability=tractability[:10],
        top_diseases=top_diseases[:8],
        known_drugs=known_drugs[:10],
        safety_liabilities=safety_liabilities,
    )

    evidence: list[EvidenceItem] = []
    if ensembl_id:
        disease_str = "; ".join(f"{d['name']} (score={d['score']})" for d in top_diseases[:5]) or "None reported"
        tract_str = ", ".join(tractability[:6]) or "No confirmed tractability flags"
        safety_str = "; ".join(safety_liabilities[:4]) or "No major liability events listed"
        source_sections = {
            "Open Targets target fields": _source_fields(target, "approvedSymbol", "approvedName", "biotype"),
            "Open Targets disease associations": [
                {"disease": _source_fields(row["disease"], "id", "name"), **_source_fields(row, "score")}
                for row in ((target.get("associatedDiseases") or {}).get("rows") or [])[:8]
                if row.get("disease")
            ],
            "Open Targets tractability flags": [
                _source_fields(row, "modality", "label", "value")
                for row in (target.get("tractability") or [])[:10]
            ],
            "Open Targets recorded safety events": [
                _source_fields(row, "event")
                for row in (target.get("safetyLiabilities") or [])[:6]
                if row.get("event")
            ],
        }
        evidence.append(
            EvidenceItem(
                evidence_id=ensembl_id,
                source="opentargets",
                title=f"OpenTargets Profile: {approved_symbol} ({approved_name})",
                summary=(
                    f"Biotype: {biotype}. Tractability: {tract_str}. "
                    f"Top disease associations: {disease_str}. "
                    f"Safety liabilities: {safety_str}."
                ),
                url=f"https://platform.opentargets.org/target/{ensembl_id}",
                metadata={
                    "approved_symbol": approved_symbol,
                    "uniprot_ids": uniprot_ids,
                    "top_diseases": top_diseases[:5],
                    "tractability": tractability[:8],
                    "safety_liabilities": safety_liabilities[:5],
                },
                passages=[
                    EvidencePassage(label=label, text=json.dumps(fields, ensure_ascii=False))
                    for label, fields in source_sections.items() if fields
                ],
            )
        )

    for drug in known_drugs[:6]:
        row = source_drug_rows[drug["drug_id"]]
        if dc_rows:
            fields = {
                **_source_fields(row, "id", "maxClinicalStage"),
                "drug": _source_fields(row["drug"], "id", "name", "drugType"),
                "diseases": [
                    _source_fields(entry["disease"], "name")
                    for entry in (row.get("diseases") or [])[:6] if entry and entry.get("disease")
                ],
            }
            label = "Open Targets candidate fields"
        else:
            fields = {
                **_source_fields(row, "drugId", "prefName", "phase", "status", "mechanismOfAction"),
                "disease": _source_fields(row.get("disease") or {}, "name"),
            }
            label = "Open Targets drug fields"
        evidence.append(
            EvidenceItem(
                evidence_id=drug["drug_id"],
                source="opentargets",
                title=f"Known Drug: {drug['name']} (Phase {drug['phase']})",
                summary=(
                    f"Target: {approved_symbol}. Mechanism: {drug['mechanism'] or 'N/A'}. "
                    f"Indication: {drug['disease'] or 'N/A'}. Status: {drug['status'] or 'Active/Reported'}."
                ),
                url=f"https://platform.opentargets.org/drug/{drug['drug_id']}",
                metadata=drug,
                passages=[EvidencePassage(label=label, text=json.dumps(fields, ensure_ascii=False))],
            )
        )

    return resolution, evidence


async def resolve_opentargets_target(
    symbol: str,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 25.0,
) -> tuple[TargetResolution, list[EvidenceItem]]:
    """Query OpenTargets GraphQL API to resolve a target gene symbol."""
    normalized = _normalize_target_symbol(symbol)
    owns_client = client is None
    if owns_client:
        client = create_async_client(timeout_seconds)
    assert client is not None
    try:
        search_resp = await request_with_retry(
            client,
            "POST",
            OPENTARGETS_GRAPHQL_URL,
            json={"query": SEARCH_TARGET_QUERY, "variables": {"queryString": normalized}},
        )
        hits = ((search_resp.json().get("data") or {}).get("search") or {}).get("hits") or []
        if not hits:
            return TargetResolution(query_symbol=symbol, approved_symbol=normalized), []

        # Prefer exact symbol match or top hit
        chosen = hits[0]
        for h in hits:
            if str(h.get("name", "")).upper() == normalized:
                chosen = h
                break
        ensembl_id = chosen["id"]

        detail_resp = await request_with_retry(
            client,
            "POST",
            OPENTARGETS_GRAPHQL_URL,
            json={"query": TARGET_DETAIL_QUERY, "variables": {"ensemblId": ensembl_id}},
        )
        return parse_opentargets_detail(symbol, detail_resp.json())
    finally:
        if owns_client:
            await client.aclose()

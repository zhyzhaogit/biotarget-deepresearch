"""ClinicalTrials.gov API v2 connector."""

from __future__ import annotations

import json
from typing import Any

import httpx

from biotarget.connectors.http_client import create_async_client, request_with_retry
from biotarget.schemas import EvidenceItem, EvidencePassage

CLINICAL_TRIALS_URL = "https://clinicaltrials.gov/api/v2/studies"


def parse_clinical_trials_json(payload: dict[str, Any]) -> list[EvidenceItem]:
    """Parse ClinicalTrials.gov APIv2 studies payload into EvidenceItems (`NCT...`)."""
    items: list[EvidenceItem] = []
    for study in payload.get("studies") or []:
        proto = study.get("protocolSection") or {}
        ident = proto.get("identificationModule") or {}
        status_mod = proto.get("statusModule") or {}
        design = proto.get("designModule") or {}
        cond_mod = proto.get("conditionsModule") or {}
        arms_mod = proto.get("armsInterventionsModule") or {}
        sponsor_mod = proto.get("sponsorCollaboratorsModule") or {}

        nct_id = (ident.get("nctId") or "").strip()
        if not nct_id:
            continue
        original_title = ident.get("briefTitle") or ident.get("officialTitle") or ""
        title = (original_title or "Untitled Study").strip()
        status = (status_mod.get("overallStatus") or "UNKNOWN").strip()
        phases = design.get("phases") or []
        conditions = cond_mod.get("conditions") or []
        interventions = [
            f"{iv.get('type', '')}: {iv.get('name', '')}".strip(": ")
            for iv in (arms_mod.get("interventions") or [])[:5]
            if iv.get("name")
        ]
        sponsor = ((sponsor_mod.get("leadSponsor") or {}).get("name") or "").strip()

        summary = (
            f"Status: {status}. Phase: {', '.join(phases) or 'N/A'}. "
            f"Conditions: {', '.join(conditions[:4]) or 'N/A'}. "
            f"Interventions: {', '.join(interventions[:4]) or 'N/A'}. "
            f"Sponsor: {sponsor or 'N/A'}."
        )
        passages = []
        if original_title.strip():
            passages.append(EvidencePassage(label="Registry title", text=" ".join(original_title.split())[:1000]))
        fields = {
            "overallStatus": status_mod.get("overallStatus"),
            "phases": phases,
            "conditions": [" ".join(condition.split())[:240] for condition in conditions[:5]],
            "interventions": [
                {key: " ".join(iv[key].split())[:240] for key in ("type", "name") if iv.get(key)}
                for iv in (arms_mod.get("interventions") or [])[:5]
                if iv.get("name")
            ],
            "leadSponsorName": sponsor[:240],
        }
        fields = {key: value for key, value in fields.items() if value}
        if fields:
            passages.append(EvidencePassage(label="Registry protocol fields", text=json.dumps(fields, ensure_ascii=False)))
        brief_summary = ((proto.get("descriptionModule") or {}).get("briefSummary") or "").strip()
        if brief_summary:
            passages.append(EvidencePassage(label="Registry brief summary", text=" ".join(brief_summary.split())[:6000]))
        items.append(
            EvidenceItem(
                evidence_id=nct_id,
                source="clinicaltrials",
                title=title,
                summary=summary,
                url=f"https://clinicaltrials.gov/study/{nct_id}",
                metadata={
                    "nct_id": nct_id,
                    "status": status,
                    "phases": phases,
                    "conditions": conditions[:5],
                    "interventions": interventions[:5],
                    "sponsor": sponsor,
                },
                passages=passages,
            )
        )
    return items


async def fetch_clinical_trials(
    query: str,
    *,
    max_results: int = 6,
    condition: str = "",
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 25.0,
) -> list[EvidenceItem]:
    """Fetch clinical trials from ClinicalTrials.gov v2 API."""
    owns_client = client is None
    if owns_client:
        client = create_async_client(timeout_seconds)
    assert client is not None
    try:
        params: dict[str, str | int] = {
            "query.term": query,
            "pageSize": max_results,
            "sort": "LastUpdatePostDate:desc",
        }
        if condition.strip():
            params["query.cond"] = condition.strip()
        resp = await request_with_retry(client, "GET", CLINICAL_TRIALS_URL, params=params)
        return parse_clinical_trials_json(resp.json())
    finally:
        if owns_client:
            await client.aclose()

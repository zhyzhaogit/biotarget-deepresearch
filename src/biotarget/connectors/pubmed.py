"""PubMed NCBI E-utilities connector (esearch + efetch XML)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import httpx

from biotarget.connectors.http_client import create_async_client, request_with_retry
from biotarget.schemas import EvidenceItem, EvidencePassage

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def parse_pubmed_xml(xml_text: str) -> list[EvidenceItem]:
    """Parse PubMed efetch XML into EvidenceItems with canonical `PMID:<id>` identifiers."""
    root = ET.fromstring(xml_text)
    items: list[EvidenceItem] = []
    for article in root.findall(".//PubmedArticle"):
        pmid = (article.findtext(".//MedlineCitation/PMID") or "").strip()
        if not pmid:
            continue
        title_el = article.find(".//Article/ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else "Untitled"
        journal = (article.findtext(".//Article/Journal/Title") or "").strip()
        year = (
            article.findtext(".//Article/Journal/JournalIssue/PubDate/Year")
            or article.findtext(".//Article/Journal/JournalIssue/PubDate/MedlineDate")
            or ""
        ).strip()[:4]
        sections = article.findall(".//Article/Abstract/AbstractText")
        abstract_parts = ["".join(section.itertext()).strip() for section in sections]
        passages = []
        if title_el is not None and title:
            passages.append(EvidencePassage(label="Article title", text=" ".join(title.split())[:1000]))
        remaining = 16_000
        for section, raw_text in zip(sections, abstract_parts, strict=True):
            text = " ".join(raw_text.split())[:min(6000, remaining)]
            if text:
                heading = section.get("Label") or section.get("NlmCategory") or ""
                label = f"Abstract: {' '.join(heading.split())[:120]}" if heading.strip() else "Abstract"
                passages.append(EvidencePassage(label=label, text=text))
                remaining -= len(text)
            if remaining == 0 or len(passages) >= 25:
                break
        abstract = " ".join(p for p in abstract_parts if p)
        snippet = abstract[:520] + ("..." if len(abstract) > 520 else "")
        items.append(
            EvidenceItem(
                evidence_id=f"PMID:{pmid}",
                source="pubmed",
                title=title,
                summary=f"[{journal}, {year or 'n.d.'}] {snippet or 'No abstract available.'}",
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                metadata={"pmid": pmid, "journal": journal, "year": year},
                passages=passages,
            )
        )
    return items


async def fetch_pubmed_articles(
    query: str,
    *,
    max_results: int = 6,
    ncbi_email: str = "",
    ncbi_api_key: str = "",
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 25.0,
) -> list[EvidenceItem]:
    """Search and fetch recent PubMed articles matching `query`."""
    owns_client = client is None
    if owns_client:
        client = create_async_client(timeout_seconds)
    assert client is not None
    try:
        params = {
            "db": "pubmed",
            "term": query,
            "retmax": max_results,
            "retmode": "json",
            "sort": "relevance",
        }
        if ncbi_email:
            params["email"] = ncbi_email
        if ncbi_api_key:
            params["api_key"] = ncbi_api_key

        es = await request_with_retry(client, "GET", ESEARCH_URL, params=params)
        id_list = (es.json().get("esearchresult") or {}).get("idlist") or []
        if not id_list:
            return []

        ef_params = {
            "db": "pubmed",
            "id": ",".join(id_list),
            "retmode": "xml",
        }
        if ncbi_email:
            ef_params["email"] = ncbi_email
        if ncbi_api_key:
            ef_params["api_key"] = ncbi_api_key

        ef = await request_with_retry(client, "GET", EFETCH_URL, params=ef_params)
        return parse_pubmed_xml(ef.text)
    finally:
        if owns_client:
            await client.aclose()

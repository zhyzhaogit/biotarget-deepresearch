"""Reproducible evaluation runner for BioTarget DeepResearch (offline 20-target & live LLM)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from biotarget.auditor import audit_report
from biotarget.config import get_settings
from biotarget.graph import build_research_graph, make_resume_command
from biotarget.llm import LLMClient
from biotarget.schemas import EvidenceItem, EvidencePassage, TargetResolution

EVAL_TARGETS_PATH = Path(__file__).parent / "targets_20.json"
_OFFLINE_CLAIMS = {
    "opentargets": "The target profile lists a disease association.",
    "chembl": "The biochemical record reports IC50 of 12 nM.",
    "clinicaltrials": "The Phase 2 study is recruiting.",
    "pubmed": "The abstract describes resistance in an oncology study.",
}


class _OfflineDeterministicLLM:
    """Used strictly in `--mode offline` to verify graph, HITL, auditor & self-repair logic."""

    def __init__(self) -> None:
        self._draft_calls = 0

    def is_configured(self) -> bool:
        return True

    async def complete_json(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 1200):
        if user_prompt.startswith("{"):
            payload = json.loads(user_prompt)
            checks = []
            for claim in payload["claims"]:
                refs = claim["refs"]
                quoted = [
                    {"ref": ref, "quote": payload["passages"][ref]["text"]}
                    for ref in refs
                    if payload["passages"][ref]["text"].rstrip(".").casefold() in claim["claim"].casefold()
                ]
                checks.append({
                    "claim_id": claim["claim_id"],
                    "status": "supported" if quoted else "insufficient",
                    "reason": "Fixture text comparison",
                    "quotes": quoted[:1],
                })
            return {"checks": checks}, {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200}
        return (
            {
                "focus_indications": ["oncology"],
                "research_questions": [
                    "What is the druggability across small-molecule and biologic modalities?",
                    "Which clinical assets and mechanisms lead current trials?",
                ],
                "modalities": ["Small molecule inhibitor", "ADC"],
                "search_terms": ["target clinical trial", "resistance mechanism"],
            },
            {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
        )

    async def complete_text(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 2400):
        import re

        valid_ids = re.findall(r"^- \[((?:PMID:\d+|NCT\d{8}|ENSG\d{11}|CHEMBL\d+))\]", user_prompt, re.M)
        ensg = next((i for i in valid_ids if i.startswith("ENSG")), valid_ids[0])
        chem = next((i for i in valid_ids if i.startswith("CHEMBL")), ensg)
        nct = next((i for i in valid_ids if i.startswith("NCT")), ensg)
        pmid = next((i for i in valid_ids if i.startswith("PMID:")), ensg)

        valid = "## 1. Executive Summary\n" + "".join(
            f"- {claim.removesuffix('.')} [{eid}].\n"
            for claim, eid in zip(_OFFLINE_CLAIMS.values(), (ensg, chem, nct, pmid), strict=True)
        )
        usage = {"prompt_tokens": 180, "completion_tokens": 100, "total_tokens": 280}
        if "AUDIT FINDINGS:" in user_prompt:
            return valid, usage

        self._draft_calls += 1
        if self._draft_calls % 4 == 0:
            if self._draft_calls % 8 == 0:
                # Real ID with the wrong value. The ID check alone would pass this draft.
                return valid.replace("12 nM", "99 nM"), usage
            return valid + "- This additional claim references a fabricated trial [NCT99999999].\n", usage
        return valid, usage


def _make_fixture_evidence(symbol: str, ensembl_id: str, indication: str) -> tuple[TargetResolution, list[EvidenceItem]]:
    res = TargetResolution(
        query_symbol=symbol,
        ensembl_id=ensembl_id,
        approved_symbol=symbol,
        approved_name=f"{symbol} oncology target",
        biotype="protein_coding",
        tractability=["SM:Approved Drug", "AB:High-Quality Ligand"],
        top_diseases=[{"disease_id": "EFO_0000311", "name": indication, "score": 0.85}],
        known_drugs=[{"drug_id": "CHEMBL1001", "name": f"{symbol}-inhibitor-A", "phase": 3, "mechanism": "Inhibitor", "disease": indication}],
    )
    items = [
        EvidenceItem(evidence_id=ensembl_id, source="opentargets", title=f"{symbol} profile", summary=f"Strong link to {indication}."),
        EvidenceItem(evidence_id="CHEMBL1001", source="chembl", title=f"{symbol}-inhibitor-A", summary="IC50 = 12 nM."),
        EvidenceItem(evidence_id="NCT05123456", source="clinicaltrials", title=f"Phase 2 {symbol} study", summary=f"Recruiting in {indication}."),
        EvidenceItem(evidence_id="PMID:38123456", source="pubmed", title=f"{symbol} resistance review", summary="Peer-reviewed oncology study."),
    ]
    for item in items:
        item.passages = [EvidencePassage(label="Offline fixture source", text=_OFFLINE_CLAIMS[item.source])]
    return res, items


async def run_offline_eval() -> dict:
    targets = json.loads(EVAL_TARGETS_PATH.read_text(encoding="utf-8"))
    settings = get_settings()
    fake_llm = _OfflineDeterministicLLM()

    passed_count = 0
    leaked_invalid = 0
    repaired_count = 0
    unexpected_repair_count = 0
    total_precision = 0.0
    total_grounding = 0.0

    for index, row in enumerate(targets, start=1):
        sym = row["symbol"]
        ensg = row["expected_ensembl"]
        ind = row["indication"]
        res, items = _make_fixture_evidence(sym, ensg, ind)

        async def _resolver(symbol, _r=res, _i=items, **kwargs):
            return _r, [_i[0]]

        async def _aggregator(target_info, plan, cfg, _i=items, **kwargs):
            return _i[1:], {"opentargets": 12.0, "chembl": 18.0, "pubmed": 15.0, "clinicaltrials": 16.0}, {}

        graph = build_research_graph(settings, fake_llm, resolver_fn=_resolver, aggregator_fn=_aggregator)
        cfg = {"configurable": {"thread_id": f"eval-{sym}"}}
        await graph.ainvoke({"job_id": f"eval-{sym}", "target_symbol": sym, "indication": ind, "max_per_source": 4}, config=cfg)
        final = await graph.ainvoke(make_resume_command({"focus_indications": [ind]}), config=cfg)
        expected_repairs = int(index % 4 == 0)
        unexpected_repair_count += int(final.get("revision_count", 0) != expected_repairs)

        audit = final["audit"]
        if audit["passed"]:
            passed_count += 1
        leaked_invalid += len(audit["invalid_citations"])
        repaired_count += int(final.get("revision_count", 0))
        total_precision += float(audit["citation_precision"])
        total_grounding += float(audit["claim_grounding_rate"])

    # Standalone adversarial fabricated-ID check
    adv_items = [EvidenceItem(evidence_id="ENSG00000146648", source="opentargets", title="EGFR", summary="Target")]
    adv_audit = audit_report("- Claim with fake ID [PMID:99999999] [NCT99999999] [CHEMBL9999999].", adv_items)

    n = len(targets)
    return {
        "mode": "offline",
        "targets_evaluated": n,
        "audit_passed": f"{passed_count}/{n}",
        "avg_citation_precision": round(total_precision / n, 4),
        "avg_claim_grounding_rate": round(total_grounding / n, 4),
        "fabricated_ids_leaked_after_repair": leaked_invalid,
        "adversarial_self_repair_triggered": repaired_count,
        "unexpected_repair_count": unexpected_repair_count,
        "adversarial_detector_caught_all_fake_ids": set(adv_audit.invalid_citations) == {"PMID:99999999", "NCT99999999", "CHEMBL9999999"},
    }


async def run_live_eval(limit: int) -> dict:
    targets = json.loads(EVAL_TARGETS_PATH.read_text(encoding="utf-8"))[:limit]
    settings = get_settings()
    llm = LLMClient(settings)
    if not llm.is_configured():
        raise RuntimeError("LLM_API_KEY must be set in .env for --mode live")

    results = []
    t_all = time.perf_counter()
    for row in targets:
        sym = row["symbol"]
        ind = row["indication"]
        graph = build_research_graph(settings, llm)
        cfg = {"configurable": {"thread_id": f"live-{sym}"}}
        t0 = time.perf_counter()
        paused = await graph.ainvoke(
            {"job_id": f"live-{sym}", "target_symbol": sym, "indication": ind, "max_per_source": 5},
            config=cfg,
        )
        assert "__interrupt__" in paused, f"{sym} did not pause at HITL interrupt"
        final = await graph.ainvoke(
            make_resume_command({"focus_indications": [ind], "reviewer_notes": "Focus on clinical differentiation."}),
            config=cfg,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        audit = final["audit"]
        results.append(
            {
                "symbol": sym,
                "ensembl_id": final["target_info"].get("ensembl_id"),
                "ensembl_match": final["target_info"].get("ensembl_id") == row["expected_ensembl"],
                "evidence_count": len(final["evidence"]),
                "source_errors": final.get("source_errors", {}),
                "citation_precision": audit["citation_precision"],
                "claim_grounding_rate": audit["claim_grounding_rate"],
                "invalid_citations": audit["invalid_citations"],
                "revision_count": final.get("revision_count", 0),
                "audit_passed": audit["passed"],
                "tokens": final.get("token_usage", {}).get("total_tokens", 0),
                "latency_s": elapsed,
            }
        )
        print(
            f"[live] {sym}: ensg={final['target_info'].get('ensembl_id')} "
            f"ev={len(final['evidence'])} passed={audit['passed']} "
            f"prec={audit['citation_precision']} gr={audit['claim_grounding_rate']} "
            f"rev={final.get('revision_count', 0)} {elapsed}s errs={list((final.get('source_errors') or {}).keys())}",
            file=sys.stderr,
            flush=True,
        )

    n = len(results)
    return {
        "mode": "live",
        "model": settings.llm_model,
        "targets_evaluated": n,
        "ensembl_exact_match": f"{sum(1 for r in results if r['ensembl_match'])}/{n}",
        "audit_passed": f"{sum(1 for r in results if r['audit_passed'])}/{n}",
        "avg_evidence_items": round(sum(r["evidence_count"] for r in results) / n, 1),
        "avg_citation_precision": round(sum(r["citation_precision"] for r in results) / n, 4),
        "avg_claim_grounding_rate": round(sum(r["claim_grounding_rate"] for r in results) / n, 4),
        "fabricated_ids_leaked": sum(len(r["invalid_citations"]) for r in results),
        "self_repair_triggered": sum(r["revision_count"] for r in results),
        "total_tokens": sum(r["tokens"] for r in results),
        "total_elapsed_s": round(time.perf_counter() - t_all, 2),
        "details": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    summary = asyncio.run(run_offline_eval() if args.mode == "offline" else run_live_eval(args.limit))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.mode == "offline" and (
        summary["audit_passed"] != f"{summary['targets_evaluated']}/{summary['targets_evaluated']}"
        or summary["fabricated_ids_leaked_after_repair"]
        or summary["unexpected_repair_count"]
        or not summary["adversarial_detector_caught_all_fake_ids"]
    ):
        raise SystemExit("Offline evaluation failed its regression checks.")


if __name__ == "__main__":
    main()

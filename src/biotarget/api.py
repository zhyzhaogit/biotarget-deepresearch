"""FastAPI REST & SSE endpoints orchestrating the LangGraph HITL research pipeline."""

from __future__ import annotations

import re
import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse

from biotarget.config import PROJECT_ROOT, Settings, get_settings
from biotarget.graph import build_research_graph, make_resume_command
from biotarget.llm import LLMClient
from biotarget.schemas import (
    CitationAudit,
    ClaimCheck,
    EvidenceItem,
    JobCreateRequest,
    JobRecord,
    PlanApprovalRequest,
    ResearchPlan,
    RetrievalAttempt,
    TargetResolution,
    TokenUsage,
)
from biotarget.storage import EventBroker, JobStore

UI_HTML_PATH = Path(__file__).parent / "ui" / "index.html"


def _sync_record_from_state(record: JobRecord, state: dict[str, Any]) -> JobRecord:
    if state.get("target_info"):
        record.target_info = TargetResolution.model_validate(state["target_info"])
    if state.get("plan"):
        record.plan = ResearchPlan.model_validate(state["plan"])
    if state.get("evidence"):
        record.evidence = [EvidenceItem.model_validate(e) for e in state["evidence"]]
    if "retrieval_log" in state:
        record.retrieval_log = [RetrievalAttempt.model_validate(attempt) for attempt in state["retrieval_log"]]
    if state.get("report_markdown") is not None:
        record.report_markdown = state.get("report_markdown", "")
    if state.get("audit"):
        record.audit = CitationAudit.model_validate(state["audit"])
    if state.get("token_usage"):
        record.token_usage = TokenUsage.model_validate(state["token_usage"])
    record.revision_count = int(state.get("revision_count", record.revision_count))
    record.source_timings_ms = state.get("source_timings_ms") or record.source_timings_ms
    record.source_errors = state.get("source_errors") or record.source_errors
    record.current_stage = state.get("current_stage", record.current_stage)
    return record


def _markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]<>|&])", r"\\\1", " ".join(value.split()))


def _retrieval_appendix(attempts: list[RetrievalAttempt]) -> str:
    if not attempts:
        return ""

    lines = ["\n\n---\n\n## Retrieval Log\n", "Retrieved records are candidates for review.\n"]
    for attempt in attempts:
        condition = f"; condition: {_markdown_text(attempt.condition)}" if attempt.condition else ""
        ids = ", ".join(_markdown_text(eid) for eid in attempt.evidence_ids) or "none"
        question = _markdown_text(attempt.question or "Baseline target search")
        reused = " (reused query result)" if attempt.reused else ""
        lines.append(
            f"- **{question}** · {attempt.source} · {attempt.stage} · {attempt.status}{reused}\n"
            f"  - Query: {_markdown_text(attempt.query)}{condition}\n"
            f"  - Retrieved: {attempt.returned_count}; retained IDs: {ids}"
        )
    return "\n".join(lines) + "\n"


def _claim_appendix(checks: list[ClaimCheck]) -> str:
    heading = "\n\n---\n\n## Claim Evidence Audit\n\n"
    if not checks:
        return heading + "No claim-level evidence checks were recorded for this report.\n"

    lines = [heading, "Model-assisted assessment of the retrieved source passages and fields.\n"]
    for check in checks:
        lines.append(
            f"**Report line {check.line_number} · {check.status.capitalize()}**\n\n"
            f"{_markdown_text(check.claim)}\n\n"
            f"Citations: {', '.join(_markdown_text(cid) for cid in check.citations) or 'none'}\n"
        )
        if check.reason:
            lines.append(f"{_markdown_text(check.reason)}\n")
        for excerpt in check.quotes:
            label = _markdown_text(f"{excerpt.evidence_id} · {excerpt.source} · {excerpt.label}")
            if re.fullmatch(r"https?://[^\s<>\\]+", excerpt.url, flags=re.IGNORECASE):
                label = f"[{label}](<{excerpt.url}>)"
            lines.append(f"{label}\n\n> {_markdown_text(excerpt.quote)}\n")
    return "\n".join(lines) + "\n"


def create_app(
    settings: Settings | None = None,
    *,
    resolver_fn=None,
    aggregator_fn=None,
    llm_client: LLMClient | None = None,
) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = JobStore(cfg.database_url, fallback_sqlite_path=PROJECT_ROOT / "data" / "biotarget.db")
        broker = EventBroker(cfg.redis_url)
        await broker.initialize()
        client = llm_client or LLMClient(cfg)
        graph = build_research_graph(
            cfg,
            client,
            resolver_fn=resolver_fn,
            aggregator_fn=aggregator_fn,
        )
        app.state.settings = cfg
        app.state.store = store
        app.state.broker = broker
        app.state.llm = client
        app.state.graph = graph
        yield
        await broker.close()

    app = FastAPI(
        title="BioTarget DeepResearch API",
        version="0.1.0",
        description="Multi-agent oncology target druggability & clinical landscape research platform.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    async def index():
        return HTMLResponse(UI_HTML_PATH.read_text(encoding="utf-8"))

    @router.get("/api/health")
    async def health(request: Request):
        store: JobStore = request.app.state.store
        broker: EventBroker = request.app.state.broker
        llm: LLMClient = request.app.state.llm
        return {
            "status": "ok",
            "db_backend": store.backend,
            "broker_backend": broker.backend,
            "llm_configured": llm.is_configured(),
            "llm_model": cfg.llm_model,
        }

    @router.get("/api/jobs")
    async def list_jobs(request: Request, limit: int = 20):
        store: JobStore = request.app.state.store
        jobs = store.list_recent(limit=limit)
        return {
            "jobs": [
                {
                    "job_id": j.job_id,
                    "target_symbol": j.target_symbol,
                    "indication": j.indication,
                    "status": j.status,
                    "current_stage": j.current_stage,
                    "evidence_count": len(j.evidence),
                    "audit_passed": j.audit.passed if j.audit else None,
                    "created_at": j.created_at,
                }
                for j in jobs
            ]
        }

    @router.get("/api/jobs/{job_id}")
    async def get_job(job_id: str, request: Request):
        store: JobStore = request.app.state.store
        record = store.get(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            **record.model_dump(),
            "events": store.get_events(job_id),
        }

    @router.post("/api/jobs")
    async def create_job(payload: JobCreateRequest, request: Request):
        store: JobStore = request.app.state.store
        broker: EventBroker = request.app.state.broker
        llm: LLMClient = request.app.state.llm
        graph = request.app.state.graph

        if not llm.is_configured():
            raise HTTPException(
                status_code=503,
                detail="LLM_API_KEY is not configured. Set LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL in .env.",
            )

        job_id = uuid.uuid4().hex[:12]
        record = JobRecord(
            job_id=job_id,
            target_symbol=payload.target_symbol.strip().upper(),
            indication=payload.indication.strip(),
            status="running",
            current_stage="resolve_target",
        )
        store.save(record)
        store.append_event(job_id, "queued", f"Created research job for {record.target_symbol}")
        await broker.publish(job_id, {"stage": "queued", "target": record.target_symbol})

        t0 = time.perf_counter()
        config = {"configurable": {"thread_id": job_id}}
        init_state = {
            "job_id": job_id,
            "target_symbol": record.target_symbol,
            "indication": record.indication,
            "max_per_source": payload.max_per_source,
            "revision_count": 0,
        }

        try:
            result = await graph.ainvoke(init_state, config=config)
            record = _sync_record_from_state(record, result)
            record.latency_seconds = round(time.perf_counter() - t0, 2)

            if "__interrupt__" in result:
                record.status = "awaiting_approval"
                record.current_stage = "human_review"
                store.save(record)
                store.append_event(job_id, "human_review", "Draft plan ready for human review")
                await broker.publish(job_id, {"stage": "human_review", "status": "awaiting_approval"})

                if payload.auto_approve:
                    return await _resume_job(job_id, PlanApprovalRequest(), request, t0=t0)
            else:
                await _save_finished_job(record, store, broker)
            return record.model_dump()
        except Exception as exc:
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            record.latency_seconds = round(time.perf_counter() - t0, 2)
            store.save(record)
            store.append_event(job_id, "failed", record.error)
            raise HTTPException(status_code=500, detail=record.error) from exc

    async def _save_finished_job(record: JobRecord, store: JobStore, broker: EventBroker) -> None:
        passed = bool(record.audit and record.audit.passed and record.report_markdown.strip())
        record.status = "completed" if passed else "needs_review"
        record.current_stage = "completed" if passed else "critic_auditor"
        store.save(record)
        store.append_event(
            record.job_id,
            record.status,
            f"Generated a report with {len(record.evidence)} evidence records. Audit passed: {passed}.",
        )
        await broker.publish(record.job_id, {"stage": record.current_stage, "status": record.status})

    async def _resume_job(
        job_id: str,
        approval: PlanApprovalRequest,
        request: Request,
        *,
        t0: float | None = None,
    ) -> dict[str, Any]:
        store: JobStore = request.app.state.store
        broker: EventBroker = request.app.state.broker
        graph = request.app.state.graph

        record = store.get(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        if record.status != "awaiting_approval":
            raise HTTPException(status_code=409, detail=f"Job is in status '{record.status}', cannot approve.")

        start = t0 or time.perf_counter()
        prior_elapsed = record.latency_seconds if t0 is None else 0.0
        merged_plan = (record.plan.model_dump() if record.plan else {})
        merged_plan.update(approval.model_dump(exclude_unset=True))

        record.status = "running"
        record.current_stage = "evidence_fanout"
        store.save(record)
        store.append_event(job_id, "approved", "Plan approved; starting 4-source parallel retrieval & synthesis")
        await broker.publish(job_id, {"stage": "evidence_fanout", "status": "running"})

        config = {"configurable": {"thread_id": job_id}}
        try:
            result = await graph.ainvoke(make_resume_command(merged_plan), config=config)
            record = _sync_record_from_state(record, result)
            record.latency_seconds = round(prior_elapsed + (time.perf_counter() - start), 2)
            await _save_finished_job(record, store, broker)
            return record.model_dump()
        except Exception as exc:
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            record.latency_seconds = round(prior_elapsed + (time.perf_counter() - start), 2)
            store.save(record)
            store.append_event(job_id, "failed", record.error)
            raise HTTPException(status_code=500, detail=record.error) from exc

    @router.post("/api/jobs/{job_id}/approve")
    async def approve_job(job_id: str, approval: PlanApprovalRequest, request: Request):
        return await _resume_job(job_id, approval, request)

    @router.get("/api/jobs/{job_id}/events")
    async def stream_events(job_id: str, request: Request):
        store: JobStore = request.app.state.store
        broker: EventBroker = request.app.state.broker
        if store.get(job_id) is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return StreamingResponse(broker.stream(job_id, store), media_type="text/event-stream")

    @router.get("/api/jobs/{job_id}/export", response_class=PlainTextResponse)
    async def export_markdown(job_id: str, request: Request):
        store: JobStore = request.app.state.store
        record = store.get(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        audit = record.audit
        if record.status != "completed" or audit is None or not audit.passed or not record.report_markdown.strip():
            raise HTTPException(status_code=409, detail="Final export requires a completed report that passed the audit.")
        source_counts = Counter(item.source for item in record.evidence)
        sources = ", ".join(
            f"{source}: {source_counts[source]}" + (" (retrieval error)" if source in record.source_errors else "")
            for source in ("opentargets", "chembl", "pubmed", "clinicaltrials")
        )
        header = (
            f"# BioTarget DeepResearch Dossier: {record.target_symbol}\n\n"
            f"- **Ensembl ID**: `{record.target_info.ensembl_id if record.target_info else 'N/A'}`\n"
            f"- **Indication**: {record.indication or ', '.join(record.plan.focus_indications if record.plan else [])}\n"
            f"- **Evidence Count**: {len(record.evidence)} ({sources})\n"
            f"- **Citation ID Match Rate**: {audit.citation_precision * 100:.1f}% | "
            f"**Citation Coverage**: {audit.claim_grounding_rate * 100:.1f}% | "
            f"**Self-Repair Passes**: {record.revision_count}\n\n---\n\n"
        )
        refs = "\n\n---\n\n## Verified Evidence Appendix\n\n" + "\n".join(
            f"- **[{e.evidence_id}]** ({e.source}) [{e.title}]({e.url})" if e.url else f"- **[{e.evidence_id}]** ({e.source}) {e.title}"
            for e in record.evidence
        )
        return PlainTextResponse(
            content=(header + record.report_markdown + refs + _claim_appendix(audit.claim_checks)
                     + _retrieval_appendix(record.retrieval_log)),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="biotarget_{record.target_symbol}_{job_id}.md"'
            },
        )

    app.include_router(router)
    return app

"""SQLAlchemy 2.0 persistence (PostgreSQL primary, SQLite fallback) and Redis event broker."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from biotarget.schemas import (
    CitationAudit,
    EvidenceItem,
    JobRecord,
    ResearchPlan,
    RetrievalAttempt,
    TargetResolution,
    TokenUsage,
    utc_now_iso,
)


class Base(DeclarativeBase):
    pass


class ResearchJobModel(Base):
    __tablename__ = "research_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_symbol: Mapped[str] = mapped_column(String(64), index=True)
    indication: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    current_stage: Mapped[str] = mapped_column(String(64), default="queued")
    target_info_json: Mapped[str] = mapped_column(Text, default="")
    plan_json: Mapped[str] = mapped_column(Text, default="")
    evidence_json: Mapped[str] = mapped_column(Text, default="[]")
    report_markdown: Mapped[str] = mapped_column(Text, default="")
    audit_json: Mapped[str] = mapped_column(Text, default="")
    revision_count: Mapped[int] = mapped_column(Integer, default=0)
    token_usage_json: Mapped[str] = mapped_column(Text, default="{}")
    source_timings_json: Mapped[str] = mapped_column(Text, default="{}")
    source_errors_json: Mapped[str] = mapped_column(Text, default="{}")
    latency_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(64), default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(64), default=utc_now_iso)


class JobRetrievalLogModel(Base):
    __tablename__ = "job_retrieval_logs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts_json: Mapped[str] = mapped_column(Text)


class JobEventModel(Base):
    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(String(64), index=True)
    stage: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text, default="")
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobStore:
    """Repository wrapping SQLAlchemy 2.0 for PostgreSQL or SQLite."""

    def __init__(self, database_url: str, *, fallback_sqlite_path: Path | None = None) -> None:
        self.backend = "sqlite"
        self.active_url = database_url

        if database_url.startswith("postgresql"):
            try:
                eng = create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})
                with eng.connect() as conn:
                    conn.execute(select(1))
                self.engine = eng
                self.backend = "postgresql"
            except Exception:
                # Graceful local fallback when PostgreSQL Docker container is not running
                fb = fallback_sqlite_path or (Path.cwd() / "data" / "biotarget.db")
                fb.parent.mkdir(parents=True, exist_ok=True)
                self.active_url = f"sqlite:///{fb.as_posix()}"
                self.engine = create_engine(self.active_url, connect_args={"check_same_thread": False})
                self.backend = "sqlite-fallback"
        else:
            if database_url.startswith("sqlite:///") and not database_url.startswith("sqlite:///:memory:"):
                raw_path = database_url.replace("sqlite:///", "", 1)
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
            self.engine = create_engine(
                database_url,
                connect_args={"check_same_thread": False} if database_url.startswith("sqlite") else {},
            )
            self.backend = "sqlite"

        Base.metadata.create_all(self.engine)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def _to_record(self, row: ResearchJobModel, retrieval_log: str = "[]") -> JobRecord:
        return JobRecord(
            job_id=row.job_id,
            target_symbol=row.target_symbol,
            indication=row.indication,
            status=row.status,  # type: ignore[arg-type]
            current_stage=row.current_stage,
            target_info=TargetResolution.model_validate_json(row.target_info_json) if row.target_info_json else None,
            plan=ResearchPlan.model_validate_json(row.plan_json) if row.plan_json else None,
            evidence=[EvidenceItem.model_validate(e) for e in json.loads(row.evidence_json or "[]")],
            retrieval_log=[RetrievalAttempt.model_validate(attempt) for attempt in json.loads(retrieval_log)],
            report_markdown=row.report_markdown or "",
            audit=CitationAudit.model_validate_json(row.audit_json) if row.audit_json else None,
            revision_count=row.revision_count or 0,
            token_usage=TokenUsage.model_validate_json(row.token_usage_json) if row.token_usage_json else TokenUsage(),
            source_timings_ms=json.loads(row.source_timings_json or "{}"),
            source_errors=json.loads(row.source_errors_json or "{}"),
            latency_seconds=row.latency_seconds or 0.0,
            error=row.error or "",
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def save(self, record: JobRecord) -> JobRecord:
        record.updated_at = utc_now_iso()
        with Session(self.engine) as session:
            row = session.get(ResearchJobModel, record.job_id)
            if row is None:
                row = ResearchJobModel(job_id=record.job_id, created_at=record.created_at)
                session.add(row)
            row.target_symbol = record.target_symbol
            row.indication = record.indication
            row.status = record.status
            row.current_stage = record.current_stage
            row.target_info_json = record.target_info.model_dump_json() if record.target_info else ""
            row.plan_json = record.plan.model_dump_json() if record.plan else ""
            row.evidence_json = json.dumps([e.model_dump() for e in record.evidence], ensure_ascii=False)
            row.report_markdown = record.report_markdown
            row.audit_json = record.audit.model_dump_json() if record.audit else ""
            row.revision_count = record.revision_count
            row.token_usage_json = record.token_usage.model_dump_json()
            row.source_timings_json = json.dumps(record.source_timings_ms, ensure_ascii=False)
            row.source_errors_json = json.dumps(record.source_errors, ensure_ascii=False)
            row.latency_seconds = record.latency_seconds
            row.error = record.error
            row.updated_at = record.updated_at
            retrieval = session.get(JobRetrievalLogModel, record.job_id)
            if record.retrieval_log:
                if retrieval is None:
                    retrieval = JobRetrievalLogModel(job_id=record.job_id)
                    session.add(retrieval)
                retrieval.attempts_json = json.dumps([attempt.model_dump() for attempt in record.retrieval_log], ensure_ascii=False)
            elif retrieval is not None:
                session.delete(retrieval)
            session.commit()
        return record

    def get(self, job_id: str) -> JobRecord | None:
        with Session(self.engine) as session:
            row = session.get(ResearchJobModel, job_id)
            if row is None:
                return None
            retrieval = session.get(JobRetrievalLogModel, job_id)
            return self._to_record(row, retrieval.attempts_json if retrieval else "[]")

    def list_recent(self, limit: int = 20) -> list[JobRecord]:
        with Session(self.engine) as session:
            stmt = select(ResearchJobModel).order_by(ResearchJobModel.created_at.desc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [self._to_record(r) for r in rows]

    def append_event(self, job_id: str, stage: str, message: str, payload: dict[str, Any] | None = None) -> None:
        with Session(self.engine) as session:
            session.add(
                JobEventModel(
                    job_id=job_id,
                    stage=stage,
                    message=message,
                    payload_json=json.dumps(payload or {}, ensure_ascii=False),
                )
            )
            session.commit()

    def get_events(self, job_id: str) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(JobEventModel).where(JobEventModel.job_id == job_id).order_by(JobEventModel.id.asc())
            rows = session.scalars(stmt).all()
            return [
                {
                    "id": r.id,
                    "job_id": r.job_id,
                    "stage": r.stage,
                    "message": r.message,
                    "payload": json.loads(r.payload_json or "{}"),
                }
                for r in rows
            ]


class EventBroker:
    """Pub/sub progress broker backed by Redis when reachable, else in-memory queues."""

    def __init__(self, redis_url: str = "") -> None:
        self.redis_url = redis_url
        self.backend = "memory"
        self._redis = None
        self._queues: dict[str, list[dict[str, Any]]] = defaultdict(list)

    async def initialize(self) -> None:
        if not self.redis_url:
            return
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(self.redis_url, decode_responses=True, socket_connect_timeout=2)
            await client.ping()
            self._redis = client
            self.backend = "redis"
        except Exception:
            self._redis = None
            self.backend = "memory-fallback"

    async def publish(self, job_id: str, event: dict[str, Any]) -> None:
        self._queues[job_id].append(event)
        if self._redis is not None:
            try:
                await self._redis.publish(f"biotarget:job:{job_id}", json.dumps(event, ensure_ascii=False))
                await self._redis.lpush(f"biotarget:events:{job_id}", json.dumps(event, ensure_ascii=False))
                await self._redis.expire(f"biotarget:events:{job_id}", 3600)
            except Exception:
                pass

    async def get_recent(self, job_id: str) -> list[dict[str, Any]]:
        if self._redis is not None:
            try:
                raw = await self._redis.lrange(f"biotarget:events:{job_id}", 0, 50)
                if raw:
                    return [json.loads(x) for x in reversed(raw)]
            except Exception:
                pass
        return list(self._queues.get(job_id, []))

    async def stream(self, job_id: str, store: JobStore):
        seen = 0
        for _ in range(120):
            events = store.get_events(job_id)
            while seen < len(events):
                ev = events[seen]
                seen += 1
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            job = store.get(job_id)
            if job and job.status in ("awaiting_approval", "completed", "needs_review", "failed"):
                yield f"data: {json.dumps({'stage': 'done', 'status': job.status}, ensure_ascii=False)}\n\n"
                return
            await asyncio.sleep(0.5)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()

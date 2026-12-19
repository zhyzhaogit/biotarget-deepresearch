# BioTarget DeepResearch

> Multi-agent oncology target druggability & clinical landscape deep-research platform powered by **LangGraph (HITL interrupt/resume)**, **FastAPI**, **PostgreSQL 16 + Redis 7**, and **4 live biomedical APIs** (**OpenTargets**, **ChEMBL**, **PubMed**, **ClinicalTrials.gov**).

![CI](https://github.com/zhyzhaogit/biotarget-deepresearch/actions/workflows/ci.yml/badge.svg)

---

## Why BioTarget DeepResearch?

Evaluating a drug target (e.g., `EGFR`, `KRAS`, `CLDN18.2`, `ERBB2`) normally forces BD, translational medicine, and bioinformatics teams to manually cross-check four fragmented databases while risking LLM hallucinated paper/trial IDs.

**BioTarget DeepResearch** solves this with:
- **True LangGraph Multi-Agent Orchestration**: `resolve_target -> planner_agent -> interrupt(human_review) -> evidence_fanout -> synthesis_agent -> critic_auditor <-> revision_agent`.
- **Human-in-the-Loop (HITL)**: Pauses natively via LangGraph `interrupt()` so researchers can edit target indications, questions, modalities, and reviewer notes before running 4-source parallel retrieval.
- **Strict Deterministic Citation Auditor + Self-Repair**: Verifies every inline `[ENSG... / CHEMBL... / PMID:... / NCT...]` against retrieved evidence records and verifies substantive bullet grounding; catches fabricated IDs and routes back to a revision agent automatically.
- **Production-Ready Storage & Broker**: SQLAlchemy 2.0 ORM targeting **PostgreSQL 16** + **Redis 7** pub/sub event streaming (with Docker Compose), gracefully falling back to SQLite + in-memory queues for zero-dependency local dev & CI.
- **Single-Page Interactive Scientific Workbench**: Submit targets, review/edit HITL plans, browse tabbed 4-source evidence, inspect citation audit metrics, and export verified Markdown dossiers.

---

## Architecture

```mermaid
flowchart LR
    U[Researcher / Web UI] -->|POST /api/jobs| API[FastAPI Control Plane]
    API --> G1[resolve_target<br/>OpenTargets GraphQL]
    G1 --> G2[planner_agent<br/>LLM JSON Plan]
    G2 --> G3{{human_review<br/>LangGraph interrupt}}
    G3 -->|POST /approve<br/>Command resume| G4[evidence_fanout<br/>4-Source Async Gather]
    G4 --> OT[OpenTargets]
    G4 --> CH[ChEMBL nM-normalized]
    G4 --> PM[PubMed XML]
    G4 --> CT[ClinicalTrials.gov v2]
    OT & CH & PM & CT --> G5[synthesis_agent<br/>Grounded LLM Dossier]
    G5 --> G6[critic_auditor<br/>Deterministic ID Check]
    G6 -->|invalid IDs or uncited claims| G7[revision_agent]
    G7 --> G6
    G6 -->|passed| DB[(PostgreSQL 16 + Redis 7)]
```

---

## Evaluation Summary

Verified via `eval/run_eval.py` (exact results reproduced from real runs):

| Mode | Targets | Ensembl Match | Audit Passed | Citation Precision | Claim Grounding | Fabricated IDs Leaked | Self-Repair Triggered |
|---|---:|---:|---:|---:|---:|---:|---:|
| Offline 20-target + adversarial suite | 20 | — | **20/20** | **100.0%** | **100.0%** | **0** | 5 / 5 adversarial drafts |
| Live 4-source + real LLM (`EGFR`, `KRAS`, `ERBB2`) | 3 | **3/3** | **3/3** | **100.0%** | **96.6%** (0.9658) | **0** | 0 (1st-draft grounded) |

*Live run notes: avg **16.0** unique evidence items/target, **17,889** total tokens, **278.15s** total elapsed (~92.7s/target). During the live run, EBI ChEMBL REST timed out intermittently on the test network and was cleanly isolated by the 18s per-source timeout guard without blocking OpenTargets, PubMed, or ClinicalTrials.gov evidence synthesis.*

---

## Quickstart

### Option A: Docker Compose (PostgreSQL 16 + Redis 7 + FastAPI)
```bash
cp .env.example .env
# Edit .env with your LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL
docker compose up --build
# Open http://127.0.0.1:18100
```

### Option B: Local `uv` Environment (Python 3.12)
```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
# Edit .env with your LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL
.venv/Scripts/uvicorn biotarget.main:app --host 127.0.0.1 --port 18100
```

### Tests, Lint & Evaluation
```bash
ruff check src tests eval
pytest tests -v
python eval/run_eval.py --mode offline
python eval/run_eval.py --mode live --limit 3
```

---

## Data Sources & Attribution
- **OpenTargets Platform** (`https://platform-docs.opentargets.org/licence`) — GraphQL v4 API
- **ChEMBL Database** (`https://chembl.gitbook.io/chembl-interface-documentation/about`) — REST API (bioactivity values normalized to nM)
- **PubMed** — NCBI E-utilities (`esearch` / `efetch`)
- **ClinicalTrials.gov** — API v2

## License
MIT

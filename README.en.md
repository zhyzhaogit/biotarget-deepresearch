<div align="center">

# BioTarget DeepResearch

**Multi-Agent Oncology Target Druggability & Clinical Landscape Deep-Research Platform**

[简体中文](README.md) | **English**

[![CI](https://github.com/zhyzhaogit/biotarget-deepresearch/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/biotarget-deepresearch/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-HITL%20StateGraph-1C3C3C)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20SSE-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-Redis%207-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

*Powered by **LangGraph (Human-in-the-Loop interrupt/resume)**, **FastAPI**, **PostgreSQL 16 + Redis 7**, and **4 live biomedical APIs** (**OpenTargets**, **ChEMBL**, **PubMed**, **ClinicalTrials.gov**), protected by a **deterministic citation auditor & self-repair loop**.*

[Why This Project](#why-biotarget-deepresearch) · [Screenshots & Sample Dossier](#screenshots--sample-output) · [Architecture](#architecture--langgraph-state-machine) · [Benchmarks](#evaluation-results-reproducible) · [Quickstart](#quickstart) · [API Reference](#rest--sse-api-reference)

</div>

---

## Why BioTarget DeepResearch?

Evaluating an oncology or immunology target (e.g., `EGFR`, `KRAS`, `CLDN18.2`, `ERBB2`) typically forces BD, translational medicine, and bioinformatics teams to manually cross-check four fragmented databases — while asking a raw LLM to summarize targets risks hallucinated `PMID` / `NCT` identifiers and outdated clinical phases.

| Dimension | Manual Multi-DB Research | Raw LLM Summary | **BioTarget DeepResearch** |
| --- | --- | --- | --- |
| **Evidence Coverage** | Manual lookups across 4 portals (hours to days) | Static training memory, unverifiable | **4-source async fan-out**: OpenTargets + ChEMBL + PubMed + ClinicalTrials.gov (18s per-source timeout isolation) |
| **Hallucination Control** | Manual fact-checking | Often fabricates `PMID` / `NCT` / trial stages | **Deterministic citation auditor** checks every `[ENSG/CHEMBL/PMID/NCT]` and triggers self-repair on violations |
| **Human Steering** | Flexible but repetitive | One-shot dump, often misses research focus | **LangGraph native `interrupt()`**: pauses for human plan editing (indications/questions/modalities/notes) before fan-out |
| **Engineering Reliability** | Scattered spreadsheets & notes | No state persistence or audit trail | **PostgreSQL 16 + Redis 7** (graceful SQLite + in-memory fallback without Docker) + Markdown dossier export |

---

## Screenshots & Sample Output

> Real live-generated dossier example (15 verifiable citations + evidence appendix): [`examples/sample_egfr_dossier.md`](examples/sample_egfr_dossier.md) · Product Requirements Document (ZH): [`docs/PRD_biotarget_deepresearch.md`](docs/PRD_biotarget_deepresearch.md)

### 1. Human-in-the-Loop Plan Review (`KRAS` · Pancreatic Cancer)
After resolving `KRAS` (`ENSG00000133703`) via OpenTargets and generating a structured research plan, LangGraph pauses natively at `human_review`. Researchers can revise indications, research questions, modalities, and reviewer notes before resuming 4-source parallel retrieval.

![HITL Plan Review Workbench](docs/images/ui_hitl_review.png)

### 2. Grounded Dossier, Citation Audit Dashboard & Evidence Explorer (`EGFR` · NSCLC)
Executed end-to-end against live `OpenTargets + PubMed + ClinicalTrials.gov + gpt-6.2-sol` (intermittent ChEMBL timeout cleanly isolated and disclosed as a data limitation). Achieved **100.0%** citation ID match rate, **95.2%** citation coverage, and **0** fabricated IDs, with clickable official source badges and one-click Markdown export.

![Completed Dossier & Citation Audit Dashboard](docs/images/ui_dossier_audit.png)

### Retrieval from an approved plan

After approval, PubMed and ClinicalTrials.gov build queries for up to five research questions using the indications, search terms, and drug modalities in the plan. If an initial query returns no records and can be broadened, each source tries at most one follow-up per question and keeps the target, indication, and core topic. Recruitment uses text search. Check the registry record for the trial's actual status.

The workbench, Markdown export, and job detail API (`retrieval_log`) show the queries, initial and follow-up outcomes, returned counts, and evidence IDs retained in the catalog. The log distinguishes empty results, errors, timeouts, and exhausted source budgets. The retrieval stage allows up to 18 seconds per source.

---

### Claim-level evidence review

An independent model review pass checks factual statements against available source passages from the records each statement cites. These include retrieved PubMed abstracts, registry text, and original database fields. The review labels each statement as supported, contradicted, insufficient, or unverified. Supported and contradicted verdicts require a contiguous quote that matches the cited passage.

The workbench and export show the report line, claim, evidence ID, excerpt, and source. Items that remain unresolved after revision send the report to review. This is model-assisted assessment of the retrieved excerpts under a fixed review budget. Historical reports retain the checks recorded at generation time.

---

## Architecture & LangGraph State Machine

```mermaid
flowchart LR
    U[Researcher / Web UI] -->|POST /api/jobs| API[FastAPI Control Plane]
    API --> G1[1. resolve_target<br/>OpenTargets GraphQL]
    G1 --> G2[2. planner_agent<br/>LLM JSON Plan]
    G2 --> G3{{3. human_review<br/>LangGraph interrupt}}
    G3 -->|POST /approve<br/>Command resume| G4[4. evidence_fanout<br/>4-Source Async Gather]
    G4 --> OT[OpenTargets v4]
    G4 --> CH[ChEMBL nM-normalized]
    G4 --> PM[PubMed XML]
    G4 --> CT[ClinicalTrials.gov v2]
    OT & CH & PM & CT --> G5[5. synthesis_agent<br/>Grounded LLM Dossier]
    G5 --> G6[6. critic_auditor<br/>Deterministic ID Check]
    G6 -->|invalid IDs or uncited claims| G7[7. revision_agent<br/>Auto-Repair Pass]
    G7 --> G6
    G6 -->|passed / max retry| DB[(PostgreSQL 16 + Redis 7)]
```

| Graph Node | Responsibility | Key Engineering Detail |
| --- | --- | --- |
| `resolve_target` | Normalizes target aliases (`CLDN18.2→CLDN18`, `HER2→ERBB2`) & fetches OpenTargets profile | Uses OpenTargets GraphQL v4 `drugAndClinicalCandidates`, ranked by clinical stage |
| `planner_agent` | Drafts structured JSON research plan from target tractability, known drugs & safety liabilities | Robust JSON extraction supporting any OpenAI-compatible LLM |
| `human_review` | **HITL pause gate** | Native LangGraph `interrupt()` resumed via `Command(resume=...)` |
| `evidence_fanout` | Concurrent retrieval across OpenTargets, ChEMBL, PubMed, and ClinicalTrials.gov | `asyncio.gather` + per-source **18s** timeout guard + exact duplicate removal that preserves distinct measurements for each compound |
| `synthesis_agent` | Generates a 6-section Markdown due-diligence dossier | Grounded strictly to the retrieved catalog; explicitly discloses missing/failed sources |
| `critic_auditor` | Checks citation IDs, citation coverage, explicit trial fields and claim-level evidence | Uses model-assisted assessment with exact excerpt matching against the cited source |
| `revision_agent` | Revises reports with invalid references, uncited lines, or evidence gaps and conflicts | Bounded to 1 targeted self-repair loop before final audit |

---

## Evaluation Results (Reproducible)

Verified via `eval/run_eval.py` against [`eval/targets_20.json`](eval/targets_20.json) (20 oncology/immunology targets):

| Mode | Targets | Ensembl Match | Audit Passed | Citation ID Match Rate | Citation Coverage | Fabricated IDs Leaked | Self-Repair Triggered |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Offline 20-target + adversarial suite** | 20 | — | **20/20** | **100.0%** | **100.0%** | **0** | 5 / 5 adversarial drafts |
| **Historical live run + real LLM** (`EGFR` / `KRAS` / `ERBB2`) | 3 | **3/3** | **3/3** | **100.0%** | **96.6%** (0.9658) | **0** | 0 (first draft passed) |

Historical live scores use the original citation coverage rule for list items. The current version also checks qualifying prose and table rows. ID match rate and coverage both measure citation structure.

*Live run notes: avg **16.0** unique evidence items/target, **17,889** total tokens, **278.15s** total elapsed (~92.7s/target). During the live run, EBI ChEMBL REST timed out intermittently on the test network and was cleanly isolated by the 18s per-source timeout guard (`source_errors: {"chembl": "TimeoutError"}`) without blocking OpenTargets, PubMed, or ClinicalTrials.gov synthesis.*

---

## Quickstart

### Option A: Docker Compose (Recommended: PostgreSQL 16 + Redis 7)
```bash
git clone https://github.com/zhyzhaogit/biotarget-deepresearch.git
cd biotarget-deepresearch
cp .env.example .env
# Edit .env with your LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL
docker compose up --build
# Open http://127.0.0.1:18100
```

### Option B: Local `uv` Environment (Python 3.12, No Docker Required)
```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
# Edit .env with your LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL

# macOS / Linux
.venv/bin/uvicorn biotarget.main:app --host 127.0.0.1 --port 18100

# Windows PowerShell
.\.venv\Scripts\uvicorn.exe biotarget.main:app --host 127.0.0.1 --port 18100
```

### Environment Variables (`.env`)

| Variable | Required | Default | Description |
| --- | :---: | --- | --- |
| `LLM_API_KEY` | Yes | — | Any OpenAI-compatible API key (OpenAI, DeepSeek, SiliconFlow, DashScope, OpenRouter, etc.) |
| `LLM_BASE_URL` | Yes | `https://api.deepseek.com/v1` | OpenAI-compatible base URL (including `/v1`) |
| `LLM_MODEL` | Yes | `deepseek-chat` | Model name |
| `LLM_TEMPERATURE` | Optional | Blank (model default) | Sampling temperature (e.g., `0.1`); auto-omitted and retried if a reasoning model rejects it |
| `LLM_TIMEOUT_SECONDS` | Optional | `90` | Per-request LLM timeout in seconds |
| `DATABASE_URL` | Optional | `sqlite:///./data/biotarget.db` | Set to `postgresql+psycopg://...` in Docker; gracefully falls back to SQLite if PG is unreachable |
| `REDIS_URL` | Optional | Blank | Set to `redis://redis:6379/0` in Docker; gracefully falls back to in-memory event queues |
| `NCBI_EMAIL` / `NCBI_API_KEY` | Optional | Blank | Polite identifier for higher PubMed E-utilities rate limits |

### Lint, Tests & Evaluation
```bash
ruff check src tests eval
pytest tests -v
python eval/run_eval.py --mode offline
python eval/run_eval.py --mode live --limit 3
```

---

## REST & SSE API Reference

| Method & Path | Description |
| --- | --- |
| `GET /` | Single-page interactive scientific workbench (supports `?job=<job_id>` deep links) |
| `GET /api/health` | Service status, active DB backend (`postgresql` / `sqlite`), broker backend, and LLM status |
| `POST /api/jobs` | Create a target job; pauses at `human_review` (`awaiting_approval`) when `auto_approve=false` |
| `POST /api/jobs/{job_id}/approve` | Submit edited plan (indications/questions/modalities/notes) and resume LangGraph execution |
| `GET /api/jobs` / `GET /api/jobs/{job_id}` | List recent jobs or retrieve full evidence, dossier, audit metrics, and event log |
| `GET /api/jobs/{job_id}/events` | SSE stream of real-time job stage updates |
| `GET /api/jobs/{job_id}/export` | Download the final Markdown report with a source breakdown and evidence appendix. Returns `409` when the report is incomplete or needs review |

Minimal `curl` example (two-step HITL flow):
```bash
# 1. Start research (pauses at human_review)
curl -X POST http://127.0.0.1:18100/api/jobs \
  -H "Content-Type: application/json" \
  -d '{"target_symbol":"EGFR","indication":"non-small cell lung cancer","auto_approve":false}'

# 2. Approve plan & resume (replace <job_id>)
curl -X POST http://127.0.0.1:18100/api/jobs/<job_id>/approve \
  -H "Content-Type: application/json" \
  -d '{"focus_indications":["non-small cell lung cancer"],"reviewer_notes":"Focus on 3rd-gen TKI resistance and ADC differentiation."}'
```

---

## Repository Structure

```text
biotarget-deepresearch/
├── src/biotarget/
│   ├── connectors/            # 4-source async connectors & fault-tolerant aggregator
│   │   ├── opentargets.py     # GraphQL v4 target profile, tractability, drugs & safety
│   │   ├── chembl.py          # REST target lookup & IC50/Ki normalized to nM
│   │   ├── pubmed.py          # NCBI E-utilities XML parser
│   │   ├── clinicaltrials.py  # ClinicalTrials.gov API v2
│   │   ├── http_client.py     # certifi SSL context & retry helper
│   │   ├── search_plan.py     # Build PubMed and trial queries from approved questions
│   │   └── aggregator.py      # asyncio.gather fan-out + 18s timeout guard + dedup
│   ├── ui/index.html          # Single-page workbench (tables, citation pills & ?job= links)
│   ├── graph.py               # LangGraph StateGraph (HITL interrupt/resume + repair loop)
│   ├── auditor.py             # Deterministic ID & claim-grounding auditor
│   ├── llm.py                 # OpenAI-compatible async client (temperature fallback)
│   ├── storage.py             # SQLAlchemy 2.0 (PostgreSQL/SQLite) + Redis event broker
│   ├── api.py / main.py       # FastAPI REST & SSE endpoints + ASGI entrypoint
│   ├── config.py / schemas.py # Pydantic v2 settings & domain schemas
├── eval/
│   ├── targets_20.json        # 20 oncology/immunology benchmark targets
│   └── run_eval.py            # Offline adversarial & live end-to-end evaluator
├── tests/                     # Connector, auditor & HITL graph/API tests
├── docs/
│   ├── PRD_biotarget_deepresearch.md
│   └── images/                # Live UI screenshots
├── examples/
│   └── sample_egfr_dossier.md # Real live-generated EGFR dossier sample
├── Dockerfile / docker-compose.yml
├── .github/workflows/ci.yml   # GitHub Actions: Ruff + Pytest + 20-target offline eval
├── LICENSE
├── README.md                  # 简体中文说明
└── README.en.md               # English README (current)
```

---

## Data Sources & Attribution

- **OpenTargets Platform**: [`https://platform-docs.opentargets.org/licence`](https://platform-docs.opentargets.org/licence) — GraphQL v4 API
- **ChEMBL Database**: [`https://chembl.gitbook.io/chembl-interface-documentation/about`](https://chembl.gitbook.io/chembl-interface-documentation/about) — REST API (bioactivity values normalized to nM)
- **PubMed**: NCBI E-utilities (`esearch` / `efetch`)
- **ClinicalTrials.gov**: API v2

## License

Released under the [MIT License](LICENSE).

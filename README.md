<div align="center">

# BioTarget DeepResearch

**面向肿瘤/免疫靶点成药性与临床格局的多智能体深研平台**

**简体中文** | [English](README.en.md)

[![CI](https://github.com/zhyzhaogit/biotarget-deepresearch/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/biotarget-deepresearch/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-HITL%20StateGraph-1C3C3C)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20SSE-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-Redis%207-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

*基于 **LangGraph（Human-in-the-Loop 中断/恢复）** + **FastAPI** + **PostgreSQL 16 & Redis 7**，并发接入 **OpenTargets / ChEMBL / PubMed / ClinicalTrials.gov** 四大生物医药权威库，并内置**确定性引用核查与自动修复环**。*

[核心对比](#为什么需要-biotarget-deepresearch) · [实景界面与示例报告](#实景界面与真实输出示例) · [架构流程](#架构与-langgraph-状态机) · [评测数据](#评测结果真实复现) · [快速启动](#快速启动) · [API 参考](#rest--sse-api-参考)

</div>

---

## 为什么需要 BioTarget DeepResearch？

药企 BD、转化医学与生信团队在评估一个肿瘤/免疫靶点（如 `EGFR`、`KRAS`、`CLDN18.2`、`ERBB2`）时，通常需要人工在 4 个异构数据库之间反复交叉核查；而直接用通用大模型生成调研综述，又极易编造不存在的 `PMID`、`NCT` 编号或混淆临床阶段。

| 评估维度 | 传统人工跨库检索 | 通用大模型直接生成 | **BioTarget DeepResearch** |
| --- | --- | --- | --- |
| **多源证据覆盖** | 手工逐个查库，耗时数小时至数天 | 依赖训练记忆，信息陈旧且无法溯源 | **四源异步并发**：OpenTargets + ChEMBL + PubMed + ClinicalTrials.gov（单源 18s 超时隔离） |
| **幻觉与引用核查** | 依赖人工复核，容易漏查 | 经常编造 `PMID` / `NCT` / 临床分期 | **确定性核查器**校验全部 `[ENSG/CHEMBL/PMID/NCT]`，检出伪造或无据论断自动回流修订 |
| **研究方向可控性** | 人工随时调整，但重复劳动多 | 一次性输出长文，常偏离关注重点 | **LangGraph 原生 `interrupt()`**：拉取证据前暂停，支持人工修订适应症/问题/模态/备注后继续 |
| **工程交付与持久化** | 零散文档，难以沉淀复用 | 无任务状态与审计日志 | **PostgreSQL 16 + Redis 7**（无 Docker 时优雅降级为 SQLite + 内存队列），一键导出带附录 Markdown 卷宗 |

---

## 实景界面与真实输出示例

> 完整实网生成报告样本（可点击查看 15 条可核验引用与证据附录）：[`examples/sample_egfr_dossier.md`](examples/sample_egfr_dossier.md) · 产品需求文档：[`docs/PRD_biotarget_deepresearch.md`](docs/PRD_biotarget_deepresearch.md)

### 1. Human-in-the-Loop 人工提纲审核（`KRAS` · 胰腺癌）
系统调用 OpenTargets 解析靶点（`ENSG00000133703`）并生成结构化调研提纲后，在 `human_review` 节点暂停；研究者可直接修改聚焦适应症、调研问题、药物模态并补充审阅备注，确认后从断点恢复执行。

![HITL Plan Review Workbench](docs/images/ui_hitl_review.png)

### 2. 深研简报、引用核查看板与四源证据溯源（`EGFR` · NSCLC）
真实调用 `OpenTargets + PubMed + ClinicalTrials.gov + gpt-6.2-sol` 完成（ChEMBL 单源超时已自动隔离并显式标注数据限制）。引用 ID 命中率 **100.0%**、引文覆盖率 **95.2%**、伪造 ID **0**，支持点击任意编号直达官方原网页并一键导出 Markdown 卷宗。

![Completed Dossier & Citation Audit Dashboard](docs/images/ui_dossier_audit.png)

### 按获批提纲检索

确认提纲后，PubMed 和 ClinicalTrials.gov 按最多 5 个研究问题生成查询，纳入适应症、关键词和药物模态。首查无结果且查询还能放宽时，单个问题在每个来源最多补查一次，保留靶点、适应症与核心主题。招募主题以文本检索，具体状态以注册记录为准。

工作台和 Markdown 导出显示查询、首查或补查、返回条数及实际纳入的证据 ID，并区分无匹配、查询失败、超时和预算耗尽。任务详情 API 通过 `retrieval_log` 返回同一记录。每个来源在检索阶段最多使用 18 秒。

---

### 逐条论断的原文证据核查

报告按事实陈述逐条核查。核查模型只接收该论断引用记录中的来源内容，包括可取得的 PubMed 摘要段落、临床注册文本以及数据库原始字段。核查结果区分「支持」「冲突」「证据不足」和「未能核查」。每个支持或冲突判定都须提供可在对应来源片段中精确匹配的连续引文。

工作台和导出显示报告行、论断、证据编号、摘录及来源。修订一次后仍有未解决项的任务进入待复核。模型判定用于辅助人工阅读来源，核查范围限于本次已取得的证据，并受片段与请求预算约束。历史报告保留当时的核查结果。

---

## 架构与 LangGraph 状态机

```mermaid
flowchart LR
    U[研究者 / Web 工作台] -->|POST /api/jobs| API[FastAPI 控制面]
    API --> G1[1. resolve_target<br/>OpenTargets GraphQL]
    G1 --> G2[2. planner_agent<br/>LLM 生成 JSON 提纲]
    G2 --> G3{{3. human_review<br/>LangGraph interrupt}}
    G3 -->|POST /approve<br/>Command resume| G4[4. evidence_fanout<br/>四源异步并发检索]
    G4 --> OT[OpenTargets v4]
    G4 --> CH[ChEMBL nM 折算]
    G4 --> PM[PubMed XML]
    G4 --> CT[ClinicalTrials.gov v2]
    OT & CH & PM & CT --> G5[5. synthesis_agent<br/>严格引用报告合成]
    G5 --> G6[6. critic_auditor<br/>确定性 ID 与论断核查]
    G6 -->|发现伪造 ID 或无据论断| G7[7. revision_agent<br/>自动修复重写]
    G7 --> G6
    G6 -->|核查通过 / 达重试上限| DB[(PostgreSQL 16 + Redis 7)]
```

| 状态机节点 | 职责说明 | 关键工程设计 |
| --- | --- | --- |
| `resolve_target` | 别名映射（如 `CLDN18.2→CLDN18`、`HER2→ERBB2`）并解析 OpenTargets 靶点画像 | 适配 OpenTargets GraphQL v4 `drugAndClinicalCandidates` 字段，按临床阶段排序 |
| `planner_agent` | 结合靶点成药性/已知药物/安全风险生成结构化调研提纲 | 强制 JSON 解析兜底，支持任意 OpenAI 兼容接口 |
| `human_review` | **HITL 人工审阅暂停点** | 基于 LangGraph 原生 `interrupt()` / `Command(resume=...)` 断点续跑 |
| `evidence_fanout` | 并发拉取 OpenTargets、ChEMBL、PubMed、ClinicalTrials.gov | `asyncio.gather` + 单源 **18s** 超时隔离 + 仅合并相同证据记录，保留同分子的不同活性测量 |
| `synthesis_agent` | 基于证据目录合成 6 章节 Markdown 尽调简报 | 严格约束仅允许引用目录内 ID，数据源缺失须显式声明限制 |
| `critic_auditor` | 核对引用 ID、引文覆盖率、试验字段及逐条论断 | 核查模型判定原文支持关系，程序验证引文来自对应来源 |
| `revision_agent` | 根据引用错误、来源证据不足和事实冲突修订报告 | 最多触发 1 轮靶向修复并回到 `critic_auditor` 复检 |

---

## 评测结果（真实复现）

通过 `eval/run_eval.py` 实测（覆盖 [`eval/targets_20.json`](eval/targets_20.json) 20 个常见肿瘤/免疫靶点）：

| 评测模式 | 靶点数 | Ensembl 精确匹配 | 核查通过率 | 引用 ID 命中率 | 引文覆盖率 | 伪造 ID 泄漏 | 自修复触发 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **离线 20 靶点 + 对抗伪造测试** | 20 | — | **20/20** | **100.0%** | **100.0%** | **0** | 5 / 5（100% 拦截并修复） |
| **历史实网评测 + 真实 LLM**（`EGFR` / `KRAS` / `ERBB2`） | 3 | **3/3** | **3/3** | **100.0%** | **96.6%**（0.9658） | **0** | 0（初稿即达标） |

历史实网指标使用当时的列表条目覆盖率规则。当前版本也统计符合规则的正文行和表格数据行。ID 命中率和引文覆盖率均为引用结构指标。

*实网评测备注：平均每靶点聚合 **16.0** 条唯一证据，总计消耗 **17,889** tokens、总耗时 **278.15s**（约 92.7s/靶点）。测试网络下 EBI ChEMBL REST 出现间歇超时，被单源 18s 超时保护隔离降级（`source_errors: {"chembl": "TimeoutError"}`），未阻塞其余三源检索与报告生成，且报告中如实披露了数据源限制。*

---

## 快速启动

### 方式一：Docker Compose（推荐，含 PostgreSQL 16 + Redis 7）
```bash
git clone https://github.com/zhyzhaogit/biotarget-deepresearch.git
cd biotarget-deepresearch
cp .env.example .env
# 在 .env 中填入 LLM_API_KEY、LLM_BASE_URL 与 LLM_MODEL
docker compose up --build
# 浏览器打开 http://127.0.0.1:18100
```

### 方式二：本地 `uv` 环境（Python 3.12，无 Docker 亦可运行）
```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
# 在 .env 中填入 LLM_API_KEY、LLM_BASE_URL 与 LLM_MODEL

# Windows PowerShell
.\.venv\Scripts\uvicorn.exe biotarget.main:app --host 127.0.0.1 --port 18100

# macOS / Linux
.venv/bin/uvicorn biotarget.main:app --host 127.0.0.1 --port 18100
```

### 环境变量说明（`.env`）

| 变量名 | 必填 | 默认值 | 说明 |
| --- | :---: | --- | --- |
| `LLM_API_KEY` | ✅ | — | 任意 OpenAI 兼容接口密钥（OpenAI / DeepSeek / 硅基流动 / 百炼 / OpenRouter 等） |
| `LLM_BASE_URL` | ✅ | `https://api.deepseek.com/v1` | API 基础地址（需含 `/v1`） |
| `LLM_MODEL` | ✅ | `deepseek-chat` | 模型名称 |
| `LLM_TEMPERATURE` | 可选 | 留空（使用模型默认） | 控制输出随机性（如 `0.1`）；若推理模型拒绝该参数，客户端会自动省略重试 |
| `LLM_TIMEOUT_SECONDS` | 可选 | `90` | 单次 LLM 请求超时秒数 |
| `DATABASE_URL` | 可选 | `sqlite:///./data/biotarget.db` | Docker 下为 `postgresql+psycopg://...`；PG 不可达时自动降级本地 SQLite |
| `REDIS_URL` | 可选 | 留空 | Docker 下为 `redis://redis:6379/0`；不可达时自动降级内存事件队列 |
| `NCBI_EMAIL` / `NCBI_API_KEY` | 可选 | 留空 | PubMed 礼貌标识，不填也能正常查询（填写可获更高速率限额） |

### 运行检查、单测与评测
```bash
ruff check src tests eval
pytest tests -v
python eval/run_eval.py --mode offline
python eval/run_eval.py --mode live --limit 3
```

---

## REST & SSE API 参考

| 方法与路径 | 功能说明 |
| --- | --- |
| `GET /` | 单页交互式科学深研工作台（支持 `?job=<job_id>` 直达任务） |
| `GET /api/health` | 返回服务状态、当前 DB 后端（`postgresql` / `sqlite`）、事件队列后端及 LLM 配置状态 |
| `POST /api/jobs` | 创建靶点调研任务；`auto_approve=false` 时在 `human_review` 节点暂停并返回 `awaiting_approval` |
| `POST /api/jobs/{job_id}/approve` | 提交人工修订后的提纲（适应症/问题/模态/备注），恢复 LangGraph 执行并返回终稿与核查结果 |
| `GET /api/jobs` / `GET /api/jobs/{job_id}` | 查询历史任务列表或单个任务完整证据、报告、核查指标与事件日志 |
| `GET /api/jobs/{job_id}/events` | SSE 实时推送任务执行阶段事件 |
| `GET /api/jobs/{job_id}/export` | 下载带证据附录和来源统计的 Markdown 终稿。待复核或未完成时返回 `409` |

最小化 `curl` 示例（两步 HITL 流程）：
```bash
# 1. 创建任务（暂停在人工审核节点）
curl -X POST http://127.0.0.1:18100/api/jobs \
  -H "Content-Type: application/json" \
  -d '{"target_symbol":"EGFR","indication":"non-small cell lung cancer","auto_approve":false}'

# 2. 审核确认并恢复执行（将 <job_id> 替换为上一步返回值）
curl -X POST http://127.0.0.1:18100/api/jobs/<job_id>/approve \
  -H "Content-Type: application/json" \
  -d '{"focus_indications":["non-small cell lung cancer"],"reviewer_notes":"重点关注三代 TKI 耐药与双抗/ADC 差异化"}'
```

---

## 目录结构

```text
biotarget-deepresearch/
├── src/biotarget/
│   ├── connectors/            # 四源并发连接器与容错聚合
│   │   ├── opentargets.py     # GraphQL v4 靶点画像、成药性、药物候选与安全风险
│   │   ├── chembl.py          # REST 目标检索与 IC50/Ki 统一 nM 折算
│   │   ├── pubmed.py          # NCBI E-utilities XML 解析
│   │   ├── clinicaltrials.py  # ClinicalTrials.gov API v2
│   │   ├── http_client.py     # certifi SSL 上下文与重试封装
│   │   ├── search_plan.py     # 从获批问题构建 PubMed 和临床试验查询
│   │   └── aggregator.py      # asyncio.gather 并发扇出 + 18s 超时隔离 + 去重
│   ├── ui/index.html          # 单页深研工作台（含表格/引用徽章渲染与 ?job= 直达）
│   ├── graph.py               # LangGraph StateGraph（HITL 中断/恢复 + 核查修复环）
│   ├── auditor.py             # 确定性引用 ID 与论断覆盖率核查器
│   ├── llm.py                 # OpenAI 兼容异步客户端（temperature 自适应重试）
│   ├── storage.py             # SQLAlchemy 2.0（PostgreSQL/SQLite）+ Redis 事件队列
│   ├── api.py / main.py       # FastAPI REST & SSE 接口与 ASGI 入口
│   ├── config.py / schemas.py # Pydantic v2 配置与领域模型
├── eval/
│   ├── targets_20.json        # 20 个肿瘤/免疫评估靶点基线集
│   └── run_eval.py            # 离线对抗评测 & 实网端到端评测脚本
├── tests/                     # 连接器解析、核查器与 HITL 状态机单测/集成测试
├── docs/
│   ├── PRD_biotarget_deepresearch.md
│   └── images/                # 实景运行截图
├── examples/
│   └── sample_egfr_dossier.md # 实网生成的 EGFR 调研简报样本
├── Dockerfile / docker-compose.yml
├── .github/workflows/ci.yml   # GitHub Actions: Ruff + Pytest + 20 靶点离线评测
├── LICENSE
├── README.md                  # 简体中文说明（当前）
└── README.en.md               # English README
```

---

## 数据来源说明与开源协议

- **OpenTargets Platform**：[`https://platform-docs.opentargets.org/licence`](https://platform-docs.opentargets.org/licence)（GraphQL v4 API）
- **ChEMBL Database**：[`https://chembl.gitbook.io/chembl-interface-documentation/about`](https://chembl.gitbook.io/chembl-interface-documentation/about)（REST API，生物活性统一折算为 nM）
- **PubMed**：NCBI E-utilities（`esearch` / `efetch`）
- **ClinicalTrials.gov**：API v2

本项目基于 [MIT License](LICENSE) 开源。

# BioTarget DeepResearch Dossier: EGFR

- **Ensembl ID**: `ENSG00000146648`
- **Indication**: non-small cell lung cancer
- **Evidence Count**: 15 (OpenTargets / ChEMBL / PubMed / ClinicalTrials.gov)
- **Citation Precision**: 100.0% | **Claim Grounding**: 95.2% | **Self-Repair Passes**: 0

---

## 1. Executive Summary

- **靶点判断：EGFR 的成药性明确，但不同适应症的证据不能互换。** Open Targets 将非小细胞肺癌（NSCLC，关联分数 0.85）、肺腺癌（0.774）和头颈部鳞状细胞癌（HNSCC，0.725）列为高关联疾病，并记录了获批小分子和抗体。关联分数不是疗效指标，也不能替代药物、治疗线次和人群层面的临床证据。[ENSG00000146648]
- **肺癌：现有目录不能判定 lazertinib 与 afatinib 方案孰优。** 缺少在相同 EGFR 突变亚型、治疗线次及基线中枢神经系统（CNS）状态下可比的无进展生存期（PFS）、颅内活性和耐受性数据。第三代 EGFR 抑制剂进展后，目录也没有按耐药机制分层、可用于选择继续 EGFR 抑制或联合治疗的疗效结果。[CHEMBL4558324] [CHEMBL2105712] [PMID:28017789] [NCT02609776] [NCT07100080]
- **头颈癌与安全性：优先补齐患者选择标准和毒性所致剂量调整率。** Cetuximab sarotalocan 的目录条目支持其作为 HNSCC 相关模式纳入评估，但未提供复发 HNSCC 的患者筛选标准或地区准入条件；现有安全性资料也不能量化皮疹、腹泻或转氨酶升高导致的暂停、减量或停药比例。[CHEMBL4298088] [ENSG00000146648]

## 2. Target Biology & Tractability

- **成药性：** EGFR 为蛋白编码靶点。Open Targets 记录了含配体结构、高质量配体、高质量结合口袋，以及小分子和抗体的获批先例，为两类药物模式提供成药性依据。[ENSG00000146648]
- **肺腺癌分层：** EGFR exon 19 deletion 与 L858R 均预测对 EGFR TKI 的敏感性，但两组结局可能不同。罕见突变包括点突变、缺失、插入和重复，不宜作为单一队列与经典突变合并比较。方案评估至少应按具体变体和治疗线次分层，并区分单药与联合治疗。[PMID:31562956] [PMID:28017789] [NCT02609776]
- **第三代 EGFR TKI 进展后：** 建议将复检结果分为三类：有证据支持残余 EGFR 依赖、提示旁路驱动、或提示组织学转化。第一类用于评估继续 EGFR 抑制的依据；第二类用于评估 EGFR 与旁路联合抑制的依据；第三类应先确认组织学，不能默认仍适用原肺腺癌治疗路径。这是尽调分层框架，不是已验证的用药规则：目录没有提供足以将具体分子谱分配至治疗方案的结果。[PMID:40486879] [PMID:25846096] [NCT02609776] [NCT07100080]

## 3. Small Molecule / Modality & Competitive Landscape

- **小分子 EGFR TKI：** Open Targets 药物条目将 lazertinib、lazertinib mesylate 和 afatinib dimaleate 标记为 `APPROVAL`，并列出 NSCLC 相关适应症。Lazertinib 与其 mesylate 条目不应计为两个独立竞品；这些标签也不能替代对具体地区、突变、线次及用药组合的监管核验。[CHEMBL4558324] [CHEMBL6068478] [CHEMBL2105712]
- **Lazertinib vs. afatinib：** 未见可用于匹配比较的 PFS 中位数或风险比、颅内缓解或 CNS 进展数据，也未见按方案和不良事件拆分的剂量调整率。建议分别比较 exon 19 deletion、L858R 和各可评估罕见变体，在同一线次内匹配既往治疗和基线脑转移状态；不得把 amivantamab＋lazertinib 的疗效或毒性归因于 lazertinib 单药。[CHEMBL4558324] [CHEMBL2105712] [PMID:28017789] [NCT02609776] [NCT05498428]
- **EGFR 抗体：** Open Targets 支持 EGFR 抗体模式的成药性；目录内的 amivantamab 是 EGFR/cMet 双特异性抗体，为肺癌联合策略提供研发参照，但不能作为 cetuximab 治疗复发 HNSCC 的替代证据。目录没有提供 cetuximab 方案在该人群中的独立疗效或患者选择数据。[ENSG00000146648] [NCT02609776] [CHEMBL4298088]
- **EGFR 靶向抗体–光吸收剂偶联物：** Cetuximab sarotalocan 是本次光免疫治疗评估对象；Open Targets 将其归类为 `Antibody drug conjugate`，列出头颈癌和 HNSCC，并标记为 `APPROVAL`。复发 HNSCC 尽调应分别核验：cetuximab 方案的既往治疗、体能状态和方案耐受性要求；光免疫治疗的病灶部位与照光可达性、局部与远处病灶负荷，以及当地标签与中心能力。目录不支持把这些核验维度当作已验证的获益预测因素或正式入选标准。[CHEMBL4298088] [ENSG00000146648]
- **数据源限制：** 独立 ChEMBL 查询返回 `TimeoutError`，未取得可核验记录。本文使用的 CHEMBL 编号来自目录所载的 Open Targets 药物条目，仅用于引用这些条目，不代表已完成 ChEMBL 复核或获得完整竞品清单。[CHEMBL4558324] [CHEMBL2105712] [CHEMBL4298088]

## 4. Clinical Trial Snapshot

- **Amivantamab 剂量探索与联合研究｜Phase 1，`ACTIVE_NOT_RECRUITING`：** 晚期 NSCLC 研究，干预包括 amivantamab、lazertinib 和 carboplatin。目录未提供按治疗臂、耐药谱或 CNS 状态分层的结果，不能用于与 afatinib 对比。[NCT02609776]
- **Amivantamab 晚期实体瘤研究｜Phase 2，`RECRUITING`：** 纳入包括 EGFR-mutant NSCLC 在内的晚期或转移性实体瘤，干预列表包括 amivantamab、lazertinib、carboplatin 和 pemetrexed。所给摘要未提供分臂疗效或毒性所致剂量调整数据。[NCT05498428]
- **IZABRIGHT-Lung01｜Phase 2/3，`RECRUITING`：** 面向 EGFR TKI 治疗失败后的 EGFR-mutant NSCLC；研究标题比较 izalontamab brengitecan 与含铂化疗（加或不加 amivantamab）。该研究是进展后竞争格局的一部分，但摘要未提供结果，也不能判定哪些第三代 TKI 耐药谱应继续接受 EGFR 抑制。[NCT07100080]
- **其他研究与覆盖缺口：** LK101 的 Phase 2 研究在目录中为 `NOT_YET_RECRUITING`，所列干预并未将其定位为 EGFR 靶向方案对照。临床试验目录未提供 lazertinib 与 afatinib 的直接比较，也未提供复发 HNSCC 中 cetuximab 或 cetuximab sarotalocan 的试验记录；这是本次资料的覆盖缺口，不代表相关试验不存在。[NCT08003970] [NCT02609776] [NCT05498428] [NCT07100080] [CHEMBL4298088]

## 5. Key Literature Insights

- **突变亚型是疗效比较的关键变量。** 两篇综述分别强调经典与罕见 EGFR 变体的异质性，以及 exon 19 deletion 相较 L858R 可能具有更好的结局。若两项研究的变体构成不同，未经匹配的总体 PFS 不能解释为药物差异。[PMID:31562956] [PMID:28017789]
- **旁路信号与组织学转化应分开评估。** 多组学综述为考察 EGFR 通路以外的变化提供背景，NSCLC 向 SCLC 转化的综述则支持在尽调中单列组织学转化。两篇摘要均未给出第三代 EGFR TKI 进展后、按具体耐药机制匹配治疗的比较结果。[PMID:40486879] [PMID:25846096]
- **肺癌文献不能外推至复发 HNSCC 的患者选择。** 目录中的突变与转化文献聚焦肺癌；cetuximab sarotalocan 条目仅提供药物层面的适应症和状态信息。现有资料不足以确定 cetuximab 方案或光免疫治疗的获益人群，也不足以比较两者。[PMID:28017789] [PMID:25846096] [CHEMBL4298088]

## 6. Risks, Safety Liabilities & Recommended Next Steps

- **安全性：已有信号，剂量影响尚不可量化。** Open Targets 列出腹泻、ALT 升高、AST 升高和肝毒性，但未提供方案级发生率。对皮疹、腹泻及 ALT/AST 升高，目录均缺少按药物、联合方案和事件分别归因的暂停、减量及永久停药比例。不能用总体不良事件率替代这些指标，也不能将未报告解读为零。[ENSG00000146648] [NCT02609776] [NCT05498428] [CHEMBL4298088]
- **优先级 1｜建立肺癌匹配证据表。** 按具体变体、治疗线次、既往 EGFR TKI、单药或联合、基线脑转移及既往 CNS 局部治疗提取数据。并列记录 PFS、颅内客观缓解和 CNS 进展的定义、分母及随访；若关键人群或终点不匹配，仅作描述，不做优劣排序。[PMID:31562956] [PMID:28017789] [CHEMBL4558324] [CHEMBL2105712] [NCT02609776]
- **优先级 2｜建立进展后“耐药机制—方案—结局”矩阵。** 将进展时的分子检测和复检组织学，与后续方案及结局逐例或按队列对齐

---

## Verified Evidence Appendix

- **[ENSG00000146648]** (opentargets) [OpenTargets Profile: EGFR (epidermal growth factor receptor)](https://platform.opentargets.org/target/ENSG00000146648)
- **[CHEMBL4298088]** (opentargets) [Known Drug: CETUXIMAB SAROTALOCAN (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL4298088)
- **[CHEMBL3545311]** (opentargets) [Known Drug: BRIGATINIB (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL3545311)
- **[CHEMBL4558324]** (opentargets) [Known Drug: LAZERTINIB (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL4558324)
- **[CHEMBL2105712]** (opentargets) [Known Drug: AFATINIB DIMALEATE (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL2105712)
- **[CHEMBL6068478]** (opentargets) [Known Drug: LAZERTINIB MESYLATE (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL6068478)
- **[CHEMBL3545308]** (opentargets) [Known Drug: ROCILETINIB (Phase APPROVAL)](https://platform.opentargets.org/drug/CHEMBL3545308)
- **[PMID:31562956]** (pubmed) [Rare epidermal growth factor receptor (EGFR) mutations in non-small cell lung cancer.](https://pubmed.ncbi.nlm.nih.gov/31562956/)
- **[PMID:40486879]** (pubmed) [Multimodal omics analysis of the EGFR signaling pathway in non-small cell lung cancer and emerging therapeutic strategies.](https://pubmed.ncbi.nlm.nih.gov/40486879/)
- **[PMID:28017789]** (pubmed) [Driven by Mutations: The Predictive Value of Mutation Subtype in EGFR-Mutated Non-Small Cell Lung Cancer.](https://pubmed.ncbi.nlm.nih.gov/28017789/)
- **[PMID:25846096]** (pubmed) [Transformation from non-small-cell lung cancer to small-cell lung cancer: molecular drivers and cells of origin.](https://pubmed.ncbi.nlm.nih.gov/25846096/)
- **[NCT07100080]** (clinicaltrials) [Study of Izalontamab Brengitecan (BMS-986507) Versus Platinum-based Chemotherapy With or Without Amivantamab for EGFR-mutated Non-small Cell Lung Cancer After Failure of EGFR TKI Therapy (IZABRIGHT-Lung01)](https://clinicaltrials.gov/study/NCT07100080)
- **[NCT08003970]** (clinicaltrials) [Efficacy and Safety of LK101 Injection in Advanced Solid Tumors](https://clinicaltrials.gov/study/NCT08003970)
- **[NCT02609776]** (clinicaltrials) [Study of Amivantamab, a Human Bispecific EGFR and cMet Antibody, in Participants With Advanced Non-Small Cell Lung Cancer](https://clinicaltrials.gov/study/NCT02609776)
- **[NCT05498428]** (clinicaltrials) [A Study of Amivantamab in Participants With Advanced or Metastatic Solid Tumors Including Epidermal Growth Factor Receptor (EGFR)-Mutated Non-Small Cell Lung Cancer](https://clinicaltrials.gov/study/NCT05498428)
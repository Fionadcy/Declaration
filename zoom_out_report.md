# Goldfish Review Report

**Target:** `docs/designs/人才补贴申报材料预审系统.md`（全文 1-802 行）

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-zoom-out` | completed |
| `egm-inventive-catalyst` | completed |

## Prioritized Findings (Blockers -> Major -> Nits)

### 范围 B 仍然约为 3-5 天可交付量的 2-3 倍 — Severity: Blocker

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `## Technical Plan (Architecture)`、`## Detailed Implementation Plan`
* **Finding:** 范围 B 只砍掉了 Redis、MinIO、前端构建和字段级增量，但仍有约 61 个文件/模块、14 张表、6 类意图、一等公民的 PlanSpec（计划器 + 校验器 + 哈希）、记忆子系统、VLM 兜底、advisory LLM 规则、文档级增量、SSE 事件总线、JWT/掩码/解密审计、三模式录制回放。按有测试的实现估算约 5-5.5 人日，不是 3-5 天能做完并演示的程度。
* **Why it matters:** 最大风险不是"功能少"，而是"每块都半成品"，面试官一问细节就穿帮——这正是概念简报第 1 条警告的失败模式。
* **Recommendation:** 冻结一个约 30 个文件、约 8 张表的可走通核心：配置、用户/申报单/材料/字段/疑点/裁决/任务，DeepSeek + 阿里云 OCR 适配器，解析 + 抽取，一个规则引擎（L1-L4 + 一致性），疑点归集，一张 LangGraph 流，FastAPI + Jinja 工作台，种子数据。PlanSpec 一等公民化、记忆、VLM、advisory 规则、审计/解密 UI 全部标为 stretch，并写出每天的砍点。

### 证据图片绕过字段掩码 — Severity: Blocker

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `### 13. Web 工作台`、`### 15. 安全与隐私`、`### 12. API`
* **Finding:** 掩码只作用于 JSON 响应。`GET /api/doubts/{id}/evidence/{index}` 返回的是整页渲染图或裁剪图，图中包含完整身份证号、银行卡号；点开疑点证据时，敏感信息在没有任何解密审计的情况下被直接展示。字段级 reveal 的门槛被图片路径绕过。
* **Recommendation:** 默认返回"已脱敏页面"：按 OCR 块匹配 PII 正则，在渲染图上覆盖遮挡；原文裁剪图只能通过同一个受审计的 reveal 动作获取，审计记录带 `doubt_id` 和页码。两个产物按哈希缓存。代价是每页存储约翻倍、脱敏误判需要正则白名单/黑名单。

### "无证据不出疑点"与 VLM 无坐标相矛盾 — Severity: Blocker

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `## Goals` 第 2 条、`### 8. 多模态解析链` 第 3 条、`### 16. 关键用户旅程`
* **Finding:** 设计承诺"没有证据的疑点不得进入列表""每条疑点都能高亮到具体位置"，但 VLM 兜底的字段 `bbox=null`，只能保存裁剪图。低保真扫描件恰恰是演示缺陷之一，于是最需要证据的路径没有坐标，"抽取证据缺失"疑点本身也无法高亮。
* **Recommendation:** 在 `Evidence` 上引入 `anchor_precision: bbox > crop > page > document` 梯度；VLM 证据至少带 `crop` 与页码，UI 按实际精度高亮并显示精度标签；验收测试按 `source_type` 断言精度。另一种更小的选择是直接砍掉 VLM（Zoom Out 也建议砍）。

### PlanSpec 与 LangGraph 边重复，形成第二个控制面 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 6. 主智能体`、`### 5. 图结构`
* **Finding:** PlanSpec.steps 重新列出了图边已经强制的每个阶段；图实际只消费 `doc_ids` 和短路标记，校验器只是在重复断言固定边，`plan_hash` 哈希的是一个近乎固定的模板。两份步骤清单必须永久同步，而"主智能体真正决定什么"仍然含糊。
* **Recommendation:** 把 PlanSpec 缩成 `{intent, template_id, parse_doc_ids, short_circuit}`，只哈希这个元组；可见的步骤时间线从图 trace 事件派生，删掉顺序校验。图就是 schema。

### 六类意图不成比例 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 6. 主智能体`
* **Finding:** `QUERY_DOUBTS`、`EXPLAIN_DOUBT`、`GET_STATUS` 语义重叠；只有 `EXPLAIN_DOUBT` 出现在任何 CUJ 里。为了两个用户动作维护六类分类器、置信度阈值和关键词兜底不划算。
* **Recommendation:** 收敛到 3 类：`REVIEW`（新审/复审/替换由材料状态推断）、`ASK`（查询与解释合并）、可选 `STATUS`。仍然能展示意图识别。

### VLM 兜底是投机性复杂度和最高风险外部依赖 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 8. 多模态解析链`、`### 14. 可靠性与可观测性`
* **Finding:** VLM 只在低质页触发，返回坐标为空，字段又被强制人工确认；L2 规则本来就会把低质页变成疑点并要求重新上传。为了一个不被信任的输出，引入了第三个供应商、第三个缓存目录、额外提示词、source_type 和降级矩阵。
* **Recommendation:** v1 移除 VLM，低质页直接由 L2 生成"请重新上传清晰件"的疑点；VLM 作为文档化的后续扩展。若保留，只做非阻塞适配器，绝不进入判定链。

### 14 张表对演示过度规范化 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 11. 数据模型`
* **Finding:** `documents` 与 `materials` 是 1:1，白白多一个 join；`doubt_evidence`、`llm_calls`、`rule_packs.snapshot_json` 都可以是 `doubts`/`tasks` 或文件上的 JSONB。演示用 `create_all` + 重置脚本，每次改表都是重建。
* **Recommendation:** 收敛到约 8 张表：`users`、`applications`、`materials`（含解析缓存列）、`extracted_fields`、`doubts`（含 evidence JSONB）、`review_actions`、`tasks`（含 trace/plan/rule 快照）、`applicant_memory`；审计与 LLM 成本可写日志或并入 tasks。

### 记忆没有可演示的决策锚点 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`（概念简报第 8 条也提出）
* **Affected Scope:** `### 6. 主智能体 / 记忆`、`### 16. 关键用户旅程`
* **Finding:** 记忆有 schema，但没有任何 CUJ 展示它改变了结果。
* **Recommendation:** 只保留一个可见行为：CUJ 2 中第二次申报复用上一单人工确认的单位别名，疑点卡显示"沿用历史别名"；否则降为一张别名表，删掉 `facts_jsonb`。

### 回放键只看 plan_hash 会返回陈旧结果 — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `### 3. 确定性边界`、`### 6. 主智能体`
* **Finding:** 可复现四元组是"规则版本 + 提示词版本 + 输入哈希 + 录制响应"，但 `plan_hash = sha256(plan.steps)` 不包含文档哈希、`prompt_version`、`model_id`。材料字节变了而 `doc_id` 不变，或提示词/模型升级时，plan_hash 不变，回放会返回陈旧结果却标称可复现。
* **Recommendation:** 回放/缓存键使用完整四元组；增加版本清单作为 lockfile，`prompt_version`/`model_id` 不匹配时显式失败，而不是静默命中缓存。

### checkpoint 与 PostgreSQL 谁是权威未定义 — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `### 4. LangGraph State`、`### 11. 数据模型`
* **Finding:** State 里的 parsed_docs/fields/doubts 和 PG 表都写，但没声明权威来源，也没有恢复时的一致性校验。中断期间规则包更新或发生第二次运行，checkpoint 与表会分叉。
* **Recommendation:** PG 是业务真相，checkpoint 只作为运行索引：恢复时按 ID 从 PG 重新水合，校验 `state_version`/`plan_hash`，漂移则拒绝恢复。

### 增量跳过会永久保留失败解析 — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `### 10. 增量复核`
* **Finding:** 跳过条件是"哈希未变"，但一个此前解析失败（`status=failed` / `unparseable`）的文档，哈希也不会变，于是永远不再重试，正确性被"未变更"掩盖。
* **Recommendation:** 跳过键改为 `(sha256, parse_status, parser_version)`；上次状态不是 `ok` 的文档必须重试，持续失败进入有界重试/待人工队列，trace 区分"跳过：未变且成功"与"重试：上次失败"。

### Detailed Implementation 海拔过低 — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `## Detailed Implementation Plan`
* **Finding:** 该节规定了辅助函数、常量、库细节（PBKDF2 迭代次数、200 DPI、sha1 截断、字体名、随机种子、逐文件模块名），把过早决策锁进设计文档。
* **Decision:** 接受为模板要求的实施清单，不改变高层架构；实现阶段以此为 allowlist，但允许在不改变契约的前提下调整常量。属于已记录的取舍。

### 确定性表述略有夸大 — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 3. 确定性边界`
* **Finding:** 规则裁决是确定的；图路径取决于 LLM 意图，抽取字段取决于 LLM 抽取，端到端确定只在"意图固定 + 录制回放"下成立。
* **Recommendation:** 首句改为"规则裁决确定；图路径与抽取字段仅在意图固定 + 录制回放前提下确定"。

### 默认关闭的投机分支应删除 — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `### 6. 主智能体`、`### 9. L1-L4 规则与一致性`
* **Finding:** "可选 ReAct 反思、默认关闭"和 advisory LLM 规则都没有覆盖任何预埋缺陷。
* **Recommendation:** 直接删除 ReAct 分支；把"理由合理性"并入 `explain_doubts`，不单设规则。

### 材料数量表述不一致 — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** `## The Problem`
* **Finding:** 正文写"五份材料之间"，但范围 B 与 CUJ 1 都是 4 类。
* **Recommendation:** 统一改为"四份材料"。

### "多智能体"定位仍有过度宣称 — Severity: Nit

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** `## Overview`
* **Finding:** 工程上已诚实拆成"两个推理点 + 类型化技能"，但对外仍称多智能体应用，缺少一句可经得起追问的定义。
* **Recommendation:** 把 agent 单位定义为"拥有一个决策域及其证据契约的类型化技能"，由归集节点协调；多智能体指多个独立类型化权威，不是自由对话循环。

## 结论

规则引擎作为确定性核心、OCR 坐标为唯一证据源、冲突交人工、不自动裁决，这些方向是成立的；文档级增量也是正确的诚实取舍。但"最小版本"按 3-5 天仍然偏大，且证据图片绕过掩码、VLM 证据无坐标是两个必须在实现前修掉的硬伤。建议在进入 Stage 6 前先做一轮删减与修正。

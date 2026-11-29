# Goldfish Review Report — Stage 7 Critic Review

**Target:** `docs/designs/人才补贴申报材料预审系统.md`（FeatureRange 1-452）

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-structural` | completed |
| `egm-style` | completed |

## Prioritized Findings (Blockers -> Major -> Nits)

### `state_version` 自我否定，且引用了不存在的列 — Severity: 🔴 Blocker

* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `### 4 LangGraph State`、`#### 43 checkpointer.py`
* **Finding:** `state_version = sha256(plan_hash + rule_pack_version + 最大疑点 updated_at)`，但九张表里 `doubts` 没有 `updated_at`；更严重的是，人工裁决会改变疑点状态，从而改变这个哈希，而恢复恰恰发生在裁决之后——校验必然失败，或存储值永远陈旧。文档也没写 `tasks.state_version` 何时写入。
* **Fix:** `state_version = sha256(plan_hash + rule_pack_version + 排序后的材料 sha256 列表)`，在任务开始时写入 `tasks.state_version`，之后不再随人工裁决变化。恢复时只校验这个基线；疑点与裁决以 PG 为准重新水合。

### 单位名归一化会抹平预埋的"股份"差异 — Severity: 🔴 Blocker

* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `### 9`、`#### 18`、`### 16 CUJ 1`
* **Finding:** 归一化会去掉"有限公司/股份有限公司"后缀，而预埋缺陷是"单位名称多了'股份'二字"，两侧会归一成同一个核心名，`X-ORG-001` 不会触发，六类缺陷只剩五类。
* **Fix:** 样例改成核心词不同（例如申请表"江州云帆科技有限公司" vs 社保证明"江州云帆数码科技有限公司"），并在设计里明确：同核后缀差异归一后视为一致，核心词不同仍冲突。

### PlanSpec 的 `dispatch_checks` 节点不存在，`ANSWER_ONLY` 不可达 — Severity: 🔴 Blocker

* **Reviewer Lens:** `egm-structural` / `egm-design`
* **Affected Scope:** `### 5`、`### 6`、`#### 38`
* **Finding:** `template_id` 声称由 `dispatch_checks` 读取，但图里没有这个节点，扇出发生在 `route_after_l2`；`PlanSpec` 只在 REVIEW 分支创建，`ASK/STATUS` 永远走不到，`ANSWER_ONLY` 是不可达枚举值。
* **Fix:** PlanSpec 收敛为三个字段 `{template_id: FULL_AUDIT | INCREMENTAL_AUDIT, parse_doc_ids, short_circuit}`，只在 REVIEW 分支创建；`template_id` 由 `route_after_l2` 读取。删掉 `ANSWER_ONLY` 和 PlanSpec 里的 `intent`。

### 图短路没有读 `plan.short_circuit` — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** `### 5` 图结构
* **Fix:** 边条件改为"L1 有 blocker 且 `plan.short_circuit` → 短路；否则进入 `dispatch_parse`"。

### 缺少独立的 Risks & Mitigations 章节 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** 全文
* **Finding:** feature-spec standard 要求显式列出失败模式、安全、可扩展性限制与缓解；内容散落在可靠性、安全和 Non-Goals 里，没有统一章节，也没有明确的可扩展性上限。
* **Fix:** 在 Technical Plan 后增加 `## Risks & Mitigations`，用表格列出风险、影响、缓解和触发信号。

### `evidence_json` 绕过脱敏与 reveal 审计 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `### 11`、`### 12`、`### 15`
* **Finding:** 冲突证据把"两侧原始证据…原文"存进 `doubts.evidence_json`，列表接口会返回这些原文，身份证号/银行卡号绕过默认脱敏和 reveal 审计。
* **Fix:** `evidence_json` 只存文档、页码、bbox、证据索引和**脱敏后的**原文；未脱敏原文只能通过 reveal 接口读取并写审计。测试断言：普通列表响应不含明文证件号/银行卡/手机号。

### 记忆有三个写者 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `## Overview`、`### 4`、`### 5`、`### 6`
* **Finding:** Overview/§6 说主智能体读写记忆，State 表说 `intake` 写 `memory_snapshot`，图说 `finalize` 写回。单写者不变量被破坏。
* **Fix:** 明确唯一所有权：`intake` 只读加载并写 `memory_snapshot`；主智能体只读；`finalize` 写 `memory_updates` 并持久化到 `applicant_memory`。没有第三个写者。

### `explain_doubts` 没有输出落点 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `### 4`、`### 5`、`### 7`
* **Finding:** `doubts` 的唯一写者是 `aggregate_doubts`，但 `explain_doubts` 必须把解释展示到 UI，没有对应的 State 键。
* **Fix:** 增加 `doubt_explanations` 键，`explain_doubts` 是唯一写者；`finalize` 把它合并进 `doubts.description/suggestion` 或单独持久化，UI 读取解释字段。

### 零疑点与人工复核路径未定义，裁决写入顺序不明 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-design` / `egm-structural`
* **Affected Scope:** `### 5`、`### 12`、`### 16`
* **Finding:** `human_review` 无条件运行，零疑点也要等一次 resume；同时 `/decision` 与 `/resume` 都可能写疑点状态，谁先谁后没写。
* **Fix:** 零疑点直接 `finalize` 为通过；只有存在 blocker/major 或 `needs_human` 时进入 `human_review`。`/decision` 是裁决的唯一写者，先落 `review_actions` 与疑点状态；`/resume` 只读取已提交裁决并恢复图，不重复写。

### 增量跳过键缺少提示词/模型/模式版本 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-design` / `egm-structural`
* **Affected Scope:** `### 10`
* **Finding:** 解析缓存键包含 `prompt_version`/`model_id`，跳过键却只有 `sha256 + parse_status + parser_version`；提示词或模型升级后，未变文档会被永久跳过，新提示词永远不生效。
* **Fix:** 跳过键与缓存键对齐：`(sha256, parse_status, parser_version, prompt_version, model_id, schema_version)`。

### 主智能体与骨架的 `Send` 归属冲突 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Goal 4 vs §6
* **Fix:** Goal 4 改为"主智能体产出计划，骨架执行 `Send` 扇出"；主智能体不直接分发。

### 工作台默认展示"原文" — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** `### 13`
* **Fix:** 右栏默认显示脱敏证据与 bbox，原文标注"需 reveal 并记录审计"。

### 技能数量与图节点不一致 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** `### 7`、`## Alternatives` C
* **Finding:** 一处说"六个技能"，技能表实际 10 项（parse、extract、l1、l2、l3、l4、consistency、aggregate、explain、report）；Overview 只列五类，漏了归集与解释。
* **Fix:** 统一为"十项类型化技能"，并在 Overview 列出解析、抽取、规则、一致性、疑点归集、解释、报告。

### `answer_query` 未定义 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** `### 5`、`### 6`
* **Fix:** 明确定义为只读数据库查询 + 模板化回答，不调用 LLM；因此不增加第三个推理点。

### `/decision` 与 `/resume` 职责重叠 — Severity: 🟡 Major

* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** `### 12`
* **Fix:** 同"零疑点与人工复核路径"：`/decision` 写裁决，`/resume` 只恢复。

### 报告"可选 LLM 润色"未被 LLM 角色清单覆盖 — Severity: 🟢 Nit

* **Reviewer Lens:** `egm-structural`
* **Fix:** v1 报告只用 Jinja 模板，不做 LLM 润色。

### 图缩进把 `l1_completeness` 画进了分支内 — Severity: 🟢 Nit

* **Reviewer Lens:** `egm-structural`
* **Fix:** 统一图缩进，`l1_completeness` 与 `route_after_l1` 同级。

### 回放键未包含温度/解码参数 — Severity: 🟢 Nit

* **Reviewer Lens:** `egm-design`
* **Fix:** 完整键加入 `temperature` 等解码参数；文档写明"温度固定 0"。

### 增量重入无环上限，别名变化不触发重算 — Severity: 🟢 Nit

* **Reviewer Lens:** `egm-design`
* **Fix:** 每任务最多两次增量重入；别名变更时重算受影响单位比对对；样板数据保证同一版本每个 `doc_type` 只有一个活跃材料，稳定 ID 不含 `material_id`。

### 文案问题 — Severity: 🟢 Nit

* **Reviewer Lens:** `egm-style`
* **Finding:** 重复表述"LLM 不改判"、Qwen-VL"后续扩展"重复四处、替代方案里有"翻车""智能感""最不该放的地方"等修辞、"标记补正/要求补正"不统一、阈值占位符 N/M。
* **Fix:** 已按 Style 报告逐条修正：删除重复从句，统一为"需补正（needs_correction）"，阈值改为 0.72/80/30%，限额改为 12 次 LLM、20 页 OCR，替代方案改为可测因果。

## 结论

架构骨架、规则权威、OCR 坐标作为证据主源、文档级增量、VLM 移出 v1 的方向成立。必须在进入 Stage 8 前修掉两个 Blocker（`state_version` 自否定、单位名归一化抹平缺陷），并补齐 PlanSpec 消费点、证据脱敏、记忆单写者、零疑点路径与 Risks 章节。

# Goldfish Review Report — Stage 6 Comprehension Test

**Target:** `docs/designs/人才补贴申报材料预审系统.md`（FeatureRange 1-423，DetailedRange 424-797）

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-comprehension` | completed |

## Verbatim Section Headings (Anchors)

- Feature-spec range: **### 4. LangGraph State**
- Detailed-implementation range: **### 测试与验证计划**

## Paraphrase

文档描述一个人工审核辅助工作台：申报人提交一份申报单和四类附件，系统解析材料、抽取字段、按固定顺序执行 L1 齐全性、L2 图像质量、L3 格式、L4 资格与跨材料一致性校验，把问题汇总成分级疑点，审核员在工作台按页码/bbox 证据逐条裁决。

架构上，LangGraph 是唯一控制流所有者。一个"主智能体"节点只做三件事：把输入分类为 `REVIEW`/`ASK`/`STATUS`，产出四字段 `PlanSpec`，加载/写回申请人记忆；它不执行技能。技能用统一 Task/Result 信封交互。规则引擎是权威；LLM 输出只有两个真实推理点（意图与计划、疑点解释），只能解释或建议，不能改变裁决；抽取字段必须引用原文。共享 State 轻量、只做列表合并；PostgreSQL 是业务真相，checkpoint 只是索引，HITL 恢复时从 PG 重新水合。v1 保持九张表，明确排除 VLM 兜底、ReAct、advisory 规则和四张额外表。外部 LLM/OCR 调用走 `live/replay/auto` 适配器。增量复核是文档级哈希 diff；六个预埋演示缺陷必须被检出。

## Findings

### 🔴 Blocker — 入口路由无法按图执行

* **Location:** `### 5. 图结构`、`### 4. LangGraph State`、`### 6. 主智能体`、`#### 37/40`
* **Finding:** 图的第一条分边是 `intake` 按 `意图 = ASK/STATUS` 与 `REVIEW` 分流，但 State 表说 `intent` 由 `supervisor_intent` 写入，而它只存在于 REVIEW 分支内部。需要分支的节点拿不到它要分支的意图。另外，`STATUS` 声称"确定性、不调用 LLM"，却和 `ASK` 共用同一个前置分支，分类器又调用 DeepSeek，读者无法确定 STATUS 如何绕开 LLM。`route_after_intent` 在 `#### 41` 列出，却不在图里。
* **Fix:** 在 `intake` 之后、分支之前增加显式 `classify_intent` 节点，由它写 `intent`；STATUS 用关键词规则先判定，只有非 STATUS 才调用 DeepSeek。图里补上 `route_after_intent`。

### 🟡 Major — 两套互相矛盾的 plan_hash 定义

* **Location:** `### 6. 主智能体`、`#### 38 planner.py`
* **Finding:** 第 6 节说 `plan_hash = sha256(PlanSpec + rule_pack + prompt + model + doc hashes)`；`#### 38` 却说 `plan_hash = sha256(plan.steps)`，并引用技能目录、合法顺序和"最多 8 步"，但 PlanSpec 已经没有 `steps`。实现者不知道到底哈希什么。
* **Fix:** 只保留一个定义：`plan_hash = sha256(canonical_json({PlanSpec, rule_pack_version, prompt_version, model_id, doc_hashes}))`。删掉 `plan.steps`、技能目录、合法顺序和 8 步上限。

### 🟡 Major — advisory 同时被写进 v1 和排除出 v1

* **Location:** `### 3. 确定性边界`、`#### 32 evaluators.py`、`### 9`、`#### 30`、`#### 428`
* **Finding:** 第 3 节的 LLM 角色 3 包含"一条 advisory 合理性规则/意见"；`#### 32` 列出 `llm_advisory_reason` 求值器。但第 9 节、`#### 30` 和第 428 行明确说 advisory 不在 v1。读者无法判断。
* **Fix:** 从第 3 节和求值器列表中删除 advisory；v1 的 L4 全部确定性。若保留，必须作为明确的 `[stretch]` 单列，不能混在 v1 描述里。

### 🟡 Major — 六个预埋缺陷没有映射到规则 ID，"6 组疑点"不稳定

* **Location:** `#### 18 generate_materials.py`、`#### 30 rules`、`#### 17 scenarios.yaml`、`### 8.4`、`#### 33`
* **Finding:** 文档列出六类缺陷，也声称规则"必须覆盖"，但没有缺陷 → 规则 ID 的映射表；`scenarios.yaml` 示例只写了 `L3-ID-001, L4-SS-001, CONSISTENCY-NAME, ...`。同时，`anchor_precision=page` 会产生"证据精度不足"疑点，`rule_error` 会产生疑点，L2 每页也可能产生疑点，总数完全可能超过 6，与"30 秒内出现 6 组疑点""检出 6 类"冲突。
* **Fix:** 增加缺陷 → `rule_id` → 期望疑点表，并把验收口径改为"六类预埋缺陷各至少命中一条；疑点总数可以多于 6"。

### 🟡 Major — "PG 权威、checkpoint 索引"的恢复顺序未定义

* **Location:** `### 4. 权威来源`、`#### 43 checkpointer.py`
* **Finding:** 第 4 节说恢复时按 ID 从 PG 重新水合并校验 `plan_hash`、`state_version`；`#### 43` 说从同一 thread_id 的 checkpoint 恢复。两者如何组合（先读 checkpoint 再覆盖业务键？按哪个 ID？）没写。`state_version` 只在这一句出现，State 表、存储和校验器里都没有。
* **Fix:** 明确恢复序列：读 checkpoint → 读 Task 的 `state_version`/`plan_hash` → 按 `application_id + version` 从 PG 重新水合解析/字段/疑点 → 校验一致 → 覆盖 State 中的业务键 → 恢复。`state_version` 定义为 `sha256(plan_hash + rule_pack_version + 最大疑点 updated_at)`，存于 `tasks.state_version`。

### 🟡 Major — 人工裁决与最终结论的优先级未定义

* **Location:** `#### 40 finalize.py`、`#### 46 report_service.py`
* **Finding:** finalize 与报告服务只按"是否存在 blocker"推导结论（有 blocker → 需补正），而 Non-Goals 承诺不自动裁决，冲突又是 `needs_human`。没有说明审核员"接受"一个 blocker 后结论是否翻转，`human_decisions` 如何进入 finalize。
* **Fix:** 定义优先级：系统先算 `system_verdict`；人工裁决覆盖它——所有 blocker 被 `accepted`（确认成立）且无 `needs_correction` → 需补正；所有 blocker 被 `dismissed`（确认不是问题）且无 `needs_correction` → 通过并标注"人工覆盖"；任一 `needs_correction` → 需补正；系统永不产生"驳回"。

### 🟡 Major — 疑点状态词表从未枚举

* **Location:** `### 4`、`### 16`、`#### 40`
* **Finding:** "状态"同时指任务状态、`doubts.status`、`needs_human`、`new/persisted/resolved`、以及动作"接受/驳回/需补正"，没有 `doubts.status` 或 `source` 的枚举，读者无法构建状态机。
* **Fix:** 增加一张状态表：`doubts.status ∈ {open, needs_human, accepted, dismissed, needs_correction, resolved}`；`source ∈ {rule, consistency, system}`；任务状态 `queued/running/awaiting_human/needs_correction/pass/failed`。

### 🟡 Major — PlanSpec 的 template_id / short_circuit 看起来是惰性字段

* **Location:** `### 5`、`### 6`、`#### 38`
* **Finding:** 图按 `route_after_l1`/`route_after_l2` 的实际 blocker 结果路由，而不是 `plan.short_circuit`；`template_id` 从未显示被读取；"增量 vs 全量"用"增量只把 doc_ids 设为变更文档"循环定义。
* **Fix:** 明确消费点：`intent` 决定入口分支；`template_id` 决定是否执行完整 L1-L4+一致性，以及 `dispatch_checks` 是否限制一致性比对对；`parse_doc_ids` 进入 `Send`；`short_circuit` 被 `route_after_l1` 读取（`plan.short_circuit and has_blocker`）。为每个字段写一行"谁读它"。

### 🟢 Nit — `anchor_precision=crop` 在 UI 里没有定义

* **Location:** `### 13`、`### 2`
* **Finding:** 梯度里有 `crop`，但只解释了 `page`/`document` 的文案，没有说明何时产生 `crop`、UI 如何高亮。
* **Fix:** 定义：`bbox` 精确框；`crop` 有字段/页区域裁剪图但没有精确框，UI 显示裁剪图并标注"局部定位"；`page` 整页定位；`document` 无页码，只到文档级。

### 🟢 Nit — 记忆别名与"不得提供规则判定值"的张力

* **Location:** `### 6 记忆`
* **Finding:** 别名允许驱动归一化；若别名把两个不同单位名归一为相同，跨材料冲突会消失，这是结果层面的影响，与"记忆不得直接提供规则判定值"有轻微张力。
* **Fix:** 明确允许别名消除冲突，但必须满足：别名由人工确认、记录 `normalized_by=memory_alias` 和来源单号、在疑点页展示；未确认别名不得参与归一化。

## 清晰的部分

`### 12 API`、`### 11 数据模型`（九张表与 `#### 8`、Non-Goal 10 一致）、Non-Goal 9 的 VLM 排除，均自洽。

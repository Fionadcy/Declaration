# 人才补贴申报材料预审系统

*   **Author:** Ambition
*   **Status:** Proposed
*   **Date:** 2026-11-29

--------------------------------------------------------------------------------

## Overview

本系统是一个面向"人才补贴"申报场景的材料预审工作台。申报人提交一份申报单和若干附件，系统自动解析材料、抽取关键字段、执行分层规则校验与跨材料一致性比对，把问题汇总成分级疑点，交由审核员在工作台逐条复核。系统只做辅助预审，不替代人工审批。

系统的技术定位是"确定性审核骨架 + 有界 LLM 辅助"的多智能体应用：

- **审核骨架**由 LangGraph 编排，负责流程调度、并行扇出、条件路由、人工中断与恢复。
- **主智能体**不直接控制流程，只产出结构化的意图与计划对象，由骨架解释执行；它只读记忆快照，加载由 `intake` 完成、写回由 `finalize` 完成，避免多写者。
- **能力节点**以统一的任务信封和结果信封交互，其中两个是真实的 LLM 推理点（意图分类、疑点解释），其余是带类型契约的确定性技能（解析、抽取、分层规则、跨材料一致性、疑点归集、报告）。
- **规则引擎**是判定的权威来源；LLM 的输出只作为解释和建议，不参与最终的通过/驳回裁决。

这里把 Agent 定义为：**拥有一个决策域和证据契约的类型化技能**，由疑点归集节点统一协调。"多智能体"指多个独立的类型化权威，而不是自由对话循环；对外演示时用这一句回应"这些不都是函数吗"的追问。

系统使用 PostgreSQL 保存申报单、材料版本、抽取字段、疑点、人工裁决、规则版本、记忆和审计记录，原始文件保存在本地目录。前端是 FastAPI + Jinja2 服务端渲染的单页工作台，不做前端构建。v1 外部能力接 DeepSeek（文本）、Qwen-VL（主 OCR）与阿里云 OCR（备用），全部经过适配器，支持 `live / replay / auto` 三种模式。主 OCR 为 Qwen-VL（`qwen3-vl-plus`）：返回近似 bbox、`confidence=null`，疑点精度标为 `crop`/`page`；阿里云 OCR 作为备用，只有 `OCR_PROVIDER=aliyun` 时才作为主路径。界面与报告会标明当前主 OCR 和证据精度，不把近似坐标伪装成精确 OCR。

## The Problem

人才补贴申报的初审依赖人工逐页核对：材料是否齐全、扫描件是否清晰、证件号与日期格式是否规范、学历/年龄/社保是否满足资格条件、四份材料之间的姓名、证件号、单位名称是否一致。人工审核存在三个具体问题：

1. **标准落地不一致。** 同一份材料，不同审核员的判断不同；退回理由写得含糊，申报人反复补正。
2. **跨材料核对耗时且易漏。** 姓名差一个字、单位名称核心词不同、社保月份少一个月，这些冲突分散在四份材料里，肉眼比对容易漏。
3. **问题不可追溯。** 口头或批注指出的问题，难以定位到原文页码和位置，复核时无法快速验证。

现有做法是人工看材料、在 Excel 里登记问题、电话或系统通知补正。它无法保证同一规则每次都按同一标准执行，也无法在补正后只复核受影响的部分。

本系统要解决的不是"自动批准"，而是把可确定的检查交给规则引擎、把非结构化的理解交给 LLM、把有争议的判断留给人工，并让每一条疑点都能回到原文证据。

## Goals

1. **端到端可演示。** 一份包含 4 类附件的申报单，从上传到生成预审报告，`replay` 模式下 30 秒内完成，`live` 模式下 90 秒内完成。
2. **证据可定位。** 每个抽取字段都带来源文档、页码与置信度；有坐标者带 OCR bbox，无坐标者标记 `anchor_precision=page`。每条疑点带 `anchor_precision`（`bbox > crop > page > document`），页面按实际精度高亮并显示精度标签。没有证据锚点的疑点不得进入疑点列表。
3. **分层规则可解释。** L1 齐全性、L2 图像质量、L3 格式规范、L4 资格条件按固定顺序执行；每条规则带政策依据、严重等级和处理建议。演示数据预埋的 6 类缺陷各至少命中一条；疑点总数可以多于 6。
4. **多智能体职责可演示。** `classify_intent` 产出枚举意图，`supervisor_plan` 产出 PlanSpec（模板选择 + 文档子集）；骨架执行 `Send`（LangGraph 并行扇出原语）扇出；`intake` 加载记忆、`finalize` 写回，主智能体只读。工作台能展示意图、计划、节点时间线、并行泳道和跳过节点。
5. **人工复核不可绕过。** 冲突类疑点标记为"需人工裁决"，系统不自动给出通过/驳回结论；审核员可以接受、驳回或标记为需补正（`needs_correction`），裁决被持久化并写回记忆。
6. **文档级增量复核。** 替换一份材料后，系统按材料哈希与解析状态判断变更（见 §10），只重新解析该文档、只重跑依赖它的规则与一致性比对；工作台展示哪些节点被跳过。
7. **现场可靠。** 所有外部调用可回放；断网、限流或超时自动降级到录制结果，界面明确标注"回放"；`live` 模式可随时切换验证。
8. **设计材料齐全。** 产出可追溯到 EGM（Elephant-Goldfish Model）流程的概念简报、设计文档、评审报告和演示脚本，作为面试材料。

## Non-Goals

1. 不实现生产级账号体系、SSO、多租户、水平扩缩容和 CI/CD。
2. 不做字段级依赖图的微增量复核；第一版只做文档级哈希增量。
3. 不做自主 Agent 的自由对话、互相协商或动态工具选择。
4. 不建设真实政策库、规则可视化编辑器或政策版本管理系统。
5. 不做跨页复杂表格的通用还原；表格类材料只支持单页或简单多页表格。
6. 第一版不做对象存储服务端加密、角色密钥分离和完整解密审计链；只做字段掩码、点击解密和访问日志，并在文档中说明生产方案。
7. 不实现 FastMCP 服务；若面试需要，作为后续扩展说明。
8. 不以 OCR 精度基准、并发压测或长文档吞吐为验收目标。
9. 不实现 ReAct 反思分支；主 OCR 为 Qwen-VL，阿里云 OCR 只作备用。低质页仍由 L2 规则要求重新上传。
10. v1 不做独立的 `documents`、`doubt_evidence`、`rule_packs`、`llm_calls` 表；解析缓存并入材料表，证据并入疑点 JSON，规则快照与成本并入任务记录。

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### 1. 分层与职责边界

系统只有四个运行层。职责边界的规则是：**上层可以调用下层，下层不得反向控制上层；LangGraph 是唯一控制流所有者。**

| 层 | 拥有 | 可以调用 | 不得做 | State 权限 |
| --- | --- | --- | --- | --- |
| Web 工作台（Jinja + 少量原生 JS） | 展示、上传、人工裁决、SSE 订阅 | FastAPI | 计算规则、解析文件、直接改数据库 | 无 |
| FastAPI 服务层 | 鉴权、掩码、任务启动、SSE 推送、文件下发 | 评审服务、数据库 | 写业务规则、调用 LLM 做判定 | 无 |
| LangGraph 审核骨架 | 控制流、共享 State、checkpoint、中断/恢复 | 主智能体节点、技能节点 | 在节点外写 State | 读/写 |
| 技能层（解析、抽取、规则、一致性、报告） | 单一能力、结果信封 | 适配器（LLM/OCR/文件） | 决定流程走向、直接写库、跨技能调用 | 只读输入，返回结果 |

主智能体是骨架中的一个节点，不是骨架之上的第二个调度器。它只做三件事：把用户输入分类成枚举意图；基于意图和材料状态生成一个 `PlanSpec`；只读申请人记忆快照。它不直接执行技能，不动态创建图节点，也不写库——记忆加载由 `intake` 执行、写回由 `finalize` 执行。

### 2. 总体数据流

```text
浏览器（Jinja 工作台）
   │  上传 / 启动预审 / 人工裁决 / 订阅 SSE
   ▼
FastAPI  ── JWT、掩码、任务表、SSE ──┐
   │                                   │
   ▼                                   ▼
LangGraph 审核骨架              PostgreSQL
   │  intake → 主智能体 → L1 → 解析扇出 → L2 → 三类校验扇出
   │                                   │
   │                                   ▼
   │                              本地文件目录
   │                          uploads / pages / crops / reports
   ▼
技能层 ── 解析/抽取/规则/一致性/疑点解释/报告
   │
   ├── DeepSeek（意图、计划、解释、自由文本抽取）
   ├── Qwen-VL（主 OCR：逐行文本 + 近似 bbox）
   └── 阿里云 OCR（备用：文字块、坐标、置信度）
```

### 3. 确定性边界

这是设计的第一原则，必须在演示时能一句话说清：

- **权威判定**：规则引擎。同样的输入、同样的规则版本、同样的申请日期，规则裁决完全相同；图路径与抽取字段只在"意图固定 + 录制回放"的前提下确定，端到端不宣称无条件确定。
- **有界理解**：LLM 只做意图分类、自由文本抽取和疑点解释。计划由确定性模板生成，不交给 LLM。所有 LLM 输出必须通过 Pydantic 校验，失败时走确定性兜底。
- **可复现的定义**：不是"LLM 逐 token 相同"，而是"规则版本 + 提示词版本 + 输入哈希 + 录制响应"四元组相同。每次运行记录 `plan_hash`、`rule_pack_version`、`prompt_version`、`model_id`。
- **LLM 不得改判**：LLM 可以解释一条疑点、建议补正，但不能把 blocker 降成通过，也不能新增一条没有字段和证据锚点的疑点。没有锚点的 LLM 输出直接丢弃并记入日志。

LLM 在本系统里有三种角色，权力不同，必须区分：

1. **意图与计划（有界推理）**：决定走哪个子图模板、解析哪些文档、是否短路；输出被 `PlanSpec` 约束并哈希，可回放。
2. **结构化抽取（受约束转换）**：只用于 OCR 或自由文本，按 Pydantic Schema 填字段；每个字段必须能在原文中找到 `source_text`，否则丢弃；字段标记 `source_type=llm_extract`，置信度低于阈值时强制人工确认。它把文本变成字段，但不做"是否合格"的判断。
3. **解释与建议（只读）**：生成疑点解释和补正建议；不改变疑点的严重等级、状态或最终结论。

"两个真实 LLM 推理点"指第 1 和第 3 类；第 2 类是受 Schema 约束的抽取转换，不计为自治推理。

### 4. LangGraph State

State 只放轻量、可 msgpack 序列化的 JSON 数据：不放 Pydantic 对象、不放图片字节、不放大段原文。

| 键 | 类型 | 唯一写者 | 合并方式 |
| --- | --- | --- | --- |
| `application_id` / `version` | str / int | intake | 覆盖 |
| `user_query` | str | intake | 覆盖 |
| `intent` | dict | classify_intent | 覆盖 |
| `plan` / `plan_hash` | dict | supervisor_plan | 覆盖 |
| `materials` | list[dict] | intake | 覆盖 |
| `changed_material_ids` | list[str] | intake | 覆盖 |
| `parsed_docs` | list[dict] | parse_document（扇出） | `operator.add` |
| `extracted_fields` | list[dict] | parse_document（扇出，含抽取） | `operator.add` |
| `findings` | list[dict] | l1/l2/l3/l4 节点 | `operator.add` |
| `conflicts` | list[dict] | consistency 节点 | `operator.add` |
| `doubts` | list[dict] | aggregate_doubts（归集后统一写） | 覆盖 |
| `memory_snapshot` | dict | intake（只读加载） | 覆盖 |
| `memory_updates` | dict | finalize | 覆盖 |
| `doubt_explanations` | dict | explain_doubts | 覆盖 |
| `human_decisions` | dict | human_review（恢复时） | 覆盖 |
| `trace` | list[dict] | 所有节点 | `operator.add` |
| `errors` | list[dict] | 所有节点 | `operator.add` |

并行写入的键必须有 reducer；第一道屏障把 N 份解析结果合并成一个列表，第二道屏障把 L3/L4/一致性三类结果合并，再由 `aggregate_doubts` 统一去重和排序。只测一份文档发现不了并发写冲突，验收必须用 3-4 份文档。

**权威来源：** State 是运行索引，不是业务真相。PostgreSQL 是材料解析、抽取字段、疑点与人工裁决的权威来源；HITL 恢复时按 ID 从 PG 重新水合，避免 checkpoint 与业务表分叉。具体恢复顺序见下文。

恢复顺序固定为：读 checkpoint 得到 thread_id 对应的 State → 读 `tasks.state_version` 与 `tasks.plan_hash` → 按 `application_id + version` 从 PG 重新水合解析结果、抽取字段、疑点和人工裁决 → 校验 `state_version = sha256(plan_hash + rule_pack_version)` 是否一致 → 用 PG 数据覆盖 State 中的业务键 → 恢复图执行。`state_version` 在任务开始时写入 `tasks.state_version`，之后不随人工裁决变化；人工裁决以 `review_actions` 和疑点状态为准。替换材料会启动**新任务**（新 task_id 与 thread），在新任务开始时重新计算 `plan_hash` 与 `state_version`，旧任务 checkpoint 只作追溯，不参与恢复。

### 5. 图结构

```text
intake
  → classify_intent（先走 STATUS 关键词；其余调用 DeepSeek）
  → route_after_intent
       ├─ ASK / STATUS → answer_query → END
       └─ REVIEW → supervisor_plan（PlanSpec）
            → l1_completeness（齐全性，只看材料清单）
            → route_after_l1
                 ├─ 有 blocker 缺件 且 plan.short_circuit → aggregate_doubts（短路）
                 └─ 通过 → dispatch_parse
            → parse_document × N（Send 扇出）
            → join_parse（第一道屏障）
            → l2_quality（图像质量）
            → route_after_l2
                 ├─ 全部不可解析 → aggregate_doubts
                 └─ 否则 → Send 扇出：l3_format / l4_eligibility / consistency
            → join_checks（第二道屏障）
            → aggregate_doubts（去重、合并、分级、稳定 ID）
            → explain_doubts（唯一的疑点解释 LLM 调用，写 doubt_explanations）
            → route_after_aggregate
                 ├─ 无 blocker/major 且无 needs_human → finalize（通过）
                 └─ 否则 → human_review（interrupt，等待裁决）
                      → route_after_review
                           ├─ 需要补正 → 等待替换材料，任务暂停
                           ├─ 增量复核 → 新任务 intake（仅变更文档；每单最多两次）
                           └─ 完成 → finalize（结论、报告、记忆写回、审计）
```

`l1_completeness` 放在解析前，是为了真正演示"缺件短路"：不浪费 OCR 和 LLM 调用。`l2_quality` 必须在解析后，因为质量分来自 OCR 置信度和页面统计。

### 6. 主智能体

**意图分类。** `classify_intent` 是 `intake` 之后的独立节点，在任何分支之前写入 `intent`。固定三类：`REVIEW`（新审、复审、替换材料；具体模式由材料哈希和版本状态推断）、`ASK`（查询与解释疑点合并）、`STATUS`（只读状态）。`STATUS` 先由关键词规则判定（"状态/进度/到哪一步/完成了吗"），命中就直接路由，不调用 LLM；其余输入才调用 DeepSeek 区分 `REVIEW` 与 `ASK`。DeepSeek 返回 JSON，经 Pydantic 校验；置信度低于 0.6 或解析失败时用关键词兜底，仍无法判断则回到 `ASK` 并请求澄清，不猜测执行审核。`route_after_intent` 是显式条件边：`REVIEW` 进入 `supervisor_plan`，`ASK/STATUS` 进入 `answer_query` 并结束。

**计划生成。** `PlanSpec` 只在 REVIEW 分支创建，只保留三个字段：

```text
PlanSpec {
  template_id: FULL_AUDIT | INCREMENTAL_AUDIT,
  parse_doc_ids: [str],
  short_circuit: bool
}
```

`ASK/STATUS` 不创建 PlanSpec，直接进入 `answer_query`；因此不存在 `ANSWER_ONLY` 模板。

图本身是流程 schema，计划不再重复列出每个阶段。`plan_hash = sha256(canonical_json({PlanSpec, rule_pack_version, prompt_version, model_id, doc_hashes}))`，这是唯一哈希定义；不再有 `plan.steps`、技能目录、合法顺序或 8 步上限。可见的步骤时间线从图的 trace 事件派生，不再维护第二份步骤清单。没有 ReAct 反思分支，主智能体的动态性只体现在意图、模板和文档子集三处。

三个字段的消费点必须明确，否则它们就是惰性字段：`template_id` 由 `route_after_l2` 读取，`FULL_AUDIT` 执行全部 L1-L4 + 一致性，`INCREMENTAL_AUDIT` 只对涉及变更文档的比对对执行一致性；`parse_doc_ids` 直接进入 `Send`；`short_circuit` 由 `route_after_l1` 读取，只有 `plan.short_circuit and 存在 L1 blocker` 才跳过解析。

`answer_query` 只读数据库中的申报单、疑点和历史裁决，用模板拼出回答，不调用 LLM；因此它不构成第三个推理点。

**记忆。** 只保留一个可演示行为：同一申请人再次申报时，加载上一单人工确认的单位别名和历史裁决，供归一化与疑点页展示"沿用历史别名/沿用历史裁决"；不提供向量库、不自动套用历史裁决。记忆只影响归一化和提示，不得直接提供规则判定值。所有权固定：`intake` 只读加载并写 `memory_snapshot`，主智能体只读，`finalize` 写 `memory_updates` 并持久化到 `applicant_memory`；除此之外没有第三个写者。运行状态与 HITL 恢复由 checkpointer + PostgreSQL 重新水合共同负责，不混入业务记忆。别名只有在人工确认后才参与归一化，记录 `normalized_by=memory_alias` 和来源单号，并在疑点页展示；未确认别名不得消除冲突。

### 7. 技能契约

所有技能使用统一信封，避免每个技能自造结构：

```text
TaskEnvelope {
  task_id, skill, application_id, version, trace_id,
  inputs: {doc_ids, field_names, rule_pack_version, plan_hash},
  constraints: {deadline_ms, max_llm_calls, max_ocr_pages}
}

ResultEnvelope {
  status: ok | partial | failed | skipped,
  outputs: {...},            # 按技能定义的 Pydantic 输出
  findings: [Finding],       # 规则类技能
  evidence_refs: [Evidence],
  confidence: float | null,
  cost: {llm_tokens, ocr_pages, latency_ms},
  error: {code, message} | null,
  trace_id
}
```

| 技能 | 职责 | 实现 | 真实/简化 |
| --- | --- | --- | --- |
| `parse` | PDF 文本层提取、OCR、页面与坐标 | PyMuPDF + Qwen-VL 主 OCR；阿里云 OCR 备用 | 真实 |
| `extract` | 按文档类型抽字段并绑定证据 | 文本层用正则 + 版面；OCR/自由文本用 DeepSeek | 真实 |
| `l1_completeness` | 必备材料、页数、空文件 | 纯 Python | 真实 |
| `l2_quality` | OCR 置信度、模糊、反光、旋转 | OpenCV + OCR 统计 | 真实（指标可降级） |
| `l3_format` | 身份证校验位、日期、金额大小写、文件规范 | 纯 Python | 真实 |
| `l4_eligibility` | 年龄、学历、社保月数、单位、金额标准 | 纯 Python，全部确定性求值 | 真实 |
| `consistency` | 姓名/证件号/单位/日期/金额跨材料比对 | 归一化 + 比对 | 真实 |
| `aggregate_doubts` | 去重、合并、稳定 ID、排序 | 纯 Python | 真实 |
| `explain_doubts` | 给审核员生成疑点解释与补正建议 | DeepSeek | 真实 |
| `report` | 预审报告与补正通知书 | Jinja 模板，不调用 LLM | 真实 |

抽取技能也会调用 DeepSeek，但它不属于"推理点"：它做的是受 Pydantic Schema 约束、必须绑定 `source_text` 的转换，输出错误会被丢弃或转人工。两个真实推理点只有意图分类和疑点解释。

### 8. 多模态解析链

1. **文本层优先。** PyMuPDF 打开 PDF，若可提取文本且长度超过阈值，直接得到按页、按词的文本块和 bbox；不调用 OCR。
2. **扫描件走 OCR。** 页面按 200 DPI 渲染为 PNG，做轻度去噪和纠偏。`OCR_PROVIDER=qwen_vl` 时调用 Qwen-VL：返回逐行文本与 0-1000 归一化 bbox，换算为像素近似坐标，`confidence=null`，字段 `source_type=vlm`、`anchor_precision=crop`。`OCR_PROVIDER=aliyun` 时改用阿里云 OCR，返回文字块、坐标、置信度；Qwen-VL 作为备用。
3. **低质与降级。** OCR 成功但页面平均置信度低于 0.72、清晰度（Laplacian 方差）低于 80、反光比例高于 30% 或文本块数量异常时，生成一条 L2 疑点，要求申报人重新上传清晰件；该页仍保留 OCR 结果和页码。主 OCR 不可用（鉴权失败、持续超时、模型不可用）时尝试备用 OCR；两者都失败才把页面标记为不可解析。阈值从 L2 规则包读取，不在解析代码里硬编码。
4. **抽取。** 有文本层的文档用确定性正则与版面规则抽取；OCR 结果用 DeepSeek 按文档类型的 Pydantic Schema 抽取。每个字段必须带 `raw_value`、`normalized_value`、`source_text`、`page`、`bbox`、`confidence`、`source_type`。没有 `source_text` 的字段丢弃；有文本但没有坐标的字段标记 `anchor_precision=page`，并生成一条"证据精度不足"的疑点。
5. **缓存。** 以 `sha256(文件) + parser_version + model_id` 为键缓存解析与抽取结果；同一文件重复上传不重复调用外部服务。缓存键同时包含 `prompt_version` 与规则包版本，供回放和增量判断使用。

### 9. L1-L4 规则与一致性

| 层 | 类别 | 示例规则 | 默认严重等级 |
| --- | --- | --- | --- |
| L1 | 齐全性 | 四类必备材料齐全；每份至少 1 页；文件非空 | blocker |
| L2 | 图像质量 | OCR 平均置信度 ≥ 0.72；模糊度 ≥ 80；反光比例 ≤ 30%；旋转角 ≤ 5°；文本层页面跳过这三项 | major / minor |
| L3 | 格式规范 | 身份证 18 位校验位；日期可解析；金额大小写一致；姓名 2-20 字；银行卡 Luhn | major |
| L4 | 资格条件 | 年龄 ≤ 35；学历 ≥ 本科；社保连续 ≥ 3 个月；社保单位与申请表单位一致；银行卡户名 = 申报人；补贴金额符合标准 | blocker / major |
| 独立阶段 | 跨材料一致性 | 姓名、证件号、单位名称、日期、金额在四份材料间一致 | blocker / major |

规则以 YAML 存储，规则包版本 `2026.1`；每条规则有 `id`、`layer`、`category`、`title`、`basis`（政策依据）、`severity`、`evaluator`、`params`、`suggestion`。规则包在运行开始时快照进任务记录，疑点记录 `rule_version`。求值器是 Python 注册表，全部为确定性求值；LLM 只用于疑点解释，不参与 L4 的资格判定，也不单独设 advisory 规则。

跨材料一致性单独成阶段，不算进 L1-L4。比对前做归一化：姓名去空格、证件号 X 统一大写、单位去括号和"有限公司/股份有限公司"后缀并查历史别名、日期解析为 `date`、金额中文大写转数值。归一化只合并同核后缀差异；去掉后缀后核心词仍不同（例如"云帆科技"与"云帆数码科技"）必须产生冲突。冲突保留两侧证据（文档、页码、bbox、脱敏原文），生成一条 `needs_human` 疑点，不做自动裁决。

同一版本每个 `doc_type` 只有一个活跃材料，因此稳定 ID 不含 `material_id`；若未来允许同类型多份材料，必须把 `material_id` 加入 ID。

疑点的稳定 ID 为 `sha1(rule_id | doc_type | field | normalized_value)[:12]`。同一 ID 的不同证据合并；多个规则命中同一字段时按最高严重等级合并为一条冲突组（同一字段多规则命中的合并疑点），组内保留每条规则依据。

**6 类预埋缺陷映射：**

| 预埋缺陷 | 出现位置 | 规则 ID | 期望结果 |
| --- | --- | --- | --- |
| 姓名差一字 | 学历证书 vs 申请表 | `X-NAME-001` | 一致性疑点，`needs_human` |
| 证件号不一致 | 社保证明 vs 申请表 | `X-ID-001` | 一致性疑点，`needs_human` |
| 单位名称不一致 | 申请表 vs 社保证明 | `X-ORG-001` | 一致性疑点，`needs_human` |
| 社保仅 2 个月 | 社保证明 | `L4-SS-001` | 资格疑点，blocker |
| 身份证模糊/反光 | 身份证扫描件 | `L2-CONF-001` + `L2-BLUR-001` / `L2-GLARE-001` | 质量疑点，major/minor |
| 金额大小写不一致 | 申请表 | `L3-AMOUNT-001` | 格式疑点，major |

验收口径是"六类缺陷各至少命中一条"，不是"疑点总数恰好为 6"；L2 每页、证据精度不足、规则执行失败都可能增加疑点，测试断言按缺陷覆盖集合而不是固定数量。

**状态枚举：**

| 对象 | 取值 |
| --- | --- |
| `doubts.status` | `open`、`needs_human`、`accepted`、`dismissed`、`needs_correction`、`resolved` |
| `doubts.source` | `rule`、`consistency`、`system` |
| `tasks.status` | `queued`、`running`、`awaiting_human`、`needs_correction`、`pass`、`failed` |
| 人工动作 | `accept`（确认成立）、`dismiss`（确认不是问题）、`needs_correction`（需补正） |

冲突类疑点初始为 `needs_human`；人工裁决后变为 `accepted` / `dismissed` / `needs_correction`。增量复核后旧疑点若不再出现记为 `resolved`，仍出现保持原状态并标 `persisted`。

### 10. 增量复核

第一版只做文档级增量：

1. 替换材料时写入新版本，记录 `sha256`、`version`、替换人、时间，并启动一个新任务（新 task_id/thread）；不复用旧任务的 `state_version` 与 `plan_hash`。
2. `intake` 对比新旧哈希，得到 `changed_material_ids`；跳过键与缓存键对齐，为 `(sha256, parse_status, parser_version, prompt_version, model_id, schema_version)`，任何一个版本变化都必须重跑。
3. `dispatch_parse` 只向变更文档发 `Send`；未变且上次解析状态为 `ok` 的文档复用 `materials` 表中的解析缓存和抽取字段。上次解析失败或部分失败的文档即使哈希未变也要重试；持续失败进入有界重试或"待人工"队列，trace 区分"跳过：未变且成功"与"重试：上次失败"。
4. 规则全部重跑（纯函数、成本低）；一致性只重算包含变更文档的比对对。
5. 疑点用稳定 ID 与新结果对齐，输出 `new / persisted / resolved` 三组，工作台展示变更。
6. 任务 trace 记录被跳过的节点和原因（`skipped: unchanged_ok` / `retried: prior_failed`）。
7. 每个任务最多两次增量重入；超过上限要求人工发起新的全量预审。记忆别名发生变更时，重新计算涉及单位名称的比对对，不能因为两侧文档都未变就跳过。

不宣称字段级依赖图。面试时主动说明这是有意的取舍：先保证正确性，再谈优化。

### 11. 数据模型

PostgreSQL 表：

| 表 | 关键字段 |
| --- | --- |
| `users` | id, username, password_hash, display_name, role |
| `applications` | id, app_no, applicant_id, applicant_name, scenario, version, status, current_task_id |
| `materials` | id, application_id, doc_type, filename, file_path, sha256, version, parse_status, quality_json, page_count, parser_chain_json, parsed_json, cache_key |
| `extracted_fields` | id, material_id, application_id, doc_type, field_name, raw_value, normalized_value, page, bbox_json, confidence, source_type, source_text |
| `doubts` | id, application_id, version, stable_id, rule_id, rule_version, layer, category, severity, title, description, status, suggestion, source, anchor_precision, evidence_json（仅脱敏原文与引用） |
| `review_actions` | id, application_id, doubt_id, actor, action, note, created_at |
| `tasks` | id, application_id, version, status, intent, plan_json, plan_hash, state_version, trace_json, rule_snapshot_json, cost_json, verdict, created_at, finished_at |
| `applicant_memory` | applicant_id, facts_jsonb, last_application_id, summary, updated_at |
| `audit_logs` | id, actor, role, action, resource, detail, created_at |

本地文件目录（不通过静态目录直接暴露）：

```text
data/
├── uploads/{application_id}/{material_id}/v{version}.pdf
├── pages/{material_id}/{page}.png
├── crops/{doubt_id}/{evidence_index}.png
└── reports/{application_id}/pre_review_{version}.html
```

`tasks.trace_json` 保存节点时间线；SSE 在单进程内通过 `asyncio.Queue` 推送，多 worker 不在第一版范围。所有文件读取走 FastAPI 鉴权接口，路径由数据库记录，不接受客户端传路径。

### 12. API

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/api/auth/login` | 演示账号登录，返回 JWT |
| POST | `/api/applications` | 新建申报单 |
| GET | `/api/applications` | 申报单列表 |
| GET | `/api/applications/{id}` | 申报单、材料清单、状态、最新结论 |
| POST | `/api/applications/{id}/materials` | 上传材料（multipart，带 doc_type） |
| POST | `/api/applications/{id}/materials/{mid}/replace` | 替换材料并触发增量复核 |
| POST | `/api/applications/{id}/review` | 自然语言启动预审，返回 task_id |
| GET | `/api/tasks/{id}/events` | SSE：intent/plan/node_start/node_end/doubt/await_human/done/error |
| POST | `/api/tasks/{id}/resume` | 读取已提交裁决并恢复 interrupt |
| GET | `/api/applications/{id}/doubts` | 疑点列表，按严重等级/层分组 |
| GET | `/api/doubts/{id}/evidence/{index}` | 默认返回脱敏页/裁剪图（鉴权） |
| POST | `/api/doubts/{id}/evidence/{index}/reveal` | 请求原文，需角色和理由，写审计 |
| POST | `/api/doubts/{id}/decision` | 接受/驳回/需补正 + 备注；裁决的唯一写者 |
| GET | `/api/applications/{id}/report` | 预审报告 HTML |
| GET | `/api/tasks/{id}/trace` | 意图、计划、节点时间线、成本 |
| GET | `/api/audit` | 访问与解密审计（管理员） |

`/api/doubts/{id}/decision` 是裁决的唯一写者：先写 `review_actions` 并更新疑点状态，再返回成功。`/api/tasks/{id}/resume` 只读取已提交的裁决、执行 PG 重新水合、恢复图执行，不重复写裁决；若没有待恢复的中断，返回 409。

### 13. Web 工作台

FastAPI + Jinja2 服务端渲染，一个主页面，少量原生 JS 负责上传、SSE 和证据弹层，不引入前端构建链。

页面分区：

1. **顶栏**：当前角色、任务状态、`live/replay` 标识。
2. **左栏**：申报单列表、材料清单（类型、版本、解析状态、哈希变更标记）。
3. **中栏**：自然语言指令输入、意图与计划卡片、节点时间线（并行解析泳道、跳过节点、耗时）、疑点列表。
4. **右栏**：选中疑点的详情——规则依据、严重等级、建议、脱敏证据（页码 + bbox 高亮 + 脱敏原文；未脱敏内容需 reveal 并写审计）、裁决按钮（接受/驳回/需补正）与备注。
5. **报告视图**：最终结论、疑点汇总、补正通知书。
6. **审计视图**（管理员）：谁在什么时候解密了哪个字段、调用了多少次 LLM、花了多少 token。

证据展示使用 PyMuPDF 渲染的整页 PNG，默认版本按 OCR 块匹配 PII 正则后在图上覆盖遮挡，只提供脱敏页；原文页或裁剪图必须通过 reveal 接口获取并写审计。页面上叠加按 bbox 换算的绝对定位高亮框；坐标以 OCR 返回的像素坐标为准，页面索引统一 1-based，并在字段中显式标注坐标系与 `anchor_precision`。`bbox` 是精确框；`crop` 表示有字段或页区域的裁剪图但没有精确框，UI 显示裁剪图并标注"局部定位"；`page` 显示整页并标注"整页定位，需人工查找"；`document` 只到文档级，不显示页码。所有级别都不假装有 bbox。

### 14. 可靠性与可观测性

- **三模式适配器**：`live` 真实调用；`replay` 只读录制结果；`auto` 优先录制、缺失时真实调用并记录。录制键是完整五元组 `(输入哈希, 规则包版本, 提示词版本, 模型名, 温度/解码参数)`，不是单独的 `plan_hash`；温度固定 0，并写入键。另有一份版本清单作为 lockfile，提示词或模型版本不匹配时显式失败，不静默命中陈旧缓存。文件存在 `.cache/llm` 与 `.cache/ocr`。
- **熔断与降级**：单个外部调用超时或连续失败时，熔断到录制结果或确定性兜底；UI 显示"缓存/降级"标识。OCR 不可用时降级为 PyMuPDF 文本层；文本层也没有时生成 L2 低质疑点并要求重新上传，不中断流程。
- **限额**：每任务最多 12 次 LLM 调用、20 页 OCR；超限记疑点并停止扩展，不无限重试。
- **追踪**：每次任务生成 `trace_id`，节点、技能、外部调用都带同一 ID；模型、提示词版本、token、延迟、是否命中缓存写入 `tasks.cost_json` 与结构化日志。
- **进度**：SSE 每个节点开始/结束推送，长任务页面不假死；单节点设置超时，超时显示为"超时"而不是一直转圈。

### 15. 安全与隐私

- JWT 鉴权；角色为 `applicant`、`reviewer`、`admin`。申报人只能看自己的单；审核员可以复核；管理员可以看审计。
- 身份证号、银行卡号、手机号默认掩码；审核员点击"显示原文"时解密并写审计记录（谁、何时、哪条字段、哪条疑点）。
- 原始文件不放在静态目录，全部经 API 鉴权读取；上传限制类型和大小（PDF/PNG/JPG，≤ 30 MB）。
- 证据页默认脱敏：渲染时按 OCR 块匹配身份证号、银行卡号、手机号并覆盖遮挡；原文页与裁剪图只能通过受审计的 reveal 接口获取，审计记录包含操作者、角色、疑点 ID、页码、理由和时间。
- 密钥只从环境变量读取，不写日志、不进数据库。第一版不做对象加密和角色密钥分离，在 README 与设计文档中明确这是演示取舍，并给出生产方案（KMS + 服务端加密 + 按角色解密 + 全链路审计）。
- 日志不记录完整证件号、银行卡号、原文大段内容。

### 16. 关键用户旅程

**CUJ 1：首次预审 + 人工复核**

- Given：审核员已登录，申报单 `PR-2026-0001` 的 4 份材料已上传。
- When：输入"帮我预审这份人才补贴申请"并启动。
- Then：工作台显示意图 `REVIEW`、模板与文档子集、并行解析泳道；30 秒内走完并命中 6 类预埋缺陷（疑点总数可多于 6）；点击任一疑点可看到页码、bbox 高亮、脱敏证据、规则依据；审核员接受、驳回或标记需补正后，任务恢复并生成报告。

**CUJ 2：补正后的增量复核**

- Given：`PR-2026-0001` 已完成一轮复核，学历证书姓名与申请表冲突。
- When：上传修正后的学历证书 v2（姓名改为"张伟"），触发增量复核。
- Then：trace 显示只有学历证书重新解析，姓名一致性疑点从 `persisted` 变为 `resolved`，其余 5 组疑点保留；未变文档的解析节点显示 `skipped: unchanged_ok`。若同一申请人随后新建第二单，单位字段在归一化时命中上一单人工确认的别名，疑点卡显示"沿用历史别名"，并标注来源单号。

**CUJ 3：自然语言问答**

- Given：申报单已有疑点。
- When：输入"为什么社保被标记？"
- Then：意图识别为 `ASK`，不重跑审核，直接返回该疑点的规则依据、证据位置和建议，并附上脱敏后的原文引用。

--------------------------------------------------------------------------------

## Risks & Mitigations

| 风险 | 影响 | 缓解 | 触发信号 |
| --- | --- | --- | --- |
| DeepSeek 超时、限流或返回非法 JSON | 抽取/解释失败，演示中断 | `replay` 默认；JSON mode + Pydantic + 两次重试；确定性兜底；录制真实响应 | 校验失败率 > 2%；请求超时 |
| 主 OCR（Qwen-VL）限流/不可用 | 扫描件无法解析 | 文本层优先；切备用阿里云 OCR；两者都失败才生成 L2 疑点 | OCR 失败或平均置信度 < 0.72 |
| 合成扫描件识别质量不稳定 | 字段缺失、误报疑点 | 固定随机种子；文本层保留 2 份数字件；彩排时真实跑一遍；录制回放 | 关键字段召回 < 90% |
| Docker / PostgreSQL 未启动 | 无法演示 | 预拉镜像、健康检查、`run_local.ps1` 回退；启动前自检 | 60 秒内 unhealthy |
| `Send` 并行写冲突 | 疑点丢失 | 每个并行键声明 reducer；两道扇入屏障；用 3-4 份文档测试 | 并行运行时疑点数下降 |
| HITL 恢复失败或状态分叉 | 无法出结论 | `state_version` 基线在任务开始时固定；PG 重新水合；单进程 checkpointer | resume 409；状态漂移 |
| 证据图片泄露 PII | 合规与可信度风险 | 默认渲染脱敏页；原文走 reveal + 审计；日志脱敏；测试断言普通接口无明文 | 响应/日志出现完整证件号 |
| 增量跳过导致漏审 | 错误结论 | 跳过键含解析状态与所有版本；失败解析强制重试；最多两次重入 | 变更文档未重跑 |
| 范围再次膨胀 | 半成品系统 | v1 清单冻结；stretch 标记；D4 中午后不再加功能 | 出现未计划功能 |

**可扩展性限制（明确声明）：** v1 面向单机、单进程、单审核员演示；同一任务串行执行，不支持多 worker、多租户或并发写同一申报单；单份材料建议不超过 30 MB、20 页。生产化需要把 SSE 事件总线换成 Redis、对象存储换成加密 MinIO/S3、checkpointer 换成 PostgreSQL、并引入队列与水平扩展，这些不在第一版范围。

--------------------------------------------------------------------------------

## Alternatives Considered

### 替代方案 A：纯 Supervisor / ReAct 动态编排

- **Pros**：最贴近 task.md 字面描述；主智能体完全自主规划，演示时"智能感"强；后续扩展技能不需要改图。
- **Cons**：同一份材料两次运行可能产生不同的计划、不同的疑点顺序，甚至不同的结论；演示翻车概率高；token 成本不可预测；计划校验和错误恢复复杂。
- **Reason for Rejection**：Rejected by author：审核场景的第一要求是结果可复现、可追溯。动态编排把不确定性放进了最不该放的地方。改为"意图 → 固定子图模板 + 文档子集"，主智能体仍然存在，但计划空间是有界且可哈希的。

### 替代方案 B：纯固定流水线，不引入主智能体

- **Pros**：实现最简单，结果最稳定；没有意图识别和计划生成的失败模式。
- **Cons**：无法展示 task.md 明确要求的主智能体职责；面试官问"主智能体在哪里、规划在哪里"时没有东西可演示；自然语言问答也做不了。
- **Reason for Rejection**：Rejected by author：这是一个多智能体演示项目，完全去掉主智能体会让项目定位和 task.md 脱节。保留有界主智能体，把不确定性限制在意图分类和计划选择两个动作上。

### 替代方案 C：六个自治子智能体

- **Pros**：架构图上看起来完整；每个角色都能单独讲；扩展性强。
- **Cons**：解析、抽取、规则、一致性本质上是确定性管线步骤或单次 LLM 调用，没有工具选择和循环；包装成 Agent 只是增加框架开销和非确定性；面试官追问"它们自主在哪"时无法自圆其说。
- **Reason for Rejection**：Rejected by author：把多个管线步骤包装成 Agent 会引入不必要的框架开销，并在追问时难以自圆其说。改为"两个真实 LLM 推理点 + 类型化技能"，并在演示时主动说明边界。

### 替代方案 D：LLM 规划器动态生成节点序列

- **Pros**：最灵活，能根据材料情况跳过或插入步骤；看起来最像"任务规划"。
- **Cons**：需要动态 `Command`/`Send`、计划校验、非法节点拒绝、循环终止；3-5 天内做不稳；演示时的计划可能难以解释。
- **Reason for Rejection**：Rejected by author：改用封闭技能目录 + 固定子图模板，计划只决定"选哪个模板、解析哪些文档、是否短路"。仍然能展示计划对象、计划哈希和执行轨迹。

### 替代方案 E：Redis + MinIO + 对象加密全上

- **Pros**：最贴近简历技术栈；任务状态、缓存、对象存储、加密审计都能讲；生产形态完整。
- **Cons**：三个额外服务、密钥管理、加密往返、SSE 跨进程、对象存储适配，估算增加 4-6 人日；3-5 天内会挤掉审核主线。
- **Reason for Rejection**：Rejected by author：第一版用 PostgreSQL + 本地文件，把存储与缓存收敛到一个依赖；在设计文档中保留端口说明，生产环境可替换为 Redis/MinIO + KMS，不影响业务层。

### 替代方案 F：自建前端（Vue/React 或原生 SPA）

- **Pros**：交互更细腻，页面更像工业软件；组件化便于扩展。
- **Cons**：构建链、状态管理、路由、打包和调试会吃掉 40% 左右的前端时间；演示只需要一个工作台。
- **Reason for Rejection**：Rejected by author：使用 FastAPI + Jinja2 服务端渲染 + 少量原生 JS（上传、SSE、证据弹层），不做构建链。视觉上仍然是一个完整工作台。

### 替代方案 G：字段级依赖图的微增量复核

- **Pros**：理论最优，只重跑真正受影响的规则；是简历里最有技术深度的点。
- **Cons**：依赖图要覆盖每个规则读取的字段、每个字段的来源文档、跨材料比对的传播；做错会静默漏审，比全量重跑更危险；3-5 天无法验证正确性。
- **Reason for Rejection**：Rejected by author：第一版做文档级哈希增量，规则全量重跑（纯函数、成本低），一致性按变更文档重算。在演示中明确说明这是正确性优先的取舍。

### 替代方案 H：只用真实 API，不做录制回放

- **Pros**：最真实，面试官看到的是实时调用；没有缓存失效和录制陈旧的问题。
- **Cons**：网络、额度、限流、供应商 5xx 都可能中断演示；同一输入两次调用可能返回不同结果，影响"可复现"的叙事。
- **Reason for Rejection**：Rejected by author：所有外部调用走适配器，录制真实响应并在演示时回放；`live` 开关随时可验证真实性。回放结果在界面明确标注，不冒充实时。

### 替代方案 I：本地 PaddleOCR / 开源 VLM 替代云服务

- **Pros**：无网络依赖、无调用成本、数据不出本机；离线演示最稳。
- **Cons**：需要本地模型、GPU 或较长 CPU 推理时间；安装包体和显存占用大；Windows 环境兼容性风险高。
- **Reason for Rejection**：Rejected by author：用户已有阿里云与通义账号，云服务识别质量更稳；本地模型作为后续离线方案，不在第一版接入。

--------------------------------------------------------------------------------

## Detailed Implementation Plan

本节只描述要创建/修改的文件、接口签名、数据契约和验证方式，不写生产代码。实施顺序按阶段排列，每个阶段结束时代码必须可运行、可测试。

**Stage 5/8 决议后的 v1 收敛：** 核心约 40 个模块文件、9 张表，按 5 天排期；节点、路由与技能各合并为一个文件，不按每个函数拆文件；测试随阶段 1-4 编写，阶段 5 只做集成、彩排与缓冲。以下标 `[stretch]` 的内容不进入 v1：ReAct 反思、advisory LLM 规则、独立的 `documents`/`doubt_evidence`/`rule_packs`/`llm_calls` 表、PDF 报告、独立审计 UI（保留接口与日志）、字段级增量。Qwen-VL 主 OCR 与阿里云备用均已接线。若时间富余再补，不得为了"看起来完整"提前接线。

### 实现基线（以现有代码为准）

Stage 9 评审对照了实际代码。下表覆盖前文实施清单中与代码不一致的写法；实现以表为准，前文条目只描述意图。

| 主题 | 实际实现 |
| --- | --- |
| 图节点 | `src/app/graph/nodes.py` 单文件；不存在 `graph/nodes/` 包，不要创建 |
| 技能组织 | 不建 `skills/` 包；解析/抽取在 `parsing/`，规则与一致性在 `rules/`，疑点解释在 `graph/nodes.py`，报告在 `services/report_service.py` |
| 规则包 | `src/app/rules/packs/*.yaml`，`loader.py` 读取每文件 `version` 并计算 bundle hash；不使用 `manifest.yaml` |
| Checkpointer | v1 用 `InMemorySaver`，thread_id = task_id；`AsyncPostgresSaver`（plain `postgresql://` DSN）为 stretch |
| OCR 主备 | `OCR_PROVIDER=qwen_vl`（默认）：`QwenVLClient.ocr_page` 用 `qwen3-vl-plus` 返回近似 bbox，字段 `source_type=vlm`、`confidence=null`、`anchor_precision=crop`；`OCR_PROVIDER=aliyun` 时用 `RecognizeAdvanced`，Qwen-VL 作备用。可用模型以账号 `models.list` 为准 |
| DeepSeek | `complete_json(system, user, *, prompt_version, rule_version, node, temperature, max_tokens, timeout, images) -> LLMResult`，数据在 `.data` |
| 解析管线 | `ParsePipeline.parse(doc_type, material_id, sha256, data, *, rule_version) -> ParseResult`；低质只记录 quality，不生成疑点 |
| 数据模型 | 9 张表；JSON 用 `JSON().with_variant(JSONB,"postgresql")`；主键 `new_id(prefix)` = `prefix_<uuid4hex>` |
| 会话/初始化 | `session.py` 提供 `create_all`/`drop_all`/`get_db`；`db/init_db.py` 唯一 `init_db()`，只种演示账号 |
| 配置 | `CACHE_DIR` 单一目录，`Settings.llm_cache_dir/ocr_cache_dir/vlm_cache_dir` 为属性；不读 `CACHE_DIRS` |
| 存储 | `save_upload/save_page(...,redacted=)/save_crop/save_report/read_bytes/resolve_saved` |
| 掩码 | `mask_value`/`mask_payload(payload)`/`redact_text`；reveal 审计由路由写 `audit_logs` |
| LLM 缓存 | `make_key(*parts)`/`get_cached(kind,key)`/`put_cached(kind,key,payload)`；键含 model/prompt/rule/temperature |
| OCR 预处理 | `np_to_png/quality_report/redact_pii/crop_image/laplacian_var/glare_ratio/estimate_skew`；无 `quality.py` |
| PDF/抽取 | `text_pages/render_page/word_blocks`；`regex_extract`/`llm_extract`/`FIELD_SPECS` |
| 规则引擎 | `RuleEngine(pack).evaluate_layer(layer, ctx)`；求值器 `(ctx, rule)`；一致性 `rules/consistency.py` 含 `X-NAME/ID/ORG/DATE` |
| 种子 | `generate_scenario(scenario, out_root) -> dict`；`scenarios.yaml` 用 `documents.<type>.fields`；固定 `np.random.seed(20261129)` |
| 图接口 | `initial_state(task_id=..., application_id=..., ...)`；`build_plan(*, intent, materials, changed_material_ids, rule_version, prompt_version, model_id, doc_hashes)`；`classify_intent(query, *, status, verdict, llm, rule_version)` |
| 记忆 | `load_memory(session,...)`/`build_memory_updates(...)`；intake 读、finalize 写，主智能体只读 |
| 服务 | `task_service.create_task/resume_task`；`review_service` 提供申报单/材料/疑点/裁决；`render_report(state,doubts,verdict)` 用 `str.format`，不依赖 Jinja 报告模板 |
| API | `/api/doubts/{id}/evidence/{index}` 与 `/reveal`；裁决 `/decision` 写库，`/resume` 只恢复 |
| 增量 | 逻辑在 `graph/nodes.py` + `review_service.replace_material`；不建 `incremental.py`；跳过依赖 `cache_key = sha:prompt:model` 与 `parse_status` |
| 判定真值表 | 任一 `needs_correction` 或未处理/已接受 blocker → 需补正；blocker 全驳回 → 通过（人工覆盖）；仍有未处理 major → 待人工复核；其余 → 通过 |
| 测试库 | SQLite + `JSONType` + `aiosqlite`；replay 目录由 `CACHE_DIR` 指向测试临时目录 |
| 依赖 | 无 redis/minio/cryptography；显式 `greenlet`、`PyYAML`、`aiosqlite` |

### 阶段 0：环境与外部能力验证（0.5 天）

先写两个一次性验证脚本，验证不通过则先降级，不进入功能开发。

#### 1. `scripts/check_env.py`（创建）

- **作用**：读取 `.env`，依次验证 PostgreSQL 连接、DeepSeek JSON 输出、主 OCR（Qwen-VL）与备用阿里云 OCR 识别一张测试图。主 OCR 可用即通过；备用失败只提示。输出每项的状态、耗时、原始响应摘要。
- **行为**：任一项失败不抛异常退出，而是打印失败原因和降级建议（例如 `OCR 失败 → 使用 PyMuPDF 文本层`），退出码 1 表示至少一项失败。
- **约束**：只读外部服务，不写业务表；API key 从环境读取，不打印完整 key。

#### 2. `scripts/record_fixtures.py`（创建）

- **作用**：对 `data/demo` 下的样例材料跑一次真实解析与抽取，把 DeepSeek/OCR 的请求与响应按完整四元组写入 `.cache/llm`、`.cache/ocr`，供 `replay` 模式使用。
- **行为**：复用 `src/app/parsing/pipeline.py` 与 `src/app/llm/adapters.py`；支持 `--only ocr|llm|vlm`、`--force` 重录。
- **约束**：录制文件必须包含 `model_id`、`prompt_version`、`created_at`、原始响应，便于审计。

### 阶段 1：工程骨架、数据库与仿真数据（1 天）

#### 3. `requirements.txt`（创建）

- **作用**：锁定依赖。Day-0 验证后写入实测版本：`fastapi`、`uvicorn[standard]`、`pydantic` v2、`pydantic-settings`、`sqlalchemy` 2.x、`asyncpg`、`psycopg[binary]`、`openai`、`alibabacloud-ocr-api20210707`、`pymupdf`、`pillow`、`numpy`、`opencv-python-headless`、`reportlab`、`jinja2`、`python-multipart`、`sse-starlette`、`langgraph`、`langgraph-checkpoint-postgres`、`pyjwt`、`pytest`、`pytest-asyncio`、`ruff`。
- **注意**：不引入 `redis`、`minio`、`dashscope`；DeepSeek 与 Qwen-VL 主 OCR 都走 OpenAI 兼容接口，不需要额外 SDK。`OCR_PROVIDER=qwen_vl` 时 Qwen-VL 为主、阿里云为备用。

#### 4. `.env.example`（修改）

- **作用**：只保留范围 B 需要的变量：`APP_ENV`、`DATABASE_URL`、`SYNC_DATABASE_URL`、`JWT_SECRET`、`DEEPSEEK_*`、`ALIYUN_*`、`DASHSCOPE_*`、`EXTERNAL_MODE`、`CACHE_DIRS`、`GRAPH_CHECKPOINTER`、`UPLOAD_MAX_MB`。移除 Redis/MinIO 变量，避免误导。

#### 5. `docker-compose.yml`（创建）

- **作用**：只启动 `postgres:16`（健康检查、volume `pgdata`）与可选的 `api` 服务；`api` 使用 `Dockerfile` 构建，依赖 PostgreSQL healthy。
- **决策**：开发与演示时应用本体在 Windows venv 运行，Compose 默认只跑数据库；README 提供 `docker compose --profile full up` 的可选全量模式。

#### 6. `Dockerfile`（创建）

- **作用**：`python:3.12-slim`，安装 `libgl1`、`libglib2.0-0`（OpenCV 依赖），复制依赖并安装，运行 `uvicorn src.app.main:app`。
- **注意**：不把 `.env` 或 `data/` 打进镜像。

#### 7. `src/app/config.py`（创建）

- **作用**：`Settings(BaseSettings)`，字段与 `.env.example` 一一对应；提供 `settings` 单例和 `get_settings()`。
- **接口**：`ExternalMode(str, Enum): live | replay | auto`；`Settings.ocr_provider`（`qwen_vl` / `aliyun`）、`Settings.external_mode`、`Settings.database_url`、`Settings.sync_database_url`、`Settings.cache_dir` 及其 `llm_cache_dir`/`ocr_cache_dir`/`vlm_cache_dir` 属性。

#### 8. `src/app/db/models.py`（创建）

- **作用**：SQLAlchemy 2.0 声明式模型，v1 九张表：`User`、`Application`、`Material`、`ExtractedField`、`Doubt`、`ReviewAction`、`Task`、`ApplicantMemory`、`AuditLog`。解析缓存并入 `Material`，证据并入 `Doubt.evidence_json`，规则快照与成本并入 `Task`。
- **接口**：字段与 Technical Plan 第 11 节一致；JSON 用 `JSON().with_variant(JSONB, "postgresql")`；时间字段统一 `DateTime(timezone=True)`；主键使用 `new_id(prefix)`（`prefix_<uuid4hex>`）。
- **约束**：不存 Pydantic 对象；`Task.plan_json`、`Task.trace_json` 存 JSON 字符串/JSONB。

#### 9. `src/app/db/session.py`（创建）

- **作用**：`create_async_engine`、`async_sessionmaker`、`get_session()` 依赖、`init_db()`（`Base.metadata.create_all`）、`session_scope()` 上下文管理器。
- **决策**：演示版本不使用 Alembic；表结构变更通过 `scripts/reset_db.py` 重建。README 说明生产应使用迁移。

#### 10. `src/app/db/init_db.py`（创建）

- **作用**：建表、写入默认规则包快照、写入三个演示账号（applicant/reviewer/admin，密码 PBKDF2 哈希）和两条申请人记忆种子。
- **幂等**：按 username/version 判重，可重复执行。

#### 11. `src/app/core/security.py`（创建）

- **作用**：`hash_password`/`verify_password`（`hashlib.pbkdf2_hmac`，随机 salt，迭代 260000）；`create_access_token(subject, role)`、`decode_token(token)`；`Role` 枚举。
- **依赖**：`PyJWT`，不使用 passlib/bcrypt，避免 Windows 二进制依赖。

#### 12. `src/app/core/masking.py`（创建）

- **作用**：`mask_value(field_name, value)`：身份证保留前 3 后 4，银行卡保留后 4，手机号保留前 3 后 4；`reveal_value(...)` 返回原文并触发审计。
- **规则**：默认所有响应经过 `mask_payload(role, payload)`；`reviewer/admin` 仍需显式调用 reveal 接口才看原文。

#### 13. `src/app/core/audit.py`（创建）

- **作用**：`record_audit(session, actor, role, action, resource, detail, request)`；写入 `audit_logs`；失败不阻断主流程，但写应用日志。
- **字段**：`action` 枚举 `login / upload / review_start / doubt_decision / reveal_field / download_report / resume`。

#### 14. `src/app/core/events.py`（创建）

- **作用**：进程内事件总线。`TaskEventBus` 维护 `dict[task_id, list[asyncio.Queue]]`；`publish(task_id, event)` 向所有订阅者投递；`subscribe(task_id)` 返回异步生成器；任务结束投递 `done` 并清理。
- **约束**：单进程有效；多 worker 不在范围。事件结构固定：`{type, task_id, node, status, detail, ts}`。

#### 15. `src/app/core/ids.py`（创建）

- **作用**：`new_id(prefix)`、`stable_doubt_id(rule_id, doc_type, field, normalized_value)`（sha1 前 12 位）、`sha256_file(path)`、`sha256_bytes(data)`、`canonical_json(obj)`。

#### 16. `src/app/storage/files.py`（创建）

- **作用**：本地文件存储。`save_upload(application_id, material_id, version, data, suffix)`、`read_file(path)`、`page_image_path(material_id, page, redacted=False)`、`crop_path(doubt_id, index, redacted=False)`、`report_path(application_id, version)`；所有路径由服务端拼接，拒绝客户端路径。默认返回脱敏页路径，原文路径只能由 reveal 服务读取。
- **约束**：目录不存在时创建；写文件使用临时文件 + `os.replace` 原子替换。

#### 17. `src/app/seed/scenarios.yaml`（创建）

- **作用**：声明两个演示场景、4 类文档、字段值、预埋缺陷和期望检出的规则 ID。示例结构：

```yaml
scenarios:
  - app_no: PR-2026-0001
    applicant: {name: 张伟, id_number: ..., ...}
    documents:
      application_form: {...}
      id_card: {...}
      degree_certificate: {name: 张玮, ...}   # 姓名冲突
      social_security: {months: 2, employer: XX科技有限公司, ...}
    expected_rules: [L3-AMOUNT-001, L4-SS-001, X-NAME-001, X-ID-001, X-ORG-001, L2-CONF-001]
  - app_no: PR-2026-0002
    missing: [social_security]                 # 缺件短路演示
```

#### 18. `src/app/seed/generate_materials.py`（创建）

- **作用**：读取 `scenarios.yaml`，用 `reportlab` + `UnicodeCIDFont("STSong-Light")` 生成中文 PDF；用 PyMuPDF 渲染页面，用 PIL 加旋转 ±1.5°、高斯模糊、JPEG 压缩、反光渐变、印章遮挡；为指定文档生成 v2 修正版。
- **接口**：`generate_scenario(app_no, out_dir) -> list[GeneratedDoc]`；`GeneratedDoc(path, doc_type, defects, is_scanned)`。
- **输出**：`data/demo/{app_no}/{doc_type}_v{n}.pdf` 与 `manifest.json`（文档类型、哈希、缺陷、期望规则）。
- **可复现**：固定 `random.seed(20261129)` 与 `numpy.random.default_rng(20261129)`。
- **6 类预埋缺陷**：姓名不一致（学历证书"张玮" vs 申请表"张伟"）、证件号不一致（社保 vs 申请表）、单位名称核心词不一致（申请表"江州云帆科技有限公司" vs 社保"江州云帆数码科技有限公司"）、社保月份不足（2 个月）、扫描件低质（身份证模糊/反光）、金额大小写不一致（申请表）。第二场景缺社保，用于 L1 短路。

#### 19. `src/app/seed/__init__.py`、`scripts/seed_demo.py`（创建）

- **作用**：`seed_demo.py --reset` 清空演示数据、调用生成器、创建申报单与材料记录、写入预期的申请人记忆；`--app PR-2026-0001` 只重建单份。

### 阶段 2：适配器、解析与抽取（1 天）

#### 20. `src/app/llm/adapters.py`（创建）

- **作用**：统一 LLM 入口。
  - `DeepSeekClient.complete_json(system, user, schema, images=None, temperature=0) -> dict`：使用 `openai.AsyncOpenAI(base_url=settings.deepseek_base_url)`；请求 `response_format={"type":"json_object"}`；提示词要求"只输出 JSON"并给示例；`finish_reason` 不是 `stop` 时重试；最多 2 次重试，仍失败抛 `LLMFormatError`。
  - `QwenVLClient.describe(image_bytes, prompt) -> dict` `[stretch]`：DashScope OpenAI 兼容接口，`image_url` 使用 base64 data URI；返回文本、字段、理由，不要求像素 bbox。v1 不接线，仅保留适配器与配置项。
- **缓存**：`llm/cache.py` 提供 `make_key(model, prompt_version, rule_version, temperature, system, user, image_hashes)`、`get_cached(kind,key)`、`put_cached(kind,key,payload)`；`EXTERNAL_MODE=replay` 时缺缓存抛 `ReplayMissError`；`auto` 时真实调用并写缓存。
- **成本**：每次调用把模型、prompt_version、token、延迟、cached 写入 `tasks.cost_json` 与结构化日志。
- **降级**：`live` 超时 20 秒、`auto` 超时 8 秒后回落缓存或抛错，由调用方决定。

#### 21. `src/app/llm/prompts.py`（创建）

- **作用**：集中管理提示词模板和 `PROMPT_VERSION`：`INTENT_PROMPT`、`PLAN_PROMPT`、`EXTRACT_{doc_type}_PROMPT`、`EXPLAIN_PROMPT`。每个模板包含输出 JSON 示例、禁止项（不得编造、不得改判）、证据锚点要求。

#### 22. `src/app/ocr/adapters.py`（创建）

- **作用**：备用 OCR 适配器 `AliyunOCRClient.recognize(image_bytes) -> OcrPage`；使用 `alibabacloud_ocr_api20210707` 的 `RecognizeAdvanced`；返回 `blocks: list[OcrBlock(text, bbox, confidence)]` 和整页置信度。主 OCR 为 `QwenVLClient.ocr_page`，阿里云只在 `OCR_PROVIDER=aliyun` 或 Qwen-VL 失败时启用。
- **降级**：`ALIYUN_ACCESS_KEY_ID` 缺失或调用失败时，若 `EXTERNAL_MODE != live` 则使用缓存；否则抛 `OCRUnavailableError`，由解析链切到 PyMuPDF 文本层，文本层也没有时生成 L2 低质疑点并要求重新上传，不调用 VLM。
- **缓存**：按图片 sha256 + OCR 版本缓存 JSON。

#### 23. `src/app/ocr/preprocess.py`（创建）

- **作用**：`render_pdf_page(pdf_bytes, page_index, dpi=200) -> np.ndarray`（PyMuPDF）；`deskew(image) -> (image, angle)`；`to_png_bytes(image)`。
- **约束**：不改变原始文件；所有变换记录在 `parser_chain_json`。

#### 24. `src/app/ocr/quality.py`（创建）

- **作用**：`page_quality(image, ocr_page) -> QualityReport`：Laplacian 方差（模糊）、过曝像素比例（反光）、估计旋转角、OCR 平均置信度、文本块数量。阈值来自 L2 规则 YAML，不硬编码在函数里。

#### 25. `src/app/parsing/schemas.py`（创建）

- **作用**：Pydantic 模型：`BBox(x0,y0,x1,y1, coordinate="pixel", page_index=1)`、`OcrBlock`、`OcrPage`、`QualityReport`、`FieldValue`、`ExtractedDocument`、`ParsedDocument`、`ParseResult`。
- **约束**：所有模型可 `model_dump(mode="json")` 后存入 State；State 中只放 dict。

#### 26. `src/app/parsing/pdf.py`（创建）

- **作用**：`open_pdf(data) -> PdfInfo(page_count, has_text_layer, pages)`；`extract_text_layer(data) -> list[TextPage]`，返回按页的词/行与 bbox。
- **决策**：文本层字符数 ≥ 50 且覆盖主要区域时走文本层路径。

#### 27. `src/app/parsing/extract.py`（创建）

- **作用**：`extract_fields(doc_type, parsed, llm) -> list[FieldValue]`。文本层走 `REGEX_EXTRACTORS[doc_type]`；OCR 文本走 `DeepSeekClient.complete_json` + 文档类型 Schema；两者统一返回带证据的 `FieldValue`。
- **约束**：LLM 返回的字段必须能在原文中找到 `source_text`；找不到则丢弃并记 `evidence_missing`。

#### 28. `src/app/parsing/pipeline.py`（创建）

- **作用**：`ParsePipeline.parse(material, file_bytes, mode) -> ParseResult`，实现 Technical Plan 第 8 节的链路：文本层 → OCR → 低质判定 → 抽取；低质页生成 L2 疑点，不调用 VLM。写 `parser_chain_json`、缓存键、每页 PNG。
- **接口**：返回 `ParsedDocument`（页数、每页文本块、质量）、`list[FieldValue]`、`chain`（`["text_layer"]` / `["ocr"]` / `["ocr","vlm"]`）。
- **失败策略**：单页失败不杀整个任务，标记 `page_status=unparseable`，生成 L2/L1 疑点；全部页失败时返回 `status=failed`。

#### 29. `src/app/parsing/normalizers.py`（创建）

- **作用**：`normalize_name`、`normalize_id`、`normalize_org`（去后缀、括号、空白，查记忆别名）、`parse_date`（支持 `YYYY-MM-DD`、`YYYY年M月D日`、`YYYY/MM/DD`）、`chinese_amount_to_number`、`luhn_check`、`id_checksum_valid`、`similarity`（编辑距离/相似度）。
- **约束**：所有归一化是纯函数，单元测试覆盖边界。

### 阶段 3：规则、一致性与图（1 天）

#### 30. `src/app/rules/packs/l1_completeness.yaml`、`l2_quality.yaml`、`l3_format.yaml`、`l4_eligibility.yaml`（创建）

- **作用**：规则内容。每条规则固定字段：`id`、`layer`、`category`、`title`、`basis`、`severity`、`evaluator`、`params`、`suggestion`。
- **数量目标**：L1 3 条、L2 4 条、L3 6 条、L4 7 条；必须覆盖 6 类预埋缺陷。全部为确定性求值，不设 advisory 规则。

#### 31. `src/app/rules/loader.py`（创建）

- **作用**：读取 `packs/*.yaml`、校验必填字段、按 layer 分组、用每个文件的 `version` 汇总版本并计算 bundle hash；`load_rule_pack() -> dict`，规则快照写入 `tasks.rule_snapshot_json`，不单独建表。

#### 32. `src/app/rules/evaluators.py`（创建）

- **作用**：求值器注册表。每个函数签名 `(ctx: RuleContext, params: dict) -> list[Finding]`；`RuleContext` 提供 `application`、`fields`、`docs`、`memory`、`as_of_date`。包含：`required_docs_present`、`min_pages`、`file_non_empty`、`ocr_confidence`、`blur_score`、`glare_ratio`、`rotation`、`id_checksum`、`date_parseable`、`amount_case_match`、`name_length`、`luhn`、`phone_format`、`age_limit`、`education_min`、`social_security_months`、`bank_name_match`、`subsidy_amount_standard`、`employer_city`、`required_field_present`。全部确定性，不注册 `llm_advisory_reason`。

#### 33. `src/app/rules/engine.py`（创建）

- **作用**：`RuleEngine.evaluate(layer, ctx, rule_pack) -> list[Finding]`；只运行指定层；异常规则记为 `rule_error` 疑点，不中断整层；确定性排序（规则 ID 升序）。

#### 34. `src/app/skills/contracts.py`（创建）

- **作用**：`TaskEnvelope`、`ResultEnvelope`、`Finding`、`Evidence` 的 Pydantic 模型；提供 `ok()`、`partial()`、`failed()` 构造器；所有技能只返回这些结构。

#### 35. `src/app/skills.py`（创建；以下技能合并在一个文件，不按技能拆文件）

- **作用**：把阶段 2、3 的能力包装成统一技能入口。每个技能只做一件事，返回 `ResultEnvelope`。
- **`consistency_skill`**：`compare(fields, doc_types) -> list[Conflict]`；按字段分组，归一化后比对；冲突保留两侧证据；输出 `needs_human=True`。
- **`explain_skill`**：一次 DeepSeek 调用，输入是疑点 + 证据原文（截断到 800 字/条），输出解释与补正建议；失败时使用规则 `suggestion` 兜底。
- **`report_skill`**：Jinja2 模板渲染 HTML，不调用 LLM。

#### 36. `src/app/graph/state.py`（创建）

- **作用**：`AuditState(TypedDict)`，字段与 Technical Plan 第 4 节完全一致；所有并行写的键使用 `Annotated[list[dict], operator.add]`；提供 `initial_state(application, materials, user_query, memory)`。
- **约束**：State 内不含 Pydantic、bytes、Path；日期用 ISO 字符串。

#### 37. `src/app/graph/intents.py`（创建）

- **作用**：`Intent` 枚举、`classify_intent(query, application_state, llm) -> IntentResult`；LLM JSON 失败或置信度 < 0.6 时用关键词规则；`IntentResult(intent, confidence, rationale, slots)`。

#### 38. `src/app/graph/planner.py`（创建）

- **作用**：`build_plan(intent, materials, changed_ids) -> PlanSpec`，只在 REVIEW 分支调用。`template_id` 由 `changed_ids` 决定（空为 `FULL_AUDIT`，非空为 `INCREMENTAL_AUDIT`）；`parse_doc_ids` 为待解析材料；`short_circuit` 默认 true。`plan_hash = sha256(canonical_json({PlanSpec, rule_pack_version, prompt_version, model_id, doc_hashes}))`，没有 `steps`、技能目录、合法顺序或 8 步上限。
- **决策**：`ASK/STATUS` 不生成计划。

#### 39. `src/app/graph/memory.py`（创建）

- **作用**：`MemoryManager.load(applicant_id)` 读 `applicant_memory` 与上一单裁决；`MemoryManager.update(application, doubts, decisions)` 写回事实摘要、单位别名、裁决统计；`merge_alias` 供归一化使用。
- **约束**：记忆值只用于提示和归一化，不直接作为规则输入；返回 `memory_hits` 供 UI 展示。

#### 40. `src/app/graph/nodes.py`（创建；以下节点函数合并在一个文件）

- `intake.py`：加载申报单/材料/记忆，计算变更哈希，写 `changed_material_ids`。
- `classify_intent.py`：先走 STATUS 关键词，再调用 DeepSeek 区分 REVIEW/ASK，写 `intent`；`supervisor_plan.py`：调用 `build_plan`，写 `plan/plan_hash`，发布 `intent`/`plan` 事件。
- `l1.py`：运行 L1，写 `findings`；返回 `short_circuit` 标记。
- `parse.py`：`parse_document` 节点，调用 `ParsePipeline` + `extract_fields`，写 `parsed_docs`/`extracted_fields`；发布节点事件；支持 `skipped`（哈希未变）。
- `l2.py`：运行 L2 质量规则。
- `l3.py` / `l4.py`：运行对应层规则。
- `consistency.py`：调用一致性技能，写 `conflicts`。
- `aggregate.py`：把 `findings + conflicts` 去重、合并、生成稳定 ID、按严重等级/层排序，写 `doubts`。
- `explain.py`：调用 `explain_skill`，把解释写入 `doubt_explanations`（不改变 severity/status）；`finalize` 把解释合并进 `doubts.description` 并优先采用其补正建议写入 `doubts.suggestion`，持久化后 API 与工作台可读取。
- `human.py`：`interrupt({doubts, summary})`；恢复后写 `human_decisions`，所有持久化放在 interrupt 之后；每个节点只有一个 interrupt。
- `answer.py`：问答意图的只读节点，从数据库读取疑点/状态并生成回答，不跑审核。
- `finalize.py`：先算 `system_verdict`（存在未处理的 blocker → 需补正；只有 major/minor → 待人工复核；无 → 通过），再应用人工裁决覆盖：所有 blocker 被 `accepted` 且无 `needs_correction` → 需补正；所有 blocker 被 `dismissed` 且无 `needs_correction` → 通过并标注"人工覆盖"；任一 `needs_correction` → 需补正；系统永不产生"驳回"。写 `tasks.verdict`、报告、记忆、审计。

#### 41. `src/app/graph/routers.py`（创建）

- **作用**：`route_after_l1`、`route_after_l2`、`route_after_intent`、`route_after_review`；返回节点名或 `Send` 列表；短路条件只由 blocker 级 L1/L2 触发。

#### 42. `src/app/graph/builder.py`（创建）

- **作用**：`build_graph(checkpointer)`：注册节点、边、条件边、`Send` 扇出；`compile(checkpointer=...)`；提供 `get_graph()` 单例。
- **约束**：`parse_document` 与三类校验使用 `Send`；`join_parse`、`join_checks` 是两个显式屏障节点（空操作，仅用于扇入）。

#### 43. `src/app/graph/checkpointer.py`（创建）

- **作用**：v1 固定 `InMemorySaver`，单进程演示；`AsyncPostgresSaver` 需要 plain `postgresql://` DSN、`await setup()` 和 async 连接，作为 `[stretch]`，不与 `ainvoke` 混用同步 saver。
- **约束**：`thread_id = f"{application_id}:{version}"`；HITL 恢复使用同一 thread_id。

### 阶段 4：服务层、API 与工作台（1 天）

#### 44. `src/app/services/task_service.py`（创建）

- **作用**：任务创建、后台执行、事件发布、状态更新。`start_review(application_id, query, user) -> task_id` 创建 `tasks` 行，`asyncio.create_task(run_graph(...))`；`run_graph` 使用 `graph.ainvoke(initial_state, config={"configurable":{"thread_id": ...}})`；捕获异常并写 `error` 事件。
- **约束**：同一申报单同时只允许一个运行任务（进程内 `asyncio.Lock` 字典）。

#### 45. `src/app/services/review_service.py`（创建）

- **作用**：编排上传、替换、查询、裁决、恢复；提供 `create_application`、`add_material`、`replace_material`、`list_doubts`、`decide_doubt`、`resume_task`、`get_report`。
- **增量**：`replace_material` 写新版本、标记 `changed_material_ids`、以 `REVIEW` 意图启动增量任务（模式由材料状态推断）。

#### 46. `src/app/services/report_service.py`（创建）

- **作用**：`render_report(application, doubts, decisions) -> html`；模板 `web/templates/report.html`；结论按 finalize 的优先级生成——未处理 blocker 或任一 `needs_correction` → "需补正"；blocker 全部 dismissed 且无补正 → "通过（人工覆盖）"；无 blocker/major → "通过预审"；其余 → "待人工复核"。不自动产生"驳回"。

#### 47. `src/app/api/deps.py`（创建）

- **作用**：`get_current_user`（解析 JWT）、`require_roles(*roles)`、`get_db`；所有响应经掩码中间件。

#### 48. `src/app/api/routes.py`（创建；以下路由合并在一个文件）

- **作用**：按 Technical Plan 第 12 节实现路由；请求/响应使用 Pydantic 模型；上传校验扩展名、大小、页数上限；SSE 使用 `EventSourceResponse`。
- **约束**：所有涉及敏感字段的响应默认掩码；`/api/doubts/{id}/evidence/{index}` 默认返回脱敏页，`/reveal` 需角色与理由并写审计；读取文件前校验申报单归属。

#### 49. `src/app/main.py`（创建）

- **作用**：创建 FastAPI 应用、注册路由、挂载静态文件（仅 CSS/JS，不挂载 `data/`）、启动时 `init_db` + 规则包快照 + graph 编译、关闭时释放资源；Jinja2 模板配置；全局异常处理返回 JSON `{code,message,trace_id}`。

#### 50. `src/app/web/templates/base.html`、`login.html`、`workbench.html`、`report.html`（创建）

- **作用**：服务端渲染页面。`workbench.html` 包含材料清单、指令输入、意图/计划卡片、节点时间线、疑点列表、脱敏证据弹层（带 reveal 入口）、裁决表单、审计面板；`report.html` 独立可打印。
- **约束**：不引入打包工具；模板只做展示，业务数据由 API 返回。

#### 51. `src/app/web/static/app.js`、`styles.css`（创建）

- **作用**：`app.js` 负责登录态、上传、`EventSource` 订阅、疑点选择、脱敏证据图定位、reveal 请求、裁决提交、轮询兜底；`styles.css` 提供工业工作台布局（左中右三栏、疑点严重等级色、证据高亮框、精度标签）。
- **约束**：原生 JS，无框架；所有用户输入通过 `textContent` 或转义模板插入，避免 XSS。

### 阶段 5：集成、彩排与缓冲（0.5 天）

测试文件在阶段 1-4 随功能编写；本阶段只做集成测试、端到端彩排、演示脚本与故障回退。

#### 52. `src/app/services/incremental.py`（创建）

- **作用**：`diff_materials(old, new)`、`affected_rule_layers(changed_doc_types)`、`merge_doubt_diff(old_doubts, new_doubts) -> {new, persisted, resolved}`；提供 `skipped_nodes` 供 trace。

#### 53. `tests/conftest.py`（创建）

- **作用**：测试数据库（SQLite 或临时 PostgreSQL schema）、假 LLM/OCR 适配器、样例 `ParsedDocument`、`TestClient` fixture；所有外部调用默认 `replay` 且从 `tests/fixtures` 读取。

#### 54. `tests/unit/`（创建）

- `test_normalizers.py`：姓名/身份证/单位/日期/金额/模糊匹配边界。
- `test_rules_l1.py`、`test_rules_l2.py`、`test_rules_l3.py`、`test_rules_l4.py`：每条规则的命中/不命中/边界值；L2 覆盖置信度、模糊、反光、旋转，并断言文本层页面不触发三项图像规则。
- `test_consistency.py`：姓名差一字、单位后缀、金额大小写、日期格式、缺字段。
- `test_doubt_ids.py`：稳定 ID 跨运行一致，证据合并。
- `test_planner.py`：模板选择（全量/增量）、文档子集、`short_circuit` 默认值、哈希稳定。
- `test_intent_fallback.py`：LLM 失败时关键词兜底。
- `test_masking.py`：角色掩码与 reveal。

#### 55. `tests/integration/`（创建）

- `test_graph_full.py`：4 份材料、假适配器，断言 6 类疑点、结论、事件顺序。
- `test_graph_short_circuit.py`：缺社保，断言不进入解析、直接生成 L1 疑点。
- `test_graph_incremental.py`：替换学历证书 v2，断言只解析该文档、姓名冲突 resolved、其余 persisted。
- `test_adapters_replay.py`：replay 缺失时抛错、auto 命中缓存、live 超时熔断。

#### 56. `tests/e2e/test_api_flow.py`（创建）

- **作用**：`TestClient` 走登录 → 建单 → 上传 → 启动 → SSE 收到 await_human → resume → 报告；断言鉴权、掩码和审计记录。

#### 57. `scripts/demo_rehearsal.py`（创建）

- **作用**：真实 HTTP 端到端彩排：`seed_demo.py --reset`、启动服务、登录、上传、预审、裁决、替换、增量复核、报告；断言耗时、疑点数、结论；打印一份可读报告。

#### 58. `scripts/run_local.ps1`（创建）

- **作用**：Windows 一键启动：激活 venv、启动 PostgreSQL（Compose）、`uvicorn src.app.main:app --reload`；环境变量缺失时给出提示。

#### 59. `README.md`（创建）

- **作用**：项目介绍、架构图、快速启动、演示账号、环境变量、Demo 脚本、降级说明、生产方案差异（Redis/MinIO/KMS）、已知限制。

#### 60. `docs/demo_script.md`（创建）

- **作用**：面试演示分步脚本、每步要讲的一句话、预期界面、故障回退（断网/API 超时/Docker 失败/服务崩溃）、彩排检查表。

#### 61. `docs/designs/人才补贴申报材料预审系统.md` 与 `docs/designs/README.md`（创建）

- **作用**：设计文档定稿与索引；最终文件为 `docs/designs/人才补贴申报材料预审系统.md` 与 `docs/designs/README.md`（修改/定稿，不是新建）。

### 测试与验证计划

1. **构建与静态检查**：`ruff check src tests scripts`；`ruff format --check`；Python 导入检查 `python -c "import src.app.main"`。
2. **单元测试**：`pytest tests/unit -q`，覆盖归一化、L1/L3/L4 规则、一致性、疑点 ID、计划校验、意图兜底、掩码。
3. **集成测试**：`pytest tests/integration -q`，覆盖完整图、缺件短路、文档级增量、适配器回放/熔断。
4. **端到端**：`pytest tests/e2e -q`；`python scripts/demo_rehearsal.py`。
5. **环境验证**：`python scripts/check_env.py` 三家外部服务全部连通；`EXTERNAL_MODE=replay` 时断网仍可跑通。
6. **演示验收**：
   - `PR-2026-0001` 检出 6 类预埋缺陷，结论"需补正"。
   - `PR-2026-0002` 缺社保，L1 短路，不调用 OCR/LLM。
   - 替换学历证书 v2 后，姓名疑点 resolved，其余 persisted，trace 显示跳过节点。
   - 人工裁决写入 `review_actions` 与 `audit_logs`；掩码与 reveal 生效。
   - 全程 `replay` 模式 ≤ 30 秒，`live` 模式 ≤ 90 秒。
7. **失败演练**：断网、单家 API 超时、Docker 未启动、数据库连接失败，确认降级与提示。

### 实施顺序与检查点

| 阶段 | 必须完成的验证 | 不通过时的降级 |
| --- | --- | --- |
| 0 | 三家 API 连通、PG16 建表、一份中文 PDF 可解析 | 文本层替代 OCR；MemorySaver 替代 PostgresSaver |
| 1 | `seed_demo.py` 生成两份材料；`init_db` 可重复执行 | 减少文档类型到 3 类 |
| 2 | 4 类文档抽取字段带页码/坐标/置信度 | 降低抽取字段数；低质页只出 L2 疑点，不接 VLM |
| 3 | 完整图 + 短路 + 增量集成测试通过 | 减少非关键 L2 规则；关闭增量，只做全量 |
| 4 | 工作台走通上传→预审→裁决→报告 | 工作台只保留疑点表 + 证据弹层 |
| 5 | 彩排 ≤ 30 秒、断网回放通过 | 缓存全部响应；录屏兜底 |

--------------------------------------------------------------------------------

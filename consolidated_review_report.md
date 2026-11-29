# Consolidated EGM Review Report

**Target:** `docs/designs/人才补贴申报材料预审系统.md`
**Process:** brainstorm（7 路 Goldfish）→ draft → Stage 5 Zoom Out → Stage 6 Comprehension → Stage 7 Critic → Stage 8 Intermediate Zoom Out → Stage 9 Implementation Readiness

## Reviewer Status

| Stage | Reviewers | Status |
| --- | --- | --- |
| Brainstorm | design_critic, codebase_details, zoom_out, comprehension, implementation_readiness, structural, inventive_catalyst | 7/7 completed |
| Stage 5 | zoom_out, inventive_catalyst | 2/2 completed |
| Stage 6 | comprehension | completed |
| Stage 7 | design, structural, style | 3/3 completed |
| Stage 8 | zoom_out | completed |
| Stage 9 | implementation_readiness, codebase_details, style | 3/3 completed |

## 阻断级问题与处置

| # | 问题 | 阶段 | 处置 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 原范围约 15-20 人日，3-5 天做不完 | Brainstorm | 选范围 B：PG + 本地文件、4 类材料、文档级增量、去掉 VLM/ReAct/advisory | 已解决 |
| 2 | 现场依赖三家真实 API，断网即失败 | Brainstorm | `live/replay/auto` 适配器 + 录制；默认 replay；熔断降级 | 已解决 |
| 3 | 确定性审计与 LLM 动态规划矛盾 | Brainstorm | LangGraph 唯一调度；规则权威；LLM 只做意图、抽取、解释 | 已解决 |
| 4 | 多智能体装饰性 | Brainstorm | 两个真实推理点 + 类型化技能；对外明确边界 | 已解决 |
| 5 | 证据图片绕过字段掩码 | Stage 5 | 默认脱敏页；原文走 reveal + 审计；证据 JSON 只存脱敏文本 | 已解决 |
| 6 | "无证据不出疑点"与 VLM 无坐标矛盾 | Stage 5 | VLM 移出 v1；低质页由 L2 疑点要求重新上传；引入 `anchor_precision` 梯度 | 已解决 |
| 7 | 入口路由在意图写入之前分支 | Stage 6 | 增加 `classify_intent` 前置节点；STATUS 关键词先行 | 已解决 |
| 8 | plan_hash 两套定义 | Stage 6/8 | 统一为 `sha256({PlanSpec, rule_pack, prompt, model, doc_hashes})`；删除 steps/8 步 | 已解决 |
| 9 | 6 类缺陷未映射到规则 ID | Stage 6 | 增加缺陷→规则 ID 表；验收改为"各命中一条，总数可多于 6" | 已解决 |
| 10 | state_version 用疑点 updated_at，人工裁决后自拒绝 | Stage 7 | 改为 `sha256(plan_hash + rule_pack_version)`，任务开始固定 | 已解决 |
| 11 | 单位名归一化抹平"股份"差异 | Stage 7 | 样例改为"云帆科技"vs"云帆数码科技"；只合并同核后缀 | 已解决 |
| 12 | PlanSpec 消费点引用不存在的 `dispatch_checks` | Stage 7 | 改为 `route_after_l2`；PlanSpec 收敛为 3 字段，仅 REVIEW 创建 | 已解决 |
| 13 | PlanSpec/plan_hash 旧写法残留在实施附录 | Stage 8 | 重写 item 38；删除 steps/8 步/validate_plan | 已解决 |
| 14 | 35 文件声明与 61 项清单不符 | Stage 8 | 合并节点/路由/技能为单文件；排期改为 5 天；实现基线表 | 已解决 |
| 15 | state_version 在替换材料后失配 | Stage 8 | 替换材料启动新任务并重新基线；thread_id = task_id | 已解决 |
| 16 | `graph/nodes/` 空包遮蔽 `nodes.py` | Stage 9 | 删除空包；图编译通过 | 已解决 |
| 17 | 同步 PostgresSaver 不能配异步图 | Stage 9 | v1 用 InMemorySaver；AsyncPostgresSaver 为 stretch | 已解决 |
| 18 | 技能包/模块二选一矛盾 | Stage 9 | 不建 skills 包；能力留在现有模块 | 已解决 |
| 19 | 规则包路径 `rules/rules` + manifest 与代码不符 | Stage 9 | 改为 `rules/packs/*.yaml` | 已解决 |

## 主要 Major 与处置

- **记忆多写者**：intake 只读加载、finalize 写回、主智能体只读；已实现。
- **`doubt_explanations` 无落点**：finalize 合并进 `doubts.description/suggestion`。
- **零疑点也要人工恢复**：零疑点直接 finalize；只有 blocker/major/needs_human 进入 HITL。
- **`/decision` 与 `/resume` 重叠**：`/decision` 唯一写裁决，`/resume` 只恢复。
- **增量跳过失败解析**：`cached_ok` + `cache_key` 校验；失败材料强制重试。
- **数字文本层被误判反光**：文本层页面跳过模糊/反光/旋转规则。
- **L2 精度被降为 document**：保留调用方传入的 `page`。
- **替换材料后旧版本材料丢失**：按 `doc_type` 取最新活跃材料。
- **决策键 doubt_id 与 stable_id 混用**：`load_pending_decisions` join 疑点后按 stable_id 返回。
- **申报单状态卡在 running**：中断/失败时同步更新 `applications.status`。

## 已接受的取舍（非缺陷）

1. v1 单进程、`InMemorySaver`；重启后未完成的 HITL 不能恢复。
2. 文档级增量，不做字段级依赖图。
3. 报告内联 HTML，不单独建 Jinja 报告文件。
4. 主 OCR 为 Qwen-VL（近似 bbox、置信度 null），阿里云 OCR 作为备用；可通过 `OCR_PROVIDER` 切换。advisory、FastMCP、对象加密、字段级增量仍为 `[stretch]`/Non-Goal。
5. 12 次 LLM / 20 页 OCR 的单任务上限；超过转人工。

## 验证证据

- `pytest tests/unit -q`：14 passed。
- LangGraph 1.2.24 图编译通过。
- 实测 API：登录、加载演示数据、缺件短路、人工裁决、恢复、结论、报告。
- 实测真实外部调用：DeepSeek + Qwen-VL 主 OCR（阿里云 OCR 备用未开通），`PR-2026-0001` 检出 8 条疑点，覆盖 6 类预埋缺陷；人工裁决后结论 `needs_correction`。
- 实测增量：替换学历证书 v2 后版本 2 为 7 条疑点，姓名冲突消失，其余保留。
- 无 OCR/VLM 时系统不崩溃：扫描件解析失败转为 L2 疑点，流程停在人工复核。

## 最终判断

设计已从"范围过大、双控制面、现场依赖真实 API"收敛为可演示的确定性审核骨架 + 有界 LLM 辅助系统；阻断级问题全部有对应处置，残余项均为明确记录的取舍。**面试前必须在 `.env` 填入 DeepSeek 与阿里云 key，并跑一遍 `scripts/check_env.py` 与 `docs/demo_script.md` 彩排。**

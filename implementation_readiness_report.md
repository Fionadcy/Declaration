# Goldfish Review Report — Stage 9 Implementation Readiness

**Target:** `docs/designs/人才补贴申报材料预审系统.md`（Detailed Implementation 部分）
**Context:** 现有代码 `src/app/*`、`tests/*`、`data/demo/*`

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-implementation-readiness` | completed |
| `egm-codebase-details` | completed |
| `egm-style` | completed |

## 结论

Stage 9 判定设计意图清楚，但实施附录与已存在代码之间存在大量签名与路径漂移。处理方式：**以代码为准**，在设计文档中新增"实现基线"表覆盖旧写法；代码侧修复实际阻断问题。以下按严重度记录。

## 已修复的 Blocker

### `graph/nodes/` 空包遮蔽 `nodes.py`

* **问题:** 仓库同时存在空的 `src/app/graph/nodes/` 包和 `src/app/graph/nodes.py`，Python 优先导入包，`build_graph()` 报 `intake_node` 不存在。
* **修复:** 删除空包；设计明确只保留 `graph/nodes.py`。

### 检查点与异步图不兼容

* **问题:** 同步 `PostgresSaver` 不实现 `aget_tuple`，不能配 `ainvoke`；`autocommit`/`dict_row` 属于连接参数，不是 saver 构造参数。
* **修复:** v1 固定 `InMemorySaver`；`AsyncPostgresSaver` 作为 `[stretch]`，需 plain `postgresql://` DSN 与 `await setup()`。设计已改。

### 技能目录自相矛盾

* **问题:** 同时计划 `skills/contracts.py`（包）和 `skills.py`（模块），二者互斥。
* **修复:** 不建 `skills/` 包；解析、规则、一致性、解释、报告分别留在现有模块。设计"实现基线"表已声明。

### 规则包路径错误

* **问题:** 设计写 `rules/rules/*.yaml` + `manifest.yaml`，实际 `loader.py` 读 `rules/packs/*.yaml`，无 manifest。
* **修复:** 设计改为 `packs/`，删除 manifest；新增规则按现有 YAML 加载。

### 接口签名与代码不一致

* **问题:** `complete_json(schema=...) -> dict`、`ParsePipeline.parse(material, bytes, mode)`、`RuleEngine.evaluate(layer,ctx,pack)`、`build_plan(intent,materials,changed_ids)`、`MemoryManager`、`page_image_path` 等均与实际代码不符。
* **修复:** 设计新增"实现基线"表，逐项列出实际签名；代码为唯一权威。抽取/解析/规则/记忆/服务均按现有函数实现。

## 已修复的 Major

| 问题 | 修复 |
| --- | --- |
| `state_version` 未在实施计划定义写入点 | `supervisor_plan` 写 `tasks.plan_hash/state_version`；恢复时校验 |
| `thread_id = application:version` 在增量时冲突 | 改为 `thread_id = task_id`；替换材料创建新任务 |
| 决策按 `doubt_id` 与 `stable_id` 混用 | `load_pending_decisions` join 疑点，按 `stable_id` 返回 |
| L1 短路仍调用解释 LLM | `explain_doubts` 跳过 `L1-*` 规则，缺件场景零外部调用 |
| 证据 JSON 可能绕过脱敏 | 聚合时对 `source_text` 调 `redact_text`；普通列表只返回脱敏文本 |
| 数字文本层页面被误判反光 | 文本层页面不参与模糊/反光/旋转规则 |
| L2 疑点精度被降成 `document` | `_finding` 在无字段证据时保留传入的 `page` |
| 替换材料后旧版本材料丢失 | 按 `doc_type` 取最新活跃材料，而不是按 `application.version` 过滤 |
| 申报单状态在等待人工时仍 running | 中断/失败时同步更新 `applications.status` |
| 演示数据 seed 与设计 schema 不一致 | 设计改为现有 `scenarios.yaml` 结构；manifest 驱动加载 |
| 测试库选择未定 | 单元测试不依赖 DB；集成测试用 SQLite + `JSONType` + `aiosqlite` |
| 依赖含未使用的 redis/minio | requirements 移除；补 `greenlet`、`PyYAML`、`aiosqlite` |

## 仍存在的已记录取舍

1. v1 使用 `InMemorySaver`，进程重启后无法恢复未完成的 HITL；演示前不要重启服务，或接受重新发起。
2. 文档级增量通过 `changed_ids` + `cache_key = sha:prompt:model` 实现；没有独立字段依赖图。
3. 报告服务用 `str.format` 内联模板，不使用独立 Jinja 报告文件；HTML 已可打印。
4. 主 OCR 为 Qwen-VL（`qwen3-vl-plus`，近似 bbox、confidence=null），阿里云 OCR 作为备用；`OCR_PROVIDER` 可切换。advisory、FastMCP、PostgresSaver、对象加密仍为 `[stretch]` 或 Non-Goal。
5. 当前账号阿里云 OCR 返回 `ocrServiceNotOpen`，但主 OCR 已切为 Qwen-VL，不再依赖阿里云；面试前运行 `scripts/check_env.py`。

## 验证结果

- `python -m compileall src scripts` 通过。
- `graph.get_graph()` 编译成功（LangGraph 1.2.24）。
- `pytest tests/unit -q`：14 passed。
- 实际 API 流程（PostgreSQL + uvicorn）：登录 → 加载演示数据 → `PR-2026-0002` 缺件短路 → `awaiting_human` → 裁决 → `resume` → `needs_correction` → 报告可读。
- `PR-2026-0001` 真实外部调用（DeepSeek + Qwen-VL 主 OCR）跑到人工复核，产出 8 条疑点，覆盖全部 6 类预埋缺陷：`X-NAME-001`、`X-ID-001`、`X-ORG-001`、`L4-SS-001`、`L3-AMOUNT-001`、`L2-BLUR-001`/`L2-GLARE-001`；裁决后结论 `needs_correction`，报告可读。
- 替换学历证书 v2 后，版本 2 产生 7 条疑点：`X-NAME-001` 消失，其余保留；未变材料复用缓存，增量任务正常完成。
- 修复了扫描件质量指标被 VLM 长文本误清空、身份证日期范围被误判格式错误两个问题。

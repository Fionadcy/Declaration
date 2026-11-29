# 人才补贴申报材料预审系统

一个面向面试演示、按真实工业软件形态搭建的申报材料辅助预审工作台。系统用 LangGraph 做确定性审核骨架，规则引擎做权威判定，LLM 只负责意图、受约束抽取和疑点解释；每条疑点都能回到原文页码与 OCR 坐标，人工复核不可绕过。

> 演示数据、政策条款、申请人和单位均为虚构，仅用于技术演示。

## 架构

```text
Jinja 工作台（上传 / 轨迹 / 疑点 / 证据 / 裁决）
        │  JWT + SSE
        ▼
FastAPI ── PostgreSQL（申报单/材料/字段/疑点/裁决/任务/记忆/审计）
        │
        ▼
LangGraph 审核骨架
  intake → classify_intent → supervisor_plan
        → L1 齐全性 → Send 并行解析 → L2 质量
        → Send 并行 L3 / L4 / 一致性 → 疑点归集 → 疑点解释
        → 人工复核 interrupt → finalize
        │
        ├── DeepSeek（意图、OCR 文本抽取、疑点解释）
        ├── Qwen-VL（主 OCR，扫描件识别，近似 bbox）
        ├── 阿里云 OCR（备用 OCR，文字块 + bbox + 置信度）
        └── 本地文件（上传原件、页面图、脱敏页、报告）
```

## 快速开始

1. 启动 PostgreSQL：

```bash
docker compose up -d postgres
```

2. 创建虚拟环境并安装依赖：

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
```

3. 填写 `.env`（DeepSeek 必填；主 OCR 使用 Qwen-VL，需填 DashScope key；阿里云 OCR 可选作备用）：

```text
DEEPSEEK_API_KEY=...
DASHSCOPE_API_KEY=...
QWEN_VL_MODEL=qwen3-vl-plus
OCR_PROVIDER=qwen_vl
# 可选备用
ALIYUN_ACCESS_KEY_ID=...
ALIYUN_ACCESS_KEY_SECRET=...
EXTERNAL_MODE=auto
```

4. 检查连通性（Qwen-VL 主 OCR 可用即通过；阿里云 OCR 备用可选）：

```bash
.venv/Scripts/python scripts/check_env.py
```

5. 生成并加载演示数据：

```bash
.venv/Scripts/python scripts/seed_demo.py --reset
```

6. 启动服务：

```bash
.venv/Scripts/python -m uvicorn src.app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000>，用 `reviewer / demo123` 登录，点击"加载演示数据"。

## 面试当天

推荐流程：

```bash
# 1. 重置数据（复用已有 PDF，哈希不变，回放缓存仍有效）
.venv/Scripts/python scripts/seed_demo.py --reset
# 2. 确认是回放模式（默认已录制本次真实调用）
#    .env: EXTERNAL_MODE=replay
# 3. 启动
.venv/Scripts/python -m uvicorn src.app.main:app --host 127.0.0.1 --port 8000
```

- `.cache/` 保存录制结果，**换机器时连同 `.cache` 一起拷走**，否则回放会缺数据。
- 想现场验证真实调用：把 `EXTERNAL_MODE` 改为 `auto` 或 `live`，再跑 `scripts/check_env.py`。
- 不要加 `--regenerate`，否则 PDF 哈希变化，旧回放缓存会失效。
- 当前主 OCR 是 Qwen-VL（`qwen3-vl-plus`）；阿里云 OCR 未开通，仅作备用。若要切回阿里云，设置 `OCR_PROVIDER=aliyun` 并开通服务。
- 如果 8000 被占用，把 `--port 8000` 改成 `--port 8010` 即可。

## 演示账号

| 用户名 | 密码 | 角色 |
| --- | --- | --- |
| applicant | demo123 | 申报人 |
| reviewer | demo123 | 审核员 |
| admin | demo123 | 管理员 |

账号仅用于本地演示，生产环境必须替换。

## 演示数据

- `PR-2026-0001`：4 类材料齐全，预埋 6 类缺陷：姓名差一字、证件号不一致、单位名称核心词不同、社保仅 2 个月、身份证扫描件低质、金额大小写不一致。另有修正版学历证书用于增量复核。
- `PR-2026-0002`：缺社保缴纳证明，用于演示 L1 齐全性短路。
- 平均 1 页/份；扫描件为图片型 PDF，需要 OCR。

## 工作台操作

1. 登录后加载演示数据。
2. 选择申报单，查看材料清单（类型、版本、页数、哈希）。
3. 输入"帮我预审这份人才补贴申请"，点击"启动预审"。
4. 观察执行轨迹：意图、PlanSpec、并行解析、规则校验、疑点归集。
5. 点击疑点查看脱敏证据页与 bbox 高亮；"显示原文"会写审计。
6. 接受/驳回/需补正，点击"提交裁决并恢复"。
7. 对学历证书点击"替换"，选择 `data/demo/PR-2026-0001/degree_certificate_v2.pdf`，观察增量复核：姓名冲突消失，其余疑点保留。
8. 点击"查看报告"打开预审报告。

## 目录

```text
src/app/
├── graph/         # state、intents、planner、memory、nodes、builder
├── parsing/       # PDF 渲染、字段抽取、归一化
├── ocr/           # Qwen-VL / 阿里云 OCR 适配、质量指标、脱敏
├── rules/         # 规则引擎、求值器、一致性、packs/*.yaml
├── llm/           # DeepSeek 适配器、提示词、回放缓存
├── services/      # 任务、申报单、报告、演示数据
├── api/           # deps、routes
├── db/            # 9 张表的模型、会话、初始化
├── seed/          # 仿真材料生成
└── web/           # Jinja 工作台、静态资源
docs/designs/      # 设计文档
tests/             # 单元测试
scripts/           # check_env、seed_demo
```

## 设计文档与评审

- [设计文档](docs/designs/人才补贴申报材料预审系统.md)
- [概念简报](concepts_brief.md)
- [EGM 评审汇总](consolidated_review_report.md)
- [演示脚本](docs/demo_script.md)

## 已知限制（演示取舍）

1. 单进程、`InMemorySaver`；服务重启后未完成的人工复核不能恢复。
2. 文档级增量，不做字段级依赖图。
3. 报告为内联 HTML，不单独使用 Jinja 报告模板。
4. 主 OCR 为 Qwen-VL，bbox 为近似值、置信度为 null；阿里云 OCR 为备用适配器。ReAct、advisory 规则、FastMCP、对象存储加密仍为后续扩展。
5. 单任务上限 12 次 LLM 调用、20 页 OCR。
6. 无外部 key 时扫描件解析失败会转为 L2 疑点，不会中断流程。

## 生产化映射

| 演示实现 | 生产建议 |
| --- | --- |
| 本地文件目录 | 加密对象存储（MinIO/S3 + KMS） |
| InMemorySaver | AsyncPostgresSaver / 托管工作流状态 |
| 进程内事件总线 | Redis Streams / 消息队列 |
| 字段掩码 + reveal 审计 | 角色密钥分离、字段级加密、KMS |
| 单进程 | 解析/Agent/MCP 服务拆分与水平扩展 |

const state = {
  token: localStorage.getItem("preaudit_token") || "",
  user: null,
  meta: null,
  apps: [],
  currentApp: null,
  currentTask: null,
  taskDetail: null,
  doubts: [],
  selectedDoubt: null,
  eventSource: null,
  filter: "all",
  replaceTarget: null,
  search: "",
  seenChecks: new Set(),
  parseSeen: 0,
  currentView: "dashboard",
  registrySearch: "",
  rules: [],
  ruleLayer: "",
  services: null,
  costSummary: null,
};

const $ = (id) => document.getElementById(id);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const PIPELINE = [
  { key: "intake", label: "材料接入", note: "读取" },
  { key: "intent", label: "意图识别", note: "识别" },
  { key: "plan", label: "任务规划", note: "计划" },
  { key: "l1", label: "齐备性", note: "L1" },
  { key: "parse", label: "多模态解析", note: "OCR" },
  { key: "l2", label: "图像质量", note: "L2" },
  { key: "checks", label: "分层校验", note: "L3/L4/X" },
  { key: "aggregate", label: "疑点归集", note: "归并" },
  { key: "human", label: "人工复核", note: "HITL" },
  { key: "finalize", label: "结论", note: "报告" },
];

const NODE_LABELS = {
  intake: "材料接入",
  classify_intent: "意图识别",
  supervisor_plan: "任务规划",
  l1_completeness: "L1 齐备性",
  parse_document: "文档解析",
  join_parse: "解析汇总",
  l2_quality: "L2 图像质量",
  l3_format: "L3 格式规范",
  l4_eligibility: "L4 资格条件",
  consistency_check: "跨材料一致性",
  join_checks: "校验汇总",
  aggregate_doubts: "疑点归集",
  explain_doubts: "疑点解释",
  human_review: "人工复核",
  finalize: "结论与报告",
  answer_query: "咨询回答",
};

const DOC_META = {
  application_form: { label: "申请表", icon: "i-file" },
  id_card: { label: "身份证", icon: "i-user" },
  degree_certificate: { label: "学历证书", icon: "i-file" },
  social_security: { label: "社保缴纳证明", icon: "i-shield" },
};

const SEV_META = {
  blocker: { label: "阻断", cls: "blocker" },
  major: { label: "严重", cls: "major" },
  minor: { label: "一般", cls: "minor" },
  info: { label: "提示", cls: "info" },
};

const STATUS_META = {
  draft: { label: "待预审", cls: "neutral" },
  running: { label: "预审中", cls: "info" },
  awaiting_human: { label: "待人工复核", cls: "warn" },
  needs_correction: { label: "需补正", cls: "danger" },
  pass: { label: "已通过", cls: "success" },
  manual_review: { label: "待复核", cls: "warn" },
  failed: { label: "失败", cls: "danger" },
  queued: { label: "排队中", cls: "neutral" },
  finished: { label: "已完成", cls: "success" },
};

const CATEGORY_LABELS = {
  completeness: "齐全性",
  image_quality: "图像质量",
  format: "格式规范",
  eligibility: "资格条件",
  consistency: "一致性",
  business: "业务合理性",
};

const COST_KIND_LABELS = { llm: "LLM", ocr: "OCR", vlm: "VLM" };

function shortText(value, max = 120) {
  const text = String(value || "");
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function kpiCard(label, value, note, cls = "blue", icon = "i-chart") {
  return `
    <div class="kpi">
      <div class="kpi-icon ${cls}"><svg class="icon"><use href="#${icon}"/></svg></div>
      <div><span>${label}</span><strong>${value}</strong><em>${note}</em></div>
    </div>`;
}

const DOUBT_STATUS_META = {
  open: { label: "待处理", cls: "neutral" },
  needs_human: { label: "需裁决", cls: "warn" },
  accepted: { label: "已接受", cls: "success" },
  dismissed: { label: "已驳回", cls: "neutral" },
  needs_correction: { label: "需补正", cls: "danger" },
  resolved: { label: "已解决", cls: "success" },
};

function statusMeta(value) {
  return STATUS_META[value] || { label: value || "—", cls: "neutral" };
}

function sevMeta(value) {
  return SEV_META[value] || { label: value || "—", cls: "info" };
}

function doubtStatusMeta(value) {
  return DOUBT_STATUS_META[value] || { label: value || "—", cls: "neutral" };
}

function makeStatusChip(status) {
  const meta = statusMeta(status);
  const chip = document.createElement("span");
  chip.className = `status-chip ${meta.cls}`;
  chip.textContent = meta.label;
  return chip;
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(path, options = {}) {
  const headers = options.headers || {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    logout();
    throw new Error("请先登录");
  }
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return response;
}

/* ===== meta / session ===== */
async function loadMeta() {
  try {
    const response = await fetch("/api/meta");
    state.meta = await response.json();
    const modeLabel = { replay: "回放模式", live: "实时模式", auto: "自动模式" }[state.meta.mode] || state.meta.mode;
    $("mode-badge").textContent = modeLabel;
    $("env-badge").innerHTML = '<i class="dot"></i>' + (state.meta.env === "dev" ? "演示环境" : state.meta.env);
    $("rule-version").textContent = state.meta.rule_version || "—";
    $("rule-hash").textContent = state.meta.rule_hash || "—";
    $("model-name").textContent = state.meta.model || "—";
    $("meta-rule").textContent = state.meta.rule_version || "—";
    $("meta-mode").textContent = modeLabel;
    $("meta-model").textContent = state.meta.model || "—";
  } catch (_) {
    /* 元信息失败不影响主流程 */
  }
}

function renderSession() {
  document.body.classList.remove("logged-out");
  $("login-panel").classList.add("hidden");
  $("workspace").classList.remove("hidden");
  $("btn-logout").classList.remove("hidden");
  $("user-name").textContent = state.user.display_name || state.user.username || "审核员";
  $("user-role").textContent = state.user.role || "reviewer";
  $("user-avatar").textContent = (state.user.display_name || state.user.username || "审").slice(0, 1);
  activateView("dashboard");
}

function activateView(view) {
  state.currentView = view;
  $$(".view").forEach((item) => item.classList.add("hidden"));
  const target = $(`view-${view}`);
  if (target) target.classList.remove("hidden");
  $$(".nav-item[data-view]").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  const labels = {
    dashboard: state.currentApp ? state.currentApp.app_no : "工作台",
    applications: "申报单管理",
    doubts: "疑点复核",
    rules: "规则库",
    audit: "审计日志",
    services: "解析服务",
    costs: "成本与调用",
  };
  $("crumb-app").textContent = labels[view] || "工作台";
}

async function switchView(view) {
  activateView(view);
  try {
    if (view === "applications") await loadRegistry();
    if (view === "doubts") await loadGlobalDoubts();
    if (view === "rules") await loadRules();
    if (view === "audit") await loadAudit();
    if (view === "services") await loadServices();
    if (view === "costs") await loadCosts();
  } catch (error) {
    toast(error.message);
  }
}

async function login() {
  const body = {
    username: $("login-user").value.trim(),
    password: $("login-pass").value,
  };
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error("账号或密码错误");
  const data = await response.json();
  state.token = data.access_token;
  state.user = data;
  localStorage.setItem("preaudit_token", state.token);
  $("login-error").classList.add("hidden");
  renderSession();
  await loadApps();
}

function logout() {
  state.token = "";
  state.user = null;
  state.currentApp = null;
  state.currentTask = null;
  state.doubts = [];
  state.selectedDoubt = null;
  if (state.eventSource) state.eventSource.close();
  localStorage.removeItem("preaudit_token");
  document.body.classList.add("logged-out");
  $("workspace").classList.add("hidden");
  $("login-panel").classList.remove("hidden");
  $("btn-logout").classList.add("hidden");
  $("user-name").textContent = "未登录";
  $("user-role").textContent = "—";
}

/* ===== apps ===== */
async function loadApps() {
  const response = await api("/api/applications");
  state.apps = await response.json();
  renderApps();
  renderKpis();
  if (state.apps.length) {
    const preferred = state.currentApp ? state.currentApp.id : null;
    const target = preferred && state.apps.some((app) => app.id === preferred) ? preferred : state.apps[0].id;
    await selectApp(target);
  } else {
    state.currentApp = null;
    renderAppHeader(null);
    renderMaterials([]);
    state.doubts = [];
    renderDoubts();
    renderKpis();
  }
}

function renderApps() {
  const tbody = $("app-list");
  tbody.innerHTML = "";
  const query = state.search.trim().toLowerCase();
  const apps = state.apps.filter((app) => {
    if (!query) return true;
    return `${app.app_no} ${app.applicant_name}`.toLowerCase().includes(query);
  });
  $("app-count").textContent = String(apps.length);
  $("apps-empty").classList.toggle("hidden", apps.length > 0);
  apps.forEach((app) => {
    const tr = document.createElement("tr");
    tr.dataset.id = app.id;
    if (state.currentApp && state.currentApp.id === app.id) tr.classList.add("active");

    const nameCell = document.createElement("td");
    const no = document.createElement("div");
    no.className = "app-no";
    no.textContent = app.app_no;
    const sub = document.createElement("div");
    sub.className = "app-sub";
    sub.textContent = `${app.applicant_name} · ${app.application_date || "—"}`;
    nameCell.append(no, sub);

    const statusCell = document.createElement("td");
    statusCell.appendChild(makeStatusChip(app.status));

    const versionCell = document.createElement("td");
    versionCell.textContent = `v${app.version}`;

    tr.append(nameCell, statusCell, versionCell);
    tr.onclick = () => selectApp(app.id);
    tbody.appendChild(tr);
  });
}

function renderKpis() {
  const pending = state.apps.filter((app) => ["draft", "running", "awaiting_human"].includes(app.status)).length;
  const blockers = state.doubts.filter((doubt) => doubt.severity === "blocker").length;
  $("kpi-pending").textContent = String(pending);
  $("kpi-doubts").textContent = String(state.doubts.length);
  $("kpi-blockers").textContent = String(blockers);
  const status = state.currentApp ? statusMeta(state.currentApp.status) : { label: "—" };
  $("kpi-status").textContent = status.label;
  $("kpi-task").textContent = state.currentTask ? state.currentTask.slice(0, 14) : "未启动";
  $("nav-doubt-count").textContent = String(state.doubts.length);
}

async function selectApp(appId) {
  const response = await api(`/api/applications/${appId}`);
  const data = await response.json();
  state.currentApp = data.application;
  state.doubts = data.doubts || [];
  state.currentTask = data.application.current_task_id;
  state.selectedDoubt = null;
  state.seenChecks = new Set();
  state.parseSeen = 0;
  renderApps();
  renderAppHeader(data.application);
  renderMaterials(data.materials || []);
  renderDoubts();
  renderKpis();
  $("crumb-app").textContent = data.application.app_no;
  $("task-line").innerHTML = "";
  const dot = document.createElement("span");
  dot.className = "dot";
  $("task-line").appendChild(dot);
  $("task-line").append(
    document.createTextNode(
      state.currentTask ? ` 任务 ${state.currentTask} · ${statusMeta(data.application.status).label}` : " 尚未启动预审",
    ),
  );
  $("btn-resume").classList.toggle("hidden", data.application.status !== "awaiting_human");
  resetTrace();
  resetPipeline();
  if (state.currentTask) {
    await loadTaskMeta(state.currentTask);
    if (["awaiting_human", "running"].includes(data.application.status)) {
      subscribe(state.currentTask);
    }
  } else {
    renderTaskMeta(null);
  }
  $("detail-body").classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  $("decision-dock").classList.add("hidden");
  $("detail-layer").textContent = "—";
}

function renderAppHeader(app) {
  if (!app) {
    $("app-title").textContent = "未选择申报单";
    $("app-subtitle").textContent = "从左侧选择一份申报材料";
    $("app-status").className = "status-chip neutral";
    $("app-status").textContent = "—";
    return;
  }
  $("app-title").textContent = `${app.app_no} · ${app.applicant_name}`;
  $("app-subtitle").textContent = `申报日期 ${app.application_date || "—"} · 当前版本 v${app.version}`;
  const meta = statusMeta(app.status);
  $("app-status").className = `status-chip ${meta.cls}`;
  $("app-status").textContent = meta.label;
}

function renderMaterials(materials) {
  const list = $("material-list");
  list.innerHTML = "";
  $("material-count").textContent = String(materials.length);
  if (!materials.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "暂无材料，点击“加载演示数据”。";
    list.appendChild(empty);
    return;
  }
  materials.forEach((material) => {
    const meta = DOC_META[material.doc_type] || { label: material.doc_type, icon: "i-file" };
    const row = document.createElement("div");
    row.className = "material-row";

    const icon = document.createElement("div");
    icon.className = "material-icon";
    icon.innerHTML = `<svg class="icon"><use href="#${meta.icon}"/></svg>`;

    const main = document.createElement("div");
    main.className = "material-main";
    const name = document.createElement("div");
    name.className = "material-name";
    name.textContent = meta.label;
    const metaLine = document.createElement("div");
    metaLine.className = "material-meta";
    metaLine.textContent = `v${material.version} · ${material.page_count} 页 · ${material.sha256}`;
    main.append(name, metaLine);

    const parseMeta = material.parse_status === "ok"
      ? { label: "已解析", cls: "success" }
      : material.parse_status === "failed"
        ? { label: "解析失败", cls: "danger" }
        : { label: "待解析", cls: "neutral" };
    const status = document.createElement("span");
    status.className = `status-chip ${parseMeta.cls}`;
    status.textContent = parseMeta.label;

    const replace = document.createElement("button");
    replace.className = "btn tiny ghost replace";
    replace.textContent = "替换";
    replace.onclick = (event) => {
      event.stopPropagation();
      state.replaceTarget = material.id;
      $("replace-file").click();
    };

    row.append(icon, main, status, replace);
    list.appendChild(row);
  });
}

/* ===== pipeline / trace ===== */
function renderPipeline() {
  const container = $("pipeline");
  container.innerHTML = "";
  PIPELINE.forEach((step, index) => {
    const div = document.createElement("div");
    div.className = "pipe-step";
    div.dataset.key = step.key;
    div.innerHTML = `<span class="pipe-index">${String(index + 1).padStart(2, "0")}</span><strong></strong><small></small>`;
    div.querySelector("strong").textContent = step.label;
    div.querySelector("small").textContent = step.note;
    container.appendChild(div);
  });
}

function setPipeline(key, status, note) {
  const el = document.querySelector(`.pipe-step[data-key="${key}"]`);
  if (!el) return;
  el.classList.remove("active", "done", "skipped", "error");
  if (status && status !== "idle") el.classList.add(status);
  if (note) el.querySelector("small").textContent = note;
}

function resetPipeline() {
  PIPELINE.forEach((step) => setPipeline(step.key, "idle", step.note));
  const pipeline = $("pipeline");
  if (pipeline) pipeline.scrollLeft = 0;
}

function activateStep(key) {
  const index = PIPELINE.findIndex((step) => step.key === key);
  if (index < 0) return;
  PIPELINE.slice(0, index).forEach((step) => {
    const el = document.querySelector(`.pipe-step[data-key="${step.key}"]`);
    if (el && !el.classList.contains("done") && !el.classList.contains("skipped")) setPipeline(step.key, "done");
  });
  setPipeline(key, "active");
}

function completeStep(key, note) {
  setPipeline(key, "done", note);
  const index = PIPELINE.findIndex((step) => step.key === key);
  const next = PIPELINE[index + 1];
  if (next) setPipeline(next.key, "active");
}

function resetTrace() {
  $("trace").innerHTML = '<div class="empty-inline">启动预审后显示节点、计划与 SSE 事件。</div>';
}

function appendTrace(event) {
  const trace = $("trace");
  const placeholder = trace.querySelector(".empty-inline");
  if (placeholder) placeholder.remove();
  const type = event.type || "message";
  const row = document.createElement("div");
  row.className = "trace-row";
  if (type === "error") row.classList.add("error");
  else if (type === "awaiting_human" || type === "plan") row.classList.add("active");
  else if (type === "run_finished" || type === "node_end") row.classList.add("done");

  const time = document.createElement("time");
  time.textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  const node = document.createElement("div");
  node.className = "trace-node";
  node.textContent = event.node ? NODE_LABELS[event.node] || event.node : type;
  const detail = document.createElement("div");
  detail.className = "trace-detail";
  detail.textContent = describeEvent(event);
  row.append(time, node, detail);
  trace.prepend(row);
  while (trace.children.length > 120) trace.removeChild(trace.lastChild);
}

function describeEvent(event) {
  const type = event.type;
  if (type === "run_started") return "任务启动，进入审核骨架";
  if (type === "intent") return `${event.intent?.intent || ""} · 置信度 ${event.intent?.confidence ?? "—"}`;
  if (type === "plan") {
    const plan = event.plan || {};
    return `${plan.template_id || ""} · 解析 ${(plan.parse_doc_ids || []).length} 份 · ${String(plan.plan_hash || "").slice(0, 12)}`;
  }
  if (type === "doubts") return `归集 ${event.count || 0} 条疑点`;
  if (type === "awaiting_human") return "等待人工复核";
  if (type === "run_finished") return `结论 ${statusMeta(event.verdict).label}`;
  if (type === "error") return event.detail || "执行失败";
  if (type === "node_end") return event.detail || "节点完成";
  return event.detail || "";
}

function applyPipelineEvent(event) {
  const type = event.type;
  const node = event.node;
  if (type === "run_started") {
    resetPipeline();
    setPipeline("intake", "active");
    return;
  }
  if (type === "intent") {
    completeStep("intake");
    completeStep("intent");
    return;
  }
  if (type === "plan") {
    completeStep("plan");
    return;
  }
  if (type === "node_end") {
    if (node === "intake") return completeStep("intake");
    if (node === "l1_completeness") return completeStep("l1");
    if (node === "parse_document") {
      state.parseSeen += 1;
      if (state.parseSeen === 1) {
        activateStep("parse");
      }
      return;
    }
    if (node === "join_parse") {
      setPipeline("parse", "done");
      return;
    }
    if (node === "l2_quality") {
      setPipeline("parse", "done");
      completeStep("l2");
      return;
    }
    if (["l3_format", "l4_eligibility", "consistency_check"].includes(node)) {
      state.seenChecks.add(node);
      activateStep("checks");
      if (state.seenChecks.size >= 3) completeStep("checks");
      return;
    }
    if (node === "aggregate_doubts") return completeStep("aggregate");
    if (node === "explain_doubts") return;
    if (node === "finalize") return;
  }
  if (type === "doubts") {
    ["parse", "l2", "checks"].forEach((key) => {
      const el = document.querySelector(`.pipe-step[data-key="${key}"]`);
      if (el && el.classList.contains("active")) setPipeline(key, "skipped");
    });
    completeStep("aggregate");
    const hasDoubts = (event.count || 0) > 0;
    if (!hasDoubts) setPipeline("finalize", "active");
    return;
  }
  if (type === "awaiting_human") {
    PIPELINE.slice(0, 8).forEach((step) => setPipeline(step.key, "done"));
    setPipeline("human", "active");
    return;
  }
  if (type === "run_finished") {
    PIPELINE.forEach((step) => setPipeline(step.key, "done"));
    setPipeline("finalize", "done", statusMeta(event.verdict).label);
    return;
  }
  if (type === "error") {
    const active = document.querySelector(".pipe-step.active");
    if (active) active.classList.add("error");
  }
}

/* ===== doubts ===== */
function renderDoubts() {
  const tbody = $("doubt-rows");
  tbody.innerHTML = "";
  const doubts = state.doubts.filter((doubt) => state.filter === "all" || doubt.severity === state.filter);
  $("doubt-count").textContent = String(state.doubts.length);
  $("doubts-empty").classList.toggle("hidden", doubts.length > 0);
  doubts.forEach((doubt) => {
    const tr = document.createElement("tr");
    tr.dataset.id = doubt.id;
    if (state.selectedDoubt && state.selectedDoubt.id === doubt.id) tr.classList.add("active");

    const severityCell = document.createElement("td");
    const sev = sevMeta(doubt.severity);
    const sevEl = document.createElement("span");
    sevEl.className = `sev ${sev.cls}`;
    sevEl.textContent = sev.label;
    severityCell.appendChild(sevEl);

    const layerCell = document.createElement("td");
    layerCell.textContent = doubt.layer;

    const titleCell = document.createElement("td");
    const title = document.createElement("div");
    title.className = "doubt-title";
    title.textContent = doubt.title;
    const rule = document.createElement("div");
    rule.className = "doubt-rule";
    rule.textContent = `${doubt.rule_id} · ${doubt.anchor_precision}`;
    titleCell.append(title, rule);

    const statusCell = document.createElement("td");
    const status = doubtStatusMeta(doubt.status);
    const chip = document.createElement("span");
    chip.className = `status-chip ${status.cls}`;
    chip.textContent = status.label;
    statusCell.appendChild(chip);

    tr.append(severityCell, layerCell, titleCell, statusCell);
    tr.onclick = () => selectDoubt(doubt.id);
    tbody.appendChild(tr);
  });
}

async function selectDoubt(doubtId) {
  const doubt = state.doubts.find((item) => item.id === doubtId);
  if (!doubt) return;
  state.selectedDoubt = doubt;
  $$("#doubt-rows tr").forEach((tr) => tr.classList.toggle("active", tr.dataset.id === doubtId));
  $("detail-empty").classList.add("hidden");
  $("detail-body").classList.remove("hidden");
  $("decision-dock").classList.remove("hidden");
  $("detail-body").scrollTop = 0;
  $("detail-title").textContent = doubt.title;
  $("detail-layer").textContent = doubt.layer;
  const severity = sevMeta(doubt.severity);
  const status = doubtStatusMeta(doubt.status);
  $("detail-meta").innerHTML = "";
  [`${severity.label}`, `${doubt.rule_id}`, `精度 ${doubt.anchor_precision}`, `${status.label}`].forEach((text) => {
    const pill = document.createElement("span");
    pill.className = "meta-pill";
    pill.textContent = text;
    $("detail-meta").appendChild(pill);
  });
  $("detail-desc").textContent = doubt.description || "—";
  $("detail-suggestion").textContent = doubt.suggestion || "无";
  $("decision-note").value = "";
  const right = document.querySelector(".right-col");
  if (right) right.scrollTop = 0;
  const canvas = document.querySelector(".evidence-canvas");
  if (canvas) canvas.scrollTop = 0;
  await loadEvidence(0);
}

async function loadEvidence(index, reveal = false) {
  const doubt = state.selectedDoubt;
  if (!doubt) return;
  const evidence = (doubt.evidence || [])[index];
  const img = $("evidence-img");
  const overlay = $("evidence-overlay");
  overlay.style.display = "none";
  if (!evidence) {
    $("precision-label").textContent = "无证据图";
    return;
  }
  const doc = DOC_META[evidence.doc_type] || { label: evidence.doc_type };
  $("precision-label").textContent = `${doc.label} · 第 ${evidence.page || "—"} 页 · ${doubt.anchor_precision} 精度`;
  const path = reveal
    ? `/api/doubts/${doubt.id}/evidence/${index}/reveal?reason=reviewer_reveal`
    : `/api/doubts/${doubt.id}/evidence/${index}`;
  try {
    const response = await api(path, { method: reveal ? "POST" : "GET" });
    const blob = await response.blob();
    if (img._url) URL.revokeObjectURL(img._url);
    img._url = URL.createObjectURL(blob);
    img.src = img._url;
    img.onload = () => {
      if (!evidence.bbox) return;
      const bbox = evidence.bbox;
      const pw = Number(bbox.page_width || img.naturalWidth || 1);
      const ph = Number(bbox.page_height || img.naturalHeight || 1);
      overlay.style.left = `${(Number(bbox.x0) / pw) * 100}%`;
      overlay.style.top = `${(Number(bbox.y0) / ph) * 100}%`;
      overlay.style.width = `${((Number(bbox.x1) - Number(bbox.x0)) / pw) * 100}%`;
      overlay.style.height = `${((Number(bbox.y1) - Number(bbox.y0)) / ph) * 100}%`;
      overlay.style.display = "block";
    };
  } catch (error) {
    $("precision-label").textContent = `证据加载失败：${error.message}`;
  }
}

async function decide(action) {
  if (!state.selectedDoubt) return;
  const note = $("decision-note").value.trim();
  await api(`/api/doubts/${state.selectedDoubt.id}/decision`, {
    method: "POST",
    body: { action, note },
  });
  toast(`已记录裁决：${action === "accept" ? "接受" : action === "dismiss" ? "驳回" : "需补正"}`);
  await refreshDoubts();
}

function syncAppInList() {
  if (!state.currentApp) return;
  const index = state.apps.findIndex((app) => app.id === state.currentApp.id);
  if (index >= 0) {
    state.apps[index] = { ...state.apps[index], ...state.currentApp };
    renderApps();
    renderKpis();
  }
}

async function refreshDoubts() {
  if (!state.currentApp) return;
  const response = await api(`/api/applications/${state.currentApp.id}`);
  const data = await response.json();
  state.currentApp = data.application;
  state.doubts = data.doubts || [];
  state.currentTask = data.application.current_task_id || state.currentTask;
  renderAppHeader(data.application);
  renderMaterials(data.materials || []);
  renderDoubts();
  renderKpis();
  syncAppInList();
  if (state.selectedDoubt) {
    const still = state.doubts.find((item) => item.id === state.selectedDoubt.id);
    if (still) await selectDoubt(still.id);
    else {
      state.selectedDoubt = null;
      $("detail-body").classList.add("hidden");
      $("detail-empty").classList.remove("hidden");
      $("decision-dock").classList.add("hidden");
      $("detail-layer").textContent = "—";
    }
  }
}

/* ===== actions ===== */
async function startReview() {
  if (!state.currentApp) {
    toast("请先选择申报单");
    return;
  }
  const response = await api(`/api/applications/${state.currentApp.id}/review`, {
    method: "POST",
    body: { query: $("query").value.trim() || "帮我预审这份人才补贴申请" },
  });
  const data = await response.json();
  state.currentTask = data.task_id;
  state.doubts = [];
  renderDoubts();
  resetTrace();
  resetPipeline();
  setPipeline("intake", "active");
  $("btn-resume").classList.add("hidden");
  $("task-line").innerHTML = `<span class="dot"></span> 任务 ${data.task_id} · 运行中`;
  renderKpis();
  subscribe(data.task_id);
  await loadTaskMeta(data.task_id);
}

function subscribe(taskId) {
  if (state.eventSource) state.eventSource.close();
  const source = new EventSource(`/api/tasks/${taskId}/events?token=${encodeURIComponent(state.token)}`);
  state.eventSource = source;
  const handler = (event) => {
    let payload = {};
    try { payload = JSON.parse(event.data); } catch (_) { payload = { type: event.type }; }
    payload.type = payload.type || event.type;
    appendTrace(payload);
    applyPipelineEvent(payload);
    if (event.type === "doubts") {
      $("btn-resume").classList.remove("hidden");
      refreshDoubts();
    }
    if (event.type === "awaiting_human") {
      $("btn-resume").classList.remove("hidden");
      $("task-line").innerHTML = `<span class="dot"></span> 任务 ${state.currentTask} · 等待人工复核`;
      refreshDoubts();
    }
    if (event.type === "run_finished") {
      $("btn-resume").classList.add("hidden");
      $("task-line").innerHTML = `<span class="dot"></span> 任务 ${state.currentTask} · 已完成 · ${statusMeta(event.verdict).label}`;
    }
    if (event.type === "error") {
      $("task-line").innerHTML = `<span class="dot"></span> 任务 ${state.currentTask} · 执行失败`;
    }
    if (["plan", "awaiting_human", "run_finished"].includes(event.type) && state.currentTask) {
      loadTaskMeta(state.currentTask);
    }
    if (event.type === "run_finished" || event.type === "error") {
      refreshDoubts();
      if (state.currentTask) loadTaskMeta(state.currentTask);
    }
  };
  ["run_started", "node_end", "intent", "plan", "doubts", "awaiting_human", "run_finished", "error"].forEach((type) => {
    source.addEventListener(type, handler);
  });
  source.onerror = () => source.close();
}

async function resumeTask() {
  if (!state.currentTask) return;
  await api(`/api/tasks/${state.currentTask}/resume`, { method: "POST" });
  toast("已提交裁决，任务恢复");
  await refreshDoubts();
  await loadTaskMeta(state.currentTask);
}

async function openReport() {
  if (!state.currentApp) return;
  const response = await api(`/api/applications/${state.currentApp.id}/report`);
  const html = await response.text();
  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  window.open(URL.createObjectURL(blob), "_blank");
}

async function loadDemo() {
  await api("/api/demo/load?reset=true", { method: "POST" });
  toast("演示数据已加载");
  state.currentApp = null;
  await loadApps();
}

async function loadTaskMeta(taskId) {
  if (!taskId) {
    renderTaskMeta(null);
    return;
  }
  try {
    const response = await api(`/api/tasks/${taskId}`);
    const task = await response.json();
    state.taskDetail = task;
    renderTaskMeta(task);
    hydratePipeline(task);
  } catch (_) {
    renderTaskMeta(null);
  }
}

function renderTaskMeta(task) {
  $("meta-task").textContent = task ? task.id : "—";
  $("meta-template").textContent = task?.plan?.template_id || "—";
  $("meta-planhash").textContent = task?.plan_hash ? task.plan_hash.slice(0, 16) : "—";
  $("meta-rule").textContent = task?.plan?.rule_version || state.meta?.rule_version || "—";
  $("meta-mode").textContent = $("mode-badge").textContent || "—";
  $("meta-model").textContent = state.meta?.model || "—";
}

function hydratePipeline(task) {
  if (!task) return;
  resetPipeline();
  if (task.status === "awaiting_human") {
    PIPELINE.slice(0, 8).forEach((step) => setPipeline(step.key, "done"));
    setPipeline("human", "active");
  } else if (task.status === "finished") {
    PIPELINE.forEach((step) => setPipeline(step.key, "done"));
    setPipeline("finalize", "done", statusMeta(task.verdict).label);
  } else if (task.status === "failed") {
    setPipeline("finalize", "error");
  } else if (task.status === "running") {
    setPipeline("intake", "active");
  }
}

/* ===== secondary views ===== */
const ACTION_LABELS = {
  login: "登录",
  upload: "上传材料",
  review_start: "启动预审",
  doubt_decision: "疑点裁决",
  reveal_field: "查看原文",
  download_report: "下载报告",
  resume: "恢复任务",
};

function formatTime(value) {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleString("zh-CN", { hour12: false });
  } catch (_) {
    return String(value);
  }
}

async function loadRegistry() {
  const response = await api("/api/applications");
  state.apps = await response.json();
  renderApps();
  renderKpis();
  renderRegistry();
}

function renderRegistry() {
  const tbody = $("registry-rows");
  tbody.innerHTML = "";
  const query = state.registrySearch.trim().toLowerCase();
  const apps = state.apps.filter((app) => {
    if (!query) return true;
    return `${app.app_no} ${app.applicant_name}`.toLowerCase().includes(query);
  });
  $("registry-count").textContent = String(apps.length);
  $("registry-empty").classList.toggle("hidden", apps.length > 0);
  const totalMaterials = apps.reduce((sum, app) => sum + (app.material_count || 0), 0);
  const totalDoubts = apps.reduce((sum, app) => sum + (app.doubt_count || 0), 0);
  const reviewPending = apps.filter((app) => ["draft", "running", "awaiting_human"].includes(app.status)).length;
  $("registry-kpis").innerHTML = [
    kpiCard("申报单总数", apps.length, "全部版本", "blue", "i-file"),
    kpiCard("待处理", reviewPending, "draft / running / 待复核", "amber", "i-clock"),
    kpiCard("材料总数", totalMaterials, "当前版本活跃材料", "green", "i-layers"),
    kpiCard("疑点总数", totalDoubts, "当前版本疑点", "red", "i-alert"),
  ].join("");
  apps.forEach((app) => {
    const tr = document.createElement("tr");
    const no = document.createElement("td");
    const noText = document.createElement("div");
    noText.className = "app-no";
    noText.textContent = app.app_no;
    no.appendChild(noText);
    const applicant = document.createElement("td");
    applicant.textContent = app.applicant_name;
    const date = document.createElement("td");
    date.textContent = app.application_date || "—";
    const version = document.createElement("td");
    version.textContent = `v${app.version}`;
    const status = document.createElement("td");
    status.appendChild(makeStatusChip(app.status));
    const material = document.createElement("td");
    material.textContent = String(app.material_count ?? "—");
    const doubt = document.createElement("td");
    doubt.textContent = String(app.doubt_count ?? "—");
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.className = "action-link";
    button.textContent = "进入工作台";
    button.onclick = async () => {
      activateView("dashboard");
      await selectApp(app.id);
    };
    action.appendChild(button);
    tr.append(no, applicant, date, version, status, material, doubt, action);
    tbody.appendChild(tr);
  });
}

async function loadGlobalDoubts() {
  const severity = $("doubt-sev-filter").value;
  const status = $("doubt-status-filter").value;
  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  const response = await api(`/api/doubts?${params.toString()}`);
  const doubts = await response.json();
  const tbody = $("global-doubt-rows");
  tbody.innerHTML = "";
  $("global-doubt-count").textContent = String(doubts.length);
  $("global-doubts-empty").classList.toggle("hidden", doubts.length > 0);
  const counts = { blocker: 0, major: 0, minor: 0, needs_human: 0 };
  doubts.forEach((doubt) => {
    if (counts[doubt.severity] !== undefined) counts[doubt.severity] += 1;
    if (doubt.status === "needs_human") counts.needs_human += 1;
  });
  $("doubt-kpis").innerHTML = [
    kpiCard("阻断级", counts.blocker, "需优先处理", "red", "i-shield"),
    kpiCard("严重", counts.major, "需人工确认", "amber", "i-alert"),
    kpiCard("一般", counts.minor, "质量/格式提示", "blue", "i-file"),
    kpiCard("需裁决", counts.needs_human, "跨材料冲突", "amber", "i-clock"),
  ].join("");
  doubts.forEach((doubt) => {
    const tr = document.createElement("tr");
    const app = document.createElement("td");
    const appNo = document.createElement("div");
    appNo.className = "app-no";
    appNo.textContent = doubt.app_no;
    const appName = document.createElement("div");
    appName.className = "app-sub";
    appName.textContent = doubt.applicant_name;
    app.append(appNo, appName);
    const severityCell = document.createElement("td");
    const sev = sevMeta(doubt.severity);
    const sevEl = document.createElement("span");
    sevEl.className = `sev ${sev.cls}`;
    sevEl.textContent = sev.label;
    severityCell.appendChild(sevEl);
    const layer = document.createElement("td");
    layer.textContent = doubt.layer;
    const title = document.createElement("td");
    const titleLine = document.createElement("div");
    titleLine.className = "doubt-title";
    titleLine.textContent = doubt.title;
    const rule = document.createElement("div");
    rule.className = "doubt-rule";
    rule.textContent = `${doubt.rule_id} · v${doubt.version}`;
    title.append(titleLine, rule);
    const statusCell = document.createElement("td");
    const st = doubtStatusMeta(doubt.status);
    const chip = document.createElement("span");
    chip.className = `status-chip ${st.cls}`;
    chip.textContent = st.label;
    statusCell.appendChild(chip);
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.className = "action-link";
    button.textContent = "查看";
    button.onclick = () => openDoubtInDashboard(doubt);
    action.appendChild(button);
    tr.append(app, severityCell, layer, title, statusCell, action);
    tbody.appendChild(tr);
  });
}

async function openDoubtInDashboard(doubt) {
  activateView("dashboard");
  await selectApp(doubt.application_id);
  const found = state.doubts.find((item) => item.id === doubt.id);
  if (found) await selectDoubt(found.id);
  else toast("该疑点属于历史版本，请在当前版本中查看");
}

async function loadRules() {
  const response = await api("/api/rules");
  const data = await response.json();
  state.rules = data.rules || [];
  $("rules-version-badge").textContent = `规则版本 ${data.version} · ${data.hash.slice(0, 12)}`;
  $("rules-count").textContent = String(state.rules.length);
  renderRules();
}

function renderRules() {
  const tbody = $("rule-rows");
  tbody.innerHTML = "";
  const rules = state.rules.filter((rule) => !state.ruleLayer || rule.layer === state.ruleLayer);
  $("rules-count").textContent = String(rules.length);
  rules.forEach((rule) => {
    const tr = document.createElement("tr");
    const id = document.createElement("td");
    id.className = "rule-id";
    id.textContent = rule.id;
    const layer = document.createElement("td");
    layer.textContent = rule.layer;
    const category = document.createElement("td");
    category.textContent = CATEGORY_LABELS[rule.category] || rule.category || "—";
    const title = document.createElement("td");
    title.textContent = rule.title;
    const severity = document.createElement("td");
    const sev = sevMeta(rule.severity);
    const sevEl = document.createElement("span");
    sevEl.className = `sev ${sev.cls}`;
    sevEl.textContent = sev.label;
    severity.appendChild(sevEl);
    const basis = document.createElement("td");
    basis.className = "rule-basis";
    basis.textContent = rule.basis || "—";
    tr.onclick = () => openRuleModal(rule);
    tr.append(id, layer, category, title, severity, basis);
    tbody.appendChild(tr);
  });
}

function openRuleModal(rule) {
  $("rule-modal-title").textContent = rule.title || rule.id;
  const body = $("rule-modal-body");
  body.innerHTML = "";
  const rows = [
    ["规则 ID", rule.id],
    ["层级", rule.layer],
    ["类别", CATEGORY_LABELS[rule.category] || rule.category],
    ["严重等级", sevMeta(rule.severity).label],
    ["求值器", rule.evaluator],
    ["规则参数", JSON.stringify(rule.params || {}, null, 0)],
    ["政策依据", rule.basis],
    ["处理建议", rule.suggestion],
  ];
  rows.forEach(([label, value]) => {
    const div = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value || "—";
    div.append(dt, dd);
    body.appendChild(div);
  });
  openModal("modal-rule");
}

async function loadAudit() {
  try {
    const response = await api("/api/audit");
    const rows = await response.json();
    const tbody = $("audit-rows");
    tbody.innerHTML = "";
    $("audit-count").textContent = String(rows.length);
    $("audit-empty").classList.toggle("hidden", rows.length > 0);
    rows.forEach((item) => {
      const tr = document.createElement("tr");
      const resource = item.resource || "—";
      const values = [
        formatTime(item.created_at),
        item.actor,
        item.role,
        ACTION_LABELS[item.action] || item.action,
        shortText(resource, 20),
        item.detail || "—",
      ];
      values.forEach((value, index) => {
        const td = document.createElement("td");
        td.textContent = value;
        if (index === 4) td.title = resource;
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  } catch (error) {
    $("audit-rows").innerHTML = "";
    $("audit-count").textContent = "0";
    $("audit-empty").classList.remove("hidden");
    $("audit-empty").querySelector("span").textContent = error.message;
  }
}

async function loadServices() {
  const response = await api("/api/services/status");
  state.services = await response.json();
  renderServices();
}

function renderServices() {
  const data = state.services;
  if (!data) return;
  const grid = $("service-grid");
  grid.innerHTML = "";
  const icons = { database: "i-database", deepseek: "i-layers", aliyun_ocr: "i-file", qwen_vl: "i-eye" };
  data.services.forEach((service) => {
    const probe = data.last_probe?.results?.find((item) => item.name === service.key);
    const primary = service.primary !== false;
    let stateText = service.configured ? "已配置" : "未配置";
    let stateClass = service.configured ? "ok" : "bad";
    if (!primary) {
      stateText = probe?.ok ? "备用可用" : "备用";
      stateClass = probe?.ok ? "ok" : "warn";
    } else if (probe) {
      stateText = probe.ok ? "连通正常" : "连通异常";
      stateClass = probe.ok ? "ok" : "bad";
    } else if (service.key === "database") {
      stateText = service.ok ? "连接正常" : "连接失败";
      stateClass = service.ok ? "ok" : "bad";
    }
    const card = document.createElement("div");
    card.className = "service-card";
    card.innerHTML = `
      <div class="service-top">
        <div class="service-icon"><svg class="icon"><use href="#${icons[service.key] || "i-layers"}"/></svg></div>
        <div><div class="service-name"></div><div class="service-key"></div></div>
      </div>
      <div class="service-detail"></div>
      <div class="service-state ${stateClass}"><span class="status-dot ${stateClass === "ok" ? "online" : ""}"></span><span></span></div>
    `;
    card.querySelector(".service-name").textContent = service.name;
    card.querySelector(".service-key").textContent = service.key;
    const detail = primary && probe && !probe.ok ? probe.message : service.detail;
    const detailNode = card.querySelector(".service-detail");
    detailNode.textContent = shortText(detail, 110);
    detailNode.title = detail;
    card.querySelector(".service-state span:last-child").textContent = stateText;
    grid.appendChild(card);
  });

  const cache = data.cache || {};
  const cacheGrid = $("cache-grid");
  cacheGrid.innerHTML = "";
  Object.entries(cache).forEach(([kind, stats]) => {
    const card = document.createElement("div");
    card.className = "cache-card";
    const label = kind === "llm" ? "LLM 回放" : kind === "vlm" ? "VLM 回放" : "OCR 回放";
    card.innerHTML = `<div class="label"></div><div class="value"></div><div class="sub"></div>`;
    card.querySelector(".label").textContent = label;
    card.querySelector(".value").textContent = `${stats.files} 条`;
    card.querySelector(".sub").textContent = `${stats.size_kb} KB · 最近 ${stats.latest ? formatTime(stats.latest) : "无"}`;
    cacheGrid.appendChild(card);
  });
  const ocrLabel = data.ocr_provider === "aliyun" ? "阿里云 OCR" : "Qwen-VL";
  $("cache-count").textContent = `${data.mode} · 主 OCR ${ocrLabel} · 规则 ${data.rules?.version || ""}`;
  renderProbe(data.last_probe);
}

function renderProbe(probe) {
  const box = $("probe-results");
  if (!probe) {
    $("probe-time").textContent = "未运行";
    box.innerHTML = '<div class="empty-inline">点击“连通性检测”会实际调用当前配置的外部服务。</div>';
    return;
  }
  $("probe-time").textContent = formatTime(probe.checked_at);
  box.innerHTML = "";
  probe.results.forEach((item) => {
    const row = document.createElement("div");
    row.className = "probe-row";
    const name = document.createElement("div");
    const tone = item.ok ? "probe-ok" : item.optional ? "probe-warn" : "probe-bad";
    name.className = `name ${tone}`;
    name.textContent = `${item.ok ? "✓ " : item.optional ? "○ " : "✕ "}${item.optional ? "备用 · " : ""}${item.name}`;
    const msg = document.createElement("div");
    msg.className = "msg";
    msg.textContent = shortText(item.message, 180);
    msg.title = item.message;
    const ms = document.createElement("div");
    ms.className = "ms";
    ms.textContent = `${item.latency_ms} ms`;
    row.append(name, msg, ms);
    box.appendChild(row);
  });
}

async function probeServices() {
  const button = $("btn-probe-services");
  button.disabled = true;
  button.textContent = "检测中…";
  try {
    const response = await api("/api/services/probe", { method: "POST" });
    const data = await response.json();
    renderProbe(data);
    await loadServices();
    toast("连通性检测完成");
  } finally {
    button.disabled = false;
    button.textContent = "连通性检测";
  }
}

async function loadCosts() {
  const response = await api("/api/costs/summary");
  state.costSummary = await response.json();
  renderCosts();
}

function renderCosts() {
  const data = state.costSummary;
  if (!data) return;
  const kpis = [
    { label: "总调用", value: data.total, note: "LLM / OCR / VLM", cls: "blue", icon: "i-chart" },
    { label: "实时调用", value: data.live, note: `缓存 ${data.cached} 次`, cls: "green", icon: "i-play" },
    { label: "Token", value: data.tokens, note: "prompt + completion", cls: "amber", icon: "i-layers" },
    { label: "平均延迟", value: `${data.avg_latency_ms}ms`, note: "实时调用", cls: "red", icon: "i-clock" },
  ];
  $("cost-kpi-row").innerHTML = kpis.map((item) => `
    <div class="kpi">
      <div class="kpi-icon ${item.cls}"><svg class="icon"><use href="#${item.icon}"/></svg></div>
      <div><span>${item.label}</span><strong>${item.value}</strong><em>${item.note}</em></div>
    </div>
  `).join("");
  const tbody = $("cost-rows");
  tbody.innerHTML = "";
  $("cost-count").textContent = String(data.total);
  $("cost-empty").classList.toggle("hidden", data.recent.length > 0);
  data.recent.forEach((item) => {
    const tr = document.createElement("tr");
    const values = [
      formatTime(item.ts),
      COST_KIND_LABELS[item.kind] || item.kind,
      item.model || item.node || "—",
      `${item.latency_ms}ms`,
      String((item.prompt_tokens || 0) + (item.completion_tokens || 0)),
      item.cached ? "缓存" : "实时",
      item.ok ? "成功" : "失败",
    ];
    values.forEach((value, index) => {
      const td = document.createElement("td");
      if (index === 1) {
        const tag = document.createElement("span");
        tag.className = "cost-kind";
        tag.textContent = value;
        td.appendChild(tag);
      } else if (index === 5) {
        const span = document.createElement("span");
        span.className = item.cached ? "cost-cached" : "cost-live";
        span.textContent = value;
        td.appendChild(span);
      } else if (index === 6) {
        const span = document.createElement("span");
        span.className = item.ok ? "cost-ok" : "cost-bad";
        span.textContent = value;
        td.appendChild(span);
      } else {
        td.textContent = value;
      }
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
}

function openModal(id) {
  $(id).classList.remove("hidden");
}

function closeModal(id) {
  $(id).classList.add("hidden");
}

async function createApplication() {
  const appNo = $("new-app-no").value.trim();
  const name = $("new-app-name").value.trim();
  const applicantId = $("new-app-applicant-id").value.trim();
  const date = $("new-app-date").value;
  if (!appNo || !name || !applicantId || !date) {
    toast("请填写完整申报单信息");
    return;
  }
  await api("/api/applications", {
    method: "POST",
    body: { app_no: appNo, applicant_id: applicantId, applicant_name: name, application_date: date },
  });
  closeModal("modal-new-app");
  toast("申报单已创建");
  activateView("dashboard");
  await loadApps();
}

/* ===== events ===== */
$("btn-login").onclick = () => {
  login().catch((error) => {
    const box = $("login-error");
    box.textContent = error.message;
    box.classList.remove("hidden");
  });
};
$("login-pass").addEventListener("keydown", (event) => {
  if (event.key === "Enter") $("btn-login").click();
});
$("btn-logout").onclick = logout;
$("btn-review").onclick = () => startReview().catch((error) => toast(error.message));
$("btn-resume").onclick = () => resumeTask().catch((error) => toast(error.message));
$("btn-resume-dock").onclick = () => resumeTask().catch((error) => toast(error.message));
$("btn-report").onclick = () => openReport().catch((error) => toast(error.message));
$("btn-demo").onclick = () => loadDemo().catch((error) => toast(error.message));
$("btn-refresh").onclick = () => loadApps().catch((error) => toast(error.message));
$("btn-reveal").onclick = () => loadEvidence(0, true).catch((error) => toast(error.message));
$("btn-clear-trace").onclick = resetTrace;
$("app-search").oninput = (event) => {
  state.search = event.target.value;
  renderApps();
};
$$("#doubt-filters .filter").forEach((button) => {
  button.onclick = () => {
    state.filter = button.dataset.filter;
    $$("#doubt-filters .filter").forEach((item) => item.classList.toggle("active", item === button));
    renderDoubts();
  };
});
$$("[data-action]").forEach((button) => {
  button.onclick = () => decide(button.dataset.action).catch((error) => toast(error.message));
});
$("replace-file").onchange = async (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file || !state.currentApp || !state.replaceTarget) return;
  const form = new FormData();
  form.append("file", file);
  try {
    await api(`/api/applications/${state.currentApp.id}/materials/${state.replaceTarget}/replace`, {
      method: "POST",
      body: form,
    });
    toast("材料已替换，增量复核已启动");
    event.target.value = "";
    await loadApps();
  } catch (error) {
    toast(error.message);
  }
};

/* ===== boot ===== */
$$(".nav-item[data-view]").forEach((item) => {
  item.onclick = () => switchView(item.dataset.view);
});
$("btn-new-app").onclick = () => openModal("modal-new-app");
$("btn-create-app").onclick = () => createApplication().catch((error) => toast(error.message));
$("btn-refresh-registry").onclick = () => loadRegistry().catch((error) => toast(error.message));
$("registry-search").oninput = (event) => {
  state.registrySearch = event.target.value;
  renderRegistry();
};
$("btn-refresh-doubts").onclick = () => loadGlobalDoubts().catch((error) => toast(error.message));
$("doubt-sev-filter").onchange = () => loadGlobalDoubts().catch((error) => toast(error.message));
$("doubt-status-filter").onchange = () => loadGlobalDoubts().catch((error) => toast(error.message));
$$("#rule-layer-filters .filter").forEach((button) => {
  button.onclick = () => {
    state.ruleLayer = button.dataset.layer || "";
    $$("#rule-layer-filters .filter").forEach((item) => item.classList.toggle("active", item === button));
    renderRules();
  };
});
$("btn-refresh-audit").onclick = () => loadAudit().catch((error) => toast(error.message));
$("btn-refresh-services").onclick = () => loadServices().catch((error) => toast(error.message));
$("btn-probe-services").onclick = () => probeServices().catch((error) => toast(error.message));
$("btn-refresh-costs").onclick = () => loadCosts().catch((error) => toast(error.message));
$$("[data-close-modal]").forEach((button) => {
  button.onclick = () => closeModal(`modal-${button.dataset.closeModal}`);
});
$$(".modal").forEach((modal) => {
  modal.onclick = (event) => {
    if (event.target === modal) modal.classList.add("hidden");
  };
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") $$(".modal").forEach((modal) => modal.classList.add("hidden"));
});
renderPipeline();
resetPipeline();
loadMeta();
if (state.token) {
  api("/api/auth/me")
    .then((response) => response.json())
    .then(async (user) => {
      state.user = { ...user, display_name: user.username };
      renderSession();
      await loadApps();
    })
    .catch(() => logout());
}

const byId = (id) => document.getElementById(id);
const periodButtons = document.querySelectorAll("[data-period]");
const amount = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 20,
});
const count = new Intl.NumberFormat("zh-CN");
const timestamp = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const exactTime = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const costSources = { provider_reported: "服务商报告", estimated: "估算", unknown: "未知" };
const usageKinds = { chat: "聊天模型", embedding: "嵌入", external: "外部调用" };

let connected = false;
let sessionId = null;
let period = "week";
let model = null;
let nextCursor = null;
let requestNumber = 0;
let pending = null;
let filters = {};

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function dollars(value) {
  const formatted = amount.format(value);
  // Amounts smaller than the formatter's precision still carry their recorded value.
  if (formatted === "$0.00" && /[1-9]/.test(value.split(/[eE]/, 1)[0])) return "USD " + value;
  return formatted;
}

function tokens(value) {
  return value == null ? "—" : count.format(value);
}

function dateBounds(now) {
  if (period === "all") return {};
  const year = now.getFullYear();
  const month = now.getMonth();
  const day = now.getDate();
  const startDay = period === "month" ? 1 : day - (period === "week" ? 6 : 0);
  return {
    started_from: new Date(year, month, startDay).toISOString(),
    started_to: new Date(year, month, day + 1).toISOString(),
  };
}

function status(message = "", error = false) {
  const label = byId("status");
  label.textContent = message;
  label.dataset.error = String(error);
}

function renderSummary(summary) {
  const total = byId("amount");
  byId("call-count").textContent = summary ? count.format(summary.call_count) : "—";
  byId("unknown-count").textContent = summary ? count.format(summary.unknown_cost_calls) : "—";
  const allUnknown = summary?.call_count > 0 && summary.call_count === summary.unknown_cost_calls;
  byId("unknown-count").classList.toggle("unknown", summary?.unknown_cost_calls > 0);
  total.classList.toggle("unknown", allUnknown);
  total.textContent = !summary ? "—" : allUnknown ? "金额待确认" :
    summary.call_count === 0 ? "暂无调用" : dollars(summary.known_cost_usd);
}

function loadPage(append = false) {
  if (!connected || (append && (pending || nextCursor === null))) return;
  const requestId = "usage-" + ++requestNumber;
  if (!append) {
    filters = {
      session_id: byId("scope").value === "current" ? sessionId : null,
      model,
      ...dateBounds(new Date()),
    };
    nextCursor = null;
    byId("rows").replaceChildren();
    byId("ledger").hidden = true;
    byId("more").hidden = true;
    renderSummary(null);
  }
  pending = { id: requestId, append };
  byId("more").disabled = true;
  status(append ? "正在读取更早的记录…" : "正在读取费用…");
  parent.postMessage({
    type: "harness:usage",
    request_id: requestId,
    ...filters,
    before: nextCursor,
    include_summary: !append,
    limit: 20,
  }, "*");
}

function filterModel(value) {
  model = value;
  byId("model-filter").hidden = !model;
  byId("model-filter-name").textContent = model ?? "";
  loadPage();
}

function renderDetails(item) {
  const details = element("tr", undefined, "details");
  const cell = details.insertCell();
  cell.colSpan = 5;
  const fields = element("dl");
  const values = [
    ["操作时间", exactTime.format(new Date(item.started_at))],
    ["用途", usageKinds[item.kind] ?? item.kind],
    ["输入 Token", tokens(item.input_tokens)],
    ["输出 Token", tokens(item.output_tokens)],
    ["精确金额", item.cost_usd == null ? "未知" : "USD " + item.cost_usd],
    ["金额来源", costSources[item.cost_source] ?? item.cost_source],
  ];
  for (const [label, value] of values) {
    const field = element("div", undefined, label.includes("Token") ? "detail-tokens" : undefined);
    field.append(element("dt", label), element("dd", value));
    fields.append(field);
  }
  const operation = element("div", undefined, "operation");
  const id = element("input");
  id.setAttribute("aria-label", "操作编号");
  id.readOnly = true;
  id.value = item.operation_id;
  const copy = element("button", "复制操作编号");
  const feedback = element("span", undefined, "copy-status");
  feedback.setAttribute("role", "status");
  copy.addEventListener("click", () => {
    id.focus();
    id.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      // The selection remains available for keyboard copy in a sandboxed frame.
    }
    feedback.textContent = copied ? "已复制操作编号" : "已选中操作编号，按 Ctrl+C 复制";
  });
  operation.append(id, copy, feedback);
  cell.append(fields, operation);
  return details;
}

function renderRow(item) {
  const row = element("tr");
  const owner = item.owner === "host" ? "宿主" : item.owner;
  const time = timestamp.format(new Date(item.started_at));
  const modelCell = element("td", undefined, "model-cell");
  if (item.model) {
    const link = element("button", item.model, "model-link");
    link.setAttribute("aria-label", "按模型筛选 " + item.model);
    link.addEventListener("click", () => filterModel(item.model));
    modelCell.append(link);
  } else {
    modelCell.append(element("span", usageKinds[item.kind] ?? "模型未知"));
  }
  modelCell.append(element("span", owner, "owner"));

  const costCell = element("td", item.cost_usd == null ? "未知" : dollars(item.cost_usd), "cost");
  costCell.classList.toggle("unknown", item.cost_usd == null);
  const detailCell = element("td", undefined, "details-cell");
  const toggle = element("button", "详情", "detail-button");
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-label", "查看费用详情 " + (item.model ?? owner) + " " + time);
  let details = null;
  toggle.addEventListener("click", () => {
    if (!details) {
      details = renderDetails(item);
      row.after(details);
    } else {
      details.hidden = !details.hidden;
    }
    toggle.setAttribute("aria-expanded", String(!details.hidden));
    toggle.textContent = details.hidden ? "详情" : "收起";
  });
  detailCell.append(toggle);
  row.append(
    element("td", time, "time"),
    modelCell,
    element("td", tokens(item.input_tokens) + " / " + tokens(item.output_tokens), "tokens"),
    costCell,
    detailCell,
  );
  return row;
}

for (const button of periodButtons) {
  button.addEventListener("click", () => {
    period = button.dataset.period;
    for (const option of periodButtons) option.setAttribute("aria-pressed", String(option === button));
    loadPage();
  });
}
byId("scope").addEventListener("change", () => loadPage());
byId("refresh").addEventListener("click", () => loadPage());
byId("clear-model").addEventListener("click", () => filterModel(null));
byId("more").addEventListener("click", () => loadPage(true));

window.addEventListener("message", (event) => {
  if (event.source !== parent) return;
  const response = event.data;
  if (response?.type === "harness:context") {
    const changedSession = sessionId !== response.session_id;
    sessionId = response.session_id;
    const scope = byId("scope");
    const reload = !connected || (changedSession && scope.value === "current");
    scope.options[1].disabled = !sessionId;
    if (!sessionId) scope.value = "all";
    connected = true;
    byId("refresh").disabled = false;
    if (reload) loadPage();
    return;
  }
  if (response?.type !== "harness:usage-result" || response.request_id !== pending?.id) return;

  const { append } = pending;
  pending = null;
  byId("more").disabled = false;
  if (response.error) {
    status("读取费用失败。请重试。 " + response.error, true);
    return;
  }
  const { items, summary, next_cursor: cursor } = response.data;
  if (!append) renderSummary(summary);
  byId("rows").append(...items.map(renderRow));
  byId("ledger").hidden = byId("rows").childElementCount === 0;
  nextCursor = cursor;
  byId("more").hidden = cursor === null;
  status(!append && items.length === 0 ? "这个范围内暂无调用记录。" : "");
});

parent.postMessage({ type: "harness:ready" }, "*");

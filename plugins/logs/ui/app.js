const byId = id => document.getElementById(id);
const statuses = {pending: "未记录终态", completed: "完成", failed: "失败", cancelled: "已停止"};
const kinds = {operation: "操作", turn: "准备与回合", model: "模型", tool: "工具", publication: "发布",
  transport: "连接", desktop: "桌面", session: "伴侣", plugin: "插件"};
const levels = {DEBUG: "调试", INFO: "信息", WARN: "警告", ERROR: "错误"};
const errors = {empty_reply: "没有可发布的回复", model_configuration: "模型配置不可用", plugin_activation: "插件激活失败",
  plugin_migration: "插件安装目录迁移失败", operation_cancelled: "操作已停止", step_limit: "已达到模型步骤上限"};
const eventTitles = {
  "host.operation.started": "操作开始", "host.operation.finished": "操作结束", "host.operation.failed": "操作失败",
  "host.operation.completed": "操作完成", "host.operation.cancel_requested": "收到停止请求", "host.operation.cancelled": "确认停止",
  "host.turn.input_accepted": "收到输入", "host.turn.model_bound": "选定角色与模型", "host.turn.tools_resolved": "选定工具",
  "host.turn.materials_collected": "收集材料", "host.turn.context_added": "添加材料", "host.turn.messages_assembled": "组装首条请求",
  "host.turn.started": "启动回合", "host.turn.execution_finished": "执行结束", "host.model.input": "模型输入已交给适配器",
  "host.model.output": "模型已返回", "host.model.step_finished": "模型步骤决定", "host.tool.requested": "模型请求工具",
  "host.tool.started": "执行工具", "host.tool.finished": "工具已结束", "host.tool.failed": "工具执行失败",
  "host.publication.reply_committed": "回复已发布", "host.publication.command_committed": "命令结果已发布",
  "host.publication.message_committed": "消息已保存",
  "host.transport.http_response": "已生成 HTTP 响应", "desktop.history_rendered": "桌面已显示回复",
  "desktop.playback_ended": "播放结束", "desktop.playback_failed": "播放失败", "desktop.session_removed": "桌面已移除伴侣",
  "host.session.renamed": "伴侣已更名", "host.session.deleted": "伴侣已删除", "host.plugin.command_invoked": "执行插件命令",
  "host.plugin.activation_failed": "插件激活失败", "host.plugin.activation_rolled_back": "已恢复旧版本",
  "host.plugin.listener_failed": "插件监听失败", "host.plugin.transform_failed": "插件转换失败",
  "host.plugin.migration_failed": "插件迁移失败", "host.plugin.dispose_failed": "插件关闭失败",
  "host.plugin.cleanup_failed": "插件清理失败",
};
const fieldLabels = {step: "步骤", duration_ms: "耗时（毫秒）", status: "状态", reason: "原因", count: "数量",
  message_count: "消息数", history_count: "历史消息数", material_count: "材料数", tool_count: "工具数", tool: "工具",
  role_id: "角色", role: "角色", model_id: "模型", decision: "决定", error_code: "错误码", command: "命令",
  scope: "范围", registration: "登记项", version: "版本", id: "材料来源"};
const values = {...statuses, requested: "已请求", running: "执行中", rejected: "已拒绝", unknown: "结果待查", continue: "继续",
  finish: "结束", stop: "停止", model_output: "模型结束回复", step_limit: "达到步骤上限",
  boundary: "即时回复已收尾", tool_receipt: "以工具回执收尾", tool_receipt_at_limit: "达到上限并保留工具回执",
  no_output: "没有输出"};
const roles = {system: "系统指令", human: "用户", ai: "助手", tool: "工具回执"};
const finishReasons = {stop: "模型结束", tool_calls: "请求调用工具", length: "达到输出上限", content_filter: "内容过滤"};
const effortLabels = {minimal: "极低", low: "低", medium: "中", high: "高", xhigh: "极高", max: "最高"};
const dateTime = new Intl.DateTimeFormat(undefined, {dateStyle: "short", timeStyle: "medium"});
const time = new Intl.DateTimeFormat(undefined, {timeStyle: "medium"});
const state = {ready: false, session: null, target: null, selected: null, row: null, cursor: null, listVersion: 0};


function element(tag, text, css) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (css) node.className = css;
  return node;
}

function button(label, action, css = "action") {
  const node = element("button", label, css);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function readableBody(text, title) {
  const body = element("pre", text);
  if (text.length < 600 && text.split("\n").length < 9) return body;
  const section = element("div", undefined, "long-log");
  const expand = element("expand-field");
  expand.field = body;
  expand.setAttribute("label", title);
  section.append(expand, body);
  return section;
}

function status(node, text = "", error = false) {
  node.textContent = text;
  node.dataset.error = error;
}

function request(type, payload = {}) {
  if (!window.HarnessPage) throw new Error("请先更新宿主，再重新打开插件页面");
  return HarnessPage.request(type, payload, {response: type === "harness:operations" ? "harness:operation-result" : type + "-result"});
}

function localDate(date) {
  const pad = value => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function dateBoundary(value, nextDay = 0) {
  if (!value) return undefined;
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year, month - 1, day + nextDay).toISOString();
}

function operationTitle(entry) {
  const parts = entry.path.split("/").filter(Boolean);
  if (entry.source.startsWith("plugin_startup")) return "插件启动";
  if (entry.source === "plugin_shutdown") return "插件退出";
  if (entry.source === "plugin_cleanup") return "插件清理";
  if (entry.path === "interactive_reply") return "伴侣即时回复";
  if (parts[1] === "sessions" && parts[3] === "inputs") return "发送即时消息";
  if (parts[1] === "sessions" && parts[3] === "reply-resumptions") return "继续伴侣回复";
  if (parts[1] === "sessions" && parts[3] === "messages") return "发送消息";
  if (parts[1] === "sessions" && parts[3] === "actions") return "执行消息动作";
  if (parts[1] === "sessions") return "管理伴侣";
  if (parts[1] === "commands") return `插件命令 ${parts[2]}`;
  if (parts[1] === "media") return "播放媒体";
  if (parts[1] === "plugins") return "管理插件";
  return entry.source;
}

function duration(ms) {
  if (ms == null) return "未记录用时";
  return ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toLocaleString(undefined, {maximumFractionDigits: 2})} 秒`;
}

function costText(cost) {
  if (!cost.call_count) return "无调用";
  if (cost.call_count === cost.unknown_cost_calls) return "金额未知";
  const amount = `USD ${cost.known_cost_usd}${cost.has_estimates ? "（含估算）" : ""}`;
  return cost.unknown_cost_calls ? `${amount} 已知 · ${cost.unknown_cost_calls} 笔未知` : amount;
}

function companion(entry) {
  return entry.session_name ?? (entry.session ? "伴侣已删除" : "全局操作");
}

function renderRow(entry) {
  const row = element("li");
  const item = button(undefined, () => void openOperation(entry.id, item), "operation");
  item.dataset.operation = entry.id;
  item.setAttribute("aria-current", String(state.selected?.id === entry.id));
  const header = element("span", undefined, "operation-title");
  header.append(element("strong", operationTitle(entry)), element("span", statuses[entry.status] ?? entry.status, entry.status));
  const metadata = element("span", undefined, "operation-meta caption");
  const when = new Date(entry.started_at);
  item.title = dateTime.format(when);
  metadata.append(element("span", time.format(when)), element("span", companion(entry)), element("span", duration(entry.duration_ms)));
  if (entry.cost.call_count) metadata.append(element("span", costText(entry.cost)));
  item.append(header, metadata);
  row.append(item);
  return row;
}

async function loadOperations(append = false) {
  if (!state.ready || (append && !state.cursor)) return;
  const version = append ? state.listVersion : ++state.listVersion;
  const list = byId("operations");
  const more = byId("more");
  const notice = byId("list-status");
  const from = byId("from").value;
  const to = byId("to").value;
  const scoped = byId("session").value === "selected";
  filterSummary.textContent = [scoped ? "当前伴侣" : "", statuses[byId("status").value],
    from || to ? `${from || "不限"} 至 ${to || "不限"}` : "全部日期"].filter(Boolean).join(" · ");
  if (!append) {
    list.replaceChildren();
    state.cursor = null;
    more.hidden = true;
  }
  if (scoped && !state.session) return status(notice, "请从宿主左栏选择伴侣。");
  if (from && to && from > to) return status(notice, "结束日期须在起始日期当天或之后。", true);
  more.disabled = true;
  status(notice, "正在读取操作…");
  try {
    const page = await request("harness:operations", {view: "summary", session_id: scoped ? state.session : undefined,
      started_from: dateBoundary(from), started_to: dateBoundary(to, 1), status: byId("status").value || undefined,
      before: append ? state.cursor : undefined, limit: 30});
    if (version !== state.listVersion) return;
    for (const entry of page.items) {
      const day = localDate(new Date(entry.started_at));
      if (day !== list.lastElementChild?.dataset.day) {
        list.append(element("li", day, "day-heading"));
      }
      const row = renderRow(entry);
      row.dataset.day = day;
      list.append(row);
    }
    state.cursor = page.next_cursor;
    more.hidden = !state.cursor;
    status(notice, list.children.length ? "" : "此范围内没有操作。");
  } catch (error) {
    if (version === state.listVersion) status(notice, error.message, true);
  } finally {
    if (version === state.listVersion) more.disabled = false;
  }
}

function updateRows() {
  for (const item of byId("operations").querySelectorAll("button")) {
    item.setAttribute("aria-current", String(item.dataset.operation === state.selected?.id));
  }
}

async function openOperation(id, row = null) {
  const selected = {id};
  state.selected = selected;
  if (row) state.row = row;
  updateRows();
  byId("workspace").dataset.detail = "true";
  byId("inspection").scrollTop = 0;
  if (row && matchMedia("(max-width: 730px)").matches) byId("back").focus();
  const detail = byId("detail");
  detail.replaceChildren();
  status(byId("detail-status"), "正在读取操作详情…");
  try {
    const entry = await request("harness:operation", {view: "summary", operation_id: id});
    if (state.selected !== selected) return;
    status(byId("detail-status"));
    renderDetail(detail, entry);
  } catch (error) {
    if (state.selected !== selected) return;
    status(byId("detail-status"), error.message, true);
    detail.append(button("重试读取", () => void openOperation(id)));
  }
}

function copy(field, notice) {
  field.focus();
  field.select();
  let copied = false;
  try { copied = document.execCommand("copy"); } catch { /* 选中的内容仍可手动复制 */ }
  status(notice, copied ? "已复制。" : "内容已选中，按 Ctrl+C 复制。");
}

function copyGroup(entry, summary) {
  const section = element("div");
  const actions = element("div", undefined, "actions");
  const id = element("input", undefined, "id-field");
  id.readOnly = true;
  id.value = entry.id;
  id.setAttribute("aria-label", "本条操作编号");
  const notice = element("span", undefined, "status-text");
  notice.setAttribute("role", "status");
  actions.append(id, button("复制操作编号", () => copy(id, notice)));
  if (entry.publication.message_id) actions.append(button("定位回复", () => parent.postMessage({type: "harness:locate",
    session_id: entry.session, message_id: entry.publication.message_id}, "*")));
  const preview = element("details");
  const content = element("textarea");
  content.readOnly = true;
  content.setAttribute("aria-label", "待复制的排障摘要");
  // 分享摘要只取固定事实。原文、名称、路径和展示回调结果留在详情。
  content.value = ["AIgirl Harness 操作诊断", `操作编号 ${entry.id}`, `开始 ${entry.started_at}`,
    `状态 ${statuses[entry.status] ?? "未知"}`, `用时 ${duration(entry.duration_ms)}`, `模型记录 ${entry.calls.filter(call => call.kind === "chat").length}`,
    `工具请求 ${entry.tool_count}`, ...summary, ...(entry.error_code ? [`错误码 ${entry.error_code}`] : [])].join("\n");
  const expand = element("expand-field");
  expand.field = content;
  expand.setAttribute("label", "排障摘要");
  preview.append(element("summary", "预览排障摘要"), expand, content, button("复制排障摘要", () => copy(content, notice)));
  section.append(actions, preview, notice);
  return section;
}

function group(label) {
  const section = element("section", undefined, "group");
  const title = element("div", undefined, "group-heading");
  title.append(element("h3", label));
  section.append(title);
  return section;
}

function showMessages(container, messages, interactiveOutput = false) {
  if (!messages?.length) {
    container.append(element("p", "暂无已保存消息。", "caption"));
    return;
  }
  for (const message of messages) {
    const role = roles[message.type] ?? message.type;
    container.append(element("div", message.tool_call_id ? `${role} · ${message.tool_call_id}` : role, "caption message-role"));
    const body = Array.isArray(message.content) && message.content.length === 0 ? "" :
      typeof message.content === "string" ? message.content : JSON.stringify(message.content, null, 2);
    const calls = message.tool_calls?.length ? message.tool_calls : message.raw_tool_calls;
    if (body) {
      if (interactiveOutput && message.type === "ai" && calls?.length && body.trim()) {
        container.append(element("p", "工具调用附带文字 · 仅日志可见", "caption"));
      }
      container.append(readableBody(body, "消息正文"));
    }
    else if (!calls?.length) container.append(element("p", "空文本", "caption"));
    if (calls?.length) {
      if (interactiveOutput && calls.some(call => call.name === "send_text" && Array.isArray(call.args?.messages))) {
        container.append(element("p", "模型拟发的文字，可在下方工具执行记录核对实际发布条数。", "caption"));
      }
      container.append(readableBody(JSON.stringify(calls, null, 2), "工具请求"));
    }
  }
}

function showInput(container, messages, ranges) {
  if (!messages?.length) { showMessages(container, messages); return; }
  let end = 0;
  const known = Array.isArray(ranges) && ranges.every(range => {
    if (!range || !Number.isSafeInteger(range.start) || !Number.isSafeInteger(range.count) ||
        range.count < 1 || range.start < end || range.start + range.count > messages.length) return false;
    end = range.start + range.count;
    return true;
  });
  if (!known) {
    container.append(element("p", "末尾预览（未记录历史来源）", "caption"));
    const last = messages.at(-1);
    const paired = last.type === "tool" && last.tool_call_id
      ? messages.findLastIndex(m => [...(m.tool_calls ?? []), ...(m.raw_tool_calls ?? [])].some(c => c.id === last.tool_call_id)) : -1;
    ranges = [];
    for (let i = 0; i < messages.length - 1; i++) {
      if (i === paired) continue;
      const prior = ranges.at(-1);
      if (prior && prior.start + prior.count === i) prior.count++;
      else ranges.push({start:i, count:1});
    }
  }
  const sections = [];
  if (ranges.length) {
    const all = button("查看全部原文", () => {
      const expand = sections.some(section => !section.open);
      for (const section of sections) section.open = expand;
      all.textContent = expand ? "收起背景" : "查看全部原文";
    });
    container.append(all);
    let cursor = 0;
    for (const range of ranges) {
      if (cursor < range.start) showMessages(container, messages.slice(cursor, range.start));
      const section = element("details");
      const body = element("div");
      section.append(element("summary", (known ? "背景聊天" : "较早的输入") + " · " + range.count + " 项"), body);
      section.addEventListener("toggle", () => {
        if (section.open && !body.hasChildNodes()) showMessages(body, messages.slice(range.start, range.start + range.count));
        if (!section.open) body.replaceChildren();
        all.textContent = sections.every(s => s.open) ? "收起背景" : "查看全部原文";
      });
      sections.push(section);
      container.append(section);
      cursor = range.start + range.count;
    }
    if (cursor < messages.length) showMessages(container, messages.slice(cursor));
  } else showMessages(container, messages);
}

function disclosure(label, load) {
  const panel = element("details");
  const notice = element("p", undefined, "status-text");
  const content = element("div");
  const summary = element("summary");
  summary.append(label);
  panel.append(summary, notice, content);
  let busy = false;
  let loaded = false;
  async function fetchContent() {
    if (busy || loaded) return;
    busy = true;
    status(notice, "正在读取…");
    content.replaceChildren();
    try {
      await load(content);
      loaded = true;
      status(notice);
    } catch (error) {
      status(notice, error.message, true);
      content.append(button("重试", () => void fetchContent()));
    } finally { busy = false; }
  }
  panel.addEventListener("toggle", () => { if (panel.open) void fetchContent(); });
  return panel;
}

function showReasoning(container, data) {
  const tokens = data.usage?.model_call?.reasoning_tokens;
  const title = tokens == null ? "思考过程" : `思考过程 · ${tokens} Token`;
  const reasoning = data.reasoning;
  const section = element("section", undefined, "reasoning-detail");
  section.append(element("h3", title));
  if (tokens == null && data.output) section.append(element("p", "服务商未报告推理 Token 数。", "caption"));
  container.append(section);
  if (reasoning?.blocks?.length) {
    const summaries = reasoning.blocks.filter(block => block.kind === "summary");
    if (summaries.length) {
      section.append(element("div", "服务商摘要", "caption message-role"));
      for (const block of summaries) section.append(element("p", block.text, "reasoning-summary"));
    }
    const original = reasoning.blocks.filter(block => block.kind === "text");
    if (original.length) {
      const detail = element("details");
      detail.append(element("summary", "查看服务商思考原文"));
      for (const block of original) detail.append(readableBody(block.text, "思考原文"));
      section.append(detail);
    }
    if (reasoning.encrypted) section.append(element("p", "服务商另返回了加密推理。", "caption message-role"));
    return;
  }
  let reason = "服务商未返回可读的思考文本。";
  if (!data.output) reason = "暂无已保存的模型输出。";
  else if (reasoning == null) reason = "此调用未单独记录思考过程。";
  else if (reasoning.encrypted) reason = "服务商仅返回加密推理。";
  else if (data.limits?.generation?.reasoning?.enabled === false) reason = "本步关闭思考，服务商未返回思考文本。";
  section.append(element("p", reason, "caption"));
}

function modelDetail(entry, call, heading) {
  const input = element("details");
  const inputHeading = element("summary", "输入消息");
  input.append(inputHeading);
  const outputHeading = element("h3", "模型输出", "message-section");
  outputHeading.tabIndex = -1;
  let destination = null;
  function focusDestination() {
    if (!destination?.isConnected) return;
    destination.focus();
    destination.scrollIntoView({block: "start"});
    destination = null;
  }
  const panel = disclosure(heading, async content => {
    const data = await request("harness:call", {operation_id: entry.id, owner: call.owner, call_id: call.call_id});
    for (const destination of data.requests ?? []) content.append(element("p", `请求地址 ${destination.url}`, "caption"));
    const reasoning = data.limits?.generation?.reasoning;
    const effort = reasoning?.effort;
    const effortLabel = Object.hasOwn(effortLabels, effort) ? effortLabels[effort] : effort || "服务商默认";
    const facts = [data.step == null ? "" : `第 ${data.step} 步`,
      reasoning ? (reasoning.enabled ? `思考档位 ${effortLabel}` : "思考已关闭") : "",
      data.finish_reason ? `结束原因 ${Object.hasOwn(finishReasons, data.finish_reason) ?
        finishReasons[data.finish_reason] : data.finish_reason}` : ""].filter(Boolean);
    const images = data.usage?.model_call?.candidate_images;
    if (images) {
      const reasons = {unknown_image_tokens: "每图 Token 上界未知", context_budget: "上下文不足",
        request_limit: "请求大小或张数超限", unavailable: "图片不可用", input_unavailable: "对应输入未保留"};
      const skipped = Object.entries(images.skipped ?? {}).map(([key, count]) => (reasons[key] ?? key) + " × " + count);
      facts.push([`候选 ${images.offered} 张，实际附图 ${images.sent?.length ?? 0} 张`, ...skipped].join(" · "));
    }
    if (facts.length) content.append(element("p", facts.join(" · "), "caption"));
    if (entry.path === "interactive_reply" && call.owner === "host" && data.output && data.published_messages) {
      content.append(element("p", `本步工具请求 ${data.tool_executions.length} 次 · 发布记录 ${data.published_messages.length} 条`, "caption"));
    }
    if (data.tools?.length) content.append(element("p", `本步可用工具 ${data.tools.join("、")}`, "caption"));
    if (data.input) inputHeading.textContent = `输入消息（${data.input.length}）`;
    const inputBody = element("div");
    input.append(inputBody);
    const renderInput = () => {
      if (input.open && !inputBody.hasChildNodes()) showInput(inputBody, data.input, data.history_ranges);
    };
    input.addEventListener("toggle", renderInput);
    renderInput();
    content.append(input);
    showReasoning(content, data);
    content.append(outputHeading);
    showMessages(content, data.output, entry.path === "interactive_reply" && call.owner === "host");
    if (data.tool_executions?.length) {
      content.append(element("h3", "本步工具执行", "message-section"));
      for (const tool of data.tool_executions) {
        const facts = [tool.tool || "工具未记录", values[tool.status] ?? tool.status,
          tool.duration_ms == null ? "" : duration(tool.duration_ms),
          tool.error_code === "input_advanced" ? "收到用户补充" : tool.error_code].filter(Boolean);
        content.append(element("p", facts.join(" · "), "tool-outcome"));
        if (tool.receipt_summary) content.append(readableBody(tool.receipt_summary, "工具回执"));
      }
    }
    if (data.step_decision) {
      const {decision, reason} = data.step_decision;
      content.append(element("p", ["宿主步骤决定", values[decision] ?? decision,
        values[reason] ?? reason].filter(Boolean).join(" · "), "caption message-role"));
    }
    if (document.activeElement === panel.firstElementChild && panel.open) focusDestination();
  });
  function open(showInput) {
    input.open = showInput;
    panel.open = true;
    destination = showInput ? inputHeading : outputHeading;
    panel.firstElementChild.focus();
    focusDestination();
  }
  return {panel, open};
}

function renderCalls(entry, callLinks) {
  const section = group("模型调用");
  const list = element("ul", undefined, "entries");
  for (const [index, call] of entry.calls.filter(item => item.kind === "chat").entries()) {
    const line = element("li");
    const amount = call.cost_usd == null ? "金额未知" : `USD ${call.cost_usd} · ${call.reported ? "服务商报告" : "估算"}`;
    const heading = element("span", undefined, "call-heading");
    heading.append(element("strong", `第 ${index + 1} 次 · ${call.model ?? "模型未记录"}`),
      element("span", `${call.owner} · 输入 / 输出 ${call.input_tokens ?? "未知"} / ${call.output_tokens ?? "未知"} Token · ${amount}`, "caption"));
    const {panel, open} = modelDetail(entry, call, heading);
    callLinks.set(JSON.stringify([call.owner, call.call_id]), {number: index + 1, open});
    line.append(panel);
    list.append(line);
  }
  section.append(list);
  return section;
}

function toolDetails(entry) {
  return disclosure(`工具记录（${entry.tool_count}）`, async content => {
    const list = element("ul", undefined, "entries");
    content.append(list);
    async function load(before = undefined) {
      const page = await request("harness:tool-calls", {operation_id: entry.id, view: "stored", before, limit: 30});
      for (const tool of page.items) {
        const row = element("li");
        row.append(element("strong", tool.tool || "工具未记录"), element("p",
          `${values[tool.status] ?? tool.status} · ${duration(tool.duration_ms)}${tool.error?.code ? ` · ${tool.error.code}` : ""}`, "caption"));
        if (tool.result?.delivery_status) {
          const cause = tool.result.delivery_status === "input_advanced" ? " · 收到用户补充" : "";
          row.append(element("p", `实际发布 ${tool.result.sent}/${tool.result.total} 条${cause}`, "caption"));
        } else if (tool.result?.summary) row.append(readableBody(tool.result.summary, "工具结果"));
        list.append(row);
      }
      if (page.next_cursor != null) {
        const more = button("更多工具记录", async () => {
          more.disabled = true;
          try { await load(page.next_cursor); more.remove(); }
          catch (error) { more.textContent = `重试 · ${error.message}`; more.disabled = false; }
        });
        content.append(more);
      }
    }
    await load();
  });
}

function selectFilter(label, initial, entries) {
  const field = element("label");
  const select = element("select");
  select.setAttribute("aria-label", label);
  function add(key, text) {
    const option = element("option", text);
    option.value = key;
    select.append(option);
  }
  add("", initial);
  for (const [key, text] of Object.entries(entries)) add(key, text);
  field.append(select);
  return {field, select, add};
}

function eventRow(event, tagLabels, entry, callLinks) {
  const row = element("li");
  const head = element("span", undefined, "event-heading");
  const clock = element("time", time.format(new Date(event.at)), "event-time");
  clock.dateTime = event.at;
  head.append(clock, element("span", levels[event.level], event.level), element("strong", eventTitles[event.type] ?? event.type));
  if (event.owner !== "host" && event.owner !== "desktop") head.append(element("span", event.owner, "caption"));
  if (event.tags.length) head.append(element("span", event.tags.map(tag => tagLabels.get(tag) ?? tag).join(" · "), "caption"));
  const summary = Object.entries(event.details).map(([key, value]) =>
    `${Object.hasOwn(fieldLabels, key) ? fieldLabels[key] : key} ${Object.hasOwn(values, value) ? values[value] : value ?? "未知"}`);
  if (summary.length) head.append(element("span", summary.join(" · "), "caption"));
  const ref = event.refs?.model_call;
  const input = event.type === "host.model.input";
  const linked = (input || event.type === "host.model.output") && ref &&
    callLinks.get(JSON.stringify([ref.owner, ref.call_id]));
  const panel = disclosure(head, async content => {
    const record = await request("harness:log", {operation_id: entry.id, ordinal: event.ordinal});
    const details = {...record.details};
    if (input && !linked && Array.isArray(details.messages)) {
      showInput(content, details.messages, details.history_ranges);
      delete details.messages;
    }
    if (input) delete details.history_ranges;
    if (linked) {
      delete details.messages;
      delete details.reasoning;
    }
    content.append(readableBody(JSON.stringify(details, null, 2), "事件详情"));
  });
  row.append(panel);
  if (linked) row.append(button(`调用 ${linked.number} · ${input ? "输入" : "输出"} ↗`, () => linked.open(input), "call-link"));
  return row;
}

function renderTimeline(entry, callLinks) {
  const section = group("事件时间线");
  const filters = element("div", undefined, "timeline-filters");
  const kind = selectFilter("环节", "全部环节", kinds);
  const level = selectFilter("等级", "全部等级", levels);
  const tag = selectFilter("标签", "全部标签", {});
  filters.append(kind.field, level.field, tag.field);
  const notice = element("p", undefined, "status-text");
  notice.setAttribute("role", "status");
  const list = element("ol", undefined, "entries timeline");
  const tagLabels = new Map();
  const displayedMessages = new Set();
  let cursor = 0;
  let version = 0;
  const more = button("更多事件", () => void load(true));
  const retry = button("重试读取事件", () => void load());
  retry.hidden = more.hidden = true;
  section.firstElementChild.append(filters);
  section.append(notice, list, more, retry);

  function appendEvent(event) {
    if (event.type === "desktop.history_rendered" && event.refs?.message_id) {
      if (displayedMessages.has(event.refs.message_id)) return;
      displayedMessages.add(event.refs.message_id);
    }
    list.append(eventRow(event, tagLabels, entry, callLinks));
  }

  async function load(append = false) {
    const revision = append ? version : ++version;
    if (!append) {
      cursor = 0;
      more.hidden = true;
      list.replaceChildren();
      displayedMessages.clear();
    }
    retry.hidden = true;
    more.disabled = true;
    status(notice, "正在读取事件…");
    try {
      const page = await request("harness:logs", {operation_id: entry.id, kind: kind.select.value || undefined,
        level: level.select.value || undefined, tag: tag.select.value ? [tag.select.value] : [], after_ordinal: cursor, limit: 35});
      if (revision !== version) return;
      page.items.forEach(appendEvent);
      cursor = page.next_ordinal;
      more.hidden = !page.has_more;
      status(notice, list.children.length ? "" : "此范围内没有结构化事件。");
    } catch (error) {
      if (revision === version) { status(notice, error.message, true); retry.hidden = false; }
    } finally { if (revision === version) more.disabled = false; }
  }

  for (const control of [kind, level, tag]) control.select.addEventListener("change", () => void load());
  tag.select.disabled = true;
  request("harness:log-tags", {operation_id: entry.id}).then(tags => {
    for (const item of tags) {
      tagLabels.set(item.id, item.label);
      tag.add(item.id, item.label);
    }
    tag.select.disabled = !tags.length;
  }).catch(() => { tag.select.options[0].textContent = "标签读取失败"; });
  void load();
  return section;
}

function renderDetail(container, entry) {
  const overview = element("section", undefined, "overview");
  const heading = element("div", undefined, "list-heading");
  heading.append(element("h2", operationTitle(entry)), element("strong", statuses[entry.status] ?? entry.status, entry.status),
    button("刷新详情", () => void openOperation(entry.id)));
  const summary = [entry.model_returned ? "有模型返回记录" : null,
    entry.publication.committed ? "已发布" : (entry.calls.some(call => call.kind === "chat") ? "未找到发布记录" : null),
    entry.publication.rendered ? "桌面已显示" : (entry.publication.committed ? "未记录桌面显示" : null),
    entry.publication.response_recorded ? "已生成 HTTP 响应" : null].filter(Boolean);
  overview.append(heading, element("p", `${dateTime.format(new Date(entry.started_at))} · ${companion(entry)}`, "caption"));
  if (summary.length) overview.append(element("p", summary.join(" · ")));
  if (entry.error_code) overview.append(element("p", errors[entry.error_code] ?? `错误码 ${entry.error_code}`, "failed"));
  const facts = element("div", undefined, "facts");
  for (const fact of [duration(entry.duration_ms), costText(entry.cost), `工具请求 ${entry.tool_count}`]) facts.append(element("span", fact));
  overview.append(facts, copyGroup(entry, summary));
  container.append(overview);
  const callLinks = new Map();
  if (entry.calls.some(call => call.kind === "chat")) container.append(renderCalls(entry, callLinks));
  if (entry.tool_count) container.append(toolDetails(entry));
  container.append(renderTimeline(entry, callLinks));
}

function findOperation() {
  const input = byId("operation-id").value.trim().toLowerCase();
  if (!/^(?:[a-f0-9]{32}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$/.test(input)) {
    status(byId("list-status"), "请输入完整的操作编号。", true);
    return;
  }
  status(byId("list-status"));
  void openOperation(input.replaceAll("-", ""));
}
byId("find-operation").addEventListener("click", findOperation);
byId("operation-id").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.isComposing) findOperation();
});
for (const field of ["session", "status", "from", "to"]) byId(field).addEventListener("change", () => void loadOperations());
byId("more").addEventListener("click", () => void loadOperations(true));
byId("refresh").addEventListener("click", () => void loadOperations());
byId("back").addEventListener("click", () => {
  state.selected = null;
  updateRows();
  byId("workspace").dataset.detail = "false";
  byId("detail").replaceChildren();
  status(byId("detail-status"), "选择一条操作查看详情。");
  (state.row?.isConnected ? state.row : byId("operation-id")).focus();
});

const filters = document.querySelector(".filters");
const filterPanel = element("details", undefined, "filter-panel");
const filterHeading = element("summary", "筛选 ");
const filterSummary = element("span", undefined, "caption");
filterHeading.append(filterSummary);
filters.before(filterPanel);
filterPanel.append(filterHeading, filters);

const now = new Date();
byId("to").value = localDate(now);
now.setDate(now.getDate() - 6);
byId("from").value = localDate(now);
window.addEventListener("message", ({source, data}) => {
  if (source !== parent || !data) return;
  if (data.type === "harness:context") {
    const changed = state.session !== data.session_id;
    state.session = data.session_id;
    if (!state.ready || (changed && byId("session").value === "selected")) {
      state.ready = true;
      void loadOperations();
    }
    if (data.operation_id && data.operation_id !== state.target) {
      state.target = data.operation_id;
      void openOperation(state.target);
    }
    return;
  }

});
parent.postMessage({type: "harness:ready"}, "*");

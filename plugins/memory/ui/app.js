"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
const resident = "resident.md";
let session, companion, role, view, doc, generation = 0, selected = 0, timer;
let drafts = {}, busy = false;
const request = (type, fields = {}) => new Promise((resolve, reject) => {
  const request_id = crypto.randomUUID();
  pending.set(request_id, {resolve, reject});
  parent.postMessage({type: "harness:" + type, request_id, ...fields}, "*");
});
const command = (name, args = {}) => request("command", {command: name, arguments: args, session_id: session});
const resource = path => request("page-data", {resource: path});
const text = (id, message) => { $(id).textContent = message };
const visible = (id, show) => { $(id).hidden = !show };
const label = path => view.files.find(f => f.path === path)?.title ?? path;
const node = (tag, caption) => Object.assign(document.createElement(tag), {textContent: caption});

function notice(message, error = false) {
  const id = $("historyPanel").open ? "historyError" : $("panel").open ? "warning" : "notice";
  $(id).classList.toggle("error", error);
  text(id, message);
}
function run(action) {
  return async () => {
    if (busy) return;
    const version = generation;
    const current = () => generation === version;
    busy = true;
    $("apply").disabled = true;
    try { await action(current) }
    catch (err) { if (current()) notice(err.message, true) }
    finally { busy = false; $("apply").disabled = false }
  };
}
function remember() {
  const state = drafts;
  request("page-state", {action: "set", state}).catch(err => notice(err.message, true));
}
function editing() {
  const changed = $("editor").value !== doc.text;
  text("draft", changed ? "未保存 · 关闭窗口后丢弃" : "");
  text("size", $("editor").value.length + " 字符");
  $("save").disabled = $("editor").readOnly || !changed;
  visible("discard", changed);
  return changed;
}
function links(content) {
  $("sources").replaceChildren();
  const seen = new Set();
  for (const match of content.matchAll(/\[([^\]]+)\]\(message:([0-9a-f-]{32,36})\)/gi)) {
    if (seen.has(match[2])) continue;
    seen.add(match[2]);
    const button = node("button", "定位 · " + match[1]);
    button.onclick = () => parent.postMessage({type: "harness:locate", message_id: match[2]}, "*");
    $("sources").append(button);
  }
}
async function openFile(path) {
  const token = ++selected;
  const current = await resource(path);
  if (token !== selected) return;
  const draft = drafts[session]?.[path];
  doc = draft?.original || current;
  text("title", label(path));
  text("path", path);
  $("editor").value = draft?.text ?? current.text;
  $("editor").readOnly = !view.options.enabled || !!view.replay || path === "README.md";
  links(current.text);
  editing();
  if (doc.revision !== current.revision) notice("原文已更改。保留了你的草稿，请先复制需要的内容再放弃修改并重读。", true);
  for (const entry of $("files").children) entry.setAttribute("aria-current", entry.dataset.path === path);
}
function draw(files) {
  $("files").replaceChildren();
  for (const item of files) {
    const entry = node("button", item.title + (drafts[session]?.[item.path] ? " ·" : ""));
    if (item.excerpt) entry.append(node("small", item.excerpt));
    entry.dataset.path = item.path;
    entry.setAttribute("aria-current", item.path === doc?.path);
    entry.onclick = run(async () => { notice(""); await openFile(item.path) });
    $("files").append(entry);
  }
  if (!files.length) $("files").append(node("small", "没有找到相关内容"));
}

const states = {running:"整理中", saved:"已保存", no_change:"无需修改", clarify:"需要问清",
                interrupted:"中途退出", failed:"未完成"};
const kinds = {daily:"日记", weekly:"周记", monthly:"月记", yearly:"年记", resident:"常驻", request:"委托"};
function activity() {
  const v = view, u = v.usage;
  const working = v.queue || v.running && !v.interrupted;
  const blocked = v.blocked || v.interrupted;
  const following = working || v.replay && !v.replay.paused;
  historyPanel.render(v, working || blocked);
  const recent = v.files.find(f => f.path.includes("/daily/"));
  visible("recent", !!recent);
  if (recent) {
    text("recent","最近" + recent.title);
    $("recent").onclick = run(() => openFile(recent.path));
  }
  text("alert", v.replay ? "" : blocked ? "整理已暂停，请核对下方记录" : working ? "正在整理，可继续聊天" :
    v.marked ? "已选消息 · 从手动整理核对并提交" : "");
  const nodeList = $("progress");
  nodeList.replaceChildren();
  visible("stop", working && !v.replay);
  visible("resume", blocked && !v.replay);
  $("organize").disabled = !v.options.enabled || !!working || blocked || !!v.replay;
  if (v.last_replay && !v.replay) {
    const job = v.last_replay;
    nodeList.append(node("p", (job.action === "fill" ? "补写历史" : "重新整理") +
      (job.status === "completed" ? "已完成" : "已结束") + " · " + job.done + "/" + job.total +
      " 项 · " + historyDates(job)));
  }
  if (v.queue) nodeList.append(node("p", "已排队 · " + kinds[v.queue.kind] + " · 等待模型可用及聊天空闲"));
  if (v.interrupted) nodeList.append(node("p", "上次退出时结果未确认，请先核对文稿和操作记录。不会自动重发。"));
  for (const row of [v.running, v.last, v.delegation].filter(Boolean)) {
    const cap = row.available_steps ?? row.job_steps;
    const count = (cap == null ? "" : " · 上限 " + cap + " 步") +
      (row.calls == null ? "" : " · " + row.calls + " 次整理请求 · " +
        (row.cost == null ? "费用未知" : "$" + row.cost));
    const detail = row.files?.map(label).join("、") || row.detail || row.target || "";
    const status = v.interrupted && row === v.running ? "中断" : states[row.status];
    nodeList.append(node("p", row.at.slice(0,16).replace("T"," ") + " · " +
      (row.auto ? "自动" : "") + kinds[row.kind] + " · " + status + count + "\n" +
      detail + (row.more && !v.replay ? " · 还有后续，请继续整理同一天" : "") + "\n操作 " + row.operation));
  }
  const due = v.due ? " · 下次检查 " + v.due.slice(0,16).replace("T"," ") : "";
  nodeList.append(node("p", "今日自动任务 " + u.jobs + "/" + v.limits.daily_jobs +
      " · 常驻 " + u.slots.length + "/" + v.options.frequency + " · 已发现待整理 " + v.pending + " 项" + due));
  if (v.marked) nodeList.append(node("p", "已选依据 · " + v.marked.text.slice(0,110) + " · 从手动整理发起"));
  if (blocked || working) $("activity").open = true;
  clearTimeout(timer);
  if (following) timer = setTimeout(poll, 950);
}
async function poll() {
  const version = generation;
  try {
    const next = await request("page-data");
    if (version !== generation || next.session_id !== session) return;
    const finished = view?.replay && !next.replay;
    view = next;
    activity();
    if (!next.running && !next.queue && !next.replay) {
      if (finished) notice("历史整理已完成 · " + next.last_replay.done + " 项");
      else if (next.last) notice(kinds[next.last.kind] + " · " + states[next.last.status] +
        (next.last.detail ? " · " + next.last.detail : ""), next.last.status === "failed");
      if (!$("keyword").value) draw(next.files);
      if (doc && !drafts[session]?.[doc.path]) await openFile(doc.path);
      await inclusion();
    }
  } catch (err) {
    if (version === generation) {
      notice(err.message, true);
      if (view?.replay) timer = setTimeout(poll, 2000);
    }
  }
}
async function inclusion() {
  const v = view, opt = v.options;
  text("state", opt.enabled ? "记忆已开启 · " + (opt.automatic ? "自动整理" : "手动整理") +
    (opt.delegate ? " · 可委托修改" : "") : "这位伴侣尚未启用记忆");
  let copy = opt.enabled ? "还没有常驻文稿" : "从记忆设置开启。手动查阅文库不会调用模型。";
  if (opt.enabled && v.tokens && !v.problem) {
    try {
      const preview = await request("turn-preview", {session_id:session, text:"你好"});
      const included = preview.messages.some(m => m.source === "memory.resident");
      copy = (included ? "当前预览带入常驻" : "当前预览未带入常驻") + " · 约 " + v.tokens + "/" + v.limits.resident_tokens + " Token";
    } catch { copy = "暂时无法核对预设是否带入常驻" }
  }
  if (view === v) text("summary", (v.problem || copy) + (v.model.status === "ready" ? "" : " · 整理模型未就绪"));
}
async function load(message = "", preferred) {
  const version = ++generation;
  ++selected;
  clearTimeout(timer);
  if (!session) {
    document.querySelector("main").hidden = true;
    return notice("请先选择一位伴侣");
  }
  const [data, cache] = await Promise.all([request("page-data"), request("page-state", {action:"get"})]);
  if (version !== generation || session !== data.session_id) return;
  view = data;
  drafts = cache || {};
  document.querySelector("main").hidden = false;
  $("keyword").value = "";
  text("root", view.root);
  notice(message);
  draw(view.files);
  activity();
  await Promise.all([openFile(preferred ?? Object.keys(drafts[session] || {})[0] ?? resident), inclusion()]);
}

let manualView;
function describeTask() {
  const kind = $("kind").value;
  visible("dayLabel", kind === "daily");
  text("scope", kind === "request"
    ? (manualView.marked ? "仅据此更新现状和对应常驻\n" + manualView.marked.text : "先在消息菜单选作记忆依据")
    : kind === "resident" ? "根据当前认识重新组装常驻，不占自动额度。"
    : "读取所选日期的已发布消息，包含启用前和关闭期间。一次处理一批，长日可以接着整理。");
}
function showModel(data, steps, jobs, automatic) {
  const model = data.model;
  const status = {ready:"可用",unconfigured:"未绑定",incompatible:"不支持工具",unavailable:"不可用"};
  text("model", "整理模型 · " + (model.model_name ?? model.model_id ?? "未选择") + " · " + status[model.status]);
  const m = model.limits;
  const total = automatic && steps > 0 && jobs > 0 && Number.isSafeInteger(steps * jobs)
    ? " · 自动额度 " + jobs + " 项，每天最多 " + (steps * jobs) + " 步" : "";
  text("budget", "输入预算 " + (m.input_token_budget ?? "未知") + " · 窗口 " + (m.context_window_tokens ?? "未知") +
    " · 输出上限 " + (m.max_output_tokens ?? "未知") + " Token\n每项最多 " +
    (Number.isSafeInteger(steps) && steps > 0 ? steps + " 步" : "待设置") + total +
    " · 聊天委托与主回复共享步骤。" +
    (model.status === "ready" ? "" : "请在模型管理中绑定「记忆整理」。"));
  $("budget").title = [model.use_id,model.model_id,model.step_source,...Object.values(m.sources)].filter(Boolean).join("\n");
  text("risk", "整理可能向该模型发送聊天及文稿，多次请求按用量结算，预计金额未知。后台任务可在整理记录中停止，已发请求仍可能收费。关闭委托对后续聊天生效。带入常驻会增加聊天输入。");
}

const settingsForm = new MemorySettings();
const historyPanel = new MemoryHistory();

function panel(settings) {
  text("panelTitle", settings ? "记忆设置 · " + companion : "手动整理");
  $("panel").classList.toggle("wide", settings);
  visible("options", settings);
  visible("manual", !settings);
  visible("discardSettings", false);
  visible("modelInfo", true);
  text("settingsNote", "");
  $("settingsNote").classList.remove("dirty");
  text("apply", settings ? "保存设置" : "提交本次整理");
  text("warning", "");
  if (!$("panel").open) $("panel").showModal();
}
async function openSettings(current) {
  if (!session) return notice("请先选择一位伴侣");
  const [data, rules] = await Promise.all([request("page-data"), resource("instructions")]);
  if (!current() || data.session_id !== session) return;
  if (data.revision !== rules.revision) throw new Error("设置刚刚更新，请重新打开。");
  panel(true);
  settingsForm.open(data, rules);
}
function clearSettingsDraft() {
  if (drafts.settings) delete drafts.settings[session];
  remember();
}
$("settings").onclick = run(openSettings);
$("discardSettings").onclick = run(async current => {
  clearSettingsDraft();
  await openSettings(current);
});
$("organize").onclick = run(async current => {
  const data = await request("page-data");
  if (!current() || data.session_id !== session) return;
  manualView = data;
  $("day").max = $("day").value = data.date;
  $("kind").value = data.marked ? "request" : "daily";
  describeTask();
  panel(false);
  showModel(data, Math.min(data.limits.job_steps, data.model.max_steps), data.limits.daily_jobs, false);
});
$("kind").onchange = describeTask;
$("close").onclick = () => $("panel").close();
$("apply").onclick = run(async current => {
  const configure = !$("options").hidden;
  if (configure) {
    const options = settingsForm.validated();
    $("options").inert = true;
    try { await command("configure", options) }
    finally { $("options").inert = false }
    if (current()) clearSettingsDraft();
  } else {
    const kind = $("kind").value;
    await command("organize", {kind, day:$("day").value, revision:manualView.revision,
      model_id:manualView.model.model_id, message_id:kind === "request" ? manualView.marked?.id : null});
  }
  if (!current()) return;
  $("panel").close();
  await load(configure ? "设置已保存" : "已提交，请查看整理记录", doc?.path);
});
$("editor").oninput = () => {
  drafts[session] ??= {};
  if (editing()) drafts[session][doc.path] = {text:$("editor").value, original:doc};
  else delete drafts[session][doc.path];
  remember();
};
$("save").onclick = run(async current => {
  const path = doc.path, content = $("editor").value;
  await command("save", {path, text:content, revision:doc.revision});
  if (!current()) return;
  if ($("editor").value === content) delete drafts[session][path];
  remember();
  await load("已保存到当前伴侣的文库", path);
});
$("discard").onclick = run(async () => {
  delete drafts[session][doc.path];
  remember();
  notice("已放弃修改");
  await openFile(doc.path);
});
$("refresh").onclick = run(() => load("", doc?.path));
$("search").onsubmit = event => {
  event.preventDefault();
  run(async current => {
    const key = $("keyword").value.trim();
    const rows = key ? await resource("search/" + key) : view.files;
    if (current()) draw(rows);
  })();
};
$("keyword").oninput = () => { if (!$("keyword").value) draw(view.files) };
$("stop").onclick = run(async current => {
  await command("stop",{operation:view.running?.operation});
  if (current()) await load("已请求停止，最终结果见整理记录", doc.path);
});
$("resume").onclick = run(async current => {
  await command("resume",{operation:(view.running || view.last).operation});
  if (current()) await load("已解除暂停。自动整理按剩余额度继续，手动任务请重新提交。", doc.path);
});
window.addEventListener("message", event => {
  if (event.source !== parent) return;
  const msg = event.data;
  if (msg?.type === "harness:context") {
    companion = msg.session_name;
    text("companion", companion ? companion + "的记忆" : "未选择伴侣");
    if (session === msg.session_id && role === msg.role_id && view) return;
    session = msg.session_id;
    role = msg.role_id;
    view = doc = null;
    $("panel").close();
    $("historyPanel").close();
    document.querySelector("main").hidden = true;
    load().catch(err => notice(err.message, true));
    return;
  }
  const waiter = pending.get(msg?.request_id);
  if (!waiter) return;
  pending.delete(msg.request_id);
  if (msg.error) waiter.reject(new Error(msg.error));
  else waiter.resolve(msg.data);
});
parent.postMessage({type:"harness:ready"}, "*");

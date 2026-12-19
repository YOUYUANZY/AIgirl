"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let session, role, companion, generation = 0;
let library, tools, editor, personal = false, busy = false;
const request = (type, fields = {}) => new Promise((resolve, reject) => {
  const request_id = crypto.randomUUID();
  pending.set(request_id, {resolve, reject});
  parent.postMessage({type: "harness:" + type, request_id, ...fields}, "*");
});

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("error", error);
}

function confirmAction(title, copy, label) {
  const dialog = $("confirm");
  $("confirm-title").textContent = title;
  $("confirm-copy").textContent = copy;
  $("confirm-ok").textContent = label;
  dialog.returnValue = "cancel";
  dialog.showModal();
  return new Promise(resolve => {
    dialog.onclose = () => resolve(dialog.returnValue === "ok");
  });
}

function clearPreview() {
  $("result").hidden = true;
  $("reasons").replaceChildren();
  $("material").textContent = "";
}

function scope(showPersonal) {
  personal = showPersonal && !!session;
  $("global").setAttribute("aria-pressed", String(!personal));
  $("session").setAttribute("aria-pressed", String(personal));
  $("session").disabled = !session;
  $("session").title = session ? companion : "先选择一位伴侣";
  $("personal").hidden = !personal;
  $("library").hidden = personal;
  $("companion").textContent = companion;
  clearPreview();
  showBudget();
}

function showBudget() {
  const size = personal ? library.session_chars : editorSize();
  const over = size > library.limit;
  $("budget").textContent = (personal ? "当前启用" : "全局默认") + "  " + size + " / " + library.limit + " 字";
  $("budget").classList.toggle("over", over);
  $("limit-warning").hidden = !over;
  $("limit-warning").textContent = personal
    ? "这位伴侣的技能总字数超限，已暂停带入。请关闭部分技能或缩短全局正文。"
    : "全局默认技能超出字数上限，请缩短或关闭部分技能。超限的伴侣会暂停带入技能。";
}

function editorSize() {
  const all = library.guides.map(g => g.id === editor.id ? editor.guide : g);
  if (!editor.id) all.push(editor.guide);
  return Array.from(all.filter(g => g.enabled).map(g =>
    "## " + g.title.trim() + "（" + g.tools.join("、") + "）\n" + g.body.trim()
  ).join("\n\n")).length;
}

function fields(guide) {
  const {title, body, enabled, tools} = guide;
  return {title, body, enabled, tools};
}

function openEditor(item) {
  const guide = item ? fields(item) : {title: "", body: "", enabled: true, tools: []};
  editor = {id: item?.id ?? null, revision: library.revision, guide,
            base: item ? fields(item) : null, original: item?.original ?? null};
  renderEditor();
  remember();
}

function dirty() {
  return !editor.id || JSON.stringify(editor.guide) !== JSON.stringify(editor.base);
}

function remember() {
  const changed = dirty();
  $("dirty").textContent = changed ? "未保存" : "";
  $("draft-flag").textContent = changed ? "全局有未保存修改" : "";
  $("discard").disabled = !changed;
  $("save").disabled = !changed;
  showBudget();
  request("page-state", {action: "set", state: changed ? editor : null})
    .catch(error => notice("窗口草稿保存失败，" + error.message, true));
}

function editFields() {
  editor.guide.title = $("title").value;
  editor.guide.body = $("body").value;
  editor.guide.enabled = $("enabled").checked;
  notice();
  remember();
}

async function selectItem(item) {
  if (item && item.id === editor.id) return;
  if (dirty() && !await confirmAction("放弃当前修改？", "切换后将丢弃尚未保存的全局草稿。", "放弃修改")) return;
  notice();
  openEditor(item);
  if (!item) $("title").focus();
}

function drawRows() {
  const query = $("filter").value.trim().toLowerCase();
  const rows = $("rows");
  rows.replaceChildren();
  for (const item of library.guides) {
    if (![item.title, ...item.tools].some(t => t.toLowerCase().includes(query))) continue;
    const row = element("button", null, "row");
    row.setAttribute("aria-pressed", String(item.id === editor.id));
    const label = element("span", item.title, "guide-label");
    label.append(element("small", (item.original ? "内置" : "自建") + " · " + item.tools.length + " 项工具"));
    row.append(label, element("span", item.enabled ? "开启" : "关闭", item.enabled ? "state on" : "state"));
    row.onclick = () => selectItem(item);
    rows.append(row);
  }
  if (!rows.childElementCount) rows.append(element("p", "没有匹配的技能", "hint"));
}

function drawTools() {
  const list = $("tools");
  list.replaceChildren();
  const selected = editor.guide.tools;
  const names = new Set(selected);
  if (!editor.original) for (const key of tools.keys()) names.add(key);
  for (const name of names) {
    const tool = tools.get(name);
    const tag = element(editor.original ? "span" : "label", null, "tool");
    if (!editor.original) {
      const box = element("input");
      box.type = "checkbox";
      box.value = name;
      box.checked = selected.includes(name);
      box.onchange = () => {
        editor.guide.tools = [...list.querySelectorAll(":checked")].map(node => node.value);
        editFields();
      };
      tag.append(box);
    }
    if (!tool || (session && !tool.available)) {
      tag.classList.add("missing");
      const reason = !tool ? "未在当前目录中" : tool.reason || "本轮不可用";
      tag.title = reason;
      tag.append(element("span", (tool?.title || name) + " · " + (tool ? "当前伴侣不可用" : "未找到")));
    } else {
      tag.append(element("span", tool.title || name));
    }
    if (tool?.title && tool.title !== name) tag.append(element("code", name));
    list.append(tag);
  }
  if (!names.size) list.append(element("p", "工具目录为空，请先安装提供工具的插件。", "hint"));
}

function renderEditor() {
  const fixed = !!editor.original;
  $("heading").textContent = fixed ? editor.guide.title : editor.id ? "编辑技能" : "新建技能";
  $("title-field").hidden = fixed;
  $("title").value = editor.guide.title;
  $("body").value = editor.guide.body;
  $("enabled").checked = editor.guide.enabled;
  $("restore").hidden = !fixed;
  $("delete").hidden = fixed || !editor.id;
  drawTools();
  drawRows();
}

function renderChoices() {
  const list = $("choices");
  list.replaceChildren();
  for (const guide of library.guides) {
    const row = element("div", null, "choice");
    const label = element("div", null, "guide-label");
    const effective = guide.choice ?? guide.enabled;
    label.append(element("strong", guide.title), element("small",
      "全局默认" + (guide.enabled ? "开启" : "关闭") + " · 当前" + (effective ? "开启" : "关闭")));
    const select = element("select");
    select.setAttribute("aria-label", guide.title + "的启停");
    select.append(new Option("跟随全局", "inherit"), new Option("单独开启", "on"), new Option("单独关闭", "off"));
    select.value = guide.choice === null ? "inherit" : guide.choice ? "on" : "off";
    select.onchange = () => {
      const enabled = select.value === "inherit" ? null : select.value === "on";
      run(async current => {
        await request("command", {command: "choose", session_id: session,
          arguments: {id: guide.id, revision: library.revision, previous: guide.choice, enabled}});
        if (current()) await load(guide.title + "的启停选择已保存");
      });
    };
    row.append(label, select);
    list.append(row);
  }
}

async function run(work) {
  if (busy) return;
  const token = generation;
  const current = () => token === generation;
  busy = true;
  document.querySelector("main").inert = true;
  clearPreview();
  notice();
  try {
    await work(current);
  } catch (error) {
    if (current()) {
      renderChoices();
      if (error.code === "skills_conflict") {
        await load("已载入最新设置。编辑稿仍保留，请复制所需内容后放弃旧稿。", true);
      } else {
        notice(error.message, true);
      }
    }
  } finally {
    if (current()) {
      busy = false;
      document.querySelector("main").inert = false;
    }
  }
}

async function load(message = "", error = false, selectId = null) {
  const token = ++generation;
  busy = true;
  document.querySelector("main").inert = true;
  clearPreview();
  try {
    const [data, catalog, draft] = await Promise.all([
      request("page-data"),
      request("tool-config", {action: "catalog", scope: "global", session_id: session})
        .catch(err => ({problem: err.message, tools: []})),
      request("page-state", {action: "get"}),
    ]);
    if (token !== generation || session !== data.session_id) return;
    library = data;
    tools = new Map(catalog.tools.map(t => [t.name, t]));
    $("tool-error").hidden = !catalog.problem;
    $("tool-error").textContent = catalog.problem || "";
    const selected = selectId ?? editor?.id;
    if (draft) {
      editor = draft;
      renderEditor();
      remember();
    } else {
      openEditor(data.guides.find(g => g.id === selected) ?? data.guides[0]);
    }
    renderChoices();
    scope(personal);
    if (draft && draft.revision !== data.revision) {
      notice("全局技能已有新版本。请先复制要保留的内容，再放弃旧稿以载入新版。", true);
    } else {
      notice(message, error);
    }
  } catch (err) {
    if (token === generation) {
      $("library").hidden = $("personal").hidden = true;
      notice("读取失败，请重新打开技能页。" + err.message, true);
    }
  } finally {
    if (token === generation) {
      busy = false;
      document.querySelector("main").inert = false;
    }
  }
}

async function saveGlobal(current) {
  const {title, body, tools: required} = editor.guide;
  if (!title.trim() || !body.trim() || !required.length) {
    notice("请填写名称和正文，并至少选择一项必要工具。", true);
    return;
  }
  const response = await request("command", {command: "save", arguments: {
    id: editor.id, revision: editor.revision, guide: editor.guide,
  }});
  if (!current()) return;
  await request("page-state", {action: "set", state: null});
  if (current()) {
    $("filter").value = "";
    await load("全局技能已保存", false, response.result.id);
  }
}

async function removeGlobal() {
  if (!await confirmAction("删除全局技能？",
    "删除「" + editor.base.title + "」后，所有伴侣都会失去这项技能和对应的单独设置。", "删除技能")) return;
  await run(async current => {
    await request("command", {command: "delete", arguments: {id: editor.id, revision: editor.revision}});
    if (!current()) return;
    await request("page-state", {action: "set", state: null});
    if (current()) await load("已删除全局技能和对应的单独设置");
  });
}

async function preview(current) {
  const text = $("sample").value.trim();
  if (!text) return notice("请输入试算消息", true);
  const plan = await request("turn-preview", {session_id: session, text});
  if (!current()) return;
  const content = plan.messages.filter(m => m.source === "skills.guides").map(m => m.text).join("\n");
  const offered = new Set(plan.tools.map(t => t.tool_id));
  const reasons = $("reasons");
  for (const guide of library.guides) {
    const missing = guide.tools.filter(name => !offered.has(name));
    let status;
    if (!(guide.choice ?? guide.enabled)) status = "未启用";
    else if (library.session_chars > library.limit) status = "超过字数上限";
    else if (missing.length) status = "缺少 " + missing.map(name => tools.get(name)?.title || name).join("、");
    else status = content ? "已带入" : "当前编排未带入";
    reasons.append(element("div", guide.title + " · " + (guide.choice === null ? "跟随全局" : "单独设置") + " · " + status));
  }
  $("material").textContent = content;
  $("material").hidden = !content;
  $("result").hidden = false;
  $("result").scrollIntoView({block: "nearest"});
}

$("confirm-ok").onclick = () => $("confirm").close("ok");
$("cancel").onclick = () => $("confirm").close("cancel");
$("preview").onclick = () => run(preview);
$("sample").onkeydown = event => {
  if (event.key === "Enter" && !event.isComposing) run(preview);
};
$("sample").oninput = clearPreview;
$("save").onclick = () => run(saveGlobal);
$("delete").onclick = removeGlobal;
$("new").onclick = () => selectItem(null);
$("filter").oninput = drawRows;
$("global").onclick = () => scope(false);
$("session").onclick = () => scope(true);
$("discard").onclick = async () => {
  if (!await confirmAction("放弃全局修改？", "未保存的内容将被清除。", "放弃修改")) return;
  await run(async current => {
    await request("page-state", {action: "set", state: null});
    if (current()) await load("已放弃修改");
  });
};
$("restore").onclick = () => {
  $("body").value = editor.original;
  editFields();
};
for (const id of ["body", "title", "enabled"]) $(id).oninput = editFields;

window.addEventListener("message", event => {
  if (event.source !== parent) return;
  const msg = event.data;
  if (msg?.type === "harness:context") {
    if (session === msg.session_id && role === msg.role_id && library) return;
    session = msg.session_id;
    role = msg.role_id;
    companion = msg.session_name || "当前伴侣";
    $("sample").value = "";
    if ($("confirm").open) $("confirm").close("cancel");
    load();
    return;
  }
  const waiter = pending.get(msg?.request_id);
  if (!waiter) return;
  pending.delete(msg.request_id);
  if (msg.error) waiter.reject(Object.assign(new Error(msg.error), {code: msg.code}));
  else waiter.resolve(msg.data);
});
parent.postMessage({type: "harness:ready"}, "*");

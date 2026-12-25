const el = id => document.getElementById(id);
const icons = new Map(Object.entries({
  memory: "book-heart", presets: "notebook-pen", stickers: "smile", voice: "audio-lines",
  model_manager: "boxes", skills: "sparkles", tool_manager: "wrench", usage: "chart-no-axes-column", logs: "scroll-text",
  real_time: "orbit", quote_reply: "arrow-left", chat_history: "scroll-text",
}));
const chosen = new Set();
let view, revision, busy, rows = [];

function element(tag, text, style) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (style) node.className = style;
  return node;
}

function size(bytes) {
  if (bytes < 1024) return bytes + " B";
  return bytes < 1024 ** 2 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1024 ** 2).toFixed(1) + " MB";
}

function describe(row) {
  const details = element("details");
  const list = element("dl");
  const range = "≥ " + row.min_app + (row.max_app ? " 且 < " + row.max_app : "");
  const fields = [
    ["插件 ID", row.id], ["适用本体", range],
    ["版本说明", row.changes], ["许可", row.license], ["源码地址", row.source_url],
  ];
  for (const [term, value] of fields) {
    if (value) list.append(element("dt", term), element("dd", value, term === "源码地址" ? "source" : ""));
  }
  details.append(element("summary", "查看详情"), list);
  return details;
}

function selectable(row) {
  return row.action === "install" || row.action === "update";
}

function submit(items) {
  if (busy || !items.length) return;
  parent.postMessage({type: "market:install", revision, items: items.map(({id, version}) => ({id, version}))}, "*");
}

function showSelection() {
  const selected = rows.filter(row => chosen.has(row.id));
  document.querySelector("footer").hidden = !selected.length;
  el("selection").textContent = "已选 " + selected.length + " 项 · " + size(selected.reduce((sum, row) => sum + row.bytes, 0));
  el("submit").disabled = busy;
  el("submit").textContent = view === "updates" ? "更新所选" : "安装所选";
  for (const box of document.querySelectorAll("input[type=checkbox]")) box.checked = chosen.has(box.value);
}

function card(row) {
  const article = element("article");
  const icon = element("span", "", "symbol");
  icon.append(element("i", "", icons.get(row.id) ?? "puzzle"));
  const title = element("h3", row.title);
  const version = row.action === "update" ? row.installed_version + " → " + row.version : row.version;
  title.append(element("small", version + " · " + size(row.bytes)));
  const info = element("div");
  info.append(title, element("p", row.description));
  if (row.requirements) info.append(element("p", row.requirements, "requirements"));
  if (row.installed_version) {
    const status = [];
    if (row.origin === "local") status.push("本地 ZIP " + row.installed_version);
    if (row.origin === "project") status.push("项目源码 " + row.installed_version);
    if (row.running_version) status.push("正在使用 " + row.running_version);
    if (!row.enabled) status.push("已停用");
    else if (row.pending_restart) status.push("已保存 " + row.installed_version);
    else if (!row.running_version) status.push("未运行，请到「已安装」查看");
    info.append(element("p", status.join(" · "), "state"));
  }
  if (row.reason) info.append(element("p", row.reason, "blocked"));
  if (selectable(row)) {
    const box = element("input");
    box.type = "checkbox";
    box.value = row.id;
    box.setAttribute("aria-label", "选择" + row.title);
    box.disabled = busy;
    box.onchange = () => {
      if (box.checked) chosen.add(row.id);
      else chosen.delete(row.id);
      showSelection();
    };
    const action = element("button", row.action === "update" ? "更新" : row.origin === "local" ? "换为官方版" : "安装", "primary");
    action.disabled = busy;
    action.onclick = () => submit([row]);
    article.append(box, icon, info, action);
  } else {
    const status = row.pending_restart ? "待重启" : row.action === "installed" ? "已安装" : "不可用";
    article.append(element("span"), icon, info, element("span", status, "state"));
  }
  article.append(describe(row));
  return article;
}

function render() {
  const list = el("results");
  const term = el("search").value.trim().toLowerCase();
  const matches = rows.filter(row => [row.title, row.id, row.description, row.requirements]
    .some(text => text?.toLowerCase().includes(term)));
  const groups = new Map();
  for (const row of matches) {
    const section = view === "updates" ? (row.action === "update" ? "可更新" : "暂时无法更新")
      : (row.recommended ? "常用插件" : "更多插件");
    if (!groups.has(section)) groups.set(section, []);
    groups.get(section).push(row);
  }
  list.replaceChildren();
  for (const key of ["常用插件", "更多插件", "可更新", "暂时无法更新"]) {
    if (groups.has(key)) list.append(element("h2", key), ...groups.get(key).map(card));
  }
  if (!matches.length) {
    const message = term ? "没有匹配的插件。" : view === "updates" ? "当前目录中没有可更新的官方插件。" : "目录为空，请刷新目录或从本地 ZIP 安装。";
    list.append(element("p", message, "empty"));
  }
  el("recommended").hidden = Boolean(term) || view !== "discover" || !rows.some(recommended);
  el("recommended").disabled = busy;
  showSelection();
}

function recommended(row) {
  return row.recommended && row.action === "install" && !row.installed_version;
}

el("recommended").onclick = () => {
  for (const row of rows.filter(recommended)) chosen.add(row.id);
  showSelection();
};
el("search").oninput = () => {
  render();
  el("results").scrollTop = 0;
};
el("clear").onclick = () => {
  chosen.clear();
  showSelection();
};
el("submit").onclick = () => submit(rows.filter(row => chosen.has(row.id)));
window.addEventListener("message", event => {
  const data = event.data;
  if (event.source !== parent || data?.type !== "market:catalog") return;
  if (view !== data.view || revision !== data.revision) {
    chosen.clear();
    el("search").value = "";
    el("results").scrollTop = 0;
  }
  ({view, revision, busy} = data);
  rows = view === "discover" ? data.items : data.items.filter(row => row.origin === "official" &&
    (row.action === "update" || (row.action === "blocked" && row.version !== row.installed_version)));
  for (const id of chosen) {
    if (!rows.some(row => row.id === id && selectable(row))) chosen.delete(id);
  }
  render();
});
parent.postMessage({type: "market:ready"}, "*");

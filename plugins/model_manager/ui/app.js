const byId = (id) => document.getElementById(id);
let snapshot;
let pending = false;
let editing;
let directory;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, click, className) {
  const element = node("button", text, className);
  element.type = "button";
  element.addEventListener("click", click);
  return element;
}

function request(action, payload = {}) {
  if (action !== "read") payload = {...payload, operation_id: crypto.randomUUID().replaceAll("-", "")};
  const waiting = {save: "仍在等待保存结果", test: "仍在等待推理测试结果", connection_catalog: "仍在读取服务商模型目录"};
  const onWaiting = Object.hasOwn(waiting, action) ? () => report(waiting[action] + " · 操作 " + payload.operation_id) : undefined;
  if (!window.HarnessPage) throw new Error("请先更新宿主，再重新打开插件页面");
  return HarnessPage.request("harness:model-config", {action, ...payload}, {onWaiting});
}

function report(text, error = false) {
  const notice = byId("notice");
  notice.textContent = text;
  notice.dataset.error = String(error);
}

function switchTab(tab) {
  for (const item of document.querySelectorAll("[data-tab]")) {
    const active = item.dataset.tab === tab;
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
    byId(item.dataset.tab).hidden = !active;
  }
}

function row(name, note, controls) {
  const row = node("article", null, "row");
  const body = node("div");
  body.append(node("h3", name));
  if (note) body.append(node("p", note, "muted"));
  row.append(body);
  if (controls) row.append(controls);
  return row;
}

function labelFor(model) {
  const connection = snapshot.connections.find((item) => item.id === model.connection_id);
  if (connection) return `${model.name}（${connection.name}）`;
  if (model.source === "plugin") return `${model.name}（${model.id.split(".")[0]}）`;
  return model.name;
}

function renderCompanionModels() {
  const configured = snapshot.companion_models;
  const models = new Map(snapshot.models.map(model => [model.id, model]));
  const defaultId = snapshot.uses.find(use => use.id === "default_chat" && use.status === "ready")?.model_id;
  const list = byId("companion-model-list");
  const select = byId("add-companion-model");
  const add = byId("pin-companion-model");
  list.replaceChildren();
  select.replaceChildren(new Option("选择已登记模型", ""));
  const save = (model_ids) => void saveChange({action: "save_companion_models", model_ids}, "主伴侣模型清单已保存");
  if (defaultId && !configured.includes(defaultId)) {
    list.append(row(labelFor(models.get(defaultId)), "全局默认 · 自动列入"));
  }
  configured.forEach((id, index) => {
    const model = models.get(id);
    const controls = node("div", null, "actions");
    for (const [label, offset] of [["上移", -1], ["下移", 1]]) {
      const position = index + offset;
      const move = button(label, () => {
        const next = [...configured];
        [next[index], next[position]] = [next[position], next[index]];
        save(next);
      });
      move.disabled = Boolean(snapshot.error) || position < 0 || position >= configured.length;
      controls.append(move);
    }
    const remove = button("移出清单", () => save(configured.filter(key => key !== id)));
    remove.disabled = Boolean(snapshot.error);
    controls.append(remove);
    const note = id === defaultId ? "全局默认" : model?.available ? "" : "当前不可用";
    list.append(row(model ? labelFor(model) : id, note, controls));
  });
  for (const model of snapshot.models) {
    if (model.available && !configured.includes(model.id)) {
      select.add(new Option(labelFor(model) + (model.id === defaultId ? "（固定在清单）" : ""), model.id));
    }
  }
  select.disabled = Boolean(snapshot.error) || select.options.length === 1;
  add.disabled = true;
  select.onchange = () => { add.disabled = !select.value; };
  add.onclick = () => save([...configured, select.value]);
}

function effortLabel(effort) {
  const labels = {minimal: "极低", low: "低", medium: "中", high: "高", xhigh: "极高", max: "最高"};
  return Object.hasOwn(labels, effort) ? labels[effort] : effort;
}

function reasoningLabel(reasoning, status) {
  if (status === "unadapted") return "推理待适配";
  if (!reasoning) return "推理能力未知";
  if (reasoning.mode === "unavailable") return "无推理";
  const defaultEffort = reasoning.default_effort || reasoning.provider_default_effort;
  const mode = reasoning.mode === "required" ? "推理固定开启" : "可开启推理";
  return `${mode} · 默认${defaultEffort ? effortLabel(defaultEffort) : "由服务商决定"}`;
}

function renderUses() {
  const names = new Map(snapshot.models.map((model) => [model.id, labelFor(model)]));
  const statuses = {ready: "", unconfigured: "未选择模型", unavailable: "已选模型当前不可用", incompatible: "已选模型不满足能力要求"};
  const list = byId("use-list");
  list.replaceChildren();
  for (const use of snapshot.uses) {
    const controls = node("div", null, "binding");
    const select = node("select");
    select.setAttribute("aria-label", `${use.title}的模型`);
    select.add(new Option("未选择", ""));
    for (const id of use.candidates) select.add(new Option(names.get(id), id));
    if (use.model_id && !use.candidates.includes(use.model_id)) {
      const unavailable = new Option(names.get(use.model_id) || use.model_id, use.model_id);
      unavailable.disabled = true;
      select.add(unavailable);
    }
    const value = use.model_id || "";
    select.value = value;
    select.disabled = Boolean(snapshot.error);
    const save = button("保存选择", () => void saveChange(
      {action: "bind", use_id: use.id, model_id: select.value || null}, `${use.title}已更新`), "primary");
    save.disabled = true;
    select.addEventListener("change", () => { save.disabled = select.value === value; });
    controls.append(select, save);
    const owner = use.id === "default_chat" ? "原生聊天" : use.owner;
    const capabilities = use.capabilities.map((name) => name === "tools" ? "工具调用" : name);
    const note = [owner, ...capabilities, statuses[use.status], use.candidates.length ? "" : "暂无匹配的模型"]
      .filter(Boolean).join(" · ");
    list.append(row(use.title, note, controls));
  }
  const inactive = byId("inactive-list");
  inactive.replaceChildren();
  for (const use of snapshot.inactive_bindings) {
    const remove = button("解除绑定…", () => void removeItem("解除绑定", use.id,
      {action: "bind", use_id: use.id, model_id: null}));
    remove.disabled = Boolean(snapshot.error);
    inactive.append(row(use.id, names.get(use.model_id) || use.model_id, remove));
  }
  byId("inactive").hidden = snapshot.inactive_bindings.length === 0;
}

function renderModels() {
  const list = byId("model-list");
  list.replaceChildren();
  if (snapshot.models.length === 0) list.append(node("p", "还没有模型。请先添加服务连接，再登记模型。", "empty"));
  for (const model of snapshot.models) {
    const linked = snapshot.uses.filter((use) => use.model_id === model.id).map((use) => use.title);
    const inactive = snapshot.inactive_bindings.filter((use) => use.model_id === model.id).map((use) => use.id);
    const capacity = model.context_window_tokens == null ? null : `上下文 ${model.context_window_tokens.toLocaleString()} Token`;
    const visionLabel = model.vision?.mode === "text" ? "仅文字" : model.vision ? "可看候选图" : "图片能力未知";
    const note = [visionLabel, model.provider_model !== model.name ? model.provider_model : null, capacity, reasoningLabel(model.reasoning, model.reasoning_status),
      ...linked, ...inactive].filter(Boolean).join(" · ");
    const controls = node("div", null, "actions");
    if (model.source === "managed") {
      const edit = button("编辑", () => openEditor("model", model));
      const test = button("推理测试…", () => void runTest(model));
      const remove = button("删除…", () => void removeItem("删除模型登记", labelFor(model),
        {action: "delete_model", id: model.id}), "danger");
      for (const item of [edit, test, remove]) item.disabled = Boolean(snapshot.error);
      controls.append(edit, test, remove);
    }
    list.append(row(labelFor(model), note, controls));
  }
}

function renderConnections() {
  const list = byId("connection-list");
  list.replaceChildren();
  if (!snapshot.connections.length) list.append(node("p", "添加 OpenAI 兼容服务的 API 地址和密钥变量名。", "empty"));
  for (const connection of snapshot.connections) {
    const controls = node("div", null, "actions");
    const test = button("测试连通", () => void queryDirectory(connection, "test"));
    const browse = button("获取模型", () => void queryDirectory(connection, "list"));
    const edit = button("编辑", () => openEditor("connection", connection));
    const remove = button("删除…", () => void removeItem("删除服务连接", connection.name,
      {action: "delete_connection", id: connection.id}), "danger");
    for (const item of [test, browse, edit, remove]) item.disabled = Boolean(snapshot.error);
    controls.append(test, browse, edit, remove);
    list.append(row(connection.name, connection.base_url, controls));
  }
}

async function queryDirectory(connection, mode) {
  if (pending) return;
  pending = true;
  report(`正在读取「${connection.name}」的模型目录…`);
  try {
    const result = await request("connection_catalog", {connection_id: connection.id, revision: snapshot.revision, mode});
    const source = result.fake ? "假模型目录已返回" : "模型目录已连通";
    report(`${source}，${result.model_count} 个模型，${result.duration_ms} 毫秒。模型调用 0 次。操作 ${result.operation_id}`);
    if (mode === "list") {
      directory = {connection, result};
      byId("directory-title").textContent = `${connection.name}的模型目录`;
      byId("directory-search").value = "";
      renderDirectory();
      byId("directory").showModal();
    }
  } catch (error) {
    if (error.code === "model_config_conflict") {
      try { await load(); } catch { /* 可通过刷新重新读取配置。 */ }
    }
    report(error.message, true);
  } finally {
    pending = false;
  }
}

function renderDirectory() {
  const query = byId("directory-search").value.trim().toLowerCase();
  const {connection, result} = directory;
  const models = result.models.filter(({id, name}) => `${name} ${id}`.toLowerCase().includes(query));
  byId("directory-count").textContent = `显示 ${models.length} / ${result.model_count} 个模型`;
  const list = byId("directory-list");
  list.replaceChildren();
  if (!models.length) list.append(node("p", query ? "没有匹配的模型。" : "服务商返回的目录为空。", "empty"));
  const price = (amount) => amount == null ? "未提供" : `$${amount}`;
  for (const model of models) {
    const registered = snapshot.models.find((item) => item.connection_id === connection.id && item.provider_model === model.id);
    const controls = node("div", null, "actions");
    if (model.chat !== false) {
      controls.append(button(registered ? "更新登记…" : "带入登记…", () => {
        byId("directory").close();
        openEditor("model", registered, {...model, connection_id: connection.id});
      }));
    }
    const item = row(model.name, model.name === model.id ? null : model.id, controls);
    const tokens = model.context_window_tokens?.toLocaleString();
    const capabilities = [tokens ? `上下文 ${tokens} Token` : "上下文未提供",
      model.max_completion_tokens != null ? `最大输出 ${model.max_completion_tokens.toLocaleString()} Token` : "",
      model.vision ? (model.vision.mode === "text" ? "仅文字" : "支持图片输入") : "",
      model.reasoning ? reasoningLabel(model.reasoning) : "", model.chat === false ? "目录未声明支持聊天补全" : ""];
    item.firstElementChild.append(node("p", capabilities.filter(Boolean).join(" · "), "muted"));
    const additional = [model.request_usd != null && model.request_usd !== "0" ? `每次请求 $${model.request_usd}` : "",
      model.has_price_overrides ? "有条件费率" : ""].filter(Boolean);
    const rates = [`输入 ${price(model.input_usd_per_million)}`, `输出 ${price(model.output_usd_per_million)}`, ...additional];
    item.firstElementChild.append(node("p", rates.join(" · "), "muted"));
    list.append(item);
  }
}

async function load() {
  snapshot = await request("read");
  if (!Array.isArray(snapshot.companion_models)) throw new Error("请先更新 Harness 宿主，再使用此版本的模型管理。");
  byId("add-model").disabled = Boolean(snapshot.error);
  byId("add-connection").disabled = Boolean(snapshot.error);
  renderUses();
  renderCompanionModels();
  renderModels();
  renderConnections();
  if (snapshot.error) report("实例配置无法读取。请修复数据根下 model-config/config.toml 后重启。", true);
}

async function saveChange(change, message, editor = false) {
  if (pending) return;
  pending = true;
  const save = byId("save-edit");
  save.disabled = true;
  try {
    const receipt = await request("save", {change: {revision: snapshot.revision, ...change}});
    if (editor) byId("editor").close();
    try {
      await load();
      report(message);
    } catch {
      report(`设置已保存，页面刷新失败。可点「刷新」查看 · 操作 ${receipt.operation_id}`, true);
    }
  } catch (error) {
    if (error.code === "model_config_conflict") {
      if (editor) byId("editor").close();
      try { await load(); } catch { /* 刷新入口仍可用。 */ }
      report(error.message, true);
    } else if (editor) {
      byId("edit-error").textContent = error.message;
      byId("edit-error").hidden = false;
    } else {
      report(error.message, true);
    }
  } finally {
    pending = false;
    save.disabled = false;
  }
}

function confirmAction(title, text, label) {
  const dialog = byId("confirmation");
  byId("confirm-title").textContent = title;
  byId("confirm-body").textContent = text;
  byId("confirm-action").textContent = label;
  dialog.returnValue = "cancel";
  dialog.showModal();
  return new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue === "accept"), {once: true}));
}

async function removeItem(action, name, change) {
  if (pending) return;
  if (await confirmAction(action, `${name}\n模型调用 0 次，费用 $0。`, action)) {
    await saveChange(change, `${action}已完成`);
  }
}

function openEditor(kind, item, listed = null) {
  if (pending) return;
  if (kind === "model" && snapshot.connections.length === 0) {
    switchTab("connections");
    openEditor("connection");
    return;
  }
  editing = {kind, item};
  byId("editor-title").textContent = kind === "model" ? (item ? "编辑模型" : "登记模型") :
    (item ? "编辑服务连接" : "添加服务连接");
  byId("edit-error").hidden = true;
  byId("fields").replaceChildren(byId(`${kind}-fields`).content.cloneNode(true));
  const fields = byId("edit-form").elements;
  if (kind === "model") {
    for (const connection of snapshot.connections) fields.connection_id.add(new Option(connection.name, connection.id));
  }
  if (item) {
    for (const field of fields) {
      if (!field.name) continue;
      if (field.type === "checkbox") field.checked = Boolean(item[field.name]);
      else field.value = item[field.name] ?? (field.name === "reasoning_protocol" ? "auto" : "");
    }
  }
  if (listed) {
    fields.connection_id.value = listed.connection_id;
    fields.provider_model.value = listed.id;
    if (!item) fields.name.value = listed.name.slice(0, 240);
    if (listed.context_window_tokens != null) fields.context_window_tokens.value = listed.context_window_tokens;
    if (!item && listed.tools != null) fields.tools.checked = listed.tools;
  }
  if (kind === "model") {
    const vision = item?.vision?.source === "manual" ? item.vision : listed?.vision ?? item?.vision;
    const modeField = byId("edit-vision"), costField = byId("edit-vision-cost");
    const showVision = (value) => {
      editing.vision = value;
      modeField.value = value?.mode ?? "";
      costField.value = value?.tokens_per_image ?? "";
      byId("edit-vision-budget").hidden = !["tool", "user"].includes(modeField.value) || !!costField.value;
      byId("edit-vision-source").textContent = value?.source === "directory" ? "来自服务商目录" :
        modeField.value ? "手动登记" : "能力未知，使用文字资料";
    };
    showVision(vision);
    const manual = () => showVision(modeField.value ? {mode: modeField.value, source: "manual",
      tokens_per_image: costField.valueAsNumber || null} : null);
    modeField.addEventListener("change", manual);
    costField.addEventListener("change", manual);
    for (const field of [fields.connection_id, fields.provider_model]) field.addEventListener("input", () => showVision(null));
    const saved = item?.reasoning;
    const imported = saved?.source === "manual" ? saved : listed?.reasoning ?? saved;
    const reasoning = imported && {...imported,
      default_effort: imported.levels.includes(saved?.default_effort) ? saved.default_effort : imported.default_effort};
    editing.reasoning = reasoning;
    const mode = byId("edit-reasoning-mode");
    const levels = byId("edit-reasoning-levels");
    mode.value = reasoning?.mode ?? "";
    levels.value = reasoning?.levels.join(", ") ?? "";
    renderReasoningEditor(reasoning?.default_effort);
    for (const field of [mode, levels]) field.addEventListener("input", () => {
      editing.reasoning = null;
      renderReasoningEditor(byId("edit-reasoning-default").value);
    });
    for (const field of [fields.connection_id, fields.provider_model]) field.addEventListener("change", () => {
      if (editing.reasoning?.source !== "directory") return;
      editing.reasoning = null;
      mode.value = "";
      levels.value = "";
      renderReasoningEditor();
    });
  }
  byId("editor").showModal();
}

function reasoningLevels() {
  return byId("edit-reasoning-levels").value.split(/[,，\s]+/).filter(Boolean);
}

function renderReasoningEditor(defaultEffort) {
  const mode = byId("edit-reasoning-mode").value;
  const supportsReasoning = mode === "optional" || mode === "required";
  byId("edit-reasoning-fields").hidden = !supportsReasoning;
  const source = byId("edit-reasoning-source");
  source.hidden = !mode;
  source.textContent = editing.reasoning?.source === "directory" ? "能力来源 · 服务商目录" : "能力来源 · 手工登记";
  const select = byId("edit-reasoning-default");
  const levels = reasoningLevels();
  select.replaceChildren(new Option(editing.reasoning?.provider_default_effort ?
    `随服务商默认（${effortLabel(editing.reasoning.provider_default_effort)}）` : "随服务商默认", ""));
  for (const level of levels) select.add(new Option(effortLabel(level), level));
  select.value = levels.includes(defaultEffort) ? defaultEffort : "";
}

function connectionImpact(connectionId) {
  return snapshot.models.filter((model) => model.connection_id === connectionId).map((model) => {
    const uses = snapshot.uses.filter((use) => use.model_id === model.id).map((use) => use.title);
    return uses.length ? `${model.name}（${uses.join("、")}）` : model.name;
  });
}

byId("save-edit").addEventListener("click", async () => {
  const form = byId("edit-form");
  if (pending || !form.reportValidity()) return;
  const {kind, item} = editing;
  const data = {};
  for (const field of form.elements) {
    if (!field.name) continue;
    data[field.name] = field.type === "checkbox" ? field.checked :
      field.type === "number" ? (field.value ? field.valueAsNumber : null) : field.value.trim();
  }
  if (kind === "model") {
    const connection = snapshot.connections.find(value => value.id === data.connection_id);
    data.vision = editing.vision ? {base_url: connection.base_url, provider_model: data.provider_model, ...editing.vision} : null;
    const mode = byId("edit-reasoning-mode").value;
    const enabled = mode === "optional" || mode === "required";
    data.reasoning = mode ? {mode, levels: enabled ? reasoningLevels() : [],
      default_effort: enabled ? byId("edit-reasoning-default").value || null : null,
      provider_default_effort: editing.reasoning?.provider_default_effort ?? null,
      source: editing.reasoning?.source ?? "manual"} : null;
  }
  if (kind === "connection" && item) {
    const impact = connectionImpact(item.id);
    if (impact.length && !await confirmAction("保存连接修改", `以下模型会使用新的连接设置。\n${impact.join("\n")}`, "保存连接")) return;
  }
  await saveChange({action: `save_${kind}`, id: item?.id ?? null, [kind]: data},
    kind === "model" ? "模型已保存" : "服务连接已保存", true);
});

byId("edit-form").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.tagName === "INPUT" && event.target.type !== "checkbox") {
    event.preventDefault();
    byId("save-edit").click();
  }
});

async function runTest(model) {
  if (pending) return;
  pending = true;
  report("正在准备测试…");
  try {
    const result = await request("test", {model_id: model.id, revision: snapshot.revision});
    if (result.cancelled) {
      report("测试已取消");
      return;
    }
    const status = result.has_text ? "已收到文本回复" : "已收到模型响应，正文为空";
    const cost = result.cost_usd == null ? "费用未知" : `费用 $${result.cost_usd}`;
    report(`${model.name}：${status}，${result.model_calls} 次调用，${result.duration_ms} 毫秒，${cost}。操作 ${result.operation_id}`);
  } catch (error) {
    report(error.message, true);
  } finally {
    pending = false;
  }
}

for (const tab of document.querySelectorAll("[data-tab]")) tab.addEventListener("click", () => switchTab(tab.dataset.tab));
byId("reload").addEventListener("click", () => {
  if (!pending) void load().then(() => { if (!snapshot.error) report(""); }).catch((error) => report(error.message, true));
});
byId("add-connection").addEventListener("click", () => openEditor("connection"));
byId("add-model").addEventListener("click", () => openEditor("model"));
byId("expand-editor").addEventListener("click", event => {
  const expanded = byId("editor").classList.toggle("wide");
  event.currentTarget.setAttribute("aria-pressed", String(expanded));
  event.currentTarget.textContent = expanded ? "还原大小" : "展开表单";
});
byId("cancel-edit").addEventListener("click", () => byId("editor").close());
byId("cancel-confirm").addEventListener("click", () => byId("confirmation").close("cancel"));
byId("confirm-action").addEventListener("click", () => byId("confirmation").close("accept"));
byId("close-directory").addEventListener("click", () => byId("directory").close());
byId("directory-search").addEventListener("input", renderDirectory);
byId("editor").addEventListener("cancel", (event) => { if (pending) event.preventDefault(); });
byId("add-connection").disabled = byId("add-model").disabled = true;
parent.postMessage({type: "harness:ready"}, "*");
void load().catch((error) => report(error.message, true));

export function protocolName(protocol) {
  const options = document.getElementById("basic-protocol").options;
  return Array.from(options).find(option => option.value === protocol)?.text || protocol || "";
}

export function setupSettings({api, feedback, runWithErrorFeedback, refreshModel, applyPacing, loadAbout}) {
  const el = id => document.getElementById(id);
  const modelForm = el("basic-model-form");
  const promptForm = el("chat-prompt-form");
  const pacingForm = el("chat-pacing-form");
  const sections = [...el("settings-view").querySelectorAll("[data-section]")];
  const content = el("settings-view").querySelector(".settings-content");
  let model, protocolAddress, prompt, promptDraft, pacing, pacingDraft, generation = 0;
  const current = version => version === generation && !el("settings-view").hidden;

  function showSection(section) {
    for (const button of sections) {
      const active = button.dataset.section === section;
      button.setAttribute("aria-pressed", String(active));
      el(button.getAttribute("aria-controls")).hidden = !active;
      if (active) button.focus({preventScroll: true});
    }
    content.scrollTop = 0;
    if (section === "appearance") content.querySelector(".appearance-scroll").scrollTop = 0;
    if (section === "about") void loadAbout();
  }
  sections.forEach((button, index) => {
    button.addEventListener("click", () => showSection(button.dataset.section));
    button.addEventListener("keydown", event => {
      const step = {ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1}[event.key];
      if (!step || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      sections[(index + step + sections.length) % sections.length].click();
    });
  });

  function connectionState() {
    const address = el("basic-address").value.trim().replace(/\/+$/, "");
    const sameAddress = address === model.base_url;
    const protocol = el("basic-protocol");
    if (address !== protocolAddress) {
      protocolAddress = address;
      protocol.value = sameAddress ? model.reasoning_protocol : "auto";
    }
    const sameProtocol = protocol.value === model.reasoning_protocol;
    const saved = sameAddress && sameProtocol && el("basic-model").value.trim() === model.model;
    el("basic-effective-protocol").textContent = saved && model.effective_protocol ?
      "当前使用 " + protocolName(model.effective_protocol) : "保存后显示实际协议";
    const keep = sameAddress && model.has_key;
    el("basic-key").required = !keep;
    el("basic-key").placeholder = keep ? "已配置 · 留空保留" : "输入 API Key";
    const check = el("check-basic-connection");
    check.disabled = !model.connection_id || !sameAddress || !sameProtocol || !!el("basic-key").value;
    check.title = check.disabled ? "先保存此连接" : "读取已保存连接的模型目录";
  }
  function showImageBudget() {
    el("basic-vision-budget").hidden = !["tool", "user"].includes(el("basic-vision").value) || !!el("basic-vision-cost").value;
  }
  function displayModel(data) {
    model = data;
    el("configured-default").textContent = data.error ? "模型配置文件无法读取，请修复后重启" :
      "当前默认 · " + (data.default_model || "未设置");
    protocolAddress = data.base_url;
    el("basic-address").value = data.base_url;
    el("basic-protocol").value = data.reasoning_protocol;
    el("basic-model").value = data.model;
    el("basic-tools").checked = data.tools;
    el("basic-vision").value = data.vision?.mode ?? "";
    el("basic-vision-cost").value = data.vision?.tokens_per_image ?? "";
    el("basic-vision-source").textContent = data.vision?.source === "directory" ? "来自服务商目录" : data.vision ? "手动登记" : "图片能力未知";
    showImageBudget();
    el("basic-key").value = "";
    el("basic-timeout").value = data.timeout_seconds ?? "";
    el("reload-basic-model").hidden = true;
    el("connection-result").textContent = "";
    connectionState();
    modelForm.elements[0].disabled = data.error;
  }
  function promptStatus() {
    const changed = promptDraft && promptDraft.revision !== prompt.revision;
    el("prompt-source").textContent = changed ? "· 已保存版本有变化，保留了原草稿" :
      promptDraft ? "· 未保存，仅本窗口" : prompt.source === "instance" ? "· 当前实例" : "· 内置";
    el("restore-chat-prompt").disabled = prompt.source === "builtin" || Boolean(changed);
    el("reload-chat-prompt").hidden = !promptDraft;
    el("reload-chat-prompt").textContent = promptDraft ? "放弃修改并重新载入" : "重新载入提示词";
  }
  function displayPrompt(data) {
    prompt = data;
    el("settings-prompt").value = promptDraft?.text ?? data.text;
    promptStatus();
    promptForm.elements[0].disabled = false;
  }
  el("settings-prompt").addEventListener("input", event => {
    const text = event.target.value;
    promptDraft = text === prompt.text ? null : {text, revision: promptDraft?.revision ?? prompt.revision};
    promptStatus();
  });
  async function reload(path, render) {
    const version = generation;
    const data = await api("/settings/" + path);
    if (current(version)) render(data);
  }
  function listen(element, eventName, form, conflictButton, action) {
    element.addEventListener(eventName, event => {
      event.preventDefault();
      const version = generation;
      form.elements[0].disabled = true;
      runWithErrorFeedback(async () => {
        try {
          await action(version);
        } catch (error) {
          if (current(version)) {
            if (["prompt_conflict", "model_config_conflict"].includes(error.code)) el(conflictButton).hidden = false;
            throw error;
          }
        } finally {
          if (current(version)) form.elements[0].disabled = form === modelForm && model?.error;
        }
      });
    });
  }
  for (const id of ["basic-model", "basic-address"]) el(id).addEventListener("input", () => {
    el("basic-vision").value = "";
    el("basic-vision-cost").value = "";
    showImageBudget();
    el("basic-vision-source").textContent = "新模型或地址，图片能力待登记";
  });
  for (const id of ["basic-vision", "basic-vision-cost"]) el(id).addEventListener("input", () => {
    showImageBudget();
    el("basic-vision-source").textContent = el("basic-vision").value ? "手动登记" : "图片能力未知";
  });
  modelForm.addEventListener("input", () => {
    el("connection-result").textContent = "";
    connectionState();
  });
  listen(modelForm, "submit", modelForm, "reload-basic-model", async version => {
    const key = el("basic-key").value;
    const result = await api("/settings/model", {method: "PUT", source: "native_desktop.settings_model", body: {
      revision: model.revision, base_url: el("basic-address").value.trim(), model: el("basic-model").value.trim(),
      reasoning_protocol: el("basic-protocol").value,
      tools: el("basic-tools").checked, timeout_seconds: el("basic-timeout").valueAsNumber,
      vision: el("basic-vision").value ? {mode: el("basic-vision").value,
        base_url: el("basic-address").value.trim().replace(/\/+$/, ""), provider_model: el("basic-model").value.trim(),
        source: el("basic-vision-source").textContent === "来自服务商目录" ? "directory" : "manual",
        tokens_per_image: el("basic-vision-cost").valueAsNumber || null} : null,
      ...(key ? {api_key: key} : {}),
    }});
    const message = "默认聊天模型已保存，跟随默认模型的伴侣从下一次回复生效。";
    if (current(version)) {
      el("basic-key").value = "";
      feedback(message, false, result.operation_id);
    }
    const refreshed = await Promise.allSettled([reload("model", displayModel), refreshModel()]);
    if (current(version) && refreshed.some(item => item.status === "rejected")) {
      el("reload-basic-model").hidden = false;
      feedback(message + " 页面暂未刷新。", true, result.operation_id);
    }
  });
  listen(el("check-basic-connection"), "click", modelForm, "reload-basic-model", async version => {
    const result = await api("/model-config/connection-catalog", {method: "POST",
      source: "native_desktop.settings_check", body: {revision: model.revision, connection_id: model.connection_id, mode: "test"}});
    if (current(version)) el("connection-result").textContent =
      (result.fake ? "本地模拟目录" : "目录已连接") + " · " + result.model_count + " 个模型" + (result.has_more ? "（仅首批）" : "");
  });
  async function savePrompt(version, text) {
    const result = await api("/settings/chat-prompt", {method: "PUT", source: "native_desktop.settings_prompt",
      body: {revision: promptDraft?.revision ?? prompt.revision, text}});
    promptDraft = null;
    if (current(version)) {
      const message = text === null ? "已恢复内置提示词。" : "提示词已保存，从下一次即时回复使用。";
      feedback(message, false, result.operation_id);
      try { await reload("chat-prompt", displayPrompt); }
      catch {
        if (current(version)) {
          el("reload-chat-prompt").hidden = false;
          feedback(message + " 页面暂未刷新。", true, result.operation_id);
        }
      }
    }
  }
  listen(promptForm, "submit", promptForm, "reload-chat-prompt", version => savePrompt(version, el("settings-prompt").value));
  listen(el("restore-chat-prompt"), "click", promptForm, "reload-chat-prompt", version => {
    if (window.confirm("恢复内置 CHAT.md？当前实例保存的提示词将被替换。")) return savePrompt(version, null);
  });
  listen(el("reload-basic-model"), "click", modelForm, "reload-basic-model", async version => {
    const refreshed = await Promise.allSettled([reload("model", displayModel), refreshModel()]);
    const failed = refreshed.find(item => item.status === "rejected");
    if (failed && current(version)) {
      el("reload-basic-model").hidden = false;
      throw failed.reason;
    }
  });
  listen(el("reload-chat-prompt"), "click", promptForm, "reload-chat-prompt", async () => {
    if (promptDraft && !window.confirm("放弃本窗口的提示词修改，重新读取已保存的内容？")) return;
    await reload("chat-prompt", data => {
      promptDraft = null;
      displayPrompt(data);
    });
  });
  const pacingTab = sections.find(button => button.dataset.section === "pacing");
  const pacingConflict = () => pacingDraft && pacingDraft.revision !== pacing.revision;
  function pacingStatus() {
    const settings = {};
    let changed = false;
    for (const [name, saved] of Object.entries(pacing.settings)) {
      const field = pacingForm.elements.namedItem(name);
      const toggle = field.type === "checkbox";
      settings[name] = toggle ? field.checked : field.value === "" ? "" : field.valueAsNumber;
      const title = field.closest("label").firstElementChild;
      title.querySelector("[data-saved]")?.remove();
      if (settings[name] === saved) continue;
      changed = true;
      const hint = document.createElement("small");
      hint.dataset.saved = "";
      hint.textContent = "当前 " + (toggle ? (saved ? "开启" : "关闭") : saved + " " + field.parentElement.textContent.trim());
      title.append(hint);
    }
    pacingDraft = changed ? {settings, revision: pacingDraft?.revision ?? pacing.revision} : null;
    pacingTab.toggleAttribute("data-draft", changed);
    el("pacing-state").classList.toggle("changed", changed);
    el("pacing-state").textContent = changed ? "未保存 · 仅本窗口" : pacing.source === "config" ? "使用配置默认值" : "已保存";
    el("pacing-error").textContent = pacingConflict() ? "已存设置有变化，请核对当前值。" : "";
    el("restore-chat-pacing").disabled = pacing.source === "config";
    el("restore-chat-pacing").hidden = changed;
    el("reload-chat-pacing").hidden = !changed;
    el("save-chat-pacing").hidden = !changed;
    el("save-chat-pacing").textContent = pacingConflict() ? "覆盖已存设置…" : "保存聊天节奏";
  }
  function displayPacing(data) {
    pacing = data;
    for (const [name, value] of Object.entries(pacingDraft?.settings ?? data.settings)) {
      const field = pacingForm.elements.namedItem(name);
      if (field.type === "checkbox") field.checked = value;
      else field.value = value;
    }
    pacingStatus();
    pacingForm.elements[0].disabled = false;
    applyPacing(data.settings);
  }
  async function savePacing(settings) {
    const version = generation;
    pacingForm.elements[0].disabled = true;
    el("pacing-state").textContent = "保存中…";
    el("pacing-error").textContent = "";
    try {
      const result = await api("/settings/chat-pacing", {method: "PUT", source: "native_desktop.settings_pacing",
        body: {revision: pacing.revision, settings}});
      if (current(version)) {
        pacingDraft = null;
        displayPacing(result);
      } else applyPacing(result.settings);
    } catch (error) {
      if (!current(version)) return;
      pacingStatus();
      if (error.code === "pacing_conflict") {
        try {
          await reload("chat-pacing", displayPacing);
          if (current(version) && !settings) el("pacing-error").textContent = "已存设置有变化，未恢复默认值。";
        }
        catch { if (current(version)) el("pacing-error").textContent = "已存设置有变化，请重新打开设置核对。"; }
      } else el("pacing-error").textContent = error.detail || error.message;
    } finally {
      if (current(version)) pacingForm.elements[0].disabled = false;
    }
  }
  pacingForm.addEventListener("input", pacingStatus);
  pacingForm.addEventListener("submit", event => {
    event.preventDefault();
    if (!pacingDraft || pacingConflict() && !window.confirm("用本窗口的草稿覆盖所有伴侣共用的最新聊天节奏？")) return;
    void savePacing(pacingDraft.settings);
  });
  el("restore-chat-pacing").onclick = () => savePacing(null);
  el("reload-chat-pacing").onclick = () => {
    if (!window.confirm("放弃本窗口的聊天节奏修改，恢复当前设置？")) return;
    pacingDraft = null;
    displayPacing(pacing);
  };
  return async (section = "avatars") => {
    generation++;
    showSection(section);
    el("basic-key").value = "";
    modelForm.elements[0].disabled = promptForm.elements[0].disabled = pacingForm.elements[0].disabled = true;
    await Promise.all([reload("model", displayModel), reload("chat-prompt", displayPrompt), reload("chat-pacing", displayPacing)]);
  };
}

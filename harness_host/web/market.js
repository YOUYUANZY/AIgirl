const el = id => document.getElementById(id);
const origins = {builtin: "随应用内置", project: "项目源码", local: "本地 ZIP", official: "官方市场"};
export const sourceLabel = origin => origins[origin] ?? "来源未知";

function size(bytes) {
  if (!Number.isFinite(bytes)) return "大小未知";
  if (bytes < 1024) return bytes + " B";
  return bytes < 1024 ** 2 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1024 ** 2).toFixed(1) + " MB";
}

export function setupDistribution({api, state, appearance, feedback, refreshPlugins, operationKey}) {
  const frame = el("market-frame");
  const dialog = el("market-confirm");
  const refresh = el("market-refresh");
  let view, catalog, readyTimer, frameReady = false, visited = false;
  let busy = false, updating = false, release;

  // 下载和取消是独立请求。收到取消回执后仍以原操作的最终结果为准。
  async function download(panel, path, source, body) {
    const operationId = operationKey();
    const progress = panel.querySelector("progress");
    const label = panel.querySelector("span");
    const cancel = panel.querySelector("button");
    let timer, finished = false;
    panel.hidden = false;
    progress.removeAttribute("value");
    label.textContent = "正在准备下载…";
    cancel.disabled = false;
    cancel.onclick = async () => {
      cancel.disabled = true;
      label.textContent = "正在请求取消…";
      try {
        await api("/operations/" + operationId + "/cancel", {method: "POST", source: "native_desktop.download_cancel"});
        if (!finished) label.textContent = "已请求取消，等待确认…";
      } catch (error) {
        if (finished) return;
        cancel.disabled = error.code === "operation_not_cancellable";
        label.textContent = cancel.disabled ? "正在确认最终结果…" : "取消请求未送达，请重试。";
      }
    };
    async function poll() {
      try {
        const {received, total} = await api("/distribution/progress/" + operationId);
        if (finished || cancel.disabled) return;
        if (total > 0) {
          progress.max = total;
          progress.value = received;
          label.textContent = received >= total ? "正在校验并保存…" : size(received) + " / " + size(total);
        }
      } catch {
        if (!finished && !cancel.disabled) label.textContent = "等待下载进度…";
      } finally {
        if (!finished) timer = setTimeout(poll, 500);
      }
    }
    timer = setTimeout(poll, 300);
    try {
      return await api(path, {method: "POST", body, source, operationId});
    } catch (error) {
      if (!error.httpStatus) {
        error.message = "没有收到下载回执，请先核对操作记录。";
        error.operationId = operationId;
      }
      throw error;
    } finally {
      finished = true;
      clearTimeout(timer);
      panel.hidden = true;
      cancel.onclick = null;
    }
  }

  function showCatalog() {
    refresh.disabled = busy;
    if (!view) return;
    el("market-checked").textContent = busy && el("market-progress").hidden ? "正在刷新官方目录…" :
      catalog?.checked_at ? "上次检查 " + new Date(catalog.checked_at).toLocaleString() : "尚未获取官方目录";
    el("market-warning").textContent = catalog?.warning ?? "";
    if (!frameReady || !catalog) return;
    const items = catalog.items.map(({token, ...fields}) => fields);
    frame.contentWindow.postMessage({type: "market:catalog", view, busy, revision: catalog.revision, items}, "*");
  }

  async function readCatalog(online) {
    if (busy) return;
    busy = true;
    showCatalog();
    try {
      if (online) {
        feedback();
        try {
          catalog = await api("/market/refresh", {method: "POST", source: "native_desktop.market_refresh"});
          return;
        } catch (error) {
          if (view) {
            feedback("官方目录刷新失败。" + (error.detail ?? error.message), true, error.operationId);
          }
        }
      }
      catalog = await api("/market");
    } catch (error) {
      catalog = {items: [], warning: "无法读取本机目录。请刷新重试。"};
      if (view) feedback(error.message, true, error.operationId);
    } finally {
      busy = false;
      showCatalog();
    }
  }
  refresh.onclick = () => readCatalog(true);

  function closeMarket() {
    view = null;
    clearTimeout(readyTimer);
    el("market").hidden = true;
    if (dialog.open) dialog.close("cancel");
  }

  function openMarket(tab) {
    if (!state.extensions.market_url) return;
    view = tab;
    el("market").hidden = false;
    if (!frameReady) {
      frame.hidden = true;
      el("market-loading").textContent = "正在打开插件市场…";
      clearTimeout(readyTimer);
      readyTimer = setTimeout(() => {
        el("market-loading").textContent = "市场页面无法打开。可切换到「已安装」管理插件，或重新点选此页重试。";
      }, 3000);
      frame.src = state.extensions.market_url;
    } else {
      void sendTheme();
    }
    showCatalog();
    void readCatalog(!visited);
    visited = true;
  }

  async function sendTheme() {
    frame.contentWindow.postMessage({type: "harness:context", ...await appearance.context()}, "*");
  }

  // 只从宿主保留的快照中解析选择，页面不能提供地址、安装令牌或确认文案。
  window.addEventListener("message", event => {
    if (!view || event.source !== frame.contentWindow || event.origin !== "null") return;
    const request = event.data;
    if (request?.type === "market:ready" && Object.keys(request).length === 1) {
      clearTimeout(readyTimer);
      frameReady = true;
      frame.hidden = false;
      el("market-loading").textContent = "";
      void sendTheme();
      showCatalog();
      return;
    }
    if (request?.type !== "market:install" || !frameReady || !catalog || busy || dialog.open ||
        request.revision !== catalog.revision || !Array.isArray(request.items) || !request.items.length ||
        request.items.length > catalog.items.length || Object.keys(request).length !== 3) return;
    if (request.items.length > 64) {
      feedback("每次最多选择 64 个插件，请分批安装。", true);
      return;
    }
    const selected = new Map();
    for (const item of request.items) {
      if (!item || Object.keys(item).length !== 2 || selected.has(item.id)) return;
      const entry = catalog.items.find(row => row.id === item.id && row.version === item.version);
      if (!entry || !["install", "update"].includes(entry.action)) return;
      selected.set(entry.id, entry);
    }
    confirmInstall([...selected.values()]);
  });

  function confirmInstall(items) {
    const total = items.reduce((sum, row) => sum + row.bytes, 0);
    el("market-total").textContent = "官方仓库 · " + items.length + " 个插件 · 下载 " + size(total);
    el("market-selection").replaceChildren(...items.map(row => {
      const li = document.createElement("li");
      const version = (row.installed_version ? row.installed_version + " → " : "") + row.version;
      const details = [row.title + " (" + row.id + ") " + version, row.requirements];
      if (row.origin && row.origin !== "official") details.push("将替换当前的" + sourceLabel(row.origin) + "，新代码可读取同 ID 数据。");
      if (row.installed_version && !row.enabled) details.push("更新后仍停用。");
      li.textContent = details.filter(Boolean).join("\n");
      return li;
    }));
    dialog.returnValue = "cancel";
    dialog.onclose = () => {
      if (dialog.returnValue === "install") void install(items);
    };
    dialog.showModal();
  }

  async function install(items) {
    const body = {revision: catalog.revision, confirmed: true,
      items: items.map(({id, version, sha256, token}) => ({id, version, sha256, token}))};
    busy = true;
    feedback();
    try {
      const task = download(el("market-progress"), "/market/install", "native_desktop.market_install", body);
      showCatalog();
      const result = await task;
      const active = result.installed.some(item => item.enabled);
      const disabled = result.installed.filter(item => !item.enabled).length;
      const receipt = "已保存 " + result.installed.length + " 个插件。" + (active ? "关闭并重新打开应用后生效。" : "")
        + (disabled ? disabled + " 个仍停用。" : "");
      feedback(receipt, false, result.operation_id);
    } catch (error) {
      feedback(error.message, true, error.operationId);
    } finally {
      busy = false;
      await readCatalog(false);
      if (state.view === "plugins" && !el("plugin-management").hidden) {
        try { await refreshPlugins(); } catch { feedback("请重新打开「已安装」核对结果。", true); }
      }
    }
  }

  const check = el("update-check");
  const prepare = el("update-download");
  const restart = el("update-restart");
  function showRelease() {
    el("app-version").textContent = release.version === "0.0.0" ? "开发版" : release.version;
    el("update-message").textContent = release.message;
    el("update-notice").hidden = !release.managed;
    const offer = release.managed && release.latest && release.latest !== release.version;
    el("update-offer").hidden = !offer;
    check.hidden = !release.managed;
    prepare.hidden = !offer || release.ready;
    restart.hidden = !offer || !release.ready;
    if (!offer) return;
    el("update-target").textContent = "版本 " + release.latest + " · " + (release.ready ? "已准备好" : size(release.bytes));
    el("update-changes").textContent = release.changes;
    el("update-blockers").replaceChildren(...release.blockers.map(reason => {
      const item = document.createElement("li");
      item.textContent = reason;
      return item;
    }));
  }

  async function loadAbout(action) {
    if (updating) return;
    const version = release?.latest;
    if (action === "download" && !window.confirm("下载 AIgirl " + version + "（" + size(release.bytes) + "）并校验？确认重启后才会切换版本。")) return;
    if (action === "restart") {
      if (state.sending.size || state.outbox.size || busy) {
        feedback("请先处理待发送消息并等待下载结束。", true);
        return;
      }
      const drafts = state.drafts.size || state.draftImages.size || state.draftQuotes.size;
      if (!window.confirm((drafts ? "还有未发送的聊天草稿。\n" : "") +
        "重启将关闭窗口，未保存的内容会丢失。请先保存草稿。现在重启并更新至 " + version + "？")) return;
    }
    updating = check.disabled = prepare.disabled = restart.disabled = true;
    if (action) feedback();
    try {
      if (action === "restart") {
        const result = await api("/updates/restart", {method: "POST", source: "native_desktop.update_restart",
          body: {version, confirmed: true}});
        feedback("已请求重启，正在等待应用退出。", false, result.operation_id);
        return;
      }
      if (action === "download") {
        release = await download(el("update-progress"), "/updates/download", "native_desktop.update_download",
          {revision: release.revision, version, confirmed: true});
      } else if (action === "check") {
        el("update-message").textContent = "正在检查官方发布版本…";
        release = await api("/updates/check", {method: "POST", source: "native_desktop.update_check"});
      } else {
        release = await api("/updates");
      }
      showRelease();
    } catch (error) {
      el("update-message").textContent = "暂时无法完成操作。请重新打开「关于与更新」核对本机状态。";
      if (state.view === "settings") feedback(error.message, true, error.operationId);
    } finally {
      updating = check.disabled = false;
      prepare.disabled = restart.disabled = Boolean(release?.blockers.length);
    }
  }
  check.onclick = () => loadAbout("check");
  prepare.onclick = () => loadAbout("download");
  restart.onclick = () => loadAbout("restart");
  return {openMarket, closeMarket, loadAbout};
}

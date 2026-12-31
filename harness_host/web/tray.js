// 按伴侣保存最新未读位置。恢复窗口、刷新历史和自动滚动都不代表用户看过消息。
export function setupTray({api, state, feedback, runWithErrorFeedback, recording, refreshSessions, chat, checkTimeline}) {
  const el = id => document.getElementById(id);
  const controls = el("desktop-controls");
  const sidebar = el("sidebar-toggle");
  const jump = el("unread-jump");
  const unread = new Map();
  let hidden = false, reading = false, generation = 0, ready = false;

  function badges() {
    const count = unread.size;
    if (count) sidebar.dataset.unread = String(count);
    else delete sidebar.dataset.unread;
    sidebar.title = count ? "侧栏，" + count + " 位伴侣有新消息" : "侧栏";
    sidebar.setAttribute("aria-label", sidebar.title);
    jump.hidden = !count;
    jump.querySelector("span").textContent = count + " 位伴侣";
    el("switch-session").toggleAttribute("data-unread", unread.has(state.session));
    for (const button of el("sessions").querySelectorAll("[data-session]")) {
      const pending = unread.has(button.dataset.session);
      button.toggleAttribute("data-unread", pending);
      button.setAttribute("aria-label", button.title + (pending ? "，有新消息" : ""));
    }
  }

  function updateUnread(items) {
    generation++;
    unread.clear();
    for (const item of items) unread.set(item.session_id, item.message_id);
    badges();
    observe();
  }

  function render(data) {
    for (const key of ["paused", "resident"]) el("desktop-" + key).checked = data[key];
    controls.hidden = !window.harnessDesktop;
    updateUnread(data.unread);
  }

  async function refresh() {
    if (document.body.inert) return;
    const version = generation;
    const data = await api("/event-turns");
    if (version === generation) render(data);
  }

  function lastBubble(message) {
    const prefix = el("history-location").open ? "neighbor-" : "message-";
    return el(prefix + message)?.querySelector("[data-event-end]");
  }

  function activeMessage() {
    if (!ready || hidden || document.hidden || !document.hasFocus() || state.view !== "chat") return;
    return unread.get(state.chat?.session);
  }

  const visibility = new IntersectionObserver(entries => {
    const message = activeMessage();
    if (!message || state.chat.readTarget !== message || reading) return;
    const visible = entries.some(({target, boundingClientRect: box, intersectionRect: rect}) =>
      target === lastBubble(message) && rect.width && rect.height >= Math.min(box.height / 2, 24) &&
      target.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)));
    if (!visible) return;
    const session = state.chat.session;
    clearIntent();
    reading = true;
    runWithErrorFeedback(async () => {
      try {
        const version = generation;
        const data = await api("/event-turns", {method: "POST", source: "native_desktop.event_read",
          body: {session_id: session, message_id: message}});
        if (version === generation) render(data);
        else if (unread.get(session) === message) forget(session);
      } finally {
        reading = false;
        observe();
      }
    });
  }, {threshold: [0, 0.5]});

  function forget(session) {
    generation++;
    unread.delete(session);
    badges();
    observe();
  }

  function observe() {
    visibility.disconnect();
    const message = activeMessage();
    if (!message || state.chat.readTarget !== message || reading) return;
    const bubble = lastBubble(message);
    if (bubble) visibility.observe(bubble);
  }

  function clearIntent() {
    if (state.chat) state.chat.readTarget = null;
    visibility.disconnect();
  }

  function viewed(message) {
    if (message && message === activeMessage()) {
      state.chat.readTarget = message;
      observe();
    }
  }

  for (const type of ["pointerdown", "keydown", "wheel"]) {
    document.addEventListener(type, event => {
      if (!event.isTrusted || !unread.size || event.target.closest(".expand-trigger")) return;
      const area = event.target.closest("dialog, #chat-view");
      if (area !== el("chat-view") && area !== el("history-location")) return;
      const message = activeMessage();
      if (message && lastBubble(message)) viewed(message);
    }, {passive: true});
  }
  window.addEventListener("blur", clearIntent);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearIntent();
    else if (ready && !hidden) runWithErrorFeedback(refresh);
  });

  for (const key of ["resident", "paused"]) {
    const checkbox = el("desktop-" + key);
    checkbox.onchange = () => runWithErrorFeedback(async () => {
      const flag = checkbox.checked;
      checkbox.checked = !flag;
      controls.disabled = true;
      try {
        const data = await api("/event-turns", {method: "POST", source: "native_desktop.event_settings",
          body: {[key]: flag}});
        render(data);
        feedback("已保存本机设置", false, data.operation_id);
      } finally { controls.disabled = false; }
    });
  }

  window.harnessPrepareHide = () => {
    hidden = true;
    clearIntent();
    recording.discard();
    document.querySelectorAll("audio,video").forEach(player => player.pause());
    document.querySelectorAll("input[type=password]").forEach(input => input.value = "");
    for (const frame of document.querySelectorAll("iframe")) {
      frame.contentWindow?.postMessage({type: "harness:hide"}, "*");
    }
    return true;
  };

  window.addEventListener("harness-tray-settings", ({detail}) => render(detail));
  window.addEventListener("harness-tray-error", ({detail}) => feedback(detail, true));
  window.addEventListener("harness-tray-message", ({detail}) => {
    updateUnread(detail.unread);
    if (!hidden && detail.session_id === state.session) checkTimeline(true);
  });
  async function openMessage(session, message) {
    // 展开框在 close 事件中才把原控件放回输入栏，等它收起后再切换草稿。
    const editor = document.querySelector("dialog.expanded-field[open]");
    if (editor) {
      const closed = new Promise(resolve => editor.addEventListener("close", resolve, {once: true}));
      editor.close();
      await closed;
    }
    if (!await refreshSessions(session)) return;
    if (state.session === session) await chat(message);
    else {
      await chat();
      el("switch-session").click();
    }
  }

  jump.onclick = () => {
    const latest = [...unread].at(-1);
    if (latest) runWithErrorFeedback(() => openMessage(...latest));
  };
  window.addEventListener("harness-tray-open", ({detail}) => {
    hidden = false;
    if (!ready) return;
    runWithErrorFeedback(async () => {
      if (detail) await openMessage(detail.session_id, detail.message_id);
      else checkTimeline(true);
      await refresh();
    });
  });
  document.addEventListener("close", observe, true);
  window.addEventListener("focus", () => { if (ready && !hidden) runWithErrorFeedback(refresh); });
  sidebar.addEventListener("click", () => runWithErrorFeedback(refresh));
  el("switch-session").addEventListener("click", () => runWithErrorFeedback(refresh));
  return {badges, observe, viewed, forget, target: session => unread.get(session), start() {
    ready = true;
    controls.disabled = false;
    if (!window.harnessDesktop) {
      window.setInterval(() => {
        if (!document.hidden && !reading) runWithErrorFeedback(refresh);
      }, state.extensions.reply_idle_poll_interval_ms);
    }
    return refresh();
  }};
}

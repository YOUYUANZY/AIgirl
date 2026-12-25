// 未读位置只跟随当前前台窗口中的可见消息。后台渲染本身不构成已读。
export function setupTray({api, state, feedback, runWithErrorFeedback, recording, refreshSessions, chat, checkTimeline}) {
  const el = id => document.getElementById(id);
  const controls = el("desktop-controls");
  const unread = new Map();
  let hidden = false, reading = false, generation = 0, ready = false;

  function badges() {
    el("switch-session").toggleAttribute("data-unread", unread.size > 0);
    for (const button of el("sessions").querySelectorAll("[data-session]")) {
      const pending = unread.has(button.dataset.session);
      button.toggleAttribute("data-unread", pending);
      button.setAttribute("aria-label", button.title + (pending ? "，有新消息" : ""));
    }
  }

  function render(data) {
    generation++;
    for (const key of ["paused", "resident"]) el("desktop-" + key).checked = data[key];
    controls.hidden = !window.harnessDesktop;
    unread.clear();
    for (const item of data.unread) unread.set(item.session_id, item.message_id);
    badges();
    observe();
  }

  async function refresh() {
    if (document.body.inert) return;
    const version = generation;
    const data = await api("/event-turns");
    if (version === generation) render(data);
  }

  const visibility = new IntersectionObserver(entries => {
    if (!ready || hidden || reading || document.hidden || !document.hasFocus() || state.view !== "chat") return;
    const session = state.chat?.session;
    const message = unread.get(session);
    if (!message) return;
    const visible = entries.some(({target, isIntersecting, intersectionRect: rect}) =>
      isIntersecting && target === row(message) && target.contains(
        document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)));
    if (!visible) return;
    reading = true;
    runWithErrorFeedback(async () => {
      try {
        const version = generation;
        const data = await api("/event-turns", {method: "POST", source: "native_desktop.event_read",
          body: {session_id: session, message_id: message}});
        if (version === generation) render(data);
      } finally { reading = false; }
    });
  });

  function row(id) {
    return el("history-location").open ? el("neighbor-" + id) : el("message-" + id);
  }

  function observe() {
    visibility.disconnect();
    const message = unread.get(state.chat?.session);
    if (message && row(message)) visibility.observe(row(message));
  }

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
    generation++;
    unread.set(detail.session_id, detail.message_id);
    badges();
    observe();
    if (!hidden && detail.session_id === state.session) checkTimeline(true);
  });
  window.addEventListener("harness-tray-open", ({detail}) => {
    hidden = false;
    if (!ready) return;
    runWithErrorFeedback(async () => {
      if (detail) {
        if (!await refreshSessions(detail.session_id)) return;
        if (state.session === detail.session_id) {
          await chat(detail.message_id);
        } else {
          await chat();
          el("switch-session").click();
        }
      } else checkTimeline(true);
      await refresh();
    });
  });
  document.addEventListener("close", observe, true);
  window.addEventListener("focus", () => { if (ready && !hidden) runWithErrorFeedback(refresh); });
  el("sidebar-toggle").addEventListener("click", () => runWithErrorFeedback(refresh));
  el("switch-session").addEventListener("click", () => runWithErrorFeedback(refresh));
  return {badges, observe, start() {
    ready = true;
    controls.disabled = false;
    return refresh();
  }};
}

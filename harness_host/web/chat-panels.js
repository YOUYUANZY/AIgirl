const byId = id => document.getElementById(id);

export function closePanels() {
  for (const panel of document.querySelectorAll("dialog.panel[open]")) panel.close();
}

export function openPanel(panel, trigger) {
  closePanels();
  const anchor = trigger.getBoundingClientRect();
  trigger.focus({preventScroll: true});
  panel.showModal();
  panel.scrollTop = 0;
  if (panel.id === "sidebar-content") return;
  const below = anchor.bottom + 8;
  // 模型名称、推理档位和本轮状态都可能在面板打开后改变高度。
  if (panel.id === "chat-options") panel.style.maxHeight = `calc(100dvh - ${below + 12}px)`;
  const {width, height} = panel.getBoundingClientRect();
  const above = anchor.top - height - 8;
  const top = below + height > innerHeight - 12 && above >= 12 ? above : below;
  panel.style.left = Math.max(12, Math.min(innerWidth - width - 12, anchor.right - width)) + "px";
  panel.style.top = Math.max(12, Math.min(innerHeight - height - 12, top)) + "px";
}

document.addEventListener("click", event => {
  const panel = event.target.closest("dialog.panel");
  if (!panel) return;
  if (event.target.closest("[data-close], .action-panel button")) panel.close();
  if (event.target === panel) {
    const rect = panel.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right ||
        event.clientY < rect.top || event.clientY > rect.bottom) panel.close();
  }
}, true);

window.addEventListener("resize", closePanels);

export function attachActions(article, actions) {
  if (!actions.childElementCount) return;
  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "icon-only ellipsis message-more";
  trigger.title = "更多操作";
  trigger.setAttribute("aria-label", trigger.title);
  trigger.setAttribute("aria-haspopup", "dialog");
  actions.classList.add("panel", "action-panel");
  actions.setAttribute("aria-label", "消息操作");
  article.append(trigger, actions);
  trigger.onclick = () => openPanel(actions, trigger);
  article.addEventListener("contextmenu", event => {
    if (event.target.closest("button, img, dialog, a") || !getSelection().isCollapsed) return;
    event.preventDefault();
    openPanel(actions, trigger);
  });
}

const pageIcons = new Map(Object.entries({
  memory: "book-heart", presets: "notebook-pen", stickers: "smile", voice: "audio-lines",
  model_manager: "boxes", skills: "sparkles", tool_manager: "wrench", usage: "chart-no-axes-column", logs: "scroll-text",
}));

function pageButton(page, open, status) {
  const item = document.createElement("button");
  item.type = "button";
  const label = document.createElement("span");
  label.textContent = page.title;
  if (status) {
    item.setAttribute("aria-label", page.title);
    label.append(status);
  }
  item.append(label);
  item.dataset.page = page.id;
  const icon = document.createElement("i");
  icon.className = "icon " + (pageIcons.get(page.id) ?? "puzzle");
  item.prepend(icon);
  item.onclick = () => open(page);
  return item;
}

export function setupPages(pages, api, open) {
  const pins = new Map();
  const shortcuts = byId("pinned-pages");
  const notice = byId("pin-error");
  const retry = byId("reload-pins");
  let selected = new Set();
  let busy = false;

  function render() {
    shortcuts.replaceChildren();
    for (const page of pages) {
      const pinned = selected.has(page.id);
      const pin = pins.get(page.id);
      pin.setAttribute("aria-pressed", String(pinned));
      pin.title = pinned ? "从侧栏移除「" + page.title + "」" : "在侧栏显示「" + page.title + "」";
      pin.setAttribute("aria-label", pin.title);
      if (pinned) shortcuts.append(pageButton(page, open));
    }
    byId("favorites").hidden = !shortcuts.childElementCount;
  }

  // A lost response may follow a successful write. Reconcile before allowing another edit.
  async function update(page = null) {
    if (busy) return;
    busy = true;
    notice.textContent = "";
    retry.hidden = true;
    for (const pin of pins.values()) pin.disabled = true;
    const pinned = page && !selected.has(page.id);
    try {
      let result;
      if (page) {
        try {
          result = await api("/settings/sidebar", {
            method: "PUT", source: "native_desktop.sidebar", body: {page: page.id, pinned},
          });
        } catch (error) {
          if (error.httpStatus) notice.textContent = error.message;
          else notice.textContent = "保存回执未收到，已重新核对侧栏设置。";
        }
      }
      result ??= await api("/settings/sidebar");
      selected = new Set(result.pinned);
      if (page && selected.has(page.id) !== pinned) notice.textContent += " 请重新点图钉。";
      render();
    } catch (error) {
      notice.textContent = "侧栏设置暂时无法读取。" + error.message;
      retry.hidden = false;
    } finally {
      busy = false;
      for (const pin of pins.values()) pin.disabled = !retry.hidden;
    }
  }

  retry.onclick = () => update();
  for (const page of pages) {
    const card = document.createElement("article");
    const item = pageButton(page, open, document.createElement("small"));
    item.id = "nav-page-" + page.id;
    const pin = document.createElement("button");
    pin.className = "icon-only pin";
    pin.onclick = () => update(page);
    pins.set(page.id, pin);
    card.append(item, pin);
    byId("pages").append(card);
  }
  if (!pages.length) byId("catalog").firstElementChild.textContent = "暂无可打开的插件页面。可在下方启用插件，或在「已安装」导入 ZIP。彻底退出并重新打开应用后生效。";
  render();
  void update();
}

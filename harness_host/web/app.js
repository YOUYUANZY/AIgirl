import { attachActions, closePanels, openPanel, setupPages } from "./chat-panels.js";
import { setupAvatars } from "./avatars.js";
import { setupAppearance } from "./appearance.js";
import { queryParams, runtimeRequests } from "./plugin-reads.js";
import { setupRecording } from "./recording.js";
import { setupSettings } from "./settings.js";
import { setupDistribution, sourceLabel } from "./market.js";

const byId = (id) => document.getElementById(id);
const state = { session: null, sessions: [], view: "chat", extensions: null, frame: null,
  frontErrors: new Map(), drafts: new Map(), draftQuotes: new Map(), draftImages: new Map(), selectedMessage: null, chat: null,
  outbox: new Map(), sending: new Set(), sessionRequest: 0 };
const views = ["chat", "plugins", "operations", "page", "settings"];
const toolPageDrafts = new Map();
const pageStates = new Map();
const pluginDownloads = new Map();
const operationKey = () => crypto.randomUUID().replaceAll("-", "");
let activeVoice = null;
// 试运行首屏先渲染。宿主确认切换前冻结写入，期间暂存显示回执。
let trialReceipts = window.harnessUpdateTrial ? [] : null;

function createElement(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}

function createButton(label, action) {
  const result = createElement("button", label);
  result.type = "button";
  result.addEventListener("click", () => runWithErrorFeedback(action));
  return result;
}

function feedback(message = "", error = false, operationId = null) {
  if (byId("chat-options").open) byId("option-feedback").textContent = message;
  if (byId("sidebar-content").open) byId("sidebar-feedback").textContent = message;
  byId("feedback").textContent = message;
  byId("feedback").dataset.error = String(error);
  const action = byId("view-operation");
  action.hidden = !operationId;
  action.dataset.operation = operationId ?? "";
}

async function runWithErrorFeedback(action) {
  try {
    await action();
  } catch (error) {
    feedback(error.message, true, error.operationId);
  }
}

async function api(path, { method = "GET", body, source, withCursor = false, operationId, requestNumber = 1 } = {}) {
  const headers = {};
  if (path === "/updates/ready" && window.harnessUpdateTrial) headers["X-Update-Session"] = window.harnessUpdateTrial;
  if (source) {
    headers["X-Operation-ID"] = operationId ?? crypto.randomUUID();
    headers["X-Operation-Request"] = String(requestNumber);
    headers["X-Operation-Source"] = source;
  }
  if (body && !(body instanceof FormData) && !(body instanceof Blob)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const response = await fetch("/native" + path, { method, body, headers });
  const data = await response.json();
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "请求参数无效";
    const error = new Error(data.operation_id ? detail + " · " + data.operation_id : detail);
    error.operationId = data.operation_id;
    error.code = data.code;
    error.detail = detail;
    error.confirmation = data.confirmation;
    error.httpStatus = response.status;
    throw error;
  }
  return withCursor ? { items: data, next_cursor: response.headers.get("X-Next-Cursor") } : data;
}

/** 将已发生的渲染或播放终态关联到 operation，失败不影响界面操作。 */
function desktopEvent(operation, name, item) {
  if (trialReceipts) {
    trialReceipts.push({operation, name, item});
    return;
  }
  fetch("/native/operations/" + operation + "/desktop-events", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, item }),
  }).then((response) => {
    if (!response.ok) console.warn("桌面诊断写入失败", operation, name);
  }).catch(() => console.warn("桌面诊断写入失败", operation, name));
}

function sessionPath(id = state.session) {
  return "/sessions/" + id;
}

const sidebar = byId("sidebar-content");
const sideScroll = sidebar.querySelector(".side-scroll");
const feedbackBar = document.querySelector(".feedback-bar");
let sidebarReturn = null;

// 固定插件、插件目录和消息操作可以打开同一页面，按实际点击的入口恢复侧栏。
sidebar.addEventListener("click", event => {
  const trigger = event.target.closest("#settings-tab, #plugins-tab, #pinned-pages [data-page]");
  if (trigger) sidebarReturn = {trigger, scroll: sideScroll.scrollTop};
}, true);

function navigate(view, title, nav) {
  if (state.view === "plugins" && view !== "plugins") distribution.closeMarket();
  if (view === "chat") sidebarReturn = null;
  closePanels();
  activeVoice?.pause();
  activeVoice = null;
  if (state.view === "settings" && view !== "settings") {
    appearance.close();
    byId("basic-key").value = "";
    document.querySelector(".workspace").after(feedbackBar);
  }
  if (view === "settings") byId("settings-feedback").append(feedbackBar);
  if (view !== "chat") recording.discard();
  if (byId("history-location").open) byId("history-location").close();
  if (byId("image-dialog").open) byId("image-dialog").close();
  state.view = view;
  state.chat = null;
  state.frame = null;
  byId("base-operations").hidden = true;
  byId("page-view").replaceChildren();
  for (const name of views) byId(name + "-view").hidden = name !== view;
  document.body.dataset.view = view;
  appearance.show();
  for (const item of document.querySelectorAll('[aria-current="page"]')) item.removeAttribute("aria-current");
  nav.setAttribute("aria-current", "page");
  const withCompanion = view === "chat" && Boolean(state.session);
  byId("page-title").textContent = title;
  byId("page-title").hidden = view === "chat";
  byId("chat-tab").hidden = view === "chat";
  byId("chat-tab").title = sidebarReturn ? "返回侧栏" : "返回聊天";
  byId("chat-tab").setAttribute("aria-label", byId("chat-tab").title);
  byId("switch-session").hidden = view !== "chat";
  byId("chat-options-toggle").hidden = !withCompanion;
  byId("view-title").textContent = title;
  byId("chat-avatar").hidden = !withCompanion;
  if (withCompanion) {
    avatars.paint(byId("chat-avatar"), state.session, initial(title));
    byId("message").placeholder = "和" + title + "说点什么…";
  }
  feedback();
}

function goBack() {
  const destination = sidebarReturn;
  const loading = chat();
  if (destination) {
    byId("sidebar-feedback").textContent = "";
    openPanel(sidebar, byId("sidebar-toggle"));
    sideScroll.scrollTop = destination.scroll;
    const trigger = destination.trigger;
    const target = trigger.isConnected ? trigger : sidebar.querySelector('[data-page="' + trigger.dataset.page + '"]');
    (target ?? byId("plugins-tab")).focus({preventScroll: true});
  }
  return loading;
}

const graphemes = new Intl.Segmenter("zh", {granularity: "grapheme"});

function initial(name) {
  return graphemes.segment(name.trim())[Symbol.iterator]().next().value?.segment ?? "";
}

async function refreshSessions(preferred) {
  const sequence = ++state.sessionRequest;
  const sessions = await api("/sessions");
  if (sequence !== state.sessionRequest) return false;
  state.sessions = sessions;
  const selected = preferred ?? state.session;
  selectSession(state.sessions.some(({ id }) => id === selected) ? selected : state.sessions[0]?.id ?? null);
  const list = byId("sessions");
  list.replaceChildren();
  for (const session of state.sessions) {
    const item = createButton(session.name, async () => {
      closePanels();
      if (await refreshSessions(session.id) && state.view !== "page") await chat();
    });
    item.setAttribute("aria-pressed", String(state.session === session.id));
    item.prepend(avatars.icon(session.id, initial(session.name)));
    item.title = session.name;
    const row = createElement("div", undefined, "session-row");
    row.append(item);
    if (state.session === session.id) {
      const remove = createButton("删除", () => deleteSession(session, remove));
      remove.id = "delete-session";
      remove.title = "永久删除伴侣「" + session.name + "」";
      remove.setAttribute("aria-label", remove.title);
      row.append(remove);
    }
    list.append(row);
  }
  avatars.renderEditors();
  renderPlacements(byId("session-extensions"), "session.panel", state.session);
  renderPlacements(byId("composer-extensions"), "composer.actions", state.session);
  const [first, ...others] = imagePages();
  const pickers = byId("image-pickers");
  pickers.replaceChildren();
  if (first) {
    const button = createButton("", () => openImages(first));
    button.title = first.title;
    button.setAttribute("aria-label", first.title);
    button.className = "icon-only smile";
    pickers.append(button);
  }
  byId("extra-pickers").replaceChildren(...others.map(page => createButton(page.title, () => openImages(page))));
  byId("more-tools").hidden = !others.length && !byId("composer-extensions").childElementCount;
  recording.refresh();
  if (state.frame?.ready) await postPageContext(state.frame);
  return sequence === state.sessionRequest;
}

function selectSession(session) {
  if (session === state.session) return;
  recording.discard();
  state.chat = null;
  if (byId("history-location").open) byId("history-location").close();
  if (byId("image-dialog").open) byId("image-dialog").close();
  state.session = session;
  appearance.show();
  state.selectedMessage = null;
  byId("message").value = state.drafts.get(session) ?? "";
  resizeDraft();
  renderDraftImage();
  renderDraftQuote();
}

function setDraft(session, text) {
  if (text) state.drafts.set(session, text);
  else state.drafts.delete(session);
  if (state.session === session) {
    if (byId("message").value !== text) byId("message").value = text;
    resizeDraft();
  }
}

function resizeDraft() {
  const input = byId("message");
  if (!input.offsetWidth || input.closest("dialog")) return;
  const timeline = byId("timeline");
  const follow = nearLatest();
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
  if (follow) timeline.scrollTop = timeline.scrollHeight;
}

window.addEventListener("resize", resizeDraft);
document.addEventListener("close", event => {
  if (event.target.classList.contains("expanded-field")) requestAnimationFrame(resizeDraft);
}, true);

const noTranscribers = [];
const recording = setupRecording({
  session: () => state.session,
  providers: () => state.extensions?.transcribers ?? noTranscribers,
  maxBytes: () => state.extensions.recording_max_bytes,
  setPermission: (provider, allowed) => api("/settings/transcriptions/" + encodeURIComponent(provider.id), {
    method: "PUT", body: { upload_target: provider.upload_target, allowed }, source: "desktop.transcription_permission",
  }),
  submit: (session, provider, body, once) => {
    const query = new URLSearchParams();
    if (provider.upload_target) query.set("upload_target", provider.upload_target);
    if (once) query.set("confirm_upload", "true");
    const path = sessionPath(session) + "/transcriptions/" + encodeURIComponent(provider.id);
    return api(query.size ? path + "?" + query : path, { method: "POST", body, source: "desktop.transcription" });
  },
  accept: (session, { text, operation_id: operation }) => {
    if (!state.sessions.some(item => item.id === session)) return;
    const previous = state.drafts.get(session) ?? "";
    setDraft(session, previous ? previous + "\n" + text : text);
    if (state.session === session && state.view === "chat") {
      feedback("已填入草稿", false, operation);
      byId("message").focus();
    }
  },
  feedback,
});

function renderPlacements(container, placement, session, message) {
  for (const old of container.querySelectorAll("[data-placement]")) old.remove();
  if (placement !== "settings.entries" && !session) return;
  for (const item of state.extensions.placements.filter((entry) => entry.placement === placement)) {
    const trigger = createButton(item.label, async () => {
      const result = await invokeCommand(item.command, item.arguments, session, message);
      feedback("「" + item.label + "」已完成", false, result.operation_id);
      if (result.result?.publish && session === state.session) {
        try { await pollTimeline(state.chat); }
        catch { feedback("消息已发布，聊天记录暂未刷新。", true, result.operation_id); }
      }
    });
    trigger.dataset.placement = item.id;
    container.append(trigger);
  }
}

async function invokeCommand(id, args, session, message) {
  const command = state.extensions.commands.find((item) => item.id === id);
  if (!command) throw new Error("插件命令当前不可用");
  const body = { arguments: args ?? {} };
  if (command.scope !== "global") {
    if (!session) throw new Error("请先选择伴侣");
    body.session_id = session;
  }
  if (command.scope === "message") {
    if (!message) throw new Error("请先选择消息");
    body.message_id = message;
  }
  return api("/commands/" + encodeURIComponent(id), {
    method: "POST", source: "native_desktop.plugin_command", body,
  });
}

function voiceMessage(part) {
  const group = createElement("div", undefined, "voice-message");
  const row = createElement("div", undefined, "voice-row");
  const audio = createElement("audio");
  audio.preload = "metadata";
  const play = createButton("", async () => {
    if (!audio.paused && !audio.error) {
      audio.pause();
      return;
    }
    activeVoice?.pause();
    activeVoice = audio;
    if (audio.error) audio.load();
    try {
      await audio.play();
    } catch (error) {
      if (error.name !== "AbortError") feedback("语音播放失败，可以重试或查看文字。", true);
    }
  });
  play.className = "bubble voice-play";
  const signal = createElement("span", undefined, "voice-signal");
  signal.setAttribute("aria-hidden", "true");
  const duration = createElement("span");
  play.append(signal, duration);

  function updatePlayer() {
    const seconds = Number.isFinite(audio.duration) && audio.duration > 0 ? Math.ceil(audio.duration) : 0;
    const playing = !audio.paused && !audio.ended && !audio.error;
    const action = audio.error ? "重试播放语音" : playing ? "暂停语音" : "播放语音";
    play.dataset.playing = String(playing);
    play.setAttribute("aria-label", seconds ? `${action}，${seconds}秒` : action);
    play.title = action;
    duration.textContent = audio.error ? "重试" : seconds ? `${seconds}″` : "语音";
    play.style.setProperty("--voice-length", Math.min(seconds, 60) * 2 + "px");
  }
  for (const event of ["durationchange", "play", "pause", "ended", "error"]) {
    audio.addEventListener(event, updatePlayer);
  }
  let playback;
  audio.addEventListener("play", () => {
    playback ??= api("/media/" + part.media_id + "/play", {
      method: "POST", source: "native_desktop.play_media",
    }).catch(() => null);
  });
  for (const [event, diagnostic] of [["ended", "playback_ended"], ["error", "playback_failed"]]) {
    audio.addEventListener(event, async () => {
      const pending = playback;
      playback = undefined;
      const result = await pending;
      if (result) desktopEvent(result.operation_id, diagnostic, part.media_id);
    });
  }
  audio.src = "/native/media/" + part.media_id;
  updatePlayer();
  row.append(play);
  group.append(audio, row);
  if (part.content.trim()) {
    const transcript = createElement("p", part.content, "voice-transcript");
    transcript.id = "transcript-" + crypto.randomUUID();
    transcript.hidden = true;
    const toggle = createButton("转文字", () => {
      transcript.hidden = !transcript.hidden;
      toggle.setAttribute("aria-expanded", String(!transcript.hidden));
      toggle.textContent = transcript.hidden ? "转文字" : "收起文字";
    });
    toggle.className = "voice-text-toggle";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", transcript.id);
    row.append(toggle);
    group.append(transcript);
  }
  return group;
}

function photoCaption(receipt) {
  if (receipt?.status === "attached") return "已随首次请求附图";
  if (receipt?.status === "skipped") {
    const reason = {
      unknown_image_tokens: "请在模型设置中填写每图 Token 上界",
      context_budget: "上下文空间不足", request_limit: "请求容量不足",
      unavailable: "无法生成预览", input_unavailable: "请求中未保留图片位置",
    }[receipt.reason];
    return "照片已保存，首次请求未附图" + (reason ? " · " + reason : "");
  }
  if (receipt?.mode === "tool") {
    return receipt.reason === "unknown_image_tokens"
      ? "照片已保存 · 缺每图 Token 上界，本次无法按需读图"
      : "照片已保存 · 模型可按需读取";
  }
  if (receipt?.mode === "text") return "照片已保存 · 仅发送文字说明";
  if (receipt?.mode === "unknown") return "照片已保存 · 看图能力未知";
  return "照片已保存";
}

function showPart(part, message) {
  if (!part.media_id) return createElement("div", part.content, "bubble");
  if (part.kind === "audio") return voiceMessage(part);
  const userPhoto = !part.image_ref && message.role === "user";
  const figure = createElement("figure", undefined, userPhoto ? "media user-photo" : "bubble media");
  if (part.image_ref?.owner === "stickers") figure.classList.add("sticker-message");
  const image = createElement("img");
  if (userPhoto) image.className = "bubble";
  image.src = "/native/media/" + part.media_id;
  image.alt = part.content;
  figure.append(image);
  if (!part.image_ref) {
    const caption = createElement("figcaption", userPhoto ? photoCaption(message.photo_delivery) : part.content);
    if (userPhoto && message.photo_delivery?.status === "pending") caption.dataset.pendingPhoto = message.id;
    figure.append(caption);
  }
  return figure;
}

function messageParts(message) {
  return message.parts.flatMap(part => {
    if (!state.extensions.split_chat_lines || message.role !== "assistant" || part.kind !== "text") return [showPart(part, message)];
    return part.content.split(/\r\n|[\r\n]/).filter(line => line.trim()).map(line => createElement("div", line, "bubble text-line"));
  });
}

function messageAvatar(role) {
  return role === "user" ? avatars.icon("user", "我") :
    avatars.icon(state.session, initial(byId("view-title").textContent));
}

function quoteExcerpt(quote) {
  const author = quote.role === "user" ? "我" : state.sessions.find(item => item.id === state.session)?.name ?? "伴侣";
  const content = quote.parts.map(part => {
    const kind = {image: "图片", audio: "语音"}[part.kind];
    return kind ? [kind, part.content].filter(Boolean).join(" · ") : part.content;
  }).join(" ");
  return author + "：" + content;
}

function renderDraftQuote() {
  const box = byId("draft-quote");
  const target = state.draftQuotes.get(state.session);
  box.replaceChildren();
  box.hidden = !target;
  if (!target) return;
  box.append(createElement("span", quoteExcerpt(target), "quote-excerpt"), createButton("取消引用", () => {
    state.draftQuotes.delete(state.session);
    renderDraftQuote();
    byId("message").focus();
  }));
}

async function locateMessage(chat, target, knownMessage) {
  if (!chat) return;
  const focus = element => {
    element.tabIndex = -1;
    element.focus({preventScroll: true});
    element.scrollIntoView({block: "center"});
  };
  const loaded = document.getElementById("message-" + target);
  if (loaded) { focus(loaded); return; }
  const location = Symbol();
  chat.location = location;
  const [before, message, after] = await Promise.all([
    historyPage(chat, {before: target}),
    knownMessage ?? api(sessionPath(chat.session) + "/messages/" + encodeURIComponent(target) + "?view=display"),
    historyPage(chat, {after: target}),
  ]);
  if (state.chat !== chat || chat.location !== location) return;
  const dialog = byId("history-location");
  const content = byId("history-neighbors");
  const fragment = document.createDocumentFragment();
  let selected;
  for (const item of [...before.items, message, ...after.items]) {
    const row = createElement("article", undefined, "message");
    row.dataset.role = item.role;
    row.append(messageAvatar(item.role));
    row.append(createElement("strong", item.id === target ? "定位的原消息" : (item.role === "user" ? "我" : "伴侣")));
    row.append(...messageParts(item));
    if (item.id === target) selected = row;
    fragment.append(row);
  }
  content.replaceChildren(fragment);
  if (!dialog.open) dialog.showModal();
  focus(selected);
}

function quoteLink(target) {
  const link = createButton(quoteExcerpt(target), () => locateMessage(state.chat, target.id));
  link.className = "quote-link quote-excerpt";
  link.title = "查看原消息";
  return link;
}

function messageCard(message) {
  const article = createElement("article", undefined, "message");
  article.id = "message-" + message.id;
  article.dataset.role = message.role;
  if (message.created_at) {
    const date = new Date(message.created_at);
    if (Number.isFinite(date.valueOf())) {
      article.dataset.day = date.toDateString();
      article.dataset.time = date.toLocaleString("zh-CN", {dateStyle: "medium", timeStyle: "short"});
    }
  }
  article.setAttribute("aria-label", message.role === "user" ? "我" : "伴侣");
  article.append(messageAvatar(message.role), ...messageParts(message));
  if (message.reply_to) article.append(quoteLink(message.reply_to));
  const actions = createElement("dialog", undefined, "message-actions");
  const images = message.parts.filter(part => part.kind === "image" && part.media_id);
  for (const part of images) {
    const libraries = imagePages();
    for (const page of libraries) {
      const label = libraries.length > 1 ? "收藏与用法 · " + page.title : "收藏与用法";
      actions.append(createButton(label, () => openImages(page, message, part)));
    }
  }
  if (state.extensions.message_quote) {
    const select = createButton(state.extensions.message_quote.title, () => {
      state.draftQuotes.set(message.session, {id: message.id, role: message.role, parts: message.parts});
      renderDraftQuote();
      byId("message").focus();
    });
    select.className = "quote-action";
    actions.append(select);
  }
  const hasVoiceOriginal = message.parts.some(part => part.kind === "audio" && part.content === message.original);
  if (message.role === "assistant" && !hasVoiceOriginal) {
    const details = createElement("details");
    details.append(createElement("summary", "原文"), createElement("pre", message.original));
    actions.append(details);
  }
  for (const page of state.extensions.pages) {
    if (state.extensions.image_libraries?.includes(page.id)) continue;
    if (!state.extensions.commands.some(command => command.scope === "message" && command.owner === page.id)) continue;
    actions.append(createButton("在「" + page.title + "」中打开", () => {
      visitPage(page, message.id);
    }));
  }
  for (const action of state.extensions.actions) {
    actions.append(createButton(action.title, async () => {
      const result = await api(sessionPath(message.session) + "/actions/" + action.id, {
        method: "POST", source: "native_desktop.message_action", body: { message_id: message.id },
      });
      feedback("「" + action.title + "」已完成", false, result.operation_id);
    }));
  }
  renderPlacements(actions, "message.actions", message.session, message.id);
  attachActions(article, actions);
  return article;
}

function historyPage(chat, cursor = {}) {
  return api(sessionPath(chat.session) + "/messages?" +
    new URLSearchParams({ view: "display", limit: "20", ...cursor }), { withCursor: true });
}

// Local photos decode after the initial scroll. Keep the newest message visible
// through media and composer resizing, until the reader scrolls into history.
const messageList = byId("timeline");
function nearLatest() {
  return messageList.scrollHeight - messageList.scrollTop - messageList.clientHeight < 48;
}
function keepLatestVisible() {
  if (state.chat?.followLatest) messageList.scrollTop = messageList.scrollHeight;
}
messageList.addEventListener("scroll", () => {
  if (state.chat) state.chat.followLatest = nearLatest();
});
messageList.addEventListener("load", keepLatestVisible, true);
new ResizeObserver(keepLatestVisible).observe(messageList);

function visiblePending(session) {
  return [...state.outbox.values()].filter(item => item.session === session);
}

function drawPending(item) {
  const chat = state.chat;
  if (!chat || item.session !== chat.session) return;
  const timeline = byId("timeline");
  const atBottom = nearLatest();
  const identifier = "pending-" + item.operation;
  let article = document.getElementById(identifier);
  if (!article) {
    article = createElement("article", undefined, "message pending-message");
    article.id = identifier;
    article.dataset.role = "user";
    article.append(messageAvatar("user"), createElement("div", item.text, "bubble"), createElement("div", undefined, "pending-actions"));
    if (item.image) article.prepend(draftThumbnail(item.image));
    if (!item.text) article.querySelector(".bubble")?.remove();
    if (item.quote) article.lastElementChild.before(quoteLink(item.quote));
    timeline.querySelector(".empty")?.remove();
    timeline.append(article);
  }
  const labels = { queued: "等待提交", saving: item.interactive ? "正在提交消息…" : "正在等待伴侣回复…",
    saved: "消息已保存", unknown: "发送结果待确认", failed: "发送失败" };
  article.lastElementChild.replaceChildren(createElement("span", labels[item.status], "hint"));
  if (item.error) article.lastElementChild.append(createElement("span", item.error, "hint"));
  if (["failed", "unknown"].includes(item.status)) {
    article.lastElementChild.append(createButton(item.status === "unknown" ? "查证并重试" : "重试", () => {
      if (item.status === "failed") {
        if (chat.modelUpdating) return;
        state.outbox.delete(item.operation);
        article.remove();
        item.operation = operationKey();
        item.request = 0;
        Object.assign(item, selectedDelivery(chat));
        state.outbox.set(item.operation, item);
      }
      item.status = "queued";
      item.error = null;
      drawPending(item);
      return sendQueued(item.session);
    }));
  }
  if (atBottom) timeline.scrollTop = timeline.scrollHeight;
}

function dateLabel(article) {
  if (!article?.dataset.day) return;
  const previous = article.previousElementSibling;
  if (previous?.matches("time")) previous.remove();
  if (article.previousElementSibling?.dataset.day !== article.dataset.day) {
    article.before(createElement("time", article.dataset.time));
  }
}

function insertMessages(chat, messages, { earlier = false } = {}) {
  if (state.chat !== chat) return;
  const timeline = byId("timeline");
  const atBottom = nearLatest();
  for (const message of messages) {
    const pending = message.role === "user" && state.outbox.get(message.operation);
    if (pending) {
      state.outbox.delete(message.operation);
      pending.confirm?.({ operation_id: message.operation, message_id: message.id, ordinal: message.ordinal });
      document.getElementById("pending-" + message.operation)?.remove();
      void sendQueued(chat.session);
    }
  }
  const boundary = earlier ? timeline.querySelector("article") : timeline.querySelector(".pending-message");
  if (earlier && boundary?.previousElementSibling?.matches("time")) boundary.previousElementSibling.remove();
  for (const message of messages) {
    if (chat.ids.has(message.id)) continue;
    chat.ids.add(message.id);
    timeline.querySelector(".empty")?.remove();
    const card = messageCard(message);
    timeline.insertBefore(card, boundary?.isConnected ? boundary : null);
    dateLabel(card);
    if (message.needs_display_receipt) desktopEvent(message.operation, "history_rendered", message.id);
  }
  if (earlier) dateLabel(boundary);
  else if (atBottom) timeline.scrollTop = timeline.scrollHeight;
}

async function earlierMessages(chat) {
  if (!chat?.before) return;
  if (chat.loadingEarlier) return chat.loadingEarlier;
  const load = async () => {
    const page = await historyPage(chat, { before: chat.before });
    if (state.chat !== chat) return;
    const timeline = byId("timeline");
    const previousHeight = timeline.scrollHeight;
    insertMessages(chat, page.items, { earlier: true });
    chat.before = page.next_cursor;
    byId("earlier-messages").hidden = !chat.before;
    timeline.scrollTop += timeline.scrollHeight - previousHeight;
  };
  chat.loadingEarlier = load().finally(() => { chat.loadingEarlier = null; });
  return chat.loadingEarlier;
}

function selectedDelivery(chat) {
  if (chat?.reply?.phase === "running" && !chat.reply.cancel_requested) {
    return { role: chat.reply.role_id, interactive: true };
  }
  return nextDelivery(chat);
}

function nextDelivery(chat) {
  const role = byId("role").value;
  const roleModel = state.extensions.roles.find(item => item.id === role);
  const interactive = role === "native" ? chat?.model?.current?.interactive : roleModel?.interactive?.available;
  return { role, interactive: Boolean(interactive) };
}

function effortName(effort) {
  const names = {minimal: "极低", low: "低", medium: "中", high: "高", xhigh: "极高", max: "最高"};
  return Object.hasOwn(names, effort) ? names[effort] : effort;
}

function reasoningText(reasoning) {
  if (!reasoning) return "";
  if (!reasoning.enabled) return "思考已关闭";
  return "思考 · " + (reasoning.effort ? effortName(reasoning.effort) : "服务商默认");
}

function renderChatModel(chat) {
  if (state.chat !== chat || !chat) return;
  const model = chat.model;
  const picker = byId("chat-model");
  const name = byId("chat-model-name");
  name.hidden = true;
  const effort = byId("chat-effort");
  const fixed = byId("chat-model-fixed");
  const native = byId("role").value === "native";
  picker.hidden = !native;
  effort.hidden = true;
  fixed.hidden = true;
  if (!native) {
    fixed.textContent = state.extensions.roles.find(item => item.id === byId("role").value)?.model_name || "模型未配置";
    fixed.hidden = false;
    return;
  }
  const options = model?.candidates ?? [];
  const current = model?.current;
  const defaultModel = model?.model_id === null ? current : options.find(option => option.id === model?.default_model_id);
  const defaultName = defaultModel?.available ? defaultModel.name : "未配置";
  picker.replaceChildren(new Option(model ? `${defaultName}（随全局默认）` : "正在读取模型…", ""));
  for (const option of options) {
    const duplicate = options.some(other => other.id !== option.id && other.name === option.name);
    const label = duplicate ? `${option.name}（${option.connection || option.id}）` : option.name;
    const item = new Option(option.available ? label : `${label}（不可用）`, option.id);
    item.disabled = !option.available;
    picker.add(item);
  }
  if (model?.model_id && !options.some(option => option.id === model.model_id)) {
    const unavailable = new Option(`${current?.name ?? model.model_id}（不可用）`, model.model_id);
    unavailable.disabled = true;
    picker.add(unavailable);
  }
  picker.value = model?.model_id ?? "";
  const label = picker.selectedOptions[0]?.textContent ?? "";
  picker.title = label;
  name.textContent = label;
  name.hidden = label.length < 20;
  picker.disabled = !model || chat.modelUpdating;
  const capability = current?.reasoning;
  const ready = capability?.status === "ready";
  if (!ready && !model?.effort) return;
  if (ready && capability.mode === "required" && !capability.levels.length && !model.effort) {
    fixed.textContent = "思考 · 固定开启";
    fixed.hidden = false;
    return;
  }
  const defaultEffort = capability?.default_effort || capability?.provider_default_effort;
  const defaultLabel = defaultEffort ? effortName(defaultEffort) : "服务商默认";
  effort.replaceChildren(new Option(ready ? `思考 · ${defaultLabel}（随模型默认）` : "恢复模型默认", ""));
  for (const level of capability?.levels ?? []) effort.add(new Option(`思考 · ${effortName(level)}`, level));
  if (capability?.mode === "optional") effort.add(new Option("关闭思考", "off"));
  if (model.effort && ![...effort.options].some(option => option.value === model.effort)) {
    const invalid = new Option("原思考强度不可用", model.effort);
    invalid.disabled = true;
    effort.add(invalid);
  }
  effort.value = model.effort ?? "";
  effort.disabled = !current.available || chat.modelUpdating;
  effort.hidden = false;
}

async function refreshChatModel(chat) {
  const model = await api(sessionPath(chat.session) + "/chat-model");
  if (state.chat !== chat || chat.modelUpdating) return;
  chat.model = model;
  renderChatModel(chat);
  renderReply(chat);
}

async function selectChatModel(modelId, effort) {
  const chat = state.chat;
  const saved = chat?.model;
  if (!saved || chat.modelUpdating) return;
  chat.modelUpdating = true;
  renderChatModel(chat);
  renderReply(chat);
  try {
    const {revision, catalog_revision} = saved;
    chat.model = await api(sessionPath(chat.session) + "/chat-model", {
      method: "PUT", source: "native_desktop.chat_model",
      body: {revision, catalog_revision, model_id: modelId || null, effort: effort || null},
    });
  } catch (error) {
    if (state.chat !== chat) return;
    chat.modelUpdating = false;
    await refreshChatModel(chat).catch(() => {});
    if (state.chat === chat) throw error;
  } finally {
    chat.modelUpdating = false;
    renderChatModel(chat);
    renderReply(chat);
  }
}

function renderReply(chat) {
  if (state.chat !== chat) return;
  const photoHint = byId("draft-photo-hint");
  if (photoHint) photoHint.textContent = draftPhotoHint();
  const reply = chat?.reply;
  const running = reply?.phase === "running";
  const synchronous = Boolean(reply?.synchronous_operation_id);
  const recovery = reply?.phase === "needs_action" && !synchronous;
  const active = reply?.active_model;
  const interactive = chat && (active && (running || synchronous) ? !synchronous && active.interactive : selectedDelivery(chat).interactive);
  const native = byId("role").value === "native";
  byId("delivery-mode").textContent = chat ? (interactive ? "即时聊天" : "基础文字模式") : "";
  const status = byId("reply-status");
  status.textContent = running || synchronous ? (reply.cancel_requested ? "正在停止回复…" : reply.queued ? "已收到，等待回复…" : "伴侣正在回复…") :
    recovery ? ({ step_limit: "本轮已用完模型步骤", operation_cancelled: "回复已停止",
      reply_delivery_unavailable: "此预设需要支持工具的模型并启用文字发送工具",
      reply_delivery_missing: "模型未通过发送工具交付本次回复，可继续回复",
      reply_action_missing: "本轮缺少公开回应", reply_output_limit: "已达输出上限，本轮缺少公开回应",
      reasoning_replay_missing: "模型缺少继续调用工具所需的思考字段",
      visual_redirect_rejected: "图片请求被重定向，已停止。请检查模型连接地址。",
      visual_timeout: "图片请求超时", visual_connection_failed: "图片请求连接失败",
      host_interrupted: "上次回复中断" }[reply.error_code] ??
      (/^visual_provider_http_[1-5]\d\d$/.test(reply.error_code) ? "模型服务商拒绝图片请求（HTTP " + reply.error_code.slice(-3) + "）" : "回复失败")) :
    (native && chat?.model?.error) || (chat && !interactive ? "即时聊天需要支持工具的模型" : "");
  const next = native ? chat?.model?.current : null;
  const nextReasoning = native ? chat?.model?.reasoning : null;
  const differs = active && next && (active.id !== next.id || reasoningText(active.reasoning) !== reasoningText(nextReasoning));
  byId("active-chat-model").textContent = differs && (running || synchronous) ?
    `本轮 ${[active.name, reasoningText(active.reasoning)].filter(Boolean).join(" · ")}，下轮 ${[next.name, reasoningText(nextReasoning)].filter(Boolean).join(" · ")}` : "";
  byId("role").disabled = Boolean((running && !reply.cancel_requested) || synchronous);
  byId("send-message").disabled = Boolean(chat?.modelUpdating || (native && (!chat?.model || chat.model.error) && !running));
  byId("stop-reply").hidden = !running || reply.cancel_requested;
  byId("resume-reply").hidden = !recovery;
  byId("reply-details").hidden = !recovery;
  byId("chat-model-settings").hidden = !chat || !native || (!chat.model?.error && interactive);
}

async function updatePhotoReceipts(chat) {
  const pending = byId("timeline").querySelectorAll("[data-pending-photo]");
  await Promise.all(Array.from(pending, async caption => {
    const id = caption.dataset.pendingPhoto;
    const row = await api(sessionPath(chat.session) + "/messages/" + id + "?view=display");
    if (state.chat !== chat || row.photo_delivery?.status === "pending") return;
    caption.textContent = photoCaption(row.photo_delivery);
    delete caption.dataset.pendingPhoto;
  }));
}

async function pollTimeline(chat) {
  if (!chat || state.chat !== chat) return;
  if (chat.polling) return chat.polling;
  const sync = async () => {
    const reply = await api(sessionPath(chat.session) + "/reply-state");
    if (state.chat !== chat) return;
    chat.reply = reply;
    renderReply(chat);
    const target = reply.last_message_id;
    if (!chat.initialized || (!chat.after && target)) {
      const catchFromEmpty = chat.initialized || !target;
      const page = await historyPage(chat);
      if (state.chat !== chat) return;
      chat.initialized = true;
      chat.after = page.items.at(-1)?.id;
      chat.before = page.next_cursor;
      byId("earlier-messages").hidden = !chat.before;
      insertMessages(chat, page.items);
      if (!chat.after && !visiblePending(chat.session).length && !byId("timeline").querySelector(".empty")) {
        byId("timeline").append(createElement("p", "发条消息，和对方打个招呼。", "empty"));
      }
      while (catchFromEmpty && chat.before && state.chat === chat) await earlierMessages(chat);
    }
    while (state.chat === chat && chat.after && target && !chat.ids.has(target)) {
      const page = await historyPage(chat, { after: chat.after });
      if (state.chat !== chat || !page.items.length) break;
      insertMessages(chat, page.items);
      chat.after = page.items.at(-1).id;
    }
    if (state.chat === chat && reply.phase !== "running" && !reply.synchronous_operation_id) await updatePhotoReceipts(chat);
  };
  chat.polling = sync().finally(() => { chat.polling = null; });
  return chat.polling;
}

async function chat(target, knownMessage) {
  const selected = state.sessions.find((session) => session.id === state.session);
  navigate("chat", selected?.name ?? "会话", byId("chat-tab"));
  const timeline = byId("timeline");
  byId("send").hidden = !selected;
  const earlier = byId("earlier-messages");
  earlier.hidden = true;
  timeline.replaceChildren(earlier);
  if (!selected) {
    const empty = createElement("div", "新建一位伴侣，就可以开始聊天。", "empty");
    empty.append(createButton("新建伴侣", newSession));
    timeline.append(empty);
    return;
  }
  const current = { session: selected.id, ids: new Set(), reply: null, initialized: false, followLatest: true };
  state.chat = current;
  resizeDraft();
  renderChatModel(current);
  renderReply(current);
  visiblePending(selected.id).forEach(drawPending);
  await Promise.all([pollTimeline(current), refreshTurnPolicy(), refreshChatModel(current)]);
  if (state.chat === current && target) await locateMessage(current, target, knownMessage);
}

async function refreshTurnPolicy() {
  const session = state.session;
  const current = state.chat;
  const clear = byId("clear-turn-policy");
  clear.hidden = true;
  byId("turn-policy-name").textContent = "正在读取编排…";
  if (!session) return;
  const policy = await api(sessionPath(session) + "/turn-policy");
  if (state.chat !== current || state.view !== "chat") return;
  byId("turn-policy-name").textContent = policy.status === "unavailable" ? "已选编排当前不可用" : "编排 · " + policy.title;
  clear.hidden = policy.status === "base";
}

function showPluginTab(tab) {
  for (const button of byId("plugins-view").querySelectorAll(".switch-group button")) {
    button.setAttribute("aria-pressed", String(button === tab));
  }
  byId("catalog").hidden = tab.id !== "catalog-tab";
  byId("plugin-management").hidden = tab.id !== "manage-tab";
  if (tab.id === "discover-tab" || tab.id === "updates-tab") {
    distribution.openMarket(tab.id === "updates-tab" ? "updates" : "discover");
  } else {
    distribution.closeMarket();
    if (tab.id === "manage-tab") runWithErrorFeedback(refreshPlugins);
  }
}

function plugins() {
  navigate("plugins", "插件", byId("plugins-tab"));
  showPluginTab(byId("catalog-tab"));
  renderPlacements(byId("settings-extensions"), "settings.entries");
}

for (const button of byId("plugins-view").querySelectorAll(".switch-group button")) {
  button.onclick = () => showPluginTab(button);
}
byId("discover-first").onclick = () => byId("discover-tab").click();

async function showPluginChange(message, result) {
  feedback(message, false, result.operation_id);
  try { await refreshPlugins(); }
  catch { feedback(message + " 插件列表暂未刷新。", true, result.operation_id); }
}

async function refreshPlugins() {
  const list = byId("plugins");
  const plugins = await api("/plugins");
  list.replaceChildren();
  if (!plugins.length) list.append(createElement("p", "暂无插件。", "empty"));
  for (const plugin of plugins) {
    const card = createElement("article", undefined, "entry");
    const configured = plugin.origin === "builtin" || plugin.source === "project" || plugin.installed;
    const stored = configured ? (plugin.enabled ? "已启用" : "已停用") : "已排队卸载";
    const running = plugin.running_version ? "运行中 " + plugin.running_version : "未运行";
    const runningSource = configured && plugin.running_origin && plugin.running_origin !== plugin.origin
      ? "（" + sourceLabel(plugin.running_origin) + "）" : "";
    card.append(createElement("h3", plugin.title + (plugin.version ? " · " + plugin.version : "")));
    card.append(createElement("p", sourceLabel(plugin.origin ?? plugin.running_origin) + " · " + stored + " · " + running
      + runningSource + (plugin.pending_restart ? " · 等待重启" : "")));
    if (plugin.failure) card.append(createElement("p", plugin.failure, "plugin-failure"));
    if (state.frontErrors.has(plugin.id)) card.append(createElement("p", state.frontErrors.get(plugin.id)));
    if (configured) {
      const endpoint = "/plugins/" + encodeURIComponent(plugin.id);
      const actions = createElement("footer");
      actions.append(createButton(plugin.enabled ? "停用" : "启用", async () => {
        const result = await api(endpoint, { method: "PUT", source: "native_desktop.plugin_toggle",
          body: { enabled: !plugin.enabled } });
        await showPluginChange("已安排" + (plugin.enabled ? "停用" : "启用") +
          "「" + plugin.title + "」。关闭并重新打开桌面后生效。", result);
      }));
      if (plugin.installed && plugin.origin !== "builtin") {
        actions.append(createButton("卸载", async () => {
          if (!window.confirm("卸载「" + plugin.title + "」的插件代码？已发消息、媒体、账本和插件私有数据会保留。同 ID 插件可读取保留的数据。若有同 ID 项目源码，重启后将加载源码。")) return;
          const result = await api(endpoint, { method: "DELETE", source: "native_desktop.plugin_uninstall" });
          await showPluginChange("已安排卸载「" + plugin.title + "」的 ZIP。关闭并重新打开桌面后生效。", result);
        }));
      }
      card.append(actions);
    }
    list.append(card);
  }
}

async function operations(operationId = null) {
  navigate("operations", operationPage() ? "基础记录" : "操作记录", byId("operations-tab"));
  const records = operationId ? [await api("/operations/" + encodeURIComponent(operationId))] : await api("/operations");
  const list = byId("operations");
  list.replaceChildren();
  if (!records.length) list.append(createElement("p", "暂无操作。", "empty"));
  for (const record of records) {
    const entry = createElement("details", undefined, "entry");
    const cost = record.result?.model_calls === 0 ? 0 : record.totals.cost_microusd;
    entry.append(createElement("summary", record.started_at + " · " + record.source + " · " + record.status +
      " · 费用 " + (cost === null ? "未知" : cost + " µUSD")));
    const body = createElement("pre", record.id);
    const tools = createElement("section");
    entry.append(tools, body);
    entry.addEventListener("toggle", () => {
      if (entry.open) runWithErrorFeedback(async () => {
        const [detail, calls] = await Promise.all([
          api("/operations/" + record.id), api("/tool-calls?operation_id=" + record.id),
        ]);
        body.textContent = JSON.stringify(detail, null, 2);
        tools.replaceChildren();
        renderToolCalls(tools, record.id, calls);
      });
    });
    list.append(entry);
    if (operationId) entry.open = true;
  }
}

function renderToolCalls(container, operation, page) {
  for (const call of page.items) {
    const card = createElement("article", undefined, "entry");
    card.append(createElement("strong", call.view.title), createElement("p", call.status +
      (call.duration_ms == null ? "" : " · " + call.duration_ms + " ms")));
    if (call.view.summary) card.append(createElement("p", call.view.summary));
    if (call.view.fields) card.append(createElement("pre", JSON.stringify(call.view.fields, null, 2)));
    for (const media of call.result?.media_ids ?? []) {
      const link = createElement("a", "查看媒体");
      link.href = "/native/media/" + encodeURIComponent(media);
      link.target = "_blank";
      link.rel = "noopener";
      card.append(link);
    }
    container.append(card);
  }
  if (page.next_cursor != null) {
    const more = createButton("更早的工具调用", async () => {
      const previous = await api("/tool-calls?" + queryParams({
        operation_id: operation, before: page.next_cursor,
      }, ["operation_id", "before"]));
      more.remove();
      renderToolCalls(container, operation, previous);
    });
    container.append(more);
  }
}

function operationPage() {
  const pages = state.extensions?.pages.filter(page => page.requires.includes("operation_view")) ?? [];
  return pages.length === 1 ? pages[0] : null;
}

async function openOperations(operationId = null) {
  const page = operationPage();
  if (!page || state.frontErrors.has(page.id)) return operations(operationId);
  openPage(page, byId("operations-tab"), { operationId, fallback: true });
}

function visitPage(page, messageId = null) {
  state.selectedMessage = messageId;
  const nav = byId("nav-page-" + page.id);
  openPage(page, nav, {fallback: page === operationPage()});
}

function imagePages() {
  return state.extensions?.pages.filter(page => state.extensions.image_libraries?.includes(page.id)) ?? [];
}

function draftThumbnail(item) {
  const img = createElement("img");
  img.className = "image-thumb";
  img.src = item.url ?? ("/native/plugins/" + item.ref.owner + "/images/" + item.ref.id + "/thumbnail");
  img.alt = item.name;
  return img;
}

function selectPhoto(file) {
  const session = state.session;
  if (!session || !file) return;
  if (file.size > state.extensions.photo_max_bytes) {
    feedback("照片超过 " + (state.extensions.photo_max_bytes / 1048576) + " MiB", true);
    return;
  }
  const reader = new FileReader();
  const draft = {name: file.name || "粘贴的照片"};
  state.draftImages.set(session, draft);
  renderDraftImage();
  reader.onload = () => {
    if (state.draftImages.get(session) !== draft) return;
    draft.url = reader.result;
    if (session === state.session) renderDraftImage();
  };
  reader.onerror = () => {
    if (state.draftImages.get(session) !== draft) return;
    state.draftImages.delete(session);
    if (session === state.session) {
      renderDraftImage();
      feedback("无法读取这张照片", true);
    }
  };
  reader.readAsDataURL(file);
}

function draftAttachment(item) {
  return item?.url ? { photo: item.url.slice(item.url.indexOf(",") + 1) } : { image: item?.ref };
}

byId("choose-photo").addEventListener("click", () => byId("photo-file").click());
byId("photo-file").addEventListener("change", event => {
  selectPhoto(event.target.files[0]);
  event.target.value = "";
});
byId("message").addEventListener("paste", event => {
  const file = Array.from(event.clipboardData?.files ?? []).find(item => item.type.startsWith("image/"));
  if (file) {
    event.preventDefault();
    selectPhoto(file);
  }
});

function draftPhotoHint() {
  const chat = state.chat;
  const current = chat?.model?.current;
  if (byId("role").value !== "native" || !current || chat.model.error ||
      (chat.reply?.active_model && chat.reply.active_model.id !== current.id)) return "发送后可查看附图结果";
  const info = current.photo_input;
  if (info?.missing_budget) return "缺每图 Token 上界，暂时只能发送文字说明。请检查模型设置";
  if (info?.mode === "user") return "将尝试随消息附图";
  if (info?.mode === "tool") return "读图工具可用时，模型可按需看图";
  return info?.mode === "text" ? "仅发送文字说明" : "看图能力未知，仅发送文字说明";
}

function renderDraftImage() {
  const item = state.draftImages.get(state.session);
  const box = byId("draft-image");
  byId("message").required = !item;
  box.replaceChildren();
  box.hidden = !item;
  if (item) {
    const page = imagePages().find(page => page.id === item.ref?.owner);
    if (item.url || item.ref) box.append(draftThumbnail(item));
    box.append(createElement("span", item.url || item.ref ? item.name : "正在读取照片…"));
    if (item.url) {
      const hint = createElement("span", draftPhotoHint(), "hint");
      hint.id = "draft-photo-hint";
      box.append(hint);
    }
    if (page) box.append(createButton("换图或选梗", () => openImages(page)));
    box.append(createButton("移除图片", () => {
      state.draftImages.delete(state.session);
      renderDraftImage();
    }));
  }
}

function openImages(page, message = null, part = null) {
  const iframe = createElement("iframe");
  iframe.title = page.title;
  iframe.setAttribute("sandbox", "allow-scripts");
  state.frame = {id: page.id, iframe, requires: page.requires, ready: false,
    imageMode: message ? "message" : "picker", imageMessage: message?.id, imagePart: part};
  byId("image-frame").replaceChildren(iframe);
  iframe.src = page.url;
  byId("image-dialog").showModal();
}
byId("close-image-dialog").onclick = () => byId("image-dialog").close();
byId("image-dialog").addEventListener("close", () => {
  if (state.frame?.imageMode) state.frame = null;
  byId("image-frame").replaceChildren();
  byId("message").focus();
});

function openPage(page, nav, {operationId = null, fallback = false} = {}) {
  navigate("page", page.title, nav);
  const iframe = createElement("iframe");
  iframe.title = page.title;
  iframe.setAttribute("sandbox", "allow-scripts");
  const active = { id: page.id, requires: page.requires, iframe, ready: false, operationId };
  state.frame = active;
  byId("base-operations").hidden = !fallback;
  iframe.src = page.url;
  byId("page-view").append(iframe);
  setTimeout(() => {
    if (state.frame === active && !active.ready) {
      const message = "插件页面未向宿主报告就绪。";
      state.frontErrors.set(page.id, message);
      if (fallback) runWithErrorFeedback(async () => {
        await operations(operationId);
        feedback(message, true);
      });
      else feedback(message, true);
    }
  }, 3000);
}

async function postPageContext(active) {
  const session = state.session;
  const role = byId("role").value;
  const selected = state.selectedMessage;
  const data = session ? await api(sessionPath(session) + "/pages/" + active.id) : { session_id: null, data: null };
  const colors = await appearance.context();
  if (state.frame === active && state.session === session && byId("role").value === role &&
      state.selectedMessage === selected) {
    active.iframe.contentWindow.postMessage({
      type: "harness:context", ...data, role_id: role, message_id: active.imageMessage ?? selected, image_mode: active.imageMode ?? "manage",
      image_part: active.imagePart ?? null,
      ...(state.extensions.image_libraries?.includes(active.id) ? {image_companions: state.sessions.map(({id,name}) => ({id,name}))} : {}),
      draft_image: state.draftImages.get(session)?.ref?.owner === active.id ? state.draftImages.get(session).ref : null,
      ...colors, requires: active.requires,
      session_name: state.sessions.find(({id}) => id === session)?.name ?? null,
      ...(active.requires.includes("operation_view") ? {operation_id: active.operationId} : {}),
    }, "*");
  }
}

function pageStateRequest(active, request) {
  if (!active.requires.includes("page_state")) throw new Error("插件未声明临时页面状态能力");
  if (request.action === "get") return pageStates.get(active.id) ?? null;
  if (request.action !== "set" || request.state === undefined) throw new Error("临时页面状态操作无效");
  if (request.state === null) pageStates.delete(active.id);
  else pageStates.set(active.id, request.state);
  return null;
}

function pageDataRequest(active, request, session) {
  if (!active.requires.includes("page_data")) throw new Error("插件未声明只读页面数据能力");
  const query = queryParams({session_id: session, resource: request.resource}, ["session_id", "resource"]);
  return api("/plugins/" + active.id + "/page-data?" + query);
}

async function downloadRequest(active, request) {
  let file;
  try {
    file = await downloadPluginFile(active, request);
  } catch (error) {
    if (state.frame !== active) feedback(error.message, true);
    throw error;
  }
  if (state.frame !== active && file.status === "completed") {
    feedback(file.path ? "文件已保存到 " + file.path : "文件已保存 · " + file.filename);
  } else if (state.frame !== active && file.status === "unconfirmed") {
    feedback("未能确认文件是否已保存 · " + file.filename + "。请查看下载目录。", true);
  }
  return file;
}

function commandRequest(active, request, session) {
  if (!active.requires.includes("command")) throw new Error("插件未声明命令能力");
  if (typeof request.command !== "string" || !/^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$/.test(request.command)) {
    throw new Error("命令 ID 无效");
  }
  if (request.session_id != null && request.session_id !== session) throw new Error("当前会话已切换");
  if (active.imageMode && request.message_id != null && request.message_id !== active.imageMessage) {
    throw new Error("请选择当前图片消息");
  }
  return invokeCommand(active.id + "." + request.command, request.arguments, session,
    request.message_id ?? active.imageMessage ?? state.selectedMessage);
}

function checkImageRequest(active, request, session) {
  if (!state.extensions.image_libraries?.includes(active.id) || (request.session_id ?? null) !== session) {
    throw new Error("图片提供方或会话已切换");
  }
}

async function importImageRequest(active, request, session) {
  checkImageRequest(active, request, session);
  if (!(request.file instanceof Blob) || !request.filename) throw new Error("请选择本地图片");
  const params = queryParams({filename: request.filename, session_id: session}, ["filename", "session_id"]);
  const response = await api("/plugins/" + active.id + "/images?" + params, {
    method: "POST", body: request.file, source: "native_desktop.image_import",
  });
  return response.result;
}

function chooseImageRequest(active, request, session) {
  checkImageRequest(active, request, session);
  const valid = value => typeof value === "string" && /^[A-Za-z0-9_-]{1,80}$/.test(value);
  if (!session || !active.imageMode || !valid(request.id) || (request.lore != null && !valid(request.lore))) {
    throw new Error("请选择本会话的图片");
  }
  const ref = {owner: active.id, id: request.id, ...(request.lore ? {lore: request.lore} : {})};
  state.draftImages.set(session, {ref, name: String(request.name || "图片")});
  renderDraftImage();
  byId("image-dialog").close();
  return ref;
}

function draftRequest(active, request, session) {
  if (!active.requires.includes("draft") || !session || request.session_id !== session) {
    throw new Error("草稿请求缺少能力或当前会话");
  }
  if (request.action === "set" && typeof request.text === "string") setDraft(session, request.text);
  else if (request.action !== "get") throw new Error("草稿操作无效");
  return {session_id: session, text: byId("message").value};
}

async function turnPreviewRequest(active, request, session) {
  if (!active.requires.includes("turn_preview") || !session || request.session_id !== session) {
    throw new Error("预览请求缺少能力或当前会话");
  }
  const fromDraft = !Object.hasOwn(request, "text");
  if (fromDraft && (!active.requires.includes("draft") || Object.hasOwn(request, "reply_to_message_id"))) {
    throw new Error("读取当前预览草稿需要草稿权限和当前草稿目标");
  }
  const text = fromDraft ? byId("message").value : request.text;
  const quoteId = fromDraft ? state.draftQuotes.get(session)?.id : request.reply_to_message_id;
  const assembly = request.assembly;
  if ((assembly?.inspect || assembly?.inspect_binding) && !active.requires.includes("turn_facts")) {
    throw new Error("页面未声明事实读取能力");
  }
  const override = assembly ? {...assembly, policy: ownPolicy(active, assembly.policy)} : undefined;
  return api(sessionPath(session) + "/turn-preview", {
    method: "POST", body: {
      text, ...(fromDraft ? draftAttachment(state.draftImages.get(session)) : {image: request.image}),
      reply_to_message_id: quoteId, role: request.role_id ?? byId("role").value,
      assembly: override, delivery: request.delivery ?? await pluginDelivery(session),
    },
  });
}

function ownPolicy(active, name) {
  if (!active.requires.includes("turn_policy") || typeof name !== "string" || !/^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$/.test(name)) {
    throw new Error("插件编排能力或策略 ID 无效");
  }
  return active.id + "." + name;
}

async function toolConfigRequest(active, request, session) {
  if (!active.requires.includes("tool_catalog") || (request.session_id ?? null) !== session) {
    throw new Error("工具目录权限或目标伴侣已变化");
  }
  const scope = request.scope;
  if (!["global", "session"].includes(scope) || (scope === "session" && !session)) throw new Error("请选择编辑范围");
  const key = JSON.stringify([active.id, scope === "global" ? null : session]);
  if (request.action === "draft-read") return toolPageDrafts.get(key) ?? null;
  if (!active.requires.includes("tool_config") && ["save","draft-set"].includes(request.action)) throw new Error("插件未声明工具配置能力");
  if (request.action === "draft-set") {
    if (request.draft == null) toolPageDrafts.delete(key);
    else toolPageDrafts.set(key, request.draft);
    return null;
  }
  const role = byId("role").value;
  const delivery = request.delivery ?? await pluginDelivery(session);
  if (state.frame !== active || state.session !== session || byId("role").value !== role) throw new Error("页面上下文已切换");
  const target = { session_id: session, role, delivery };
  if (request.action === "catalog") return api("/tool-catalog?" + queryParams(target, Object.keys(target)));
  const body = { ...target, scope, base: request.base, changes: request.changes };
  if (request.action === "preview") return api("/tool-config/preview", { method: "POST", body });
  if (request.action === "save") return api("/tool-config", { method: "POST", body,
    operationId: request.operation_id, source: "plugin." + active.id + ".tool_config" });
  throw new Error("未知的工具配置操作");
}

async function pluginDelivery(session) {
  const role = byId("role").value;
  if (role === "native" && session && !state.chat) {
    const model = await api(sessionPath(session) + "/chat-model");
    return model.current?.interactive ? "interactive" : "synchronous";
  }
  return nextDelivery(state.chat).interactive ? "interactive" : "synchronous";
}

async function turnPolicyRequest(active, request, session) {
  if (request.action === "catalog" && active.requires.includes("turn_facts")) {
    if ((request.session_id ?? null) !== (session ?? null)) throw new Error("请重新选择当前伴侣");
    const catalog = await api("/turn-catalog?" + queryParams({session, role: byId("role").value,
      delivery: await pluginDelivery(session)}, ["session", "role", "delivery"]));
    if (!active.requires.includes("material_sources")) catalog.materials = [];
    return catalog;
  }
  if (!session || session !== request.session_id) throw new Error("请重新选择当前伴侣");
  const path = sessionPath(session);
  if (request.action === "sources" && active.requires.includes("material_sources")) {
    const query = queryParams({role: byId("role").value}, ["role"]);
    return api(path + "/material-sources?" + query);
  }
  if (!active.requires.includes("turn_policy")) throw new Error("插件未声明编排能力");
  if (request.action === "get") return api(path + "/turn-policy");
  if (request.action !== "set") throw new Error("未知的编排配置操作");
  return api(path + "/turn-policy", { method: "PUT", source: "native_desktop.turn_policy",
    body: { policy: ownPolicy(active, request.policy), option: request.option } });
}

window.addEventListener("harness-download-finished", ({detail}) => {
  const pending = pluginDownloads.get(detail?.url);
  if (!pending) return;
  pluginDownloads.delete(detail.url);
  clearTimeout(pending.timer);
  URL.revokeObjectURL(detail.url);
  if (detail.success) {
    pending.resolve({started: true, status: "completed", filename: pending.filename, path: detail.path});
  } else {
    pending.reject(new Error("导出未完成 · " + pending.filename + "。请检查下载目录的权限或磁盘空间后重试。"));
  }
});

function downloadPluginFile(active, request) {
  if (!active.requires.includes("page_download") || typeof request.filename !== "string"
      || !/^[a-zA-Z0-9_-]{1,80}\.json$/.test(request.filename) || !request.content || typeof request.content !== "object") {
    throw new Error("插件导出请求无效");
  }
  const url = URL.createObjectURL(new Blob([JSON.stringify(request.content, null, 2)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = request.filename;
  if (window.harnessDownloadResults) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pluginDownloads.delete(url);
        URL.revokeObjectURL(url);
        resolve({started: true, status: "unconfirmed", filename: request.filename});
      }, 30000);
      pluginDownloads.set(url, {filename: request.filename, resolve, reject, timer});
      link.click();
    });
  }
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return {started: true, status: "browser", filename: request.filename};
}

async function modelConfigRequest(active, request) {
  if (!active.requires.includes("model_config")) throw new Error("插件未声明模型配置能力");
  if (request.action === "read") return api("/model-config");
  const source = "plugin." + active.id + ".model_config";
  const operationId = request.operation_id;
  if (request.action === "save") {
    const saved = await api("/model-config", { method: "POST", body: request.change, source, operationId });
    void api("/status").then(renderModelStatus).catch(() => {});
    return saved;
  }
  if (request.action === "connection_catalog") {
    if (!active.requires.includes("model_connection_catalog")) throw new Error("插件未声明服务连接查询能力");
    const {connection_id, revision, mode} = request;
    return api("/model-config/connection-catalog", {method: "POST", source, operationId, body: {connection_id, revision, mode}});
  }
  if (request.action === "test") {
    const query = queryParams(request, ["model_id", "revision"]);
    const plan = await api("/model-config/test?" + query);
    if (state.frame !== active) return { cancelled: true };
    const fee = plan.estimated_cost_usd === null ? "未知，可能产生服务商费用" : "$" + plan.estimated_cost_usd;
    const purpose = plan.fake ? "测试本地假模型" : "测试已登记模型的推理";
    const reasoning = plan.reasoning ? `\n${reasoningText(plan.reasoning)}` : "";
    const outputNote = /^qwen/i.test(plan.model) ? "\n部分千问型号仅限制可见回答，思考 Token 可能另计。" : "";
    const message = `${purpose}\n模型 ${plan.model}${reasoning}\n${plan.base_url}\n输入「${plan.text}」\n最多 ${plan.max_calls} 次调用，输出上限 ${plan.max_output_tokens} Token${outputNote}\n预计费用 ${fee}`;
    if (!window.confirm(message)) return { cancelled: true };
    return api("/model-config/test", { method: "POST", source, operationId,
      body: { model_id: plan.model_id, revision: plan.revision, confirmed: true } });
  }
  throw new Error("未知的模型配置操作");
}

const pageRequests = {
  ...runtimeRequests(api),
  "harness:command": {handle: commandRequest},
  "harness:draft": {handle: draftRequest},
  "harness:image-import": {handle: importImageRequest},
  "harness:image-choose": {handle: chooseImageRequest},
  "harness:turn-preview": {handle: turnPreviewRequest},
  "harness:model-config": {handle: modelConfigRequest},
  "harness:tool-config": {handle: toolConfigRequest},
  "harness:turn-policy": {handle: turnPolicyRequest},
  "harness:page-state": {handle: pageStateRequest},
  "harness:page-data": {handle: pageDataRequest},
  "harness:download-json": {handle: downloadRequest},
};

async function pageRequest(active, request) {
  const route = pageRequests[request.type];
  let result;
  try {
    result = {data: await route.handle(active, request, state.session)};
  } catch (error) {
    result = {error: error.message, code: error.code, operation_id: error.operationId};
  }
  if (state.frame === active) {
    active.iframe.contentWindow.postMessage({
      type: route.response ?? request.type + "-result", request_id: request.request_id, ...result,
    }, "*");
  }
}

window.addEventListener("message", (event) => {
  const active = state.frame;
  if (!active || event.source !== active.iframe.contentWindow || event.origin !== "null") return;
  const request = event.data;
  if (request?.type === "harness:ready") {
    active.ready = true;
    state.frontErrors.delete(active.id);
    runWithErrorFeedback(() => postPageContext(active));
  } else if (active.ready && typeof request?.request_id === "string" &&
             typeof request.type === "string" && Object.hasOwn(pageRequests, request.type)) {
    void pageRequest(active, request);
  } else if (request?.type === "harness:locate" && active.ready && typeof request.message_id === "string") {
    runWithErrorFeedback(async () => {
      const current = state.session;
      const session = request.session_id ?? current;
      if (!session || (session !== current && !active.requires.includes("operation_read"))) return;
      if (typeof session !== "string" || !/^[a-fA-F0-9-]{32,36}$/.test(session)) throw new Error("伴侣编号格式无效");
      const message = await api(sessionPath(session) + "/messages/" + encodeURIComponent(request.message_id) + "?view=display");
      if (state.frame !== active || state.session !== current) return;
      if (session !== current) await refreshSessions(session);
      if (state.frame !== active || state.session !== session) return;
      state.selectedMessage = message.id;
      await chat(message.id, message);
    });
  }
});

byId("role").addEventListener("change", () => {
  renderChatModel(state.chat);
  renderReply(state.chat);
  if (state.frame?.ready) runWithErrorFeedback(() => postPageContext(state.frame));
});
byId("chat-model").addEventListener("change", (event) => runWithErrorFeedback(() => selectChatModel(event.target.value, null)));
byId("chat-effort").addEventListener("change", (event) => runWithErrorFeedback(() =>
  selectChatModel(state.chat?.model?.model_id, event.target.value)));
byId("message").addEventListener("input", (event) => setDraft(state.session, event.target.value));

for (const [trigger, panel] of [
  ["sidebar-toggle", "sidebar-content"], ["switch-session", "sidebar-content"],
  ["chat-options-toggle", "chat-options"], ["more-tools", "extra-tools"],
]) {
  byId(trigger).addEventListener("click", () => {
    byId("option-feedback").textContent = "";
    byId("sidebar-feedback").textContent = "";
    openPanel(byId(panel), byId(trigger));
    if (trigger === "switch-session") byId("sessions").querySelector('[aria-pressed="true"]')?.focus();
  });
}
byId("chat-tab").addEventListener("click", () => runWithErrorFeedback(goBack));
byId("plugins-tab").addEventListener("click", () => runWithErrorFeedback(plugins));
const avatars = setupAvatars({api, state, initial});
const appearance = setupAppearance({api, state, avatars, initial, feedback});
const distribution = setupDistribution({api, state, appearance, feedback, refreshPlugins, operationKey});
const loadSettings = setupSettings({api, feedback, runWithErrorFeedback, loadAbout: distribution.loadAbout, applyPacing: settings => {
  const changed = state.extensions.split_chat_lines !== settings.split_lines;
  state.extensions.split_chat_lines = settings.split_lines;
  if (changed && state.view === "chat" && state.chat) runWithErrorFeedback(() => chat());
}, refreshModel: async () => {
  renderModelStatus(await api("/status"));
}});
async function settings(section = "avatars") {
  navigate("settings", "设置", byId("settings-tab"));
  appearance.open();
  await loadSettings(section);
}
byId("settings-tab").addEventListener("click", () => runWithErrorFeedback(settings));
byId("operations-tab").addEventListener("click", () => runWithErrorFeedback(() => operations()));
byId("view-operation").addEventListener("click", () => runWithErrorFeedback(() => openOperations(byId("view-operation").dataset.operation)));
byId("base-operations").addEventListener("click", () => runWithErrorFeedback(() => operations(state.frame?.operationId)));

const sessionName = byId("session-name");
const submitSession = byId("create-session").querySelector("button");

function previewSession() {
  const letter = initial(sessionName.value);
  const avatar = byId("session-initial");
  if (letter) avatar.textContent = letter;
  else avatar.replaceChildren(createElement("i", undefined, "icon sparkles"));
  submitSession.disabled = !letter;
}

function newSession() {
  sessionName.value = "";
  byId("create-feedback").textContent = "";
  previewSession();
  byId("session-dialog").showModal();
}

byId("new-session").onclick = newSession;
sessionName.oninput = previewSession;
byId("create-session").addEventListener("submit", async event => {
  event.preventDefault();
  if (submitSession.disabled) return;
  submitSession.disabled = sessionName.disabled = true;
  const dialog = byId("session-dialog");
  try {
    const created = await api("/sessions", { method: "POST", source: "native_desktop.session_create",
      body: { name: sessionName.value.trim() } });
    dialog.close();
    await refreshSessions(created.id);
    await chat();
    feedback("已新建伴侣", false, created.operation_id);
    byId("message").focus();
  } catch (error) {
    if (dialog.open) byId("create-feedback").textContent = error.message;
    else feedback(error.message, true, error.operationId);
  } finally {
    sessionName.disabled = false;
    previewSession();
  }
});

async function deleteSession(session, button) {
  if (session.id !== state.session) return;
  const warning = "永久删除伴侣「" + session.name + "」、该伴侣的头像、专属背景、全部聊天和已发布媒体？\n\n" +
    "删除后无法在应用内恢复。费用、诊断日志和插件私有数据会保留。此操作不调用模型。";
  if (!window.confirm(warning)) return;

  button.disabled = true;
  try {
    const result = await api(sessionPath(session.id), { method: "DELETE", source: "native_desktop.session_delete" });
    for (const item of visiblePending(session.id)) state.outbox.delete(item.operation);
    setDraft(session.id, "");
    state.draftQuotes.delete(session.id);
    state.draftImages.delete(session.id);
    await appearance.load();
    await refreshSessions();
    await chat();
    feedback("已永久删除", false, result.operation_id);
    desktopEvent(result.operation_id, "session_removed", result.session_id);
  } finally {
    button.disabled = false;
  }
}

byId("clear-turn-policy").addEventListener("click", () => runWithErrorFeedback(async () => {
  const session = state.session;
  if (!session) return;
  const result = await api(sessionPath(session) + "/turn-policy", {method: "PUT", source: "native_desktop.turn_policy",
    body: {policy: null, option: null}});
  if (session !== state.session || state.view !== "chat") return;
  await refreshTurnPolicy();
  if (session !== state.session || state.view !== "chat") return;
  feedback("已切回基础编排", false, result.operation_id);
}));

async function confirmSaved(item) {
  try {
    const record = await api("/operations/" + item.operation + "/state");
    if (record.status === "completed") return record.result;
    if (record.status === "pending") throw new Error("宿主仍在处理此操作");
    const error = new Error("宿主记录了发送失败");
    error.httpStatus = 409;
    throw error;
  } catch (error) {
    if (error.httpStatus === 404) return null;
    throw error;
  }
}

async function sendQueued(session) {
  if (state.sending.has(session)) return;
  state.sending.add(session);
  try {
    for (const item of visiblePending(session)) {
      if (item.status === "unknown") break;
      if (item.status !== "queued" || !state.outbox.has(item.operation)) continue;
      item.status = "saving";
      drawPending(item);
      try {
        const endpoint = sessionPath(session) + (item.interactive ? "/inputs" : "/messages");
        const confirmed = new Promise(resolve => { item.confirm = resolve; });
        const submit = async () => (item.request > 0 && await confirmSaved(item)) || api(endpoint, {
          method: "POST", source: "native_desktop.send", operationId: item.operation, requestNumber: ++item.request,
          body: { text: item.text, ...draftAttachment(item.image), role: item.role, reply_to_message_id: item.quote?.id, [item.interactive ? "expect_interactive" : "expect_basic"]: true },
        });
        const result = await Promise.race([submit(), confirmed]);
        if (state.outbox.has(item.operation)) {
          item.status = "saved";
          drawPending(item);
        }
        if (state.chat?.session === session) {
          if (item.interactive && result.reply_operation_id && (!state.chat.reply?.reply_operation_id ||
              (state.chat.reply.reply_operation_id === result.reply_operation_id && !state.chat.reply.cancel_requested))) {
            state.chat.reply = { ...state.chat.reply, phase: "running", role_id: item.role,
              reply_operation_id: result.reply_operation_id };
            renderReply(state.chat);
          }
          void pollTimeline(state.chat).catch(showTimelineError);
        }
      } catch (error) {
        if (!state.outbox.has(item.operation)) continue;
        item.status = error.httpStatus && error.httpStatus < 500 ? "failed" : "unknown";
        item.error = error.message;
        drawPending(item);
        if (error.code === "chat_delivery_changed" && state.chat?.session === session) {
          await Promise.allSettled([pollTimeline(state.chat), refreshChatModel(state.chat)]);
        }
        if (item.status === "unknown") break;
      } finally {
        delete item.confirm;
      }
    }
  } finally {
    state.sending.delete(session);
    const next = visiblePending(session).find(item => item.status === "queued" || item.status === "unknown");
    if (next?.status === "queued") void sendQueued(session);
  }
}

function showTimelineError(error) {
  if (state.chat) feedback(error.message, true, error.operationId);
}

byId("send").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = byId("message").value;
  const chat = state.chat;
  if (!chat || (!text.trim() && !state.draftImages.has(chat.session)) || byId("send-message").disabled) return;
  const image = state.draftImages.get(chat.session);
  if (image && !image.ref && !image.url) return;
  const item = { session: chat.session, operation: operationKey(), request: 0,
    status: "queued", text, image, quote: state.draftQuotes.get(chat.session), ...selectedDelivery(chat) };
  state.outbox.set(item.operation, item);
  setDraft(chat.session, "");
  state.draftImages.delete(chat.session);
  renderDraftImage();
  state.draftQuotes.delete(chat.session);
  renderDraftQuote();
  drawPending(item);
  void sendQueued(chat.session);
});

byId("earlier-messages").addEventListener("click", () => runWithErrorFeedback(() => earlierMessages(state.chat)));
byId("stop-reply").addEventListener("click", () => runWithErrorFeedback(async () => {
  const chat = state.chat;
  if (!chat?.reply?.reply_operation_id) return;
  await api("/operations/" + chat.reply.reply_operation_id + "/cancel", {
    method: "POST", source: "native_desktop.stop_reply",
  });
  await pollTimeline(chat);
}));
byId("reply-details").addEventListener("click", () => runWithErrorFeedback(() =>
  openOperations(state.chat?.reply?.reply_operation_id)));
byId("resume-reply").addEventListener("click", () => runWithErrorFeedback(async () => {
  const chat = state.chat;
  if (chat?.reply?.phase !== "needs_action") return;
  const button = byId("resume-reply");
  if (button.disabled) return;
  button.disabled = true;
  try {
    const previous = chat.reply.reply_operation_id;
    const record = await api("/operations/" + previous + "?view=summary");
    if (state.chat !== chat || chat.reply.reply_operation_id !== previous) return;
    const summary = record.cost;
    const known = summary?.known_cost_usd ?? "0";
    const cost = summary?.unknown_cost_calls ? "已知 $" + known + "，另有未知费用" : "$" + known;
    const items = record.publication?.published_count ?? 0;
    if (!window.confirm(`上次已发 ${items} 条，费用 ${cost}。继续回复会使用新的模型步骤，重新执行生成工具可能收费。`)) return;
    if (chat.resumption?.previous !== previous) chat.resumption = { previous, operation: operationKey(), request: 0 };
    await api(sessionPath(chat.session) + "/reply-resumptions", {
      method: "POST", source: "native_desktop.resume_reply", operationId: chat.resumption.operation,
      requestNumber: ++chat.resumption.request, body: { previous_reply_operation_id: previous },
    });
    await pollTimeline(chat);
  } finally {
    button.disabled = false;
  }
}));
byId("chat-model-settings").addEventListener("click", () => {
  const item = state.extensions.pages.find(page => page.id === "model_manager");
  if (item) visitPage(item);
  else runWithErrorFeedback(() => settings("model"));
});

byId("history-latest").onclick = () => {
  byId("history-location").close();
  byId("timeline").lastElementChild?.scrollIntoView({block: "end"});
};
byId("history-location").addEventListener("close", () => byId("history-neighbors").replaceChildren());

function checkTimeline(event) {
  const chat = state.chat;
  if (chat && !document.hidden) {
    const busy = chat.reply?.phase === "running" || chat.reply?.synchronous_operation_id || visiblePending(chat.session).length;
    if (!event && !busy && performance.now() < chat.nextIdlePoll) return;
    chat.nextIdlePoll = performance.now() + state.extensions.reply_idle_poll_interval_ms;
    void pollTimeline(chat).catch(error => { if (state.chat === chat) showTimelineError(error); });
  }
}

window.addEventListener("focus", checkTimeline);
document.addEventListener("visibilitychange", checkTimeline);

byId("message").addEventListener("keydown", (event) => {
  if ((event.ctrlKey || (state.draftImages.has(state.session) && !event.shiftKey)) && event.key === "Enter" && !event.isComposing && !event.target.closest("dialog")) {
    event.preventDefault();
    byId("send").requestSubmit();
  }
});

byId("install").addEventListener("submit", (event) => {
  event.preventDefault();
  runWithErrorFeedback(async () => {
    const file = byId("package").files[0];
    if (!file) return;
    feedback("正在检查并保存插件包 " + file.name + "…");
    const body = new FormData();
    body.append("package", file);
    const submit = () => api("/plugins", { method: "POST", source: "native_desktop.plugin_install", body });
    let result;
    try {
      result = await submit();
    } catch (error) {
      if (error.code !== "source_change" || !error.confirmation) throw error;
      if (!window.confirm(error.detail + "\n确认使用「" + file.name + "」替换？")) return feedback("已取消替换，原插件保持不变。");
      body.set("confirmation", error.confirmation);
      result = await submit();
    }
    byId("install").reset();
    await showPluginChange("插件包已保存 · " + result.id + " " + result.version +
      "。关闭并重新打开桌面后生效，启用状态见插件列表。", result);
  });
});

function renderModelStatus(status) {
  state.extensions.roles = status.roles;
  renderChatModel(state.chat);
  renderReply(state.chat);
  const warning = status.model_config_error ? "实例模型配置需修复" :
    status.model_ready ? "" : "请配置默认聊天模型";
  byId("model-status").textContent = [status.fake && "假模型模式", warning].filter(Boolean).join(" · ");
}

runWithErrorFeedback(async () => {
  if (window.harnessUpdateTrial) document.body.inert = true;
  state.extensions = await api("/status");
  const pollInterval = state.extensions.reply_poll_interval_ms;
  if (pollInterval !== undefined) window.setInterval(checkTimeline, pollInterval);
  renderModelStatus(state.extensions);
  for (const role of state.extensions.roles) {
    const option = createElement("option", role.title);
    option.value = role.id;
    byId("role").append(option);
  }
  setupPages(state.extensions.pages, api, visitPage);
  byId("discover-tab").hidden = byId("updates-tab").hidden = !state.extensions.market_url;
  byId("discover-first").hidden = !state.extensions.market_url || Boolean(state.extensions.pages.length);
  if (operationPage()) byId("operations-tab").textContent = "基础记录";
  const presets = state.extensions.pages.find(page => page.id === "presets");
  if (presets) {
    byId("open-presets").hidden = false;
    byId("open-presets").onclick = () => visitPage(presets);
  }
  void avatars.load();
  await Promise.all([appearance.load(), refreshSessions()]);
  await chat();
  if (window.harnessUpdateTrial) {
    try {
      const result = await api("/updates/ready", {method: "POST", source: "native_desktop.update_ready"});
      if (!result.ready) throw new Error("未能确认新版本");
      const receipts = trialReceipts;
      trialReceipts = null;
      for (const {operation, name, item} of receipts) desktopEvent(operation, name, item);
      document.body.inert = false;
    } catch (error) {
      feedback("更新验证失败，等待程序恢复。" + error.message, true, error.operationId);
    }
  }
});

import { attachActions, closePanels, openPanel, setupPages } from "./chat-panels.js";
import { setupAvatars } from "./avatars.js";
import { setupAppearance } from "./appearance.js";
import { queryParams, runtimeRequests } from "./plugin-reads.js";
import { setupRecording } from "./recording.js";
import { setupTray } from "./tray.js";
import { protocolName, setupSettings } from "./settings.js";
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
  byId("return-draft").hidden = true;
  if (byId("chat-options").open) byId("option-feedback").textContent = message;
  if (byId("sidebar-content").open) byId("sidebar-feedback").textContent = message;
  byId("feedback").textContent = message;
  byId("feedback").dataset.error = String(error);
  const action = byId("view-operation");
  action.hidden = !operationId;
  action.dataset.operation = operationId ?? "";
}

function pluginFeedback(message, failed, operationId, needsRestart) {
  const drafts = state.sessions.filter(({id}) =>
    state.drafts.get(id)?.trim() || state.draftImages.has(id) || state.draftQuotes.has(id));
  if (!needsRestart || !drafts.length || state.view !== "plugins") {
    feedback(message, failed, operationId);
    return;
  }
  const first = drafts.find(item => item.id === state.session) ?? drafts[0];
  const label = drafts.length > 1 ? drafts.length + " 位伴侣有未发内容" : first.name + "的聊天有未发内容";
  feedback(message + " " + label + "，重启后会清空。", failed, operationId);
  const back = byId("return-draft");
  back.textContent = "回到" + first.name + "的聊天";
  back.hidden = false;
  back.onclick = () => runWithErrorFeedback(async () => {
    if (await refreshSessions(first.id)) await chat();
  });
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
  closeImages();
  state.view = view;
  clearTimeout(state.chat?.bubbleTimer);
  state.chat = null;
  byId("message-receipt")?.remove();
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
  const pending = state.frame?.pendingSelection;
  const loading = chat();
  if (pending && pending.session === state.session) {
    showMessageReceipt(pending, {returning: true});
  }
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
      const target = tray.target(session.id);
      closePanels();
      if (await refreshSessions(session.id) && (target || state.view !== "page")) {
        await chat(state.session === session.id ? target : undefined);
      }
    });
    item.setAttribute("aria-pressed", String(state.session === session.id));
    item.dataset.session = session.id;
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
  tray.badges();
  avatars.renderEditors();
  renderPlacements(byId("session-extensions"), "session.panel", state.session);
  renderPlacements(byId("composer-extensions"), "composer.actions", state.session);
  const [first, ...others] = imagePages();
  const pickers = byId("image-pickers");
  pickers.replaceChildren();
  if (first) {
    const button = createButton("", () => openImages(first));
    if (first.requires.includes("draft_insert")) {
      // 让浏览器把按钮视为面板的触发器，开合由 openImages 统一处理。
      button.popoverTargetElement = byId("image-dialog");
      button.onclick = event => event.preventDefault();
    }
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
  clearTimeout(state.chat?.bubbleTimer);
  state.chat = null;
  if (byId("history-location").open) byId("history-location").close();
  closeImages();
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
  input.style.removeProperty("--draft-height");
  input.style.setProperty("--draft-height", input.scrollHeight + "px");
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
    const trigger = createButton(item.label, () => runPlacement(item, session, message));
    trigger.dataset.placement = item.id;
    container.append(trigger);
  }
}

async function runPlacement(item, session, message) {
  const chat = state.chat;
  const page = message && state.extensions.pages.find(page => page.id === item.owner);
  const selection = item.command === "memory.mark";
  let result;
  try {
    result = await invokeCommand(item.command, item.arguments, session, message?.id);
  } catch (error) {
    if (message && chat !== state.chat) return;
    if (!page || !error.httpStatus) throw error;
    showMessageReceipt({item, session, page, message}, {error, retry: selection && error.httpStatus === 409});
    return;
  }
  if (message && chat !== state.chat) return;
  if (page && selection) showMessageReceipt({item, session, page, message});
  else feedback("「" + item.label + "」已完成", false, result.operation_id);
  if (result.result?.publish && session === state.session) {
    try { await pollTimeline(state.chat); }
    catch { feedback("消息已发布，聊天记录暂未刷新。", true, result.operation_id); }
  }
}

async function invokeCommand(id, args, session, message, basis = null) {
  const command = state.extensions.commands.find((item) => item.id === id);
  if (!command) throw new Error("插件命令当前不可用");
  const body = { arguments: args ?? {} };
  if (basis) Object.assign(body, {confirm_basis: true, basis_summary: basis});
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
  const parts = message.parts.flatMap(part => {
    if (!state.extensions.split_chat_lines || message.role !== "assistant" || part.kind !== "text") return [showPart(part, message)];
    return part.content.split(/\r\n|[\r\n]/).filter(line => line.trim()).map(line => createElement("div", line, "bubble text-line"));
  });
  if (message.event_turn && parts.length) parts.at(-1).setAttribute("data-event-end", "");
  return parts;
}

function messageAvatar(role) {
  return role === "user" ? avatars.icon("user", "我") :
    avatars.icon(state.session, initial(byId("view-title").textContent));
}

function messageRow(message) {
  const row = createElement("article", undefined, "message");
  row.dataset.role = message.role;
  if (message.role === "assistant" && message.operation) row.dataset.reply = message.operation;
  row.append(messageAvatar(message.role));
  return row;
}

function groupMessage(row) {
  const reply = row.dataset.reply;
  row.classList.toggle("same-reply", Boolean(reply && row.previousElementSibling?.dataset.reply === reply));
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

function showMessageReceipt(context, {error, retry, returning} = {}) {
  const {item, page, message, session} = context;
  feedback();
  byId("message-receipt")?.remove();
  const receipt = createElement("div", undefined, "draft-quote");
  receipt.id = "message-receipt";
  const body = createElement("div");
  body.setAttribute("role", "status");
  const title = returning ? item.label + " · 待重新选择" : error ? error.detail : "已" + item.label;
  body.append(createElement("strong", title), createElement("p", quoteExcerpt(message), "quote-excerpt"));
  receipt.append(body);
  if (error?.operationId) {
    receipt.append(createButton("查看日志", () => openOperations(error.operationId)));
  }
  if (returning) {
    receipt.append(createButton("重新选择", () => runPlacement(item, session, message)));
  } else {
    receipt.append(createButton("打开" + page.title, () => {
      visitPage(page, message.id);
      if (retry) state.frame.pendingSelection = context;
    }));
  }
  const dismiss = createButton("", () => receipt.remove());
  dismiss.className = "icon-only x";
  dismiss.title = "收起提示";
  dismiss.setAttribute("aria-label", dismiss.title);
  receipt.append(dismiss);
  byId("send").before(receipt);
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
    const row = messageRow(item);
    row.id = "neighbor-" + item.id;
    row.append(createElement("strong", item.id === target ? "定位的原消息" : (item.role === "user" ? "我" : "伴侣")));
    row.append(...messageParts(item));
    if (item.id === target) selected = row;
    fragment.append(row);
    groupMessage(row);
  }
  content.replaceChildren(fragment);
  if (!dialog.open) dialog.showModal();
  focus(selected);
  tray.observe();
}

function quoteLink(target) {
  const link = createButton(quoteExcerpt(target), () => locateMessage(state.chat, target.id));
  link.className = "quote-link quote-excerpt";
  link.title = "查看原消息";
  return link;
}

function messageCard(message, parts) {
  const article = messageRow(message);
  article.id = "message-" + message.id;
  if (message.created_at) article.dataset.createdAt = message.created_at;
  article.setAttribute("aria-label", message.role === "user" ? "我" : "伴侣");
  article.append(...parts);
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
  renderPlacements(actions, "message.actions", message.session, message);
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

function layoutMessage(article) {
  groupMessage(article);
  const date = new Date(article.dataset.createdAt);
  if (!Number.isFinite(date.valueOf())) return;
  const previous = new Date(article.previousElementSibling?.dataset.createdAt);
  const newDay = date.toDateString() !== previous.toDateString();
  if (!newDay && date - previous < state.extensions.timeline_gap_minutes * 60000) return;
  const label = newDay ? date.toLocaleString("zh-CN", {dateStyle: "medium", timeStyle: "short"}) :
    date.toLocaleTimeString("zh-CN", {hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
  const time = createElement("time", label);
  time.dateTime = date.toISOString();
  article.before(time);
}

// 进入设置会重建聊天视图。每个会话只保留最近一次回复开始时的打字设置。
const replyPacing = new Map();
function rememberPacing(session, operation, settings) {
  if (operation && replyPacing.get(session)?.operation !== operation) {
    replyPacing.set(session, {operation, settings});
  }
}

function bubbleDelay(line, settings) {
  let count = 0;
  for (const {segment} of graphemes.segment(line)) if (segment.trim()) count++;
  return Math.min(1000 * count / settings.characters_per_second, settings.max_typing_ms);
}

// 一次轮询可能收到多条消息。只补足距上一泡还差的时间，轮询和发送不等计时器。
function displayBubbles(chat, flush = false) {
  if (state.chat !== chat || !chat.bubbles.length) return;
  clearTimeout(chat.bubbleTimer);
  chat.bubbleTimer = null;
  const follow = nearLatest();
  while (chat.bubbles.length) {
    const remaining = chat.bubbles[0].delay - (performance.now() - chat.lastBubbleAt);
    if (!flush && remaining > 0) {
      chat.bubbleTimer = setTimeout(() => displayBubbles(chat), Math.ceil(remaining));
      break;
    }
    chat.bubbles.shift().show();
    chat.lastBubbleAt = performance.now();
  }
  if (follow) messageList.scrollTop = messageList.scrollHeight;
  tray.observe();
}

function finishStoppedReply(chat, operation) {
  // 停止回执可能先于最后一页已提交的消息返回。
  chat.stoppedReply = operation;
  if (chat.lastReply === operation) displayBubbles(chat, true);
}

function queueBubbles(chat, message, parts, showCard, settings) {
  const sameReply = message.operation && chat.lastReply === message.operation;
  chat.lastReply = message.operation;
  parts.forEach((part, index) => {
    const delay = (index > 0 || sameReply) && part.classList.contains("text-line")
      ? bubbleDelay(part.textContent, settings) : 0;
    const show = index ? () => parts[index - 1].after(part) : () => showCard([part]);
    chat.bubbles.push({delay, show});
  });
}

function insertMessages(chat, messages, { earlier = false, live = false } = {}) {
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
  const boundary = earlier ? timeline.querySelector("article") : null;
  if (boundary?.previousElementSibling?.matches("time")) boundary.previousElementSibling.remove();
  const snapshot = replyPacing.get(chat.session);
  for (const message of messages) {
    if (chat.ids.has(message.id)) continue;
    chat.ids.add(message.id);
    timeline.querySelector(".empty")?.remove();
    const parts = messageParts(message);
    const showCard = visible => {
      const card = messageCard(message, visible);
      timeline.insertBefore(card, earlier ? boundary : timeline.querySelector(".pending-message"));
      layoutMessage(card);
      if (message.needs_display_receipt) desktopEvent(message.operation, "history_rendered", message.id);
    };
    if (live && message.role === "user") {
      displayBubbles(chat, true);
      chat.lastReply = null;
    }
    const pacing = snapshot && snapshot.operation === message.operation ? snapshot.settings : state.pacing;
    if (live && message.role === "assistant" && message.operation !== chat.stoppedReply && parts.length &&
        state.extensions.split_chat_lines && pacing?.simulate_typing && pacing.max_typing_ms) {
      queueBubbles(chat, message, parts, showCard, pacing);
    } else showCard(parts);
  }
  if (live && !chat.bubbleTimer) displayBubbles(chat);
  if (boundary) layoutMessage(boundary);
  else if (atBottom) timeline.scrollTop = timeline.scrollHeight;
  tray.observe();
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
  if (chat?.reply?.phase === "running" && chat.reply.trigger !== "event" && !chat.reply.cancel_requested) {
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

function replyFailureText(code) {
  if (code === "model_service_unavailable" || code === "visual_provider_http_503")
    return "模型服务暂不可用（HTTP 503），可稍后继续或先切换模型";
  if (code === "model_rate_limit" || code === "visual_provider_http_429")
    return "模型请求受限（HTTP 429），请检查请求频率和可用额度";
  if (/^visual_provider_http_[1-5]\d\d$/.test(code))
    return "模型服务商拒绝图片请求（HTTP " + code.slice(-3) + "）";
  return {
    model_authentication: "请检查模型密钥和访问权限",
    model_rejected: "模型服务未接受请求，请查看回复记录",
    step_limit: "本轮已用完模型步骤",
    operation_cancelled: "回复已停止",
    reply_delivery_unavailable: "此预设需要支持工具的模型并启用文字发送工具",
    reply_delivery_missing: "模型未通过发送工具交付本次回复，可继续回复",
    reply_action_missing: "本轮缺少公开回应",
    reply_output_limit: "已达输出上限，本轮缺少公开回应",
    reasoning_replay_missing: "模型缺少继续调用工具所需的思考字段",
    visual_redirect_rejected: "图片请求被重定向，已停止。请检查模型连接地址。",
    visual_timeout: "图片请求超时",
    visual_connection_failed: "图片请求连接失败",
    host_interrupted: "上次回复中断",
  }[code] ?? "回复失败";
}

function needsFirstModel(model) {
  return !!model?.error && !model.model_id && !model.candidates?.some(option => option.available);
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
  const interactive = chat && (active && ((running && reply.trigger !== "event") || synchronous) ? !synchronous && active.interactive : selectedDelivery(chat).interactive);
  const native = byId("role").value === "native";
  byId("delivery-mode").textContent = chat ? (interactive ? "即时聊天" : "基础文字模式") : "";
  const status = byId("reply-status");
  status.textContent = running || synchronous ? (reply.cancel_requested ? "正在停止回复…" : reply.queued ? "已收到，等待回复…" : "伴侣正在回复…") :
    recovery ? replyFailureText(reply.error_code) :
    (native && chat?.model?.error) || (chat && !interactive ? "当前可发文字 · 即时聊天需要支持工具的模型" : "");
  const next = native ? chat?.model?.current : null;
  const nextReasoning = native ? chat?.model?.reasoning : null;
  const differs = active && next && (active.id !== next.id || reasoningText(active.reasoning) !== reasoningText(nextReasoning));
  byId("active-chat-model").textContent = differs && (running || synchronous) ?
    `本轮 ${[active.name, reasoningText(active.reasoning)].filter(Boolean).join(" · ")}，下轮 ${[next.name, reasoningText(nextReasoning)].filter(Boolean).join(" · ")}` : "";
  byId("role").disabled = Boolean((running && reply.trigger !== "event" && !reply.cancel_requested) || synchronous);
  byId("send-message").disabled = Boolean(chat?.modelUpdating || (native && (!chat?.model || chat.model.error) && !running));
  byId("stop-reply").hidden = !running || reply.cancel_requested;
  byId("resume-reply").hidden = !recovery;
  byId("reply-details").hidden = !recovery;
  byId("chat-model-settings").hidden = !chat || !native || (!chat.model?.error && interactive);
  byId("chat-model-settings").textContent = needsFirstModel(chat?.model) ? "配置默认模型" : "选择模型";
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
    const active = reply.synchronous_operation_id || (reply.phase === "running" && reply.reply_operation_id);
    rememberPacing(chat.session, active, state.pacing);
    if (reply.cancel_requested) finishStoppedReply(chat, reply.reply_operation_id);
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
      insertMessages(chat, page.items, {live: catchFromEmpty});
      if (!chat.after && !visiblePending(chat.session).length && !byId("timeline").querySelector(".empty")) {
        byId("timeline").append(createElement("p", "发条消息，和对方打个招呼。", "empty"));
      }
      while (catchFromEmpty && chat.before && state.chat === chat) await earlierMessages(chat);
    }
    while (state.chat === chat && chat.after && target && !chat.ids.has(target)) {
      const page = await historyPage(chat, { after: chat.after });
      if (state.chat !== chat || !page.items.length) break;
      insertMessages(chat, page.items, {live: true});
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
  const current = { session: selected.id, ids: new Set(), reply: null, initialized: false, followLatest: true,
    bubbles: [], lastBubbleAt: 0 };
  state.chat = current;
  resizeDraft();
  renderChatModel(current);
  renderReply(current);
  visiblePending(selected.id).forEach(drawPending);
  await Promise.all([pollTimeline(current), refreshTurnPolicy(), refreshChatModel(current)]);
  if (state.chat === current && target) {
    await locateMessage(current, target, knownMessage);
    if (state.chat === current) tray.viewed(target);
  }
}

async function refreshTurnPolicy() {
  const session = state.session;
  const current = state.chat;
  const clear = byId("clear-turn-policy");
  clear.hidden = true;
  byId("turn-policy-name").textContent = "正在读取编排…";
  if (!session) return;
  current.policyReadFailed = false;
  let policy;
  try {
    policy = await api(sessionPath(session) + "/turn-policy");
  } catch (error) {
    if (state.chat !== current || state.view !== "chat") return;
    current.policyReadFailed = true;
    byId("turn-policy-name").textContent = "未能读取当前编排";
    throw error;
  }
  if (state.chat !== current || state.view !== "chat") return;
  const name = state.sessions.find(item => item.id === session)?.name;
  const title = policy.status === "unavailable" ? "已选编排当前不可用" : policy.title;
  byId("turn-policy-name").textContent = [name, title].filter(Boolean).join(" · ");
  clear.hidden = policy.status === "base";
}

function showPluginTab(tab) {
  for (const button of byId("plugins-view").querySelectorAll(".switch-group button")) {
    button.setAttribute("aria-pressed", String(button === tab));
  }
  byId("catalog").hidden = tab.id !== "catalog-tab";
  byId("plugin-management").hidden = tab.id !== "manage-tab";
  byId("retry-plugins").hidden = true;
  if (tab.id === "discover-tab" || tab.id === "updates-tab") {
    distribution.openMarket(tab.id === "updates-tab" ? "updates" : "discover");
  } else {
    distribution.closeMarket();
    runWithErrorFeedback(refreshPlugins);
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
byId("retry-plugins").onclick = () => {
  feedback();
  runWithErrorFeedback(refreshPlugins);
};

async function showPluginChange(pluginId, message, operationId, failed = false) {
  feedback(message, failed, operationId);
  try {
    const plugins = await refreshPlugins();
    if (plugins?.find(plugin => plugin.id === pluginId)?.pending_restart) {
      pluginFeedback(message, failed, operationId, true);
    }
  } catch {
    feedback(message + " 插件列表暂未刷新。", true, operationId);
  }
}

let pluginRequest = 0;
let savingPlugin = false;

function lockPluginActions() {
  for (const control of document.querySelectorAll("#catalog input, #other-plugins button, #plugins button")) control.disabled = true;
}

async function togglePlugin(plugin) {
  if (savingPlugin) return;
  if (plugin.enabled && !window.confirm("停用「" + plugin.title + "」？\n重启应用后停止加载，插件数据会保留。\n" +
    "系统会立即撤销此插件的主动会话授权，并请求停止依赖它的主动回复。重新启用不会恢复授权。")) return;
  savingPlugin = true;
  pluginRequest++;
  lockPluginActions();
  const operationId = operationKey();
  let failure;
  try {
    await api("/plugins/" + encodeURIComponent(plugin.id), {
      method: "PUT", source: "native_desktop.plugin_toggle", operationId, body: {enabled: !plugin.enabled},
    });
  } catch (error) {
    failure = error.httpStatus ? error.message : "未收到启停回执，请核对插件状态。";
  } finally {
    savingPlugin = false;
  }
  // 写入后即使没有收到回执，也要重读。反向切换可能已取消待重启状态。
  await showPluginChange(plugin.id, failure ?? "已保存「" + plugin.title + "」的启停设置。", operationId, !!failure);
}

async function refreshPlugins() {
  if (savingPlugin) return;
  const request = ++pluginRequest;
  const retry = byId("retry-plugins");
  retry.hidden = true;
  lockPluginActions();
  let plugins;
  try {
    plugins = await api("/plugins");
  } catch (error) {
    if (request !== pluginRequest) return;
    retry.hidden = byId("catalog").hidden && byId("plugin-management").hidden;
    throw error;
  }
  if (request !== pluginRequest) return;
  const list = byId("plugins");
  const other = byId("other-plugins");
  other.querySelector("div").replaceChildren();
  for (const row of byId("pages").querySelectorAll(".plugin-power")) row.remove();
  list.replaceChildren();
  if (!plugins.length) list.append(createElement("p", "暂无插件。", "empty"));
  for (const plugin of plugins) {
    const card = createElement("article", undefined, "entry");
    const configured = plugin.origin === "builtin" || plugin.source === "project" || plugin.installed;
    const stored = configured ? (plugin.enabled ? "已启用" : "已停用") : "已排队卸载";
    const running = plugin.running_version ? "运行中 " + plugin.running_version : "未运行";
    const runningSource = configured && plugin.running_origin && plugin.running_origin !== plugin.origin
      ? "（" + sourceLabel(plugin.running_origin) + "）" : "";
    const details = sourceLabel(plugin.origin ?? plugin.running_origin) + " · " + stored + " · " + running
      + runningSource + (plugin.pending_restart ? " · 等待重启" : "");
    renderPluginControl(plugin, configured, stored, details);
    card.append(createElement("h3", plugin.title + (plugin.version ? " · " + plugin.version : "")));
    card.append(createElement("p", details));
    if (plugin.failure) card.append(createElement("p", plugin.failure, "plugin-failure"));
    if (state.frontErrors.has(plugin.id)) card.append(createElement("p", state.frontErrors.get(plugin.id)));
    if (configured) {
      const actions = createElement("footer");
      actions.append(createButton(plugin.enabled ? "停用" : "启用", () => togglePlugin(plugin)));
      if (plugin.installed && plugin.origin !== "builtin") {
        const endpoint = "/plugins/" + encodeURIComponent(plugin.id);
        actions.append(createButton("卸载", async () => {
          if (!window.confirm("卸载「" + plugin.title + "」的插件代码？已发消息、媒体、账本和插件私有数据会保留。同 ID 插件可读取保留的数据。若有同 ID 项目源码，重启后将加载源码。")) return;
          const result = await api(endpoint, { method: "DELETE", source: "native_desktop.plugin_uninstall" });
          await showPluginChange(plugin.id, "已安排卸载「" + plugin.title + "」的 ZIP。彻底退出并重新打开桌面后生效。", result.operation_id);
        }));
      }
      card.append(actions);
    }
    list.append(card);
  }
  other.hidden = !other.querySelector("article");
  return plugins;
}

function showPluginHelp(plugin, details) {
  const dialog = byId("plugin-help");
  const version = plugin.version && plugin.version !== plugin.running_version ? "说明版本 " + plugin.version + " · " : "";
  byId("plugin-help-title").textContent = plugin.title;
  byId("plugin-help-status").textContent = version + details + (plugin.failure ? " · 加载异常，请查看「已安装」" : "");
  const help = plugin.help;
  byId("plugin-help-description").textContent = help?.description ?? "这个插件没有提供使用说明。";
  let usage = help?.usage;
  if (!help) {
    usage = "请在「已安装」核对来源和运行状态，具体用法可查阅插件作者的说明。";
    if (plugin.pending_restart) usage = "请彻底退出并重新打开应用，再到「已安装」核对运行状态。";
    else if (!plugin.enabled && !plugin.failure) usage = "如需启用，请打开卡片右侧的开关，彻底退出并重新打开应用。";
  }
  for (const [key, text] of [["usage", usage], ["example", help?.example]]) {
    const paragraph = byId("plugin-help-" + key);
    paragraph.textContent = text ?? "";
    paragraph.parentElement.hidden = !text;
  }
  dialog.showModal();
  byId("plugin-help-content").scrollTop = 0;
}

function renderPluginControl(plugin, configured, stored, details) {
  const page = byId("nav-page-" + plugin.id);
  const card = page?.parentElement ?? createElement("article");
  if (page) {
    const name = state.sessions.find(item => item.id === state.session)?.name;
    const commands = state.extensions.commands.filter(item => item.owner === plugin.id);
    const personal = commands.length && commands.every(command => command.scope !== "global");
    const hint = page.querySelector("small");
    hint.id = "plugin-open-" + plugin.id;
    const currentHelp = plugin.running_version === plugin.version && plugin.help;
    hint.textContent = [personal && name ? "打开" + name + "的" + plugin.title : "", currentHelp?.description]
      .filter(Boolean).join(" · ");
    hint.classList.add("plugin-summary");
    if (hint.textContent) page.setAttribute("aria-describedby", hint.id);
    else page.removeAttribute("aria-describedby");
  } else {
    const button = createButton("", () => showPluginHelp(plugin, details));
    button.setAttribute("aria-label", "查看「" + plugin.title + "」说明");
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-describedby", "plugin-state-" + plugin.id);
    const guide = createElement("span", "说明", "guide-link");
    guide.append(createElement("i", undefined, "icon chevron-down"));
    button.append(createElement("span", plugin.title), guide);
    if (plugin.help?.description) button.append(createElement("small", plugin.help.description, "plugin-summary"));
    card.append(button);
    byId("other-plugins").querySelector("div").append(card);
  }
  const row = createElement("div", undefined, "plugin-power");
  const status = createElement("small");
  status.id = "plugin-state-" + plugin.id;
  status.textContent = configured ? "全局" + stored : stored;
  status.classList.toggle("attention", !!(plugin.pending_restart || plugin.failure || !configured));
  row.append(status);
  if (page && plugin.help) {
    const guide = createButton("说明", () => showPluginHelp(plugin, details));
    guide.className = "page-help";
    guide.setAttribute("aria-label", "查看「" + plugin.title + "」说明");
    guide.setAttribute("aria-haspopup", "dialog");
    row.prepend(guide);
  }
  card.append(row);
  if (!configured) return;
  if (plugin.failure) status.textContent = "异常 · 见已安装";
  else if (plugin.pending_restart) {
    if (!plugin.enabled) status.textContent = "重启后停用";
    else status.textContent = plugin.running_version ? "重启后更新" : "重启后启用";
  }
  const control = createElement("input");
  control.type = "checkbox";
  control.setAttribute("role", "switch");
  control.dataset.plugin = plugin.id;
  control.setAttribute("aria-label", "启用「" + plugin.title + "」");
  control.setAttribute("aria-describedby", status.id);
  control.checked = plugin.enabled;
  control.onchange = () => {
    control.checked = plugin.enabled;
    runWithErrorFeedback(() => togglePlugin(plugin));
  };
  control.title = "全局开关 · 重启后生效";
  row.append(control);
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
    const caption = createElement("span", item.url || item.ref ? item.name : "正在读取照片…");
    if (page) caption.append(createElement("small", item.ref.lore ? "已选梗" : "按当前聊天理解"));
    box.append(caption);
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

const imageDialog = byId("image-dialog");

function positionPicker() {
  const composer = byId("send").getBoundingClientRect();
  const bottom = Math.min(innerHeight - 160, innerHeight - composer.top + 8);
  imageDialog.style.setProperty("--picker-bottom", Math.max(8, bottom) + "px");
  imageDialog.style.setProperty("--picker-left", composer.left + "px");
}

const pickerSize = new ResizeObserver(positionPicker);

function closeImages() {
  if (imageDialog.matches(":popover-open")) imageDialog.hidePopover();
  if (imageDialog.open) imageDialog.close();
}

function openImages(page, message = null, part = null) {
  if (imageDialog.matches(":popover-open")) {
    const same = state.frame?.id === page.id && !message;
    closeImages();
    if (same) return;
  }
  const inline = !message && page.requires.includes("draft_insert");
  const iframe = createElement("iframe");
  iframe.title = page.title;
  iframe.setAttribute("sandbox", "allow-scripts");
  state.frame = {id: page.id, iframe, requires: page.requires, ready: false,
    pickerSession: state.session, imageMode: message ? "message" : "picker", imageMessage: message?.id, imagePart: part};
  byId("image-frame").replaceChildren(iframe);
  iframe.src = page.url;
  imageDialog.popover = inline ? "auto" : null;
  if (inline) {
    positionPicker();
    pickerSize.observe(byId("send"));
    window.addEventListener("resize", positionPicker);
    imageDialog.showPopover();
  } else imageDialog.showModal();
}
byId("close-image-dialog").onclick = () => {
  closeImages();
  byId("message").focus();
};
imageDialog.addEventListener("beforetoggle", event => {
  if (event.newState !== "closed") return;
  pickerSize.disconnect();
  window.removeEventListener("resize", positionPicker);
  if (state.frame?.imageMode) state.frame = null;
  byId("image-frame").replaceChildren();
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
  let basis = null;
  if (request.confirm_basis === true) {
    if (!active.requires.includes("event_turn") || !session || request.session_id !== session ||
        typeof request.basis_summary !== "string" || !request.basis_summary.trim()) {
      throw new Error("需要在当前伴侣下确认本次约定");
    }
    basis = request.basis_summary.trim();
    const name = state.sessions.find(item => item.id === session)?.name;
    if (!window.confirm("确认让「" + name + "」按这次约定主动联系你？\n" + basis +
        "\n由 " + active.id + " 安排，届时按已授权的模型和工具执行，可能产生费用。")) throw new Error("已取消约定");
  }
  return invokeCommand(active.id + "." + request.command, request.arguments, session,
    request.message_id ?? active.imageMessage ?? state.selectedMessage, basis);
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
  closeImages();
  byId("message").focus();
  return ref;
}

function insertDraftText(active, request, session) {
  if (!active.requires.includes("draft_insert") || active.imageMode !== "picker" ||
      !imageDialog.matches(":popover-open") || !session || active.pickerSession !== session ||
      state.chat?.session !== session || request.session_id !== session) {
    throw new Error("请从当前聊天的选择器插入文字");
  }
  const input = byId("message");
  if (typeof request.text !== "string" || !request.text.length || input.disabled || input.readOnly) {
    throw new Error("无法插入这段文字");
  }
  input.setRangeText(request.text, input.selectionStart, input.selectionEnd, "end");
  setDraft(session, input.value);
  input.focus({preventScroll: true});
  return {inserted: true};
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
    const protocol = plan.effective_protocol ? `\n接口 ${protocolName(plan.effective_protocol)}` : "";
    const reasoning = plan.reasoning ? `\n${reasoningText(plan.reasoning)}` : "";
    const outputNote = /^qwen/i.test(plan.model) ? "\n部分千问型号仅限制可见回答，思考 Token 可能另计。" : "";
    const message = `${purpose}\n模型 ${plan.model}${protocol}${reasoning}\n${plan.base_url}\n输入「${plan.text}」\n最多 ${plan.max_calls} 次调用，输出上限 ${plan.max_output_tokens} Token${outputNote}\n预计费用 ${fee}`;
    if (!window.confirm(message)) return { cancelled: true };
    return api("/model-config/test", { method: "POST", source, operationId,
      body: { model_id: plan.model_id, revision: plan.revision, confirmed: true } });
  }
  throw new Error("未知的模型配置操作");
}

async function eventTurnRequest(active, request, session) {
  if (!active.requires.includes("event_turn") || !session || session !== request.session_id) {
    throw new Error("请在当前伴侣下管理已登记的联系任务");
  }
  const path = sessionPath(session) + "/event-turns/" + encodeURIComponent(active.id);
  const source = "plugin." + active.id + ".event_turn";
  const role = byId("role").value || "native";
  const body = {action: request.action, jobs: request.jobs ?? [], tools: request.tools ?? null,
    limits: request.limits ?? {}, role};
  if (body.action === "enable") {
    body.resident = true;
    const plan = await api(path, {method: "POST", source, body: {...body, action: "preview"}});
    if (state.frame !== active || state.session !== session || byId("role").value !== role) {
      throw new Error("伴侣或角色已切换，请重新预览");
    }
    const name = state.sessions.find(item => item.id === session)?.name;
    const {model, policy, jobs, tools, external, limits} = plan.scope;
    const purposes = Object.values(jobs).map(item => item.title + (item.basis === "user_action" ? "（仅已确认的约定）" : "（持续授权）"));
    const services = [model.base_url || "模型提供方未声明地址", ...new Set(Object.values(external).flat())];
    const {steps, model: tokens} = plan.preview.limits;
    const summary = [
      "允许「" + name + "」主动联系你？",
      active.id + " · " + purposes.join("、"),
      "角色 " + role + " · 预设 " + (policy?.option || policy?.policy || "基础聊天"),
      "模型 " + model.name + " · 每轮最多 " + steps.max + " 步，单次输出上限 " + (tokens.max_output_tokens ?? "未知") + " Token",
      "工具 " + (tools.join("、") || "无"),
      "会将聊天上下文、选中材料及工具所需内容发送给 " + services.join("、"),
      "每项任务的每日上限　尝试 " + (limits.attempts ?? "不限") + "　联系 " + (limits.contacts ?? "不限") + "　媒体 " + (limits.media ?? "不限"),
      "费用未知，可能多次调用并计费。即使保持安静也可能更新预设变量并产生费用。",
      "在桌面上同时开启关窗留在托盘。隐藏后本实例的其他已授权任务也继续运行，彻底退出才会停止。",
    ];
    if (!window.confirm(summary.join("\n"))) throw new Error("已取消授权");
    Object.assign(body, {revision: plan.revision, confirmed: true, resident: true});
  }
  const result = await api(path, {method: "POST", body, source});
  if (state.frame !== active || state.session !== session) throw new Error("伴侣已切换，请刷新对应伴侣的授权状态");
  if (result.preview && !active.requires.includes("turn_preview")) {
    result.preview = {limits: result.preview.limits};
  }
  return result;
}

const pageRequests = {
  "harness:event-turn": {handle: eventTurnRequest},
  ...runtimeRequests(api),
  "harness:command": {handle: commandRequest},
  "harness:draft": {handle: draftRequest},
  "harness:draft-insert": {handle: insertDraftText},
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
    if (panel === "chat-options" && state.chat?.policyReadFailed) runWithErrorFeedback(refreshTurnPolicy);
    if (trigger === "switch-session") byId("sessions").querySelector('[aria-pressed="true"]')?.focus();
  });
}
byId("chat-tab").addEventListener("click", () => runWithErrorFeedback(goBack));
byId("plugins-tab").addEventListener("click", () => runWithErrorFeedback(plugins));
const avatars = setupAvatars({api, state, initial});
const appearance = setupAppearance({api, state, avatars, initial, feedback});
const distribution = setupDistribution({api, state, appearance, feedback, pluginFeedback, refreshPlugins, operationKey});
const tray = setupTray({api, state, feedback, runWithErrorFeedback, recording, refreshSessions, chat, checkTimeline});
const loadSettings = setupSettings({api, feedback, runWithErrorFeedback, loadAbout: distribution.loadAbout, applyPacing: settings => {
  state.pacing = settings;
  const changed = state.extensions.split_chat_lines !== settings.split_lines ||
    state.extensions.timeline_gap_minutes !== settings.timeline_gap_minutes;
  state.extensions.split_chat_lines = settings.split_lines;
  state.extensions.timeline_gap_minutes = settings.timeline_gap_minutes;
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
    replyPacing.delete(session.id);
    tray.forget(session.id);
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
        const pacing = state.pacing;
        const confirmed = new Promise(resolve => { item.confirm = resolve; });
        const submit = async () => (item.request > 0 && await confirmSaved(item)) || api(endpoint, {
          method: "POST", source: "native_desktop.send", operationId: item.operation, requestNumber: ++item.request,
          body: { text: item.text, ...draftAttachment(item.image), role: item.role, reply_to_message_id: item.quote?.id, [item.interactive ? "expect_interactive" : "expect_basic"]: true },
        });
        const result = await Promise.race([submit(), confirmed]);
        rememberPacing(session, item.interactive ? result.reply_operation_id : item.operation, pacing);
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
  displayBubbles(chat, true);
  closeImages();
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
  const operation = chat?.reply?.reply_operation_id;
  if (!operation) return;
  await api("/operations/" + operation + "/cancel", {
    method: "POST", source: "native_desktop.stop_reply",
  });
  finishStoppedReply(chat, operation);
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
    if (!window.confirm(`上次已发 ${items} 条，费用 ${cost}。继续回复会用当前模型重新请求，消耗额度，模型和生成工具可能收费。`)) return;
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
  if (item && !needsFirstModel(state.chat?.model)) visitPage(item);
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
    await showPluginChange(result.id, "插件包已保存 · " + result.id + " " + result.version +
      "。彻底退出并重新打开桌面后生效，启用状态见插件列表。", result.operation_id);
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
  const pacing = api("/settings/chat-pacing").then(({settings}) => {
    state.pacing ??= settings;
  }).catch(error => feedback("暂时无法读取打字速度，换行气泡将一起显示。" + error.message, true, error.operationId));
  await Promise.all([appearance.load(), refreshSessions(), pacing]);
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
  if (!document.body.inert) await tray.start();
});

const path = "/settings/appearance";
const builtin = "/native/ui/starfield.jpg";
const el = id => document.getElementById(id);
const swatches = [
  ["雾蓝", "#6699ed"], ["藤紫", "#a88cee"], ["樱粉", "#ee91ab"], ["薄荷", "#5cc4a5"], ["杏橙", "#f6ae76"],
];

function base64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("无法读取图片，请重新选择。"));
    reader.readAsDataURL(file);
  });
}

async function preview(file) {
  const bitmap = await createImageBitmap(file);
  try {
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/webp", .9);
  } finally {
    bitmap.close();
  }
}

// 每个预览独立跟踪目标，旧请求即使迟到也不能替换当前伴侣的背景。
const targets = new WeakMap();
function paint(element, urls) {
  const previous = targets.get(element);
  if (previous && previous.length === urls.length && urls.every((url, i) => url === previous[i])) return;
  targets.set(element, urls);
  element.style.removeProperty("--wallpaper");
  function use(index) {
    if (targets.get(element) !== urls) return;
    const url = urls[index] ?? builtin;
    element.style.setProperty("--wallpaper", 'url("' + url + '")');
    if (url === builtin || url.startsWith("data:")) return;
    const image = new Image();
    image.onerror = () => use(index + 1);
    image.src = url;
  }
  use(0);
}

export function setupAppearance({api, state, avatars, initial, feedback}) {
  const form = el("settings-appearance");
  const status = el("appearance-status");
  const reload = el("appearance-reload");
  const save = el("appearance-save");
  const cancel = el("appearance-cancel");
  const color = el("accent-custom");
  const themes = form.querySelectorAll("[data-theme-id]");
  let saved, draft, saving, loading, conflict = false;
  let generation = 0;

  async function context() {
    // 保存或重读时立刻打开插件，等配色确定后只发送一次完整上下文。
    if (loading) await loading.catch(() => null);
    if (saving) await saving;
    const {theme, accent} = saved ?? {theme: "starfield", accent: null};
    return {theme: document.documentElement.dataset.mode, appearance: {theme, accent}};
  }

  function background(owner) {
    if (draft && Object.hasOwn(draft.changes, owner)) return draft.changes[owner]?.url;
    const version = saved.backgrounds[owner];
    if (version) return "/native" + path + "/background/" + owner + "?v=" + version;
  }

  function show() {
    if (!saved) return;
    const value = draft ?? saved;
    window.HarnessTheme.apply(value);
    const style = document.body.style;
    style.setProperty("--wall-opacity", (100 - value.transparency) / 100);
    style.setProperty("--wall-blur", value.blur + "px");
    const global = background("global");
    const local = state.view === "chat" && state.session && background(state.session);
    paint(document.body, [local, global].filter(Boolean));
  }

  function controls() {
    const busy = !!loading || !!saving || !!draft?.pending;
    form.querySelector("fieldset").disabled = busy || !draft;
    save.disabled = busy || !draft || conflict;
    cancel.disabled = loading || saving || !saved;
    reload.hidden = !conflict && !!saved;
    reload.disabled = busy;
  }

  function render() {
    controls();
    if (!draft) return;
    show();
    for (const button of themes) {
      button.setAttribute("aria-pressed", String(button.dataset.themeId === draft.theme));
    }
    color.value = draft.accent ?? getComputedStyle(document.documentElement).getPropertyValue("--theme-fill").trim();
    el("accent-reset").setAttribute("aria-pressed", String(!draft.accent));
    for (const button of el("accent-swatches").children) {
      button.setAttribute("aria-pressed", String(button.dataset.accent === draft.accent));
    }
    for (const key of ["transparency", "blur"]) {
      const input = el("appearance-" + key);
      input.value = draft[key];
      input.nextElementSibling.value = draft[key] + (key === "blur" ? " px" : "%");
    }
    const global = background("global");
    paint(el("preview-global"), global ? [global] : []);
    el("reset-global").disabled = !global;
    el("companion-background").hidden = !draft.session;
    const local = draft.session && background(draft.session);
    el("reset-session").disabled = !local;
    el("choose-session").textContent = local ? "更换图片" : "单独换图";
    el("preview-session").hidden = !local;
    paint(el("preview-session"), local ? [local, global].filter(Boolean) : []);
  }

  function close() {
    draft = null;
    for (const key of ["global", "session"]) paint(el("preview-" + key), []);
    show();
  }

  function open() {
    if (!saved || saving || loading) return controls();
    const current = state.sessions.find(s => s.id === state.session);
    if (current) {
      el("wall-name").textContent = current.name + "的聊天背景";
      avatars.paint(el("appearance-avatar"), current.id, initial(current.name));
    }
    const {theme, accent, transparency, blur, revision} = saved;
    draft = {theme, accent, transparency, blur, revision, session: current?.id, changes: {}};
    if (!conflict) status.textContent = "";
    render();
  }

  async function load() {
    const request = ++generation;
    loading = api(path);
    controls();
    try {
      const value = await loading;
      if (request !== generation) return;
      if (!saved || value.revision >= saved.revision) saved = value;
      conflict = false;
      show();
    } catch {
      if (request !== generation) return;
      conflict = true;
      status.textContent = "外观读取失败，请重新载入。";
    } finally {
      if (request === generation) {
        loading = null;
        if (state.view === "settings" && !conflict) open();
        else controls();
      }
    }
  }

  function change(values) {
    if (!draft) return;
    if (!conflict) status.textContent = "";
    Object.assign(draft, values);
    render();
  }

  for (const button of themes) button.onclick = () => change({theme: button.dataset.themeId});
  for (const [name, accent] of swatches) {
    const button = document.createElement("button");
    button.type = "button";
    button.title = name;
    button.setAttribute("aria-label", name);
    button.dataset.accent = accent;
    button.style.backgroundColor = accent;
    button.onclick = () => change({accent});
    el("accent-swatches").append(button);
  }
  color.oninput = () => change({accent: color.value});
  el("accent-reset").onclick = () => change({accent: null});
  for (const key of ["transparency", "blur"]) {
    el("appearance-" + key).oninput = event => change({[key]: event.target.valueAsNumber});
  }

  for (const key of ["global", "session"]) {
    const input = el("background-" + key);
    const owner = () => key === "global" ? key : draft.session;
    el("choose-" + key).onclick = () => input.click();
    el("reset-" + key).onclick = () => {
      draft.changes[owner()] = null;
      change({});
    };
    input.onchange = async () => {
      const file = input.files[0];
      input.value = "";
      if (!file || !draft) return;
      const current = draft;
      current.pending = true;
      controls();
      try {
        if (file.size > state.extensions.photo_max_bytes) {
          status.textContent = "图片超过 8 MiB，请选择较小的图片。";
          return;
        }
        const url = await preview(file);
        if (draft !== current) return;
        current.changes[owner()] = {file, url};
        if (!conflict) status.textContent = "";
      } catch {
        if (draft === current) status.textContent = "无法预览，请选择有效的 PNG、JPEG、WebP 或 GIF 图片。";
      } finally {
        current.pending = false;
        if (draft === current) render();
      }
    };
  }

  async function submit(body) {
    const operationId = crypto.randomUUID();
    try {
      return await api(path, {method: "PUT", body, operationId, source: "native_desktop.appearance"});
    } catch (error) {
      if (error.httpStatus && error.httpStatus < 500) throw error;
      const operation = await api("/operations/" + operationId + "/state").catch(() => null);
      const current = await api(path).catch(() => null);
      if (operation?.status === "completed" && operation.result.revision === current?.revision) return current;
      if (current?.revision === body.revision && operation?.status === "failed") throw error;
      conflict = true;
      throw new Error("保存结果尚未确认，请重新载入外观。");
    }
  }

  async function persist() {
    status.textContent = "正在保存…";
    const {changes, revision, theme, accent, blur, transparency} = draft;
    try {
      const backgrounds = {};
      for (const [owner, image] of Object.entries(changes)) {
        backgrounds[owner] = image ? await base64(image.file) : null;
      }
      const value = await submit({revision, theme, accent, blur, transparency, backgrounds});
      if (value.revision >= saved.revision) saved = value;
      conflict = false;
      close();
      return "外观已保存。";
    } catch (error) {
      if (error.httpStatus === 409 || error.httpStatus === 404) conflict = true;
      if (state.view !== "settings" || form.hidden) {
        feedback("外观未能确认保存 · " + error.message, true, error.operationId);
      }
      return error.message;
    }
  }

  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    saving = persist();
    controls();
    const message = await saving;
    saving = null;
    if (!draft && state.view === "settings") open();
    status.textContent = message;
    controls();
  };
  cancel.onclick = open;
  reload.onclick = load;
  return {load, show, open, close, context};
}

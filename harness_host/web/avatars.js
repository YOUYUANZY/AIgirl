// 头像按实例或伴侣保存。只有确认保存才把原图交给本机宿主。
export function setupAvatars({api, state, initial}) {
  const el = id => document.getElementById(id);
  const path = "/settings/avatars";
  const file = el("avatar-file");
  const dialog = el("avatar-dialog");
  const preview = el("avatar-preview");
  const error = el("avatar-error");
  const cancel = el("cancel-avatar");
  const save = el("save-avatar");
  const notice = el("avatar-notice");
  const reload = el("reload-avatars");
  let versions = {};
  let selected, draft, busy = false, loaded = false;

  function paint(node, owner, letter) {
    node.dataset.owner = owner;
    node.dataset.initial = letter;
    node.replaceChildren();
    if (!versions[owner]) return;
    const img = new Image();
    img.alt = "";
    img.onerror = () => img.remove();
    img.src = "/native" + path + "/" + owner + "?v=" + versions[owner];
    node.append(img);
  }

  function icon(owner, letter) {
    const node = document.createElement("span");
    node.className = "avatar";
    node.setAttribute("aria-hidden", "true");
    paint(node, owner, letter);
    return node;
  }

  function editor(owner, name, compact = false) {
    const row = document.createElement("div");
    row.className = "avatar-row";
    const label = document.createElement("span");
    label.className = "avatar-label";
    label.textContent = compact ? "伴侣头像" : name;
    if (owner === "user" || (!compact && owner === state.session)) {
      const info = document.createElement(owner === "user" ? "small" : "em");
      info.textContent = owner === "user" ? "所有对话共用" : "当前聊天";
      label.append(info);
    }
    row.append(icon(owner, initial(name)), label);
    const action = (text, style, handler) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = style;
      button.textContent = text;
      button.setAttribute("aria-label", name + " · " + text);
      button.onclick = handler;
      button.disabled = !loaded || busy;
      row.append(button);
    };
    if (versions[owner]) action("恢复默认", "avatar-reset", () => {
      if (window.confirm("恢复「" + name + "」的默认头像？已保存的自定义头像将移除。")) {
        void update({owner, name, photo: null});
      }
    });
    action(versions[owner] ? "更换头像" : "选择头像", "avatar-choose", () => {
      selected = {owner, name};
      file.value = "";
      file.click();
    });
    return row;
  }

  function renderEditors() {
    el("my-avatar").replaceChildren(editor("user", "我"));
    const list = el("companion-avatars");
    list.replaceChildren(...state.sessions.map(s => editor(s.id, s.name)));
    if (!state.sessions.length) list.textContent = "新建伴侣后可以在这里设置头像。";
    const active = state.sessions.find(s => s.id === state.session);
    el("companion-avatar").replaceChildren(...(active ? [editor(active.id, active.name, true)] : []));
  }

  function repaint(owner) {
    for (const item of document.querySelectorAll(".avatar[data-owner]")) {
      if (owner && owner !== item.dataset.owner) continue;
      paint(item, item.dataset.owner, item.dataset.initial);
    }
  }

  async function load() {
    reload.hidden = true;
    notice.textContent = "";
    try {
      versions = (await api(path)).versions;
      loaded = true;
      repaint();
    } catch {
      loaded = false;
      notice.textContent = "无法读取头像，请重新读取。";
      reload.hidden = false;
    }
    renderEditors();
  }
  reload.onclick = load;

  function readPhoto(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(new Error("无法读取图片"));
      reader.readAsDataURL(blob);
    });
  }

  file.onchange = async () => {
    const image = file.files[0];
    if (!image || !selected) return;
    const current = {...selected};
    draft = current;
    cancel.textContent = "取消";
    el("avatar-title").textContent = "更换「" + current.name + "」的头像";
    error.textContent = "";
    save.disabled = true;
    preview.hidden = true;
    dialog.showModal();
    if (image.size > state.extensions.photo_max_bytes) {
      error.textContent = "图片超过 " + state.extensions.photo_max_bytes / 1048576 + " MiB";
      return;
    }
    try {
      // ImageBitmap 固定第一帧，画布和宿主都按校正后的方向居中方裁。
      const bitmap = await createImageBitmap(image, {imageOrientation: "from-image"});
      try {
        if (draft !== current) return;
        const {width, height} = bitmap;
        const side = Math.min(width, height);
        const ctx = preview.getContext("2d");
        ctx.clearRect(0, 0, preview.width, preview.height);
        ctx.drawImage(bitmap, (width - side) / 2, (height - side) / 2, side, side, 0, 0, preview.width, preview.height);
        preview.hidden = false;
      } finally {
        bitmap.close();
      }
      current.photo = await readPhoto(image);
      if (draft === current) save.disabled = false;
    } catch {
      if (draft === current) error.textContent = "无法读取图片，请选择 PNG、JPEG、WebP 或 GIF。";
    }
  };
  dialog.onclose = () => {
    draft = null;
    file.value = "";
    preview.getContext("2d").clearRect(0, 0, preview.width, preview.height);
  };
  cancel.onclick = () => dialog.close();
  save.onclick = () => update(draft);

  async function update(change) {
    if (busy || !change) return;
    const {owner, photo} = change;
    const operationId = crypto.randomUUID();
    busy = true;
    cancel.textContent = "关闭";
    save.disabled = true;
    error.textContent = "";
    notice.textContent = "";
    const options = el("chat-options");
    for (const button of document.querySelectorAll(".avatar-row button")) button.disabled = true;
    const report = text => {
      notice.textContent = text;
      if (options.open && owner === state.session) el("option-feedback").textContent = text;
    };
    try {
      let result;
      try {
        result = await api(path + "/" + owner, {method: "PUT", source: "native_desktop.avatar",
          operationId, body: {photo}});
      } catch (problem) {
        if (problem.httpStatus && problem.httpStatus < 500) throw problem;
        const status = await api("/operations/" + operationId + "/state").catch(() => null);
        await load();
        if (!loaded || !status || status.status === "pending") {
          loaded = false;
          reload.hidden = false;
          notice.textContent = "保存结果尚未确认，请在设置中重新读取头像。";
          throw new Error(notice.textContent);
        }
        if (status.status !== "completed" || status.result.version !== (versions[owner] ?? null)) throw problem;
        result = status.result;
      }
      if (owner !== "user" && !state.sessions.some(s => s.id === owner)) return;
      if (result.version) versions[owner] = result.version;
      else delete versions[owner];
      repaint(owner);
      if (draft === change) dialog.close();
      report(photo ? "头像已保存。" : "已恢复默认头像。");
    } catch (problem) {
      if (draft === change) error.textContent = problem.message;
      else report(problem.message);
    } finally {
      busy = false;
      if (draft === change) {
        save.disabled = !loaded;
        cancel.textContent = loaded ? "取消" : "关闭";
      }
      renderEditors();
    }
  }
  return {load, icon, paint, renderEditors};
}

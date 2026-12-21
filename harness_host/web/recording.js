export function setupRecording({ session, providers, maxBytes, submit, setPermission, accept, feedback }) {
  const controls = document.getElementById("recording-controls");
  const button = document.getElementById("record");
  const cancel = document.getElementById("cancel-recording");
  const provider = document.getElementById("transcriber");
  const destination = document.getElementById("recording-destination");
  const description = document.getElementById("recording-provider");
  const revoke = document.getElementById("ask-each-recording");
  const confirmation = document.getElementById("transcription-confirm");
  const mime = "audio/webm;codecs=opus";
  let active = null;
  let configured = [];
  let local = "";
  let saving = false;

  function selected() {
    return configured.find(item => item.id === provider.value);
  }

  function refresh() {
    const available = providers();
    if (available !== configured) {
      configured = available;
      provider.replaceChildren(...available.map(item => new Option(
        item.upload_target ? item.title + "（上传录音，可能收费）" : item.title, item.id)));
      local = available.find(item => !item.upload_target)?.id ?? "";
      if (!local) provider.prepend(new Option("选择转写服务", ""));
      provider.value = local;
    }
    const item = selected();
    controls.hidden = !session() || !available.length;
    provider.hidden = Boolean(local) && available.length < 2;
    provider.disabled = Boolean(active) || saving;
    destination.hidden = !item?.upload_target;
    if (item?.upload_target) {
      description.textContent = item.title + " · 上传录音和转写设置，可能收费 · " + (item.upload_allowed ? "始终允许" : "每次询问");
      description.title = item.upload_target;
    }
    revoke.hidden = !item?.upload_allowed;
    revoke.disabled = Boolean(active) || saving;
    button.disabled = !item || saving || Boolean(active && active.phase !== "recording");
    const label = ({ opening: "正在打开麦克风", recording: "停止录音",
      stopping: "正在停止", confirming: "等待确认", saving: "保存授权中", submitting: "正在转写" })[active?.phase] ?? "录音";
    button.classList.toggle("icon-only", !active);
    button.textContent = active ? label : "";
    button.title = label;
    button.setAttribute("aria-label", label);
    cancel.hidden = !active || !["opening", "recording"].includes(active.phase);
  }

  provider.addEventListener("change", () => {
    if (selected() && !selected().upload_target) local = provider.value;
    refresh();
  });

  async function changePermission(item, allowed) {
    saving = true;
    refresh();
    try {
      const result = await setPermission(item, allowed);
      item.upload_allowed = result.upload_allowed;
      return result;
    } finally {
      saving = false;
      refresh();
    }
  }

  revoke.addEventListener("click", async () => {
    try {
      const result = await changePermission(selected(), false);
      feedback("下次向此服务上传录音前会再次询问", false, result.operation_id);
    } catch (error) {
      feedback(error.message, true, error.operationId);
    }
  });

  function release(current) {
    window.clearTimeout(current.timer);
    for (const track of current.stream?.getTracks() ?? []) track.stop();
  }

  function reset() {
    active = null;
    const item = selected();
    if (item?.upload_target && !item.upload_allowed) provider.value = local;
    refresh();
  }

  function discard() {
    if (active?.phase === "submitting") return;
    const current = active;
    if (confirmation.open) confirmation.close();
    reset();
    if (!current) return;
    if (current.recorder?.state === "recording") current.recorder.stop();
    release(current);
  }

  function finish(current) {
    if (current !== active || current.phase !== "recording") return;
    current.phase = "stopping";
    current.recorder.stop();
    release(current);
    refresh();
  }

  function ready(current) {
    if (current !== active) return;
    if (!current.bytes) {
      discard();
      feedback("录音为空，请重新录音", true);
      return;
    }
    const item = current.provider;
    if (item.upload_target && !item.upload_allowed) {
      current.phase = "confirming";
      document.getElementById("upload-service").textContent = item.title + " · " + item.upload_target;
      refresh();
      confirmation.showModal();
      return;
    }
    void upload(current);
  }

  async function upload(current, choice) {
    if (confirmation.open) confirmation.close();
    try {
      if (choice === "always") {
        current.phase = "saving";
        await changePermission(current.provider, true);
        if (active !== current) return;
      }
      current.phase = "submitting";
      refresh();
      const response = await submit(current.session, current.provider, new Blob(current.chunks, { type: mime }), choice === "once");
      accept(current.session, response);
    } catch (error) {
      if (["transcription_target_changed", "transcription_confirmation_required"].includes(error.code)) {
        current.provider.upload_allowed = false;
      }
      feedback(error.message, true, error.operationId);
    } finally {
      if (active === current) reset();
    }
  }

  confirmation.addEventListener("cancel", discard);
  document.getElementById("cancel-upload").addEventListener("click", discard);
  for (const choice of ["once", "always"]) {
    document.getElementById("allow-" + choice).addEventListener("click", () => {
      if (active?.phase === "confirming") void upload(active, choice);
    });
  }

  button.addEventListener("click", async () => {
    if (active) {
      finish(active);
      return;
    }
    if (!session() || !provider.value) return;
    if (!navigator.mediaDevices?.getUserMedia || !globalThis.MediaRecorder?.isTypeSupported(mime)) {
      feedback("当前窗口无法录制 WebM 音频", true);
      return;
    }
    const current = { session: session(), provider: selected(), phase: "opening", chunks: [], bytes: 0 };
    active = current;
    refresh();
    try {
      current.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (current !== active) {
        release(current);
        return;
      }
      current.recorder = new MediaRecorder(current.stream, { mimeType: mime });
      current.recorder.addEventListener("dataavailable", ({ data }) => {
        if (current !== active || !data.size) return;
        current.bytes += data.size;
        if (current.bytes > maxBytes()) {
          release(current);
          reset();
          feedback("录音超过大小上限，请缩短后重试", true);
        } else {
          current.chunks.push(data);
        }
      });
      current.recorder.addEventListener("error", () => {
        if (current !== active) return;
        release(current);
        reset();
        feedback("录音中断，请检查麦克风", true);
      });
      current.recorder.addEventListener("stop", () => {
        release(current);
        if (current.phase === "stopping") ready(current);
        else if (current === active) {
          discard();
          feedback("麦克风已断开", true);
        }
      });
      current.recorder.start(500);
      current.phase = "recording";
      current.timer = window.setTimeout(() => finish(current), 59900);
      refresh();
    } catch (error) {
      if (current !== active) return;
      discard();
      feedback(error.name === "NotAllowedError" ? "麦克风权限未授予" : "无法启动麦克风", true);
    }
  });

  cancel.addEventListener("click", discard);
  window.addEventListener("pagehide", discard);
  return { refresh, discard };
}

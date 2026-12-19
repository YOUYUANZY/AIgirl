export function setupRecording({ session, providers, maxBytes, submit, accept, feedback }) {
  const controls = document.getElementById("recording-controls");
  const button = document.getElementById("record");
  const cancel = document.getElementById("cancel-recording");
  const provider = document.getElementById("transcriber");
  const mime = "audio/webm;codecs=opus";
  let active = null;
  let configured = [];

  function refresh() {
    const available = providers();
    if (available !== configured) {
      configured = available;
      provider.replaceChildren(...available.map(item => new Option(item.title, item.id)));
    }
    controls.hidden = !session() || !available.length;
    provider.hidden = available.length < 2;
    provider.disabled = Boolean(active);
    button.disabled = Boolean(active && active.phase !== "recording");
    const label = ({ opening: "正在打开麦克风", recording: "停止录音",
      submitting: "正在转写" })[active?.phase] ?? "录音";
    button.classList.toggle("icon-only", !active);
    button.textContent = active ? label : "";
    button.title = label;
    button.setAttribute("aria-label", label);
    cancel.hidden = !active || active.phase === "submitting";
  }

  function release(current) {
    window.clearTimeout(current.timer);
    for (const track of current.stream?.getTracks() ?? []) track.stop();
  }

  function discard() {
    if (!active || active.phase === "submitting") return;
    const current = active;
    active = null;
    if (current.recorder?.state === "recording") current.recorder.stop();
    release(current);
    refresh();
  }

  function finish(current) {
    if (current !== active || current.phase !== "recording") return;
    current.phase = "submitting";
    current.recorder.stop();
    release(current);
    refresh();
  }

  async function upload(current) {
    if (current !== active) return;
    try {
      if (!current.bytes) throw new Error("录音为空，请重新录音");
      const response = await submit(current.session, current.provider, new Blob(current.chunks, { type: mime }));
      accept(current.session, response);
    } catch (error) {
      feedback(error.message, true, error.operationId);
    } finally {
      active = null;
      refresh();
    }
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
    const current = { session: session(), provider: provider.value, phase: "opening", chunks: [], bytes: 0 };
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
          active = null;
          refresh();
          feedback("录音超过大小上限，请缩短后重试", true);
        } else {
          current.chunks.push(data);
        }
      });
      current.recorder.addEventListener("error", () => {
        if (current !== active) return;
        release(current);
        active = null;
        refresh();
        feedback("录音中断，请检查麦克风", true);
      });
      current.recorder.addEventListener("stop", () => {
        release(current);
        if (current.phase === "submitting") void upload(current);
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

/* Optional client for sandboxed plugin pages. Host capability checks remain in the parent. */
globalThis.HarnessPage = (() => {
  const pending = new Map();
  let sequence = 0;
  function finish(id) {
    const item = pending.get(id);
    if (item) {
      pending.delete(id);
      clearTimeout(item.timer);
    }
    return item;
  }
  window.addEventListener("message", ({source, data}) => {
    if (source !== parent || !data) return;
    const item = pending.get(data.request_id);
    if (!item || data.type !== item.response) return;
    finish(data.request_id);
    if (data.error) item.reject(Object.assign(new Error(data.error), {code: data.code}));
    else item.resolve(data.data);
  });
  window.addEventListener("pagehide", () => {
    for (const id of pending.keys()) finish(id).reject(new Error("插件页面已关闭"));
  });
  function request(type, payload = {}, {response = type + "-result", timeout = 10000, onWaiting} = {}) {
    const id = String(++sequence);
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (onWaiting) { onWaiting(); return; }
        finish(id);
        const detail = payload.operation_id ? "操作结果待确认，请查看运行日志 " + payload.operation_id : "请刷新后查看";
        reject(Object.assign(new Error("等待宿主响应超时，" + detail), {code: "page_request_timeout"}));
      }, timeout);
      pending.set(id, {resolve, reject, response, timer});
      parent.postMessage({...payload, type, request_id: id}, "*");
    });
  }
  return {request};
})();

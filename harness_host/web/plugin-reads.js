/** 插件页面的运行记录查询。只向各个接口传递它们支持的字段。 */
export function queryParams(request, fields) {
  const query = new URLSearchParams();
  for (const key of fields) {
    if (request[key] != null) query.set(key, request[key]);
  }
  return query;
}

function logQuery(active, request, session) {
  const query = queryParams(request, ["operation_id", "session_id"]);
  if (!active.requires.includes("operation_read")) {
    if (!session) throw new Error("请先选择伴侣");
    if (request.session_id != null && request.session_id !== session) throw new Error("查询超出当前伴侣范围");
    query.set("session_id", session);
  }
  return query;
}

function listLogs(active, request, session) {
  const query = logQuery(active, request, session);
  const filters = queryParams(request, ["kind", "event_type", "emitter", "owner", "level",
    "min_level", "at_from", "at_to", "after_ordinal", "limit"]);
  for (const [key, value] of filters) query.set(key === "event_type" ? "type" : key, value);
  if (request.tag != null && !Array.isArray(request.tag)) throw new Error("标签筛选须使用数组");
  for (const tag of request.tag ?? []) query.append("tag", tag);
  return "/logs?" + query;
}

function getLog(active, request, session) {
  const query = logQuery(active, request, session);
  if (!Number.isSafeInteger(request.ordinal) || request.ordinal < 1) throw new Error("日志序号格式无效");
  return "/logs/" + request.ordinal + "?" + query;
}

function sessionQuery(active, request, session, toolCalls) {
  const query = queryParams(request, ["operation_id", "session_id", "limit", toolCalls ? "before" : "after_ordinal"]);
  if (toolCalls && request.view === "stored") query.set("view", "stored");
  // 跨伴侣读取仍需明确工具调用所属的操作或伴侣。
  const needsTarget = toolCalls && !query.has("operation_id") && !query.has("session_id");
  if (needsTarget || !active.requires.includes("operation_read")) {
    if (!session) throw new Error("请先选择伴侣");
    query.set("session_id", session);
  }
  return query;
}

function operationPath(request) {
  if (typeof request.operation_id !== "string" || !/^[a-fA-F0-9-]{32,36}$/.test(request.operation_id)) {
    throw new Error("操作编号格式无效");
  }
  return "/operations/" + request.operation_id;
}

const filters = ["session_id", "started_from", "started_to", "before", "limit"];

export function runtimeRequests(api) {
  function globalRead(read) {
    return (active, request) => {
      if (!active.requires.includes("operation_read")) throw new Error("插件未声明操作记录读取能力");
      return read(request);
    };
  }

  return {
    "harness:logs": {handle: (...args) => api(listLogs(...args))},
    "harness:log": {handle: (...args) => api(getLog(...args))},
    "harness:log-tags": {handle: (...args) => api("/logs/tags?" + logQuery(...args))},
    "harness:events": {handle: (active, request, session) =>
      api("/events?" + sessionQuery(active, request, session, false))},
    "harness:tool-calls": {handle: (active, request, session) =>
      api("/tool-calls?" + sessionQuery(active, request, session, true))},
    "harness:operations": {
      response: "harness:operation-result",
      handle: globalRead(request => api("/operations?" + queryParams(request, [...filters, "status", "view"]),
        {withCursor: true})),
    },
    "harness:operation": {handle: globalRead(request =>
      api(operationPath(request) + (request.view === "summary" ? "?view=summary" : "")))},
    "harness:call": {handle: globalRead(request =>
      api(operationPath(request) + "/call?" + queryParams(request, ["owner", "call_id"])))},
    "harness:usage": {handle: globalRead(request =>
      api("/usage?" + queryParams(request, [...filters, "model", "owner", "include_summary"])))},
  };
}

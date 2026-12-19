"use strict";
const $ = id => document.getElementById(id);
const pending = new Map();
let session, role, scope = "global", catalog, selected, draft, projection;
let generation = 0, saving = false, stale = false;
const target = () => ({session_id: session ?? null, scope, delivery: $("delivery").value || undefined});
const scopeTitle = key => ({provider:"提供方", global:"全局默认", session:$("session").textContent})[key];
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function request(action, fields = {}) {
  const request_id = crypto.randomUUID();
  return new Promise((resolve, reject) => {
    pending.set(request_id, {resolve, reject});
    parent.postMessage({type:"harness:tool-config", request_id, action, ...target(), ...fields}, "*");
  });
}
function report(text = "") { $("notice").textContent = text; }
function guard(action) {
  return async () => {
    try { await action(); } catch (error) { report(error.message); }
  };
}
function own(row) { return row.overrides[scope] ?? {}; }
function changes() { return Object.values(draft?.edits ?? {}); }
function stash() {
  return request("draft-set", {draft:changes().length ? draft : null});
}
function edit(row, key, value) {
  const change = draft.edits[row.name] ??= {tool:row.name, set:{}, clear:[]};
  delete change.set[key];
  change.clear = change.clear.filter(k => k !== key);
  if (value === undefined && Object.hasOwn(own(row), key)) change.clear.push(key);
  if (value !== undefined && (value !== own(row)[key] || row.stale[scope]?.includes(key))) change.set[key] = value;
  if (!Object.keys(change.set).length && !change.clear.length) delete draft.edits[row.name];
  draft.operation = crypto.randomUUID();
  projection = null;
  generation++;
  void stash().catch(e => report(e.message));
  footer();
}
function valueAt(row, key) {
  const change = draft.edits[row.name];
  if (Object.hasOwn(change?.set ?? {},key)) return {value:change.set[key], source:scope};
  if (!change?.clear.includes(key) && Object.hasOwn(own(row),key) && !row.stale[scope]?.includes(key))
    return {value:own(row)[key], source:scope};
  if (scope === "session" && Object.hasOwn(row.overrides.global ?? {},key) && !row.stale.global?.includes(key))
    return {value:row.overrides.global[key], source:"global"};
  const fn = row.default?.function;
  const value = key === "enabled" ? true : key === "description" ? fn?.description : fn?.parameters?.properties[key.slice(6)]?.description;
  return {value,source:"provider"};
}
function footer() {
  const n = changes().length;
  $("actions").hidden = !n;
  const invalid = changes().some(c => Object.values(c.set).some(v => typeof v === "string" && !v.trim()));
  $("changes").textContent = invalid ? "请填写说明或恢复继承" : scopeTitle(scope) + " · " + n + " 项草稿";
  $("save").textContent = "保存 " + n + " 项";
  $("save").disabled = saving || stale || invalid;
  $("preview").disabled = saving || invalid;
  $("preview").textContent = stale ? "重新比对" : "预览变更";
}
function displayRow(row) { return projection?.tools.find(t => t.name === row.name) ?? row; }
function provider(row) {
  if (row.owner === "host") return "宿主";
  const p = catalog.providers.find(p => p.id === row.owner);
  if (!p) return row.owner + " · 已移除";
  return (p.title || row.owner) + (p.pending_restart ? " · 待重启" : !p.running_version ? " · 未运行" : "");
}
function drawRows() {
  const list = $("rows");
  list.replaceChildren();
  for (const row of catalog.tools) {
    const current = displayRow(row), mode = valueAt(row,"enabled");
    if (![row.name,row.title,provider(row)].join(" ").toLowerCase().includes($("search").value.trim().toLowerCase())) continue;
    if ($("filter").value === "off" && current.available || $("filter").value === "custom" && !Object.keys(own(row)).length && !draft.edits[row.name]) continue;
    const item = node("div",null,"tool-row" + (row.name === selected ? " selected" : ""));
    const pick = node("button",null,"pick");
    pick.setAttribute("aria-pressed",String(row.name === selected));
    const note = draft.edits[row.name] && !projection ? "有草稿" : current.reason || "可用";
    pick.append(node("strong",row.title),node("small",provider(row) + " · " + note));
    pick.onclick = () => { selected=row.name; $("app").dataset.detail="true"; render();
      if (matchMedia("(max-width:720px)").matches) $("back").focus(); };
    item.append(pick);
    if (row.editable.includes("enabled")) {
      const select = node("select",null,"mode");
      select.setAttribute("aria-label",row.title + "的开关");
      const inherited = scope === "session" ? row.overrides.global?.enabled ?? true : true;
      for (const [label,value] of [["继承 · " + (inherited ? "开" : "关"),"inherit"],["开启","on"],["关闭","off"]]) select.add(new Option(label,value));
      select.value = mode.source !== scope ? "inherit" : mode.value ? "on" : "off";
      select.onchange = guard(async () => {
        edit(row,"enabled",select.value === "inherit" ? undefined : select.value === "on");
        render();
        await project(false);
      });
      item.append(select);
    }
    list.append(item);
  }
  if (!list.children.length) list.append(node("p","没有匹配的工具","muted"));
}
function fieldEditor(row, key, title) {
  const block = node("div"), header = node("div",null,"field-head"), label = node("label",title);
  const input = node("textarea"), reset = node("button","恢复继承","quiet"), source = node("small");
  label.htmlFor=input.id="edit-" + key;
  const current=valueAt(row,key);
  input.value=current.value ?? "";
  input.rows=key === "description" ? 4 : 2;
  input.maxLength=8000;
  function updateSource() {
    const {source:from} = valueAt(row,key);
    const other = scope === "global" && Object.hasOwn(row.overrides.session ?? {},key);
    source.textContent="来源 · " + scopeTitle(from) + (other ? "　此伴侣使用单独设置" : "");
    reset.disabled=from !== scope;
  }
  input.oninput=() => { edit(row,key,input.value); updateSource(); drawRows(); updateSchema(row); };
  reset.onclick=() => { edit(row,key,undefined); render(); };
  updateSource();
  const expand = node("expand-field");
  expand.field = input;
  expand.setAttribute("label", title);
  expand.setAttribute("heading", row.title + " · " + title);
  const actions = node("div",null,"bar");
  actions.append(expand,reset);
  header.append(label,actions); block.append(header,input,source);
  return block;
}
function updateSchema(row) {
  const current = displayRow(row);
  $("schema").textContent = changes().length && !projection ? "点击「预览变更」查看草稿声明" :
    current.available ? JSON.stringify(current.wire,null,2) : current.reason;
}
function render() {
  drawRows();
  const row = catalog.tools.find(t => t.name === selected);
  $("editor").hidden = !row;
  footer();
  if (!row) return;
  $("title").textContent=row.title; $("name").textContent=row.name; $("owner").textContent=provider(row);
  const current = displayRow(row), meta = catalog.providers.find(p => p.id === row.owner);
  $("availability").textContent=[session ? $("session").textContent : "全局目录", current.reason || "可用",
    row.definition_mode === "factory" ? "登记值，执行时确认" : "", row.upstream_changed?.length ? "提供方定义已更新" : "",
    meta?.running_version ? "运行版本 " + meta.running_version : ""].filter(Boolean).join(" · ");
  const fields = $("fields");
  const expanded = fields.querySelector("details")?.open;
  fields.replaceChildren();
  if (row.editable.includes("description")) fields.append(fieldEditor(row,"description","模型工具描述"));
  const params = row.editable.filter(key => key.startsWith("param."));
  if (params.length) {
    const details=node("details");
    details.open=Boolean(expanded);
    details.append(node("summary","参数说明 · " + params.length));
    for (const key of params) details.append(fieldEditor(row,key,key.slice(6)));
    fields.append(details);
  }
  const obsolete = row.default ? row.stale[scope] ?? [] : Object.keys(own(row));
  for (const key of obsolete) {
    const button=node("button",draft.edits[row.name]?.clear.includes(key) ? "已列入清理" : "清除覆盖","quiet");
    button.disabled=draft.edits[row.name]?.clear.includes(key) ?? false;
    button.onclick=() => {edit(row,key,undefined);render();};
    const p=node("p",key+" · "+own(row)[key]+"　");p.append(button);fields.append(p);
  }
  $("original").textContent=row.default ? JSON.stringify(row.default,null,2) : "提供方当前未登记";
  updateSchema(row);
}
function conflict(base) {
  return base.catalog !== catalog.base.catalog || base.global !== catalog.base.global ||
    (scope === "session" && base.session !== catalog.base.session);
}
async function load(message = "") {
  const run = ++generation;
  $("app").inert=true;
  try {
    const [data, stored] = await Promise.all([request("catalog"),request("draft-read")]);
    if (run !== generation) return;
    catalog=data; projection=null;
    document.querySelector(".layout").inert = false;
    draft=stored ?? {base:data.base,operation:crypto.randomUUID(),edits:{}};
    stale=conflict(draft.base);
    if (!data.tools.some(t => t.name === selected)) selected=data.tools[0]?.name;
    for (const key of ["global","session"]) $(key).setAttribute("aria-pressed",String(scope === key));
    $("session").disabled=!session;
    report(stale ? "设置已更新，草稿已保留。请重新比对。" : message);
    render();
  } finally { if (run === generation) $("app").inert=false; }
}
async function project(open) {
  const run=generation;
  if (!changes().length || $("preview").disabled) return;
  const base=stale ? catalog.base : draft.base;
  let result;
  try {
    result=await request("preview",{base,changes:changes()});
  } catch (error) {
    if (error.code!=="tool_config_conflict" || run!==generation) throw error;
    await load();
    return;
  }
  if (run !== generation) return;
  projection=result.after;
  if (stale && open) { draft.base=base; draft.operation=crypto.randomUUID(); stale=false; await stash(); }
  render();
  if (!open) return;
  const out=$("difference"); out.replaceChildren();
  for (const item of result.after.tools) {
    const prior=result.before.tools.find(t => t.name===item.name);
    if (!result.changed.includes(item.name) && prior?.code===item.code && prior?.reason===item.reason) continue;
    const row=node("div",null,"change");
    row.append(node("strong",item.title),node("p",(result.changed.includes(item.name) ? "直接修改" : "依赖变化")+" · "+(prior?.reason||"可用")+" → "+(item.reason||"可用")));
    const edit=draft.edits[item.name];
    for (const key of [...Object.keys(edit?.set??{}),...(edit?.clear??[])]) {
      const old=prior?.overrides[scope]?.[key] ?? "继承";
      row.append(node("p",key+" · "+old+" → "+(item.overrides[scope]?.[key]??"继承"),"muted"));
    }
    out.append(row);
  }
  $("context").textContent=(session ? $("session").textContent : "全局目录")+" · "+result.after.offered.length+" 项可用 · 工具估算 "+
    result.before.estimated_tool_tokens+" → "+result.after.estimated_tool_tokens+" Token · 含即时聊天指令 "+result.before.estimated_tool_and_instruction_tokens+" → "+result.after.estimated_tool_and_instruction_tokens+" Token"+(result.after.unconfirmed.length?"（含执行时确认项）":"");
  $("comparison").showModal();
}
async function save() {
  saving=true; $("app").inert=true;
  const run=generation, destination=target();
  try {
    const receipt = await request("save",{base:draft.base,changes:changes(),operation_id:draft.operation});
    if (run !== generation) return;
    const message = receipt.changed.length ? "工具设置已保存，从下一次新回复生效。" : "设置无变化。";
    try { await request("draft-set",{...destination,draft:null}); }
    catch {
      if (run === generation) {
        stale = true;
        document.querySelector(".layout").inert = true;
        report(message + " 草稿暂未清除，可重新打开工具管理。");
      }
      return;
    }
    if (run !== generation) return;
    draft = {base:receipt.base,operation:crypto.randomUUID(),edits:{}};
    const loading = load(message);
    const refresh = generation;
    try { await loading; }
    catch {
      if (refresh === generation) {
        document.querySelector(".layout").inert = true;
        report(message + " 工具列表暂未刷新，可重新打开工具管理。");
      }
    }
  } catch (error) {
    if (error.code==="tool_config_conflict" && run===generation) await load();
    throw error;
  } finally { saving=false; if (run===generation) $("app").inert=false; if (draft) footer(); }
}
for (const key of ["global","session"]) $(key).onclick=guard(async () => {scope=key;await load();});
$("delivery").onchange=guard(load.bind(null,""));
$("preview").onclick=guard(() => project(true)); $("save").onclick=guard(save);
$("discard").onclick=guard(async () => {await request("draft-set",{draft:null});await load("已放弃草稿");});
$("close-preview").onclick=() => $("comparison").close();
$("search").oninput=$("filter").onchange=() => {if(catalog) drawRows();};
$("back").onclick=() => {$("app").dataset.detail="false";$("search").focus();};
window.addEventListener("message", e => {
  if (e.source!==parent) return;
  const msg=e.data;
  if (msg.type==="harness:context") {
    if (msg.session_id===session && role===msg.role_id && catalog) return;
    if (session===undefined || !msg.session_id) scope=msg.session_id ? "session" : "global";
    session=msg.session_id;role=msg.role_id;
    $("session").textContent=msg.session_name || "当前伴侣";
    guard(load.bind(null,""))();
  } else if (msg.type==="harness:tool-config-result") {
    const waiter=pending.get(msg.request_id);
    if (!waiter) return;
    pending.delete(msg.request_id);
    if (msg.error) waiter.reject(Object.assign(new Error(msg.error),{code:msg.code}));
    else waiter.resolve(msg.data);
  }
});
parent.postMessage({type:"harness:ready"},"*");

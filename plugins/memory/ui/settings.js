"use strict";

const promptNames = {
  work: ["通用 Prompt", "所有整理任务"],
  diary: ["日记整理", "每天的对话和变化"],
  recap: ["周期回顾", "周记、月记、年记共用"],
  resident: ["常驻组装", "整理聊天带入的短稿"],
  request: ["明确委托", "聊天委托或已选消息"]
};

class MemorySettings {
  constructor() {
    for (const tab of $("tabs").children) tab.onclick = () => this.section(tab.dataset.section);
    for (const [key, [title, hint]] of Object.entries(promptNames)) {
      const button = node("button", title);
      button.dataset.key = key;
      button.append(node("small", hint));
      button.onclick = () => this.select(key);
      $("promptList").append(button);
    }
    $("runtime").oninput = () => this.changed();
    $("promptText").oninput = () => {
      const value = $("promptText").value;
      if (value === this.rules.defaults[this.key]) delete this.custom[this.key];
      else this.custom[this.key] = value;
      this.badges();
      this.changed();
    };
    $("resetPrompt").onclick = () => {
      delete this.custom[this.key];
      this.select(this.key);
      this.changed();
    };
    $("previewKind").onchange = () => this.preview();
  }

  open(data, rules) {
    this.view = data;
    this.rules = rules;
    const {options, limits} = data;
    const draft = drafts.settings?.[session];
    this.original = {
      revision:data.revision, enabled:options.enabled, automatic:options.automatic,
      delegate:options.delegate, frequency:options.frequency,
      batch_tokens:limits.batch_tokens, job_steps:limits.job_steps, daily_jobs:limits.daily_jobs, prompts:rules.custom
    };
    const value = draft ?? this.original;
    this.revision = value.revision;
    this.custom = {...value.prompts};
    for (const id of ["enabled", "automatic", "delegate"]) $(id).checked = value[id];
    $("advanced").disabled = !value.enabled;
    const hours = limits.resident_hours.map(h => String(h).padStart(2,"0") + ":00");
    $("frequency").replaceChildren(new Option("每日一次 · " + hours[0],1),
      new Option("最多两次 · " + hours.join("、"),2));
    $("frequency").value = value.frequency;
    text("hours", "次日 " + limits.diary_hour + " 点后整理。暂停保留积压，恢复后继续。无变化跳过常驻。");
    $("steps").value = value.job_steps || "";
    $("batchTokens").value = value.batch_tokens || "";
    text("batchHint", "默认 " + data.defaults.batch_tokens.toLocaleString("zh-CN") +
      " Token。按天分批，计入消息格式。自动、单日和历史整理共用，按已知模型容量调整。");
    $("jobs").value = value.daily_jobs || "";
    $("previewKind").replaceChildren(...Object.keys(rules.parts).map(kind => new Option(kinds[kind], kind)));
    this.select("work");
    this.section("runtime");
    this.showLimits();
    this.note(!!draft);
    if (this.revision !== data.revision) notice("设置有更新。已保留旧稿，请复制需要的内容再放弃修改并重读。", true);
  }

  section(id) {
    for (const tab of $("tabs").children) {
      const match = id === tab.dataset.section;
      tab.setAttribute("aria-pressed", match);
      visible(tab.dataset.section, match);
    }
    visible("modelInfo", id === "runtime");
    if (id === "preview") this.preview();
    $("panel").scrollTop = 0;
  }

  select(key) {
    this.key = key;
    $("promptText").value = this.custom[key] ?? this.rules.defaults[key];
    const kind = Object.keys(this.rules.parts).find(k => this.rules.parts[k].includes(key));
    if (key !== "work" && kind) $("previewKind").value = kind;
    this.badges();
  }

  badges() {
    for (const button of $("promptList").children) {
      const key = button.dataset.key;
      button.setAttribute("aria-pressed", this.key === key);
      button.classList.toggle("modified", Object.hasOwn(this.custom, key));
    }
    const custom = Object.hasOwn(this.custom, this.key);
    text("promptTitle", promptNames[this.key][0] + (custom ? " · 自定义" : " · 内置"));
    $("resetPrompt").disabled = !custom;
  }

  preview() {
    const keys = this.rules.parts[$("previewKind").value];
    text("parts", keys.map(k => promptNames[k]?.[0] ?? "结果约定").join(" + "));
    text("system", keys.map(k => this.custom[k] ?? this.rules.defaults[k]).join(this.rules.separator));
  }

  values() {
    return {revision:this.revision, enabled:$("enabled").checked, automatic:$("automatic").checked,
      delegate:$("delegate").checked, frequency:Number($("frequency").value),
      batch_tokens:Number($("batchTokens").value), job_steps:Number($("steps").value),
      daily_jobs:Number($("jobs").value), prompts:{...this.custom}};
  }

  changed() {
    $("advanced").disabled = !$("enabled").checked;
    const values = this.values();
    const dirty = JSON.stringify(values) !== JSON.stringify(this.original);
    drafts.settings ??= {};
    if (dirty) drafts.settings[session] = values;
    else delete drafts.settings[session];
    remember();
    this.showLimits();
    this.note(dirty);
    text("warning", "");
  }

  note(dirty) {
    text("settingsNote", dirty ? "未保存 · 本窗口保留草稿，刷新或退出后丢弃" : "只对当前伴侣生效 · 编辑和保存不调用模型");
    $("settingsNote").classList.toggle("dirty", dirty);
    visible("discardSettings", dirty);
  }

  showLimits() {
    const {model, limits, defaults, usage, replay} = this.view;
    const {job_steps:steps, daily_jobs:jobs, enabled, automatic, batch_tokens:tokens} = this.values();
    const max = model.max_steps;
    const effective = Math.min(steps, max);
    const source = steps === defaults.job_steps ? "插件默认值" : "本伴侣设置";
    const advice = effective < 3 ? "读取、写入再确认通常至少需要 3 步。" : "一步可用多个工具，完成即停。";
    text("stepHint", source + " · 宿主上限 " + max + " 步。" + advice);
    $("stepHint").title = model.step_source;
    text("jobHint", "今天已用 " + usage.jobs + " 项 · 默认 " + defaults.daily_jobs + " 项。已调用后失败也计入，手动和聊天委托另计。");
    const active = enabled && automatic;
    text("impact", replay ? "保存会暂停历史整理，继续前请重新核对剩余任务。" :
      active && (steps > limits.job_steps || jobs > limits.daily_jobs || tokens > limits.batch_tokens || !this.view.options.automatic)
      ? "保存后可能自动处理积压，实际费用取决于用量。" : "");
    showModel(this.view, effective, jobs, active);
  }

  validated() {
    const values = this.values();
    if (values.revision !== this.view.revision) throw new Error("设置有更新，请先保留所需内容再放弃修改并重读。");
    const max = this.view.model.max_steps;
    const exceeds = values.job_steps > max && values.job_steps !== this.original.job_steps;
    for (const [key, id] of [["batch_tokens","batchTokens"],["job_steps","steps"],["daily_jobs","jobs"]]) {
      if (!Number.isSafeInteger(values[key]) || values[key] < 1 || (id === "steps" && exceeds)) {
        this.section("runtime");
        $(id).focus();
        throw new Error(id === "steps" ? "步数请填 1 至 " + max + " 之间的整数。" :
          id === "batchTokens" ? "每批原话预算请填正整数。" : "每日项数请填正整数。");
      }
    }
    for (const [key, value] of Object.entries(values.prompts)) {
      if (!value.trim()) {
        this.section("prompts");
        this.select(key);
        $("promptText").focus();
        throw new Error(promptNames[key][0] + " 不能为空，可以恢复内置。");
      }
    }
    return values;
  }
}

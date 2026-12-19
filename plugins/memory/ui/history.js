"use strict";

const historyActions = {
  fill: {
    title:"补写历史", group:"range", costs:true,
    mode:"保留现有文稿，只补写尚未整理的聊天，包含启用前和关闭期间的消息。",
    effect:"只补写未处理的原话。整理时可以读取并更新当前文库。"
  },
  rebuild: {
    title:"重新整理", group:"range", costs:true, replace:true,
    mode:"用已保存的 Prompt 从空文库开始。所选范围外的旧记忆仅保留在上版。",
    effect:"将从空文库重建所选范围的记忆，当前文库和进度会转为上版。"
  },
  reset: {
    title:"重置记忆", group:"library", costs:false, replace:true, success:"记忆已重置",
    effect:"当前记忆和整理进度将保存为上版。新文库从现在开始记录。"
  },
  restore: {
    title:"恢复上版", group:"library", costs:false, success:"已恢复上版",
    effect:"将恢复上版的文稿与进度，当前版会成为可恢复的上版。"
  },
  continue: {
    title:"继续整理", group:"control", costs:true,
    effect:"从第一项未完成的任务继续。已提交的文稿与进度保留。"
  },
  finish: {
    title:"结束整理", group:"control", costs:false, success:"已结束，保留已提交的文稿",
    effect:"保留已提交的文稿与进度，放弃剩余任务。之后补写会跳过已处理的原话。想稍后继续，请保持暂停。"
  }
};

function historyAction(action) {
  if (!Object.hasOwn(historyActions, action)) throw new Error("历史整理操作无效，请重新打开。");
  return historyActions[action];
}

function historyDates(job) {
  const start = job.start || job.first_day, end = job.end_day || job.last_day;
  return start === end ? start : start + " 至 " + end;
}

class MemoryHistory {
  constructor() {
    this.panel = $("historyPanel");
    $("history").onclick = run(current => this.open("fill", current));
    $("libraryMenu").onclick = run(current => this.open("library", current));
    $("historyCancel").onclick = () => this.panel.close();
    this.panel.oncancel = event => { if (this.committing) event.preventDefault() };
    $("fill").onclick = () => this.choose("fill");
    $("rebuild").onclick = () => this.choose("rebuild");
    $("historyRange").onchange = () => this.range();
    $("historyOptions").oninput = () => text("historyError", "");
    $("monthly").onchange = () => this.levels();
    $("historyBack").onclick = () => this.options();
    $("historyPreview").onclick = run(current => this.preview(this.action, current));
    $("resetLibrary").onclick = run(current => this.preview("reset", current));
    $("restoreLibrary").onclick = run(current => this.preview("restore", current));
    $("replayContinue").onclick = run(current => this.open("continue", current));
    $("replayFinish").onclick = run(current => this.open("finish", current));
    $("replayPause").onclick = run(async current => {
      await command("control", this.control("pause", view));
      if (current()) await load("已请求暂停，已发出的请求仍可能计费。", doc?.path);
    });
    $("historyConfirm").onclick = run(current => this.submit(current));
  }

  control(action, data) {
    return {action, id:data.replay.id, revision:data.revision, model_id:data.model.model_id};
  }

  render(data, unavailable) {
    const job = data.replay;
    const disabled = !data.options.enabled || !!job || !!unavailable;
    $("history").disabled = disabled;
    $("libraryMenu").disabled = disabled;
    visible("replayBox", !!job);
    if (!job) return;
    const stopping = job.paused && data.running && !data.interrupted;
    const title = stopping ? "正在暂停" : job.paused ? "已暂停" : "进行中";
    text("replayTitle", historyAction(job.action).title + " · " + title + "　" + job.done + " / " + job.total + " 项");
    $("replayProgress").max = job.total;
    $("replayProgress").value = job.done;
    visible("replayPause", !job.paused);
    visible("replayContinue", job.paused && !stopping);
    visible("replayFinish", job.paused && !stopping);
    $("replayContinue").disabled = !data.options.enabled;
    const reason = data.interrupted ? "上次中断，请先核对整理记录。" :
      job.paused ? job.reason || "请核对后继续。" : "可以离开本页继续聊天。";
    const period = job.kind === "yearly" ? job.target.split("/")[1] : job.target.split("/").pop().replace(/\.md$/, "");
    const target = job.kind === "resident" ? "常驻记忆" : period + " · " + kinds[job.kind];
    text("replayDetail", target + "　" + reason);
  }

  async open(action, current) {
    if (action !== "finish" && (Object.keys(drafts[session] || {}).length || drafts.settings?.[session])) {
      throw new Error("还有未保存的文稿或设置，请先保存或放弃修改。");
    }
    const data = await request("page-data");
    if (!current() || data.session_id !== session) return;
    this.data = data;
    this.action = action;
    this.library = action === "library";
    this.plan = null;
    const spec = this.library ? null : historyAction(action);
    const control = spec?.group === "control";
    if (control && (!data.replay || view.replay?.id !== data.replay.id)) {
      return load("任务已变化，请核对整理记录。", doc?.path);
    }
    text("historyTitle", (this.library ? "文库管理" : control ? spec.title : "历史整理") + " · " + companion);
    text("historyError", "");
    if (control) {
      if (action === "continue") await this.preview(action, current);
      else this.summary({action});
      if (!current()) return;
    } else {
      $("historyRange").value = "all";
      for (const id of ["weekly", "monthly", "yearly", "residentCheck"]) $(id).checked = true;
      for (const id of ["historyStart", "historyEnd"]) $(id).value = $(id).max = data.date;
      this.options();
    }
    this.panel.showModal();
    this.panel.scrollTop = 0;
  }

  options() {
    this.plan = null;
    text("historyError", "");
    visible("historyInfo", false);
    visible("libraryActions", this.library);
    visible("historyOptions", !this.library);
    visible("historyPreview", !this.library);
    visible("historyConfirm", false);
    visible("historyBack", false);
    text("historyHint", this.library ? "仅保留一份上版" : "预览不调用模型");
    if (this.library) {
      const at = this.data.backup?.at;
      $("restoreLibrary").disabled = !at;
      text("backupDate", at ? "上版保存于 " + at.slice(0,16).replace("T"," ") + "。恢复后可切回当前版。" :
        "暂无上版。重置或重新整理时会自动保留一份。");
    } else this.choose(this.action);
  }

  choose(action) {
    this.action = action;
    const rebuild = action === "rebuild";
    $("fill").setAttribute("aria-pressed", !rebuild);
    $("rebuild").setAttribute("aria-pressed", rebuild);
    text("historyMode", historyAction(action).mode);
    const repeat = rebuild && !!this.data.last_replay;
    $("repeatRange").hidden = $("repeatRange").disabled = !repeat;
    if (!repeat && $("historyRange").value === "repeat") $("historyRange").value = "all";
    this.range();
    this.levels();
  }

  levels() {
    const disabled = !$("monthly").checked && this.action === "rebuild";
    if (disabled) $("yearly").checked = false;
    $("yearly").disabled = disabled;
    text("yearHint", disabled ? "新文库需要先生成月记才能写年记。" : "年记取材于月记，没有下级材料时跳过。");
  }

  range() {
    text("historyError", "");
    const range = $("historyRange").value, last = this.data.last_replay;
    visible("historyDates", range === "dates");
    text("historySpan", range === "repeat" ?
      historyDates(last) + " · 沿用上次的日期与截止消息，包含该范围内已整理的原话。" :
      range === "dates" ? "包含所选的第一天和最后一天。" : "从最早的聊天到预览时的最后一条。");
  }

  async preview(action, current) {
    const args = {action};
    if (historyAction(action).group === "range") {
      const range = $("historyRange").value;
      if (range === "dates") {
        args.start = $("historyStart").value;
        args.end = $("historyEnd").value;
        if (!args.start || !args.end || args.start > args.end) throw new Error("请选择有效的起止日期。");
      }
      args.repeat = range === "repeat";
      for (const kind of ["weekly", "monthly", "yearly"]) args[kind] = $(kind).checked;
      args.resident = $("residentCheck").checked;
    }
    text("historyError", "");
    text("historyHint", "正在核对范围…");
    $("historyOptions").inert = $("libraryActions").inert = true;
    try {
      const {result} = await command("plan", args);
      if (!current()) return;
      if (result.action !== action) throw new Error("整理计划已变化，请重新预览。");
      this.summary(result);
    } finally {
      $("historyOptions").inert = $("libraryActions").inert = false;
      if (!this.plan) text("historyHint", "");
    }
  }

  summary(plan) {
    const {action, backup, model, levels} = plan;
    const {title, group, costs, replace, effect} = historyAction(action);
    this.plan = plan;
    const resume = action === "continue", empty = costs && plan.total === plan.done;
    visible("historyOptions", false);
    visible("libraryActions", false);
    visible("historyInfo", true);
    visible("historyStats", costs);
    visible("historyCost", costs && !empty);
    visible("historyPreview", false);
    visible("historyBack", group !== "control");
    visible("historyConfirm", !empty);
    text("historyBack", this.library ? "返回" : "返回修改");
    text("historyConfirm", resume ? "确认继续" : "确认" + title);
    text("historyHint", costs && !empty ? "按实际用量计费" : "本次操作不调用模型");
    let summary = title + " · " + companion;
    if (costs) {
      text("messageCount", plan.messages.toLocaleString("zh-CN"));
      text("batchCount", plan.batches);
      text("taskCount", plan.total);
      summary = empty ? "没有待整理的原话，文库保持原样。" :
        historyDates(plan) + (resume ? " · 剩余" : " · ") +
        Object.entries(levels).filter(([, count]) => count).map(([kind, count]) => kinds[kind] + " " + count).join(" / ");
      if (plan.undated) summary += "\n另有 " + plan.undated + " 条无发布时间的消息无法归入日记。";
      text("historyModel", (model.model_name || model.model_id) + (resume ? " · 剩余 " + (plan.total - plan.done) + " 项，" : " · ") + "最多 " +
        plan.max_calls.toLocaleString("zh-CN") + " 个模型步骤");
      text("historyBudget", "每项最多 " + plan.job_steps + " 步，手动整理单独计费。会向整理模型发送聊天及文稿。" +
        "服务商请求数和费用未知，暂停后已发出的请求仍可能计费。");
    }
    text("historySummary", summary);
    text("historyEffect", empty ? "" : effect +
      (this.library || replace ? "聊天、Prompt、设置和已用额度保留。" : ""));
    const warnings = [];
    if (!empty && replace && backup) warnings.push("将覆盖 " + backup.at.slice(0,16).replace("T"," ") + " 保存的上版，覆盖后无法找回该版。");
    if ((this.library || action === "finish") && this.data.options.automatic) warnings.push("自动整理已开启，后续到期任务可能产生费用。");
    text("historyCaution", warnings.join("\n"));
    this.panel.scrollTop = 0;
  }

  async submit(current) {
    const {action, confirmation} = this.plan;
    const {group, success} = historyAction(action);
    this.committing = true;
    this.panel.inert = true;
    try {
      const {result} = group === "control" ?
        await command("control", {...this.control(action, this.data), confirmation}) :
        await command("start", {confirmation});
      if (!current()) return;
      this.panel.close();
      const message = result.status === "queued" ? "历史整理已提交" : success;
      await load(message + (result.warning ? " · " + result.warning : ""), resident);
    } finally {
      this.panel.inert = false;
      this.committing = false;
    }
  }
}

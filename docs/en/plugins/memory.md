# Companion memory

[简体中文](../../../plugins/memory/README.md)

Select a companion in the sidebar. Open **Plugins → Memory → Memory settings → Run settings (插件 → 记忆 → 记忆设置 → 运行设置)**. Turn on **Use memory for this companion (这位伴侣使用记忆)** and save.

Memory starts off for every companion. Once enabled, you can write and search documents and include a short memory note in chat. On first use, the plugin fixes the library’s calendar to your computer’s current UTC offset. Automatic processing starts with messages after that point. To include earlier conversations, use [History processing (历史整理)](#backfill-or-rebuild-from-chat-history).

The library, editor, and settings follow the theme and accent color in **Settings → Appearance (设置 → 外观)**. Keep the host and plugin up to date together on installed copies.

## What you can do

| Task | How it works |
| --- | --- |
| Write, read, and search | Select a document on the left to edit it as UTF-8 Markdown. Search by phrase, filename, or date. Reading, editing, and previewing make no model requests. This window keeps separate drafts for each companion. Closing or refreshing it clears unsaved drafts. |
| Include a note in chat | The `memory.resident` source provides a short standing note before the chat history. Your preset determines whether the model gets it. Check the current preview. The default body limit is about 4,000 tokens, plus a short introduction and message formatting. Each request that includes the note uses input tokens. If an external edit takes it over the limit, AIgirl pauses inclusion and shows a warning. |
| Ask about the past | **Recall experiences (回想经历)** lets your companion browse daily, weekly, monthly, and yearly journals, read by date, or search before opening an entry. Use [Search chat history](chat_history.md) to check exact wording. |
| Ask your companion to remember or correct something | In [Model Manager (模型管理)](model_manager.md), assign a model with tool support to **Organize memories (记忆整理)**. Allow delegation in this companion’s settings. In interactive chat, `memory__request` uses the most recent user statement it can verify in the current step. It reports what was actually saved. Without reliable evidence, nothing is written. |
| Choose messages yourself | **More actions → Use as memory evidence (更多操作 → 选作记忆依据)** only saves the selection. Review it in **Manual processing (手动整理)** and submit **Remember selected messages (记住已选的消息)** to call the organizing model. |
| Process one day or refresh the standing note | Choose a day or rebuild the standing note under **Manual processing (手动整理)**. A selected day includes published messages from before memory was enabled and while it was off. Selecting the same day again picks up where you left off. With no new messages, the task skips that day. |
| Process several batches | In **History processing (历史整理)**, choose **Backfill history (补写历史)** or **Rebuild (重新整理)**. Preview the range and maximum model calls before confirming. Pause, resume, or end the job on the Memory page. |
| Switch libraries | Use **Library management (文库管理)** to reset memory or restore the previous edition. Only one previous edition is retained. Switching makes no model calls. |

### Automatic processing

Turn on automatic processing separately. It runs only while AIgirl is open. The plugin checks at startup and at scheduled times, giving chat priority.

- Daily journals become eligible at 04:00 the next day. Weekly reviews use ISO weeks. Monthly reviews use calendar months. Yearly reviews draw from monthly entries.
- Completed lower-level entries determine when a broader review is due.
- The plugin refreshes the standing note only when something has changed, after 06:00. Choosing two refreshes adds an 18:00 window. Missed windows do not accumulate.

To stop one task, request a stop under **Processing history (整理记录)**. If an automatic or one-off manual task fails, is interrupted, or needs clarification, check the operation ID, documents, and cost before clearing the pause. Automatic work resumes within the remaining quota. Submit a one-off manual task again yourself.

Pausing automatic processing keeps the backlog. Turning off memory for a companion suspends context, tools, and jobs. You can still read the library. When you turn memory back on, automatic processing skips the messages sent while it was off. Choose again whether to allow delegation and automatic processing.

Disabling or uninstalling the plugin takes effect after restart. Deleting a companion leaves the plugin’s private library in place. A new companion with the same name does not inherit it.

## How companions browse journals

Enable memory for the companion, leave **Recall experiences (回想经历)** available in [Tool Manager](tool_manager.md), and use a chat model with tool support. Your companion can browse the current library even if the original conversation has fallen out of context. Reading requires no delegation permission, automatic processing, or separate organizing model.

Open the operation record to see the actual `memory__recall` call, arguments, and result.

| Question | Example arguments | Result |
| --- | --- | --- |
| Which entries exist? | `{}` or `{"kind":"weekly"}` | Counts and a newest-first directory of the four journal types. Specifying a type limits the list to it. |
| What happened that day? | `{"date":"2026-04-11"}` | The daily entry, or `not_found` if there is none. |
| How did that week turn out? | `{"date":"2026-04-11","kind":"weekly"}` | The ISO week containing that date. Use `monthly` or `yearly` for the corresponding calendar month or year. |
| I only remember mentioning the last bus. | `{"keyword":"末班车"}` | The tool checks current notes first, then searches history from newest to oldest. It returns paths and short excerpts. Add `kind` to narrow the search. With no match, it returns `no_match` and a directory so the model can still choose an entry. |
| Can we read that journal entry? | `{"path":"journal/2026/daily/2026-04-11.md"}` | The text at a `journal/` path from the directory or search results. This only opens journals and reviews from this companion’s current edition. |

The standing note still follows the preset. Directory results contain only titles, paths, and counts. To continue a long entry, supply the last `next_offset` as `offset`. A value of `null` means the end. Directories are paginated too.

The defaults in [config.toml](../../../plugins/memory/config.toml) allow up to 60 directory entries or 6,000 characters of text per page, and eight excerpts per search.

Lookup runs locally. It leaves the documents untouched and does not start the memory agent. Tool definitions and results take up chat context, and the next request sends the retrieved text to the chat model. Listing entries, opening one, then answering usually takes three main model requests. If the date is known, the model can go straight to the entry. The chat model chooses the steps, and charges depend on actual usage.

## Configure the memory agent

Open **Memory → Memory settings (记忆 → 记忆设置)** and check the companion at the top. You can edit settings before enabling memory or assigning a model. The window keeps drafts while you switch companions or pages and even after you close the settings panel. **Discard changes (放弃修改)** reloads saved settings. Refreshing or quitting AIgirl clears unsaved drafts. If a revision conflict occurs, copy the text you need before discarding the old draft.

### Message budget and model capacity

Under **Run settings (运行设置)**, enter a positive integer for the original messages allowed in each batch. The [default](../../../plugins/memory/config.toml) is **65,536 tokens**. Automatic processing, a single day of manual processing, and history jobs share this setting.

The plugin groups messages by day, in publication order. Estimates include each message’s ID, sequence number, time, speaker role, and text. A batch can fit many short messages. Increasing the budget may reduce the number of batches and increase the cost of each step.

When the model’s context window is known, the plugin also reserves room for instructions, tools, the directory, and the known output allowance. A single message over your chosen budget may occupy a batch by itself. If even that message exceeds known capacity, the task reports an error and leaves the original message and progress untouched. Shorten the instructions or choose a model with a larger window. With unknown capacity, the plugin uses your budget and may still hit the model’s limit at runtime.

### Steps and automatic quota

Both limits in **Run settings (运行设置)** take positive integers. The defaults are 64 steps per task and four automatic tasks per day. Automatic processing starts off. With the defaults, enabling it allows up to 256 automatic model steps per companion per day.

Increasing the quota can restart a backlog immediately. Tasks already counted stay counted. Disabling automatic processing requests a stop for the current automatic task. Disabling delegation applies to subsequent chat requests.

### Prompts, skills, and preview

Under **Prompt and Skills (Prompt 和 Skills)**, edit the shared prompt and four Markdown instructions.

| Skill | Used for |
| --- | --- |
| Daily journal | Processing a day’s messages |
| Periodic review | Weekly, monthly, and yearly entries |
| Standing note | Rebuilding the short note included in chat |
| Explicit request | Requests delegated from chat and messages you selected yourself |

You can restore each built-in instruction independently. Unmodified instructions follow plugin updates. Editing instructions does not expand file permissions. The separate [Skills plugin (技能)](skills.md) guides the main companion on when to recall or delegate.

Choose a task under **Preview (预览)** to see the draft system instructions in execution order. The final [result protocol](../../../plugins/memory/skills/protocol.md) is read-only. It defines how to skip, request clarification, report failure, and suggest a refresh. At runtime, the model also gets the specific task, available tools, read and write scope, and material it requests.

**Save settings (保存设置)** saves all edits for the current companion together. Editing, previewing, restoring, and saving make no model calls. First-time activation uses the timeline as it stands at that point. Changing prompts or step limits leaves past entries intact.

### How the built-in instructions choose what to remember

The companion writes the diary for its future self. It uses “I” for itself and the third person for the user, by default “他” (“he”) unless you specify a form of address. Direct quotes preserve the speaker’s words.

> I asked where he wanted to go. He said, “That bookstore you mentioned last time.”

The same passage in the companion’s own words would read, “He wanted to go to the bookstore I mentioned last time.”

The [daily journal skill](../../../plugins/memory/skills/diary.md) uses six fictional conversations to illustrate what matters. A routine “I’m home” may be skipped. If the last bus was canceled and the companion had been worried, those words can bring the whole evening back. A microphone check may be forgettable. The moment someone recognizes a familiar laugh during the test can be worth keeping.

The diary gives each significant event its own space, keeps the tone of a joke, and ends a goodbye at the last reply. It waits for later messages before describing what happened next. If the two speakers disagree about whether a message arrived, the entry records both accounts. When a preference turns out to apply only in certain situations, the diary records the clarification and the current notes replace the old generalization.

These examples add input tokens to each diary step. A small context window may require more batches or make a previously manageable long message too large. Use **History processing → Preview plan (历史整理 → 预览计划)** to check first. If a single message exceeds the window, switch to a larger model context or customize the diary skill.

The diary checks speakers and times against the original messages before updating current notes. Weekly, monthly, and yearly reviews focus on events and link by date to the entries they draw from. The standing note retains what still applies and removes expired reminders. If he says on Monday, “I might go tomorrow,” Monday’s diary can record the plan. By Wednesday, the note needs later evidence to say whether he went.

For a request in chat, the model follows what you explicitly asked it to do. When you submit **Remember selected messages (记住已选的消息)**, the selection itself can serve as evidence. “I usually drink weak tea” can establish a preference. A joke alone need not become a promise.

You can review the model’s judgments in the library and processing history. A write result of `draft` and `committed=false` means the change is staged. Once all necessary edits are ready, the model finishes with a sentence and the host commits the changes together.

| Result | Effect |
| --- | --- |
| `SKIP` | No change required. Progress can advance. |
| `ASK` | The model needs clarification. |
| `FAILED` | The task did not finish. |

All three results discard the staged drafts for that task. After an upgrade, customized instructions keep their saved text. To adopt an updated default, click **Restore built-in (恢复内置)** for that entry, check **Preview (预览)**, and save. Existing documents stay as they were.

## Backfill or rebuild from chat history

Assign a tool-capable model to **Organize memories (记忆整理)**. Save or discard drafts for the current companion, then open **Plugins → Memory → History processing (插件 → 记忆 → 历史整理)**.

| Mode | Effect on your library |
| --- | --- |
| Backfill history (补写历史) | Extends existing documents and skips messages already processed. Reviews can consult existing entries for that period. |
| Rebuild (重新整理) | **Replaces the entire library using the selected conversation history.** Confirmation switches immediately to a new library containing just the reading guide. Your old documents, including handwritten notes and material outside the selected range, move to the previous edition along with their progress. This overwrites any earlier backup edition. |

1. Choose **All history (全部历史)** or **Date range (指定日期)**. Both dates are inclusive and the end date cannot be later than today. Both modes can use published messages from before activation and while memory was off. The preview fixes the last included message. Processing and follow-up lookups respect the chosen range.
2. Daily processing writes journal entries and current notes first. Weekly, monthly, and yearly reviews and the standing note are selected by default. Clear any you do not need. Review scheduling follows the dates of unprocessed messages. The plugin skips reviews with no supporting entries. Yearly reviews use only monthly entries, so clearing monthly reviews during a rebuild also clears yearly reviews. If there are no messages to process, the library stays unchanged.
3. Click **Preview plan (预览计划)**. Check the companion, dates, message count, daily batches, task count, model, and call limit. The plan counts messages without timestamps separately. Messages that cannot be assigned to a day are skipped. Previewing is free. Once confirmed, tasks run and accrue charges individually, even if you leave the Memory page.
4. In the progress panel, choose **Pause (暂停)** to keep the remaining plan. After a failure, interruption, or change in memory settings or visible model details, choose **Continue (继续)** to review the model and remaining call limit. Committed work stays in place. Unfinished tasks run again. A budget change can regroup pending messages. Requests already sent may still incur charges.

**Choose Pause if you want to pick up where you left off.** After pausing, **End (结束)** keeps committed results and discards the rest of the plan. If the diary batches have already finished, another backfill may find no outstanding messages and leave unfinished reviews unwritten.

You can read the library while a history job is running or paused. Wait until it finishes or you end it before saving manual edits, delegating from chat, running other processing tasks, or switching libraries.

### Compare prompts on the same messages

**If you need the original library, quit the app and make a separate copy before starting.** The first run saves the original as the previous edition. The second saves the first run’s results in its place. Both runs are billed by usage.

1. Select **Rebuild → Date range (重新整理 → 指定日期)**, for example June 8–10. To compare daily entries alone, clear all four optional outputs. Preview, confirm, and wait for the first run to finish.
2. Edit and save the prompt or daily journal skill. Choose **Rebuild → Last range (重新整理 → 上次范围)** and keep the review options the same. The second run uses the first run’s dates and last message, excluding later messages even on the same dates. Switch editions in **Library management (文库管理)** to compare the entries.

## Manage library editions

**Reset memory (重置记忆)** starts a new library for the current companion with only the reading guide. The standing note, search results, and progress follow the active edition. Resetting or rebuilding sets the new library’s automatic starting point at the last message present when you confirm. The current library and its progress become the only previous edition. This replaces any existing previous edition and needs additional disk space.

**Restore previous edition (恢复上版)** swaps the two libraries and their progress. You can switch back again. Both editions skip chats from periods when memory was disabled during automatic processing.

Switching leaves chat history, model assignments, switches, budgets, prompts, skills, and the automatic quota already used unchanged. It makes no model calls. If automatic processing is enabled, it can continue from the current progress within the remaining quota.

## Steps and charges

A step is one model decision. It can request several tools at once. Reading messages, writing a document, and reporting the result might take just three steps. The model stops when it finishes.

For each history confirmation, the **host call limit equals the remaining task count multiplied by the effective steps per task**. The effective limit is the lower of the companion’s setting and the host limit. For example, two diary batches, one weekly review, one monthly review, one yearly review, and one standing note make six tasks. At five steps each, the limit is 30 steps. Resuming recalculates the remaining limit. The exact provider request count and cost cannot be known in advance.

Each diary batch, review, or standing note refresh counts as one task. Only automatic tasks use the daily automatic quota. A failure after a model call still uses a task. If the first step exceeds the context window and no model request was recorded, the plugin returns that quota slot and any reserved standing note window.

Manual processing, history jobs, and delegated chat requests are billed separately. Delegation also accounts for steps the main chat has already used or reserved for its reply.

If the last step ends on a tool result or the final output is truncated, the task commits neither staged documents nor progress. Adjust settings, then resume or resubmit through the appropriate page. If delegation fails, you can use **Use as memory evidence (选作记忆依据)** instead.

Opening manual processing reloads the model, quota, and selected messages. If memory settings or the model change before submission, reopen the page and check again. After you authorize a task, the selected model may receive the companion’s conversations and documents.

Processing history shows available steps, actual organizing requests, and charges separately. If you delegate again after an interruption, only the latest task appears there. Check the [operation ledger](usage.md) for the entire turn. Billing follows actual usage. Unknown amounts stay unknown.

## Files and access

At the bottom of the page, **Library location and retention (文库位置和保留范围)** shows the active library’s absolute path. To move a library, quit the app, back up any existing destination files, and copy the entire Markdown library. Choose permissions again in the new instance. Chats and media remain with the original instance.

All paths below are relative to `plugin_files/memory/data/`.

| Path | Contents |
| --- | --- |
| `libraries/<companion ID>/` | Initial library |
| `editions/<companion ID>/<edition ID>/library/` | Libraries created by resetting or rebuilding |
| `progress/<companion ID>.json` | IDs and progress for both editions, the history plan, permissions, quotas, and custom instructions. A plan stores only batch boundaries. Tasks read the messages from the host timeline when they run. |
| `previous/<companion ID>/` or the edition’s `previous/` | A copy of each document before replacement |

Inside each library, `README.md` describes the calendar and reading order. `resident.md` is the standing note. The folders `self/`, `user/`, `relationship/`, and `knowledge/` hold current notes. `journal/` records what happened and what was known at the time.

Saving checks both the library and document revisions. You cannot save an old draft directly after switching editions. Copy anything you need before resolving a conflict. Retiring a current note may leave earlier references in journals, chat, backups, or diagnostics.

The memory agent can only use the lookup, creation, and partial replacement tools granted for the task. Daily processing can update current notes. A periodic review writes only its target period. A standing note task edits only the standing note. Correcting today’s information does not automatically rewrite the past.

Use `[原话](message:消息ID)` with the actual message ID to create a jump button in the page. Ordinary chat uses the short standing note and required tool descriptions. The [Skills plugin](skills.md) can give the main model guidance for `memory__recall` and `memory__request`. Turning off Skills leaves library permissions unchanged.

## Plugin commands

The page submits private commands through the [host message bridge](../sdk/README.md). The `mark` command targets a message. Other commands target the current companion. Use `configure` to save settings, with `batch_tokens` as the message budget per batch. Use `save` for documents and `organize`, `stop`, or `resume` for one-off or automatic tasks.

| Command | Parameters and result |
| --- | --- |
| `plan` | Set `action` to `fill`, `rebuild`, `reset`, `restore`, or `continue`. The first two accept dates `start` and `end` in YYYY-MM-DD format and the flags `weekly`, `monthly`, `yearly`, and `resident`. Only `rebuild` accepts `repeat=true`. Returns a single-use `confirmation`, remaining counts by type in `levels`, and the host call limit in `max_calls`. |
| `start` | Submit `confirmation` unchanged to reset, restore, or queue a history plan. The host accounts for background requests task by task. Each companion keeps only its most recent preview. Generate another preview if it expires. |
| `control` | Pass `replay.id` as `id`, the page’s `revision`, `model.model_id` as `model_id`, and `action` set to `pause`, `continue`, or `finish`. When resuming, include the `confirmation` returned by `plan`. |

Page data identifies the current and previous editions as `edition` and `backup`. The fields `replay` and `last_replay` show the active and most recently ended plans. Starting an empty plan returns `memory_empty`. A task conflict returns `memory_busy`. An expired confirmation returns `memory_approval_changed`. If a successful switch returns a `warning`, check for files left behind by the replaced edition as directed.

## Build and install

The host discovers the plugin when running from source. In an installed desktop app, select its ZIP under **Plugins → Manage plugins (插件 → 管理插件)** and restart AIgirl. Run the following in PowerShell from the project root to build a standalone ZIP.

```powershell
New-Item -ItemType Directory -Force -Path runtime/plugin-packages | Out-Null
Push-Location plugins/memory
try {
    python -B -m zipfile -c ../../runtime/plugin-packages/memory-1.3.1.zip plugin.json plugin.py recall.py vault.py versions.py history.py replay.py schedule.py tools.py settings.py organizer.py config.toml README.md skills ui
} finally {
    Pop-Location
}
```

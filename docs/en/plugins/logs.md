# Run logs

[简体中文](../../../plugins/logs/README.md)

Open **Plugins → Run logs (插件 → 运行日志)** in the sidebar to follow an operation from the first model call to the moment a message appeared on screen.

If sending a message or installing a plugin fails, look for **View logs (查看日志)** beside the result. You can also copy an operation ID from [Costs](usage.md), paste it into the log page, and click **Find (查找)** or press Enter.

## Find an operation

The list groups operations by date and starts with the last seven calendar days for all companions. Expand **Filters (筛选)** to choose a companion, status, and date range. To focus on one conversation, select a companion in the host sidebar and switch the filter to the current companion. The host applies the status and date filters before querying records.

An operation’s details show what the model returned, what the host published, the HTTP response, and what the desktop confirmed it displayed. The page distinguishes known costs, zero cost, unknown amounts, and partially known totals.

Filter the timeline by stage, severity, or tag. Each assistant message shows the first time the desktop acknowledged displaying it. Expand individual events to inspect their fields. Input and output events link directly to their model call when available. Otherwise the event details show the saved text. Older calls use the stored model, tool, and step records.

## Inspect a model step

Open an operation and expand a call under **Model calls (模型调用)**. For interactive replies, the page shows the number of tool requests and publication records in that step.

- **Input messages (输入消息)** initially shows this turn’s messages and tool steps. Earlier chat stays in place, collapsed under **Background chat · N items (背景聊天 · N 项)**. Expand a section or click **View all original text (查看全部原文)**. For older records without source labels, you first see the last item and, if it is a tool result, its matching request.
- **Images** lists the candidate count, the number actually attached, and reasons for skipping images. If the per-image token bound is missing, enter it in the model’s image input settings.
- **Reasoning** shows the provider’s summary when available. Click **View original provider reasoning (查看服务商思考原文)** for the full text. If the provider returned only encrypted state, only a reasoning token count, or no output, the page explains what it received. Missing usage is shown as unknown. A reported zero appears as `0`.
- **Tool execution** shows which tool the model requested, whether it ran successfully, and a result summary or error code. Compare these with the reasoning level, finish reason, and the host’s decision to continue or stop.

When the main model returns both text and tool requests, **Model output (模型输出)** labels the text **Text accompanying a tool call · log only (工具调用附带文字 · 仅日志可见)**. For a sequence of messages, compare what the model intended to send with the number actually published in the tool record. If a new message interrupted the sequence, you can see how far it got. Only published text appears in chat.

See [Individual model calls](../api/operations.md#individual-model-calls) and [Tool execution](../api/operations.md#tool-execution) for the underlying records.

## Read and share diagnostics

Open long messages, tool results, reasoning text, or event details in a larger view. You can also expand the troubleshooting summary, select text, and copy it. Press Esc to return to the record.

The host saves reasoning alongside the model’s output in local logs, with the same access and retention rules as the original text. Preview the troubleshooting summary before copying. It uses a fixed set of fields such as operation ID, status, counts, and error codes.

Viewing, filtering, refreshing, expanding, and copying make no model calls. Copy writes to the local clipboard. The host’s basic operation records remain available after the plugin is disabled or removed.

## Install and package

The list, selected record, and expanded text follow **Settings → Appearance (设置 → 外观)**. Update the host and plugin together. For an installed copy of AIgirl, update the host first, then build the ZIP from the project root, install it under **Plugins → Manage plugins (插件 → 管理插件)**, and restart the app.

```powershell
$packageDir = New-Item -ItemType Directory -Force runtime/plugin-packages
Push-Location plugins/logs
try {
    python -m zipfile -c (Join-Path $packageDir.FullName 'logs-1.3.4.zip') plugin.json ui
} finally {
    Pop-Location
}
```

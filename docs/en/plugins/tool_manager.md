# Tool Manager

[简体中文](../../../plugins/tool_manager/README.md)

Open **Plugins → Tool Manager (插件 → 工具管理)**. At the top, choose whether to edit the global defaults or the current companion. Use the selector on the right to preview a chat mode.

The switch next to each tool controls whether the chat model can call it. For example, turning off **Send media (发送媒体)** also removes **Prepare voice (准备语音)** from interactive replies because the latter depends on it. You can still transcribe recordings, preview voices, and play past messages.

## Edit and preview tools

1. Select a tool to edit its description for the model. Under **Parameter descriptions (参数说明)** you can change how the model sees the published parameters. The tool provider controls parameter types, required fields, and validation.
2. Click **Expand (展开)** beside a description, parameter help, or the JSON declaration for a larger editor. Collapsing the editor preserves the draft.
3. Choose **Preview changes (预览变更)** to see the tools the selected companion will get, your direct edits, and any changes caused by dependencies. The page explains when no media source is available. It estimates tokens locally for tool declarations alone and again with the active interactive chat instructions included.
4. Click **Save N changes (保存 N 项)** to save all edits in the selected scope together. Changes take effect with the next new reply. To see the definitions used for an earlier reply, open **Selected tools (选定工具)** in its [run log](logs.md).

You can leave the page and return to your draft in the same desktop window. Use **Discard draft (放弃草稿)** to start over. If another copy of the page or an HTTP client has saved a newer revision, compare the changes again before saving.

## Inheritance and installation

Each companion can override individual fields in the global defaults. Restoring inheritance picks up the current parent value. The host keeps applying saved choices when you disable or remove the management page. If a plugin stops running, you can still inspect and clear its saved overrides. Deleting a companion also deletes its tool settings. Editing, previewing, and restoring settings make no model calls.

The tool list, declaration editor, and preview follow the theme and accent color in **Settings → Appearance (设置 → 外观)**. Keep the plugin and host up to date together. The host needs `tool_catalog` and `tool_config`.

Install the ZIP under **Plugins → Manage plugins → Install or update (插件 → 管理插件 → 安装或更新)**, then restart AIgirl. To build the ZIP, run this command in `plugins/tool_manager/`.

```powershell
python -m zipfile -c ../../runtime/plugin-packages/tool_manager-1.0.4.zip plugin.json ui
```

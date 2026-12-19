# Skills

[简体中文](../../../plugins/skills/README.md)

Skills are short instructions that help a chat model decide when and how to use its tools. The plugin comes with **Recall exact wording (回想原话)**, **Send a voice message (发送语音)**, and **Pick a sticker (挑选表情)**. It uses the host’s tool catalog, preview, and context APIs. You can install it independently of [Memory](memory.md).

## Edit a global skill

Open **Plugins → Skills (插件 → 技能)**. The default tab, **Global skills (全局技能)**, works even before you select a companion.

Each skill has one Markdown document. You can change the text and default switch of a built-in skill. Its name and required tools are fixed. **Restore built-in text (恢复内置正文)** changes your draft. Click **Save globally (保存到全局)** to apply it.

To add a skill, choose **New skill (新建技能)**, enter a name and instructions, and select one or more required tools. Describe when to act, what to do, and when to stop. For a skill that uses chat history search and text messages, you might write the following.

> When checking an arrangement, look up who suggested it and whether the time changed. If you can’t find the original message, ask for another clue.

Editing the global text affects every companion using the skill. Deleting a custom skill requires confirmation and removes its individual settings for every companion. Reusing its name creates a new skill.

The desktop window keeps one unsaved global draft while you switch pages or companions. Switching to another skill asks whether to discard it. Refreshing or closing the window clears it. If there is a revision conflict, copy any text you want to keep before clicking **Discard changes (放弃修改)** to load the latest version.

## Choose skills for a companion

Select a companion and switch to **Current companion (当前伴侣)**. Each choice saves immediately, leaving your global draft untouched.

| Choice | Global default on | Global default off |
| --- | --- | --- |
| Follow global setting (跟随全局) | On | Off |
| Always on (单独开启) | On | On |
| Always off (单独关闭) | Off | Off |

Existing and new companions start by following the global setting. Explicit choices persist even if they match today’s default. Select **Follow global setting (跟随全局)** to remove an override.

Under **Preview saved settings (预览已保存效果)**, enter a sample message and click **Preview (预览)**. The preview uses the current companion, chat mode, role, and preset. It shows the saved skill text the model would see or explains why it was omitted. It sends no chat message. At runtime, if a required tool fails to load and is removed, its skill is omitted too.

## When a skill appears

| Built-in skill | Required functions |
| --- | --- |
| Recall exact wording | `chat_history__search` |
| Send a voice message | `voice__prepare` and `send_media` |
| Pick a sticker | `stickers__search` and `send_media` |

All required functions must be available in the current turn. Enabling a skill leaves tool permissions unchanged. Disabling a skill still allows the model to call the tool. Use [Tool Manager (工具管理)](tool_manager.md) to restrict calls.

The model receives the instructions as text. The plugin does not execute scripts or open files mentioned in the text. Keep secrets out of skills. Whether the model follows the guidance depends on the conversation and the model’s capabilities.

By default, AIgirl groups eligible skills into one block before the chat history. Presets can collect them in a pre-history slot or place or disable the **Skills (技能)** source, `skills.guides`, separately. A preset that omits this source sends no skills.

AIgirl reads saved skills when it first assembles a reply. A change saved while it waits for consecutive messages can affect that batch. Once the first step has been assembled, interruptions and later steps in that reply keep the same version.

## Limits and cost

Installing, editing, previewing, and assembling skills make no extra model calls. Skill text counts toward input tokens on every request that includes it and may add to the cost. Follow-up steps after a tool call are billed normally. The usual logging and history rules apply to model inputs and published messages.

In [config.toml](../../../plugins/skills/config.toml), `max_enabled_chars` defaults to 1,600 characters, including headings, function names, text, and separators. Every enabled skill counts toward this editing limit, even if a required tool is temporarily unavailable. Saving checks the combination for the scope you are editing, either global defaults or the current companion.

If a global edit, plugin update, or lower limit puts one companion over the cap, AIgirl leaves skills out of that companion’s requests. Chat still works. You can shorten the text or disable skills in stages. The instructions return once the total is within the limit.

## Install and store settings

The global library and companion settings follow **Settings → Appearance (设置 → 外观)**. Keep the host and plugin up to date together. The host discovers this plugin when run from source. In the installed app, select its ZIP under **Plugins → Manage plugins (插件 → 管理插件)** and restart. To build it, run this PowerShell command from the project root.

```powershell
New-Item -ItemType Directory -Force -Path runtime/plugin-packages | Out-Null
Push-Location plugins/skills
try {
    python -m zipfile -c ../../runtime/plugin-packages/skills-1.0.1.zip plugin.json plugin.py guides.py config.toml guides ui
} finally {
    Pop-Location
}
```

The plugin stores global definitions, built-in edits, and per-companion switches in its private host keys. Disabling the plugin stops it supplying instructions. Uninstalling the ZIP preserves the configuration for a reinstall with the same ID. Permanently deleting a companion follows the host’s retention rules. A new companion does not inherit the previous companion’s overrides.

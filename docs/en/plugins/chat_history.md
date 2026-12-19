# Search chat history

[简体中文](../../../plugins/chat_history/README.md)

When you ask about a detail from an earlier conversation, your companion can look up the exact words you exchanged. Search is limited to the current companion’s timeline.

Enable the plugin under **Plugins (插件)** when running from source. In the installed app, install the ZIP and restart AIgirl. A chat model with tool support can then use `chat_history__search`. In [Tool Manager (工具管理)](tool_manager.md), you can disable search for a particular companion or edit the tool and parameter descriptions the model sees.

## What the model gets back

Search accepts a literal keyword, a range of dates in local time, or both. It reads the local SQLite database, picks the most recent matches first, then returns them in chronological order with one neighboring message for context. Each result includes a message ID, local time, speaker role, and a flag indicating whether the message matched.

The defaults in [config.toml](../../../plugins/chat_history/config.toml) are `max_matches = 3` and `excerpt_chars = 240` per message. Longer messages show an excerpt around the keyword, with omissions marked. SQLite ignores case for ASCII characters. Keyword searches can find older messages even if their timestamps are unreliable. If nothing matches, the model receives an empty result.

## Cost and storage

The search itself makes no model calls and keeps no private database. The next chat model call includes the results and is billed according to actual usage. You can inspect the arguments and results in the operation record. Uninstalling the plugin removes the search tool.

## Build the ZIP

Run this command from `plugins/chat_history/`.

```powershell
python -m zipfile -c ../../runtime/plugin-packages/chat_history-1.1.1.zip plugin.json plugin.py config.toml
```

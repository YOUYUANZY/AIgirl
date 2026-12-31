# Plugin API v2

[简体中文](../../../harness_host/插件接口.md)

[Your first plugin](#add-a-dice-button-to-chat) · [Python API](python.md) · [Chat and models](chat.md) · [Plugin pages](pages.md) · [Bundling dependencies](workers.md) · [HTTP API](../api/README.md)

An AIgirl plugin can be as small as a single button or have its own pages, database, and background jobs. Each companion has one continuous timeline. Your plugin supplies the text or media to publish. The host stores and displays it, so people can still open messages after they uninstall the plugin.

Choose an API based on what starts the action.

| Goal | Start here | Example |
| --- | --- | --- |
| Run a command when someone clicks a button in chat | [Commands and buttons](python.md#commands-and-buttons) | The dice example below |
| Let a companion decide when to look up earlier messages | [Tools](chat.md#tool-selection-and-construction) | [Chat history](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/chat_history/plugin.py) |
| Mark breaks in history and provide a time lookup tool | [Material providers](chat.md#material-providers) | [Real time](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/real_time/plugin.py) |
| Turn a recording into a draft | [Speech transcription](chat.md#speech-transcription) | [Local transcription and upload consent](../api/media.md#transcribe-a-recording) |
| Insert emoji at the cursor without reading the draft | [Image picker](pages.md#image-picker) with `draft_insert` | [Stickers](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/stickers.md) |
| Manage content on a separate page | [Page messages](pages.md) | [Stickers](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/stickers.md) |
| Keep settings, files or a database across code updates | [Plugin data](python.md#plugin-data) | [Skills](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/skills.md), [Memory](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) |
| Organize information periodically while the app is open | [Background jobs](python.md#background-jobs) | [Memory](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) |

**Moving to v2.** Set `host_api` to `2`. Declare `plugin_storage` and use [`ctx.storage`](python.md#plugin-data) for settings and directories. The old storage methods have been removed. The host rejects v1 plugins at activation and leaves their old host database values untouched. Existing plugin files stay in place. If an old plugin blocks an application update, disable it, restart and then update the host and the plugin.

To propose a chat with no new user message, declare [event turns](python.md#event-turns) and request separate permission for each job.

## Add a dice button to chat

Click **Roll a die** under **更多工具** (More tools) in the chat composer. A message such as “You rolled a 4.” appears in the timeline. Python generates the number locally.

### 1. Write the manifest

Create an empty `dice/` directory for two UTF-8 files. Start with `plugin.json`. It tells the host where to load your code and which capabilities it needs.

```json
{
  "id": "dice",
  "title": "Roll a die",
  "version": "1.0.0",
  "host_api": 2,
  "requires": ["command", "placement"],
  "backend": "plugin.py"
}
```

### 2. Register the command and button

Save the following as `plugin.py` in the same directory.

```python
from random import randint

from harness_host.sdk import PartDraft


def roll(context, arguments):
    value = randint(1, 6)
    text = PartDraft("text", f"You rolled a {value}.")
    return {"value": value, "publish": {"parts": [text]}}


def activate(registry):
    registry.command("roll", "session", roll)
    registry.placement("composer.actions", "roll_button", "Roll a die", "roll")
```

At startup, the host calls `activate`. The `command` registration names the command `roll` and gives it `session` scope, which ties each invocation to one companion. The `placement` registration adds the button beside the composer. When someone clicks it, the host binds the current session to `context.session_id`, calls `roll`, and writes the returned `publish.parts` to that timeline.

### 3. Install and try it

**Run from source.** Set up the [development environment](../development.md) and put `dice/` under `plugins/` in the project root. Run the following from that root. The `--fake` flag selects the local test model. The separate `--data-root` keeps your test companions and messages in their own directory.

```powershell
./runtime/dev/Scripts/python.exe -B -m harness_host --fake --port 0 --data-root runtime/plugin-dev
```

Open the address printed after `HARNESS_URL`. Under **插件 → 已安装** (Plugins → Installed), check that **Roll a die** is running. Create a test companion, open **更多工具** (More tools) beside the composer, and click **Roll a die** twice. Look for two separate messages in the timeline.

**Share a desktop build.** Run this command inside `dice/`, or select both files and compress them together. Opening the ZIP should show `plugin.json` and `plugin.py` at the top level.

```powershell
python -m zipfile -c ../dice-1.0.0.zip plugin.json plugin.py
```

In a separate desktop instance, open **插件 → 已安装 → 从本地 ZIP 安装** (Plugins → Installed → Install from a local ZIP), select the ZIP, then quit and reopen AIgirl. Try the button, uninstall the package, and restart once more. If that instance has no source plugin with the same ID, the button disappears. The rolls stay in the conversation.

### 4. Test the command directly

To debug the command without clicking the button, send a request to the running host. Use the full name `dice.roll` in the path and replace `session_id` with an ID from `GET /native/sessions`.

```http
POST /native/commands/dice.roll HTTP/1.1
Content-Type: application/json

{"session_id":"6d3386f34a294a69974e34cb378133c1","arguments":{}}
```

On success, the host returns HTTP 200. Your plugin supplies `result.value`. The host assigns `result.publish.message_id` when it saves the message. Each successful call adds a new message.

```json
{
  "operation_id": "4990bdd62db74d6bb04c6be539280037",
  "result": {
    "value": 4,
    "publish": {
      "message_id": "1bcad131c8944d18823627b229394949",
      "media_ids": []
    }
  }
}
```

## Plugin lifecycle

The ID `market` is reserved for the built-in marketplace. It ships with the application, can be disabled, and has no ZIP replacement. A release build scans only that built-in directory. Put business plugins in ZIPs with a root-level `plugin.json`. The host retrieves the catalog from an immutable GitHub release, checks file sizes, SHA-256 digests and the package manifest, and saves the provenance of each installed slot. The catalog’s `release_revision` identifies the original release containing that ZIP. `source_commit` identifies the corresponding source code. The [HTTP API](../api/plugins.md#marketplace-and-desktop-updates) distinguishes built-in, project, official and local origins. Switching origins keeps the plugin’s private data, so ask for confirmation first. Treat installed code as read-only. The host blocks marketplace takeovers and replacement of official packages if the original files have changed or cannot be verified. Save any edits before manually replacing a local ZIP with another local ZIP. Activation and rollback both check the supported application range of official packages.

At startup the host selects one directory for each plugin ID, checks the manifest, and loads the entry point. The installed version shown in the plugin manager may differ from the running version.

| Action | Takes effect | What the host does |
| --- | --- | --- |
| Put the plugin in `plugins/<id>/` | At startup | Scans immediate subdirectories only, skips those without manifests, and enables newly discovered plugins by default. |
| Install a ZIP | Next startup | Extracts to a new directory and records the selection after extraction succeeds. An installed ZIP takes precedence over source with the same ID. |
| Update a ZIP | Next startup | Removes the old directory after successful activation. If activation fails, tries the previous working ZIP. |
| Disable a plugin | Next startup | Disables all sources for that ID. The setting belongs to the current data root. |
| Uninstall a ZIP | Next startup | Removes the ZIP installation. If matching source still exists, the host rediscovers and enables it by default. You can disable source plugins in the plugin manager. |

**Activation and cleanup.** Python entry points can use relative imports within the package. Extensions become visible once `activate(registry)` completes and all registrations pass validation. An activation failure affects only that plugin. Use `registry.on_dispose(close)` to register a zero-argument cleanup callback for resources you open. The host releases resources in reverse order on activation failure or normal shutdown. Restart after editing files or the manifest.

**Installation directories.** Each ZIP gets a directory under `<data-root>/plugins/<id>/<slot>/`. The installation record selects the active slot. The host prefixes Windows reserved names with an underscore on disk, so `con` lives in `_con` and keeps the ID `con`. At startup the host migrates registered packages from the older `<data-root>/packages/<slot>/` layout, preserving slots and enabled states. If migration fails, the host logs a diagnostic, uses the old directory if readable, and retries on the next startup.

**Data ownership.** Settings and files belong to the plugin ID and survive upgrades, changes of source, and ZIP removal. Your plugin maintains its own databases, indexes, and format migrations. Use [Context storage](python.md#plugin-data) to keep your code independent of installation paths, host tables, and other plugins’ private files.

> Install plugins only from sources you trust. Python backends and bundled workers run with the current user’s system privileges. The host uses `requires` to check compatibility. It cannot restrict Python’s access to local files.

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| A source plugin is missing from the manager | Check for `plugins/dice/plugin.json` and make sure the directory name matches the manifest ID. |
| Edited code still runs the old version | Compare `source`, `running_source`, `version`, `running_version`, and `pending_restart` in `GET /native/plugins`. Look for a ZIP with the same ID. |
| The plugin is installed but the button is missing | Check the activation error and operation ID in the manager. Inspect `commands` and `placements` in `GET /native/status` and make sure a companion is selected. |
| A command fails | Use `operation_id` to find the request in **操作记录** (Operation history) and check the [command error codes](python.md#command-errors). |

## Manifest and entry points

Each package contains one UTF-8 `plugin.json` file. Its top level is a JSON object. Duplicate keys are invalid.

| Field | Type | Requirements |
| --- | --- | --- |
| `id` | string | Required. Up to 30 characters, starting with a lowercase ASCII letter. Use lowercase letters and digits with single underscores as separators, as in `chat_history`. Keep the ID across updates. |
| `title` | string | Required. The plugin list displays this name. It must contain a non-whitespace character. |
| `version` | string | Required. Three numeric parts and an optional prerelease suffix, such as `1.0.0` or `1.1.0-rc.1`. |
| `host_api` | integer | Required. Currently `2`. |
| `requires` | string[] | Defaults to `[]`. Use capability names from `capabilities` in `GET /native/status`. |
| `backend` | string | Path to a `.py` file providing `activate(registry)`. Supply at least one of `backend` and `frontend`. |
| `frontend` | string | Path to an `.html` file. Also declare `page`. A plugin can have both a frontend and a backend. |
| `python_workers` | object | Defines independent Python components by name. Requires a `backend` and the `python_worker` capability. |

Use package-relative paths with `/` as the separator. For a page-only plugin, put the ready-to-run HTML, CSS, and scripts in one page directory.

## API index

| Task | Examples and reference |
| --- | --- |
| <a id="python-registration"></a>Register Python callbacks | The [Python API](python.md) covers registration, callback timing, read and write access, and return values. Register local names. The host adds the plugin ID, as in `dice.roll` for HTTP commands and `sample__greet` for tools. See `GET /native/status`. |
| <a id="chat-tools"></a>Build a chat tool | [Create a chat tool](chat.md#create-a-chat-tool) using two files. Make a call with the local test model and compare the tool result with the final reply. |
| <a id="interactive-chat"></a>Send and receive messages | [Interactive chat](chat.md#interactive-chat) covers `send_text`, `send_media`, and interruptions. Subscribe to `message_published` to act after each message commits. |
| <a id="message-quotes"></a>Quote messages | See [Message quotes](chat.md#message-quotes) for action registration and valid IDs for manual and tool-generated quotes. |
| <a id="turn-policies"></a>Assemble model input | [Materials and policies](chat.md#material-providers) covers `registry.context`, `registry.turn_policy`, and the difference between previews and live requests. |
| <a id="turn-facts"></a>Share structured data | Use [turn facts](chat.md#structured-turn-facts) to let other plugins read fields from versioned JSON sources. |
| <a id="history"></a>Search a conversation | The [context window](chat.md#context-window) controls which turns reach the model. [History queries](python.md#history-queries) support keywords, times, and message IDs in the current session. |
| <a id="image-library"></a>Connect an image library | See [Image libraries](chat.md#image-libraries) for imports, thumbnails, images in messages, and the chat picker. |
| <a id="image-candidates"></a>Offer images to the model | Use [image candidates](chat.md#image-candidates) to supply thumbnails with `ImageCandidate` and read the original only when sending. |
| <a id="background-jobs"></a>Schedule work | [Background jobs](python.md#background-jobs) schedule work per companion. [Tool subturns](python.md#tool-subturns) give a command, job, or tool its own temporary tool set. |
| <a id="plugin-pages"></a>Build a plugin page | The [page guide](pages.md) includes a working example, theme styles, and a `postMessage` reference. |
| <a id="on-demand-data"></a>Load data on demand | [Tool selection](chat.md#tool-selection-and-construction) determines when to offer media delivery. [Page data](pages.md#page-data) supports individual resources by name. |
| <a id="structured-logs"></a>Write logs | See [Structured logs](python.md#structured-logs) for event types, tags, summaries, and write receipts. Pages can [fetch details separately](pages.md#operations-and-logs). |
| <a id="operation-history"></a>View operation history | See [Operations and logs](pages.md#operations-and-logs) to learn how a page can handle the history view, receive operation IDs, and locate messages. |
| <a id="python-workers"></a>Bundle Python dependencies | [Bundling private libraries](workers.md) walks through an independent worker, build targets, dependency directories, timeouts, and cleanup. |

# AIgirl architecture

[简体中文](../architecture.md)

AIgirl runs on a single Windows computer. The desktop app manages the window and process lifecycle. The Python host owns sessions and storage. The execution engine runs the model and tool loop. Plugins extend the host through public interfaces.

[Processes and data](#processes-and-data) · [Interruptions](#interruptions-and-cancellation) · [Plugin design](#plugin-design) · [Trace a reply](#trace-a-reply)

![The desktop client talks to the host, which runs the engine, stores messages, and loads plugins. Plugins can request separate workers.](architecture.svg)

## Processes and data

Several components in the diagram share a process. The host loads the execution engine and each plugin's Python entry point directly. Plugins can declare separate worker processes for libraries they need.

| Component | Responsibility | Source |
| --- | --- | --- |
| Desktop client | Tauri creates the WebView2 window, starts the Python host, and reads the local server address. Closing the window stops the host by default. With tray mode on, it hides the window and keeps the host running. | [main.rs](../../harness_desktop/src/main.rs) · [Tray](../../harness_desktop/src/tray.rs) · [Host startup](../../harness_host/__main__.py) |
| UI | JavaScript manages input, drafts, and message display. The desktop window and the development browser use the same HTTP API. | [app.js](../../harness_host/web/app.js) · [Routes](../../harness_host/http.py) |
| Application host | Validates requests, schedules replies, stores messages, manages plugins, and records model calls and tool results for each operation. | [interactive.py](../../harness_host/interactive.py) · [reply_store.py](../../harness_host/reply_store.py) |
| Execution engine | Takes the assembled messages, model, and tools. Runs model steps, matches tool results to calls by ID, enforces step limits, and tracks usage. | [executor.py](../../harness/executor.py) · [metering.py](../../harness/metering.py) |
| Plugins | Register context, tools, commands, pages, or background jobs. Plugins submit messages through the SDK and maintain their own data. | [sdk.py](../../harness_host/sdk.py) · [Plugin loader](../../harness_host/plugins.py) |

The host listens only on `127.0.0.1`. Each running instance has exclusive use of its data directory. Plugin API v2 keeps each plugin's settings, files and caches under `plugin_files/<plugin ID>/`. The first key-value write creates `settings.sqlite3`. Updating the code switches installation directories. The host doesn't automatically import plugin settings from its old database. The SQLite database `host.sqlite3` stores structured records such as sessions, messages, and operations. Media, settings, and plugin resources also use local files. Before migrating, quit the app and [back up the entire directory](install.md#backup-and-uninstall).

## From input to reply

Scripts that need a complete reply can wait for `POST /native/sessions/{session}/messages`. Basic text mode uses this synchronous endpoint too. With a tool-capable model and interactive chat enabled, the desktop app uses the [interactive chat API](api/chat.md#interactive-chat) so you can keep typing while the model works.

1. The client sends a message to `POST /native/sessions/{session}/inputs`. The host saves the original text and returns `202 Accepted` with a reply operation ID. The model may not have received a request yet.
2. By default, the host waits 800 ms after the last user message. It saves each message separately so the next model request can read several at once. You can change the delay in Chat timing.
3. Before each request, the host collects new input. The engine runs the model and its tools. A single `send_text` call can publish several messages in sequence, each with its own ID.
4. The client polls `reply-state` and reads new timeline entries by passing the last message ID it saw to `messages?after=`.

### What reaches the model?

Interactive chat uses the [built-in system prompt](../../harness_host/prompts/CHAT.md) or the version saved for this instance. Presets arranges instructions, skills, memory and history for the selected companion. The model and preset revision are fixed at the start of a turn. Switching either affects the next turn.

The [host](../../harness_host/prompt_tags.py) labels each section before calculating the context budget. For example, `<system_card>` contains shared instructions, `<material>` identifies plugin content and `<preset>` marks system entries from a preset. [Previews](api/turns.md#preview-model-input) and live requests use the same assembly logic. Original chat messages retain speaker roles. Tool arguments and results keep their protocol format.

## Interruptions and cancellation

Suppose a reply to message 41 has two parts. You add something just after the first part appears. What happens to the second part?

| Step | Timeline | Host behavior |
| --- | --- | --- |
| 1 | The model sees user message 41. | The host records the latest user message the request has seen, `seen = 41`. |
| 2 | Assistant message 42 commits. | The first part can be displayed and quoted immediately. The latest user message is still 41. |
| 3 | You send message 43. | The host appends it to the timeline for the next model request. |
| 4 | The earlier reply tries to publish its second part. | The latest user message is now 43. It differs from `seen`, so the host blocks the stale message and keeps message 42. |

The check uses the **latest user message ID**. Comparing against the last entry in the whole timeline would let the assistant's own message 42 interrupt the rest of its reply.

The [reply store](../../harness_host/reply_store.py) checks that the reply is still active and that the latest user input hasn't changed within the same write transaction. If a send and an interruption race, database commit order decides the outcome. The [scheduler](../../harness_host/interactive.py) connects to the [execution engine](../../harness/executor.py) through `before_request` and `after_step` so the next step can see the new input.

A model request or tool call already in flight may finish. When a step is interrupted, the host can discard stale text and keep tool calls paired with their results. Stopping a reply prevents further publication. Messages already sent and usage already incurred remain available. Resuming starts a new run with the current model settings.

## Proactive conversations (experimental)

The [Proactive conversations plugin](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/proactive.md) keeps each companion's schedule, appointments and progress. When a check-in is due, it proposes an event turn to the [host](../../harness_host/event_turns.py). The host checks [permissions](api/plugins.md#event-turn-permissions), pause status, expiry and the timeline. An eligible turn receives an `<event>` as input. The host doesn't add a fabricated user message to the timeline.

The event turn uses the same model, tools and publication process as interactive chat. The companion can stay silent. Requests already made still count toward usage. If you send a message, the host keeps published messages, blocks any remaining parts and starts a regular reply. Interrupted event turns can't be resumed manually.

Granting permission on the desktop also enables tray mode. Jobs cannot run after the app quits or while Windows sleeps. Expired appointments are skipped. Disabling the plugin immediately revokes its permission and requests that dependent proactive replies stop.

## Plugin design

### What survives an uninstall?

Voice owns voice profiles, reference recordings, and the synthesis engine. When a message is published, the host stores the audio, its text, and its place in the timeline. Old voice messages remain playable after you disable the plugin. Third-party plugins can also publish through the [SDK](sdk/README.md) without writing to the host database directly.

The built-in marketplace shows available versions. The host verifies the release source, file size and SHA-256 digest, records plugin choices and manages the Installed view. The app and plugins each use the latest immutable release in their own GitHub repository. The Windows launcher switches app versions after exit and restores the previous program if a trial fails. See the [distribution API](api/plugins.md#marketplace-and-desktop-updates).

At startup, the host selects an installation for each plugin ID, checks that `host_api` is `2` in `plugin.json` and the required capabilities are available, and makes the registered extensions available after activation succeeds. If an updated ZIP fails to activate, the host tries the previous working package. Installations, updates, and changes to enabled status take effect on restart. See [Plugin lifecycle](sdk/README.md#plugin-lifecycle).

### Why are Presets and Voice separate downloads?

Presets uses V8 to run templates. Speech recognition depends on PyAV and sherpa-onnx. Each plugin stores its libraries in its own `dependencies/` directory. The host starts separate Python workers on demand with the same interpreter and separate module search paths. This allows different library versions to coexist at the cost of process startup and interprocess communication.

You provide the local speech models. Some synthesis models run with the bundled sherpa-onnx library. CosyVoice and Qwen3-TTS use a separate Python environment. Cloud transcription and synthesis require credentials and user consent and may incur charges. Workers isolate dependencies but still run with your Windows account's permissions. Load only trusted plugins. See the [worker lifecycle implementation](../../harness_host/plugin_workers.py) and the [worker tutorial](sdk/workers.md).

### Why keep memory separate from chat?

The timeline keeps the original messages. A model's context window limits how much of that history it can read in a single request. The [Memory plugin](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) maintains editable persistent notes, journal entries, and summaries. It provides them through context and search tools. Editing a summary leaves the original conversation intact. Automatic organization makes extra model calls. Memory is off by default for each companion.

## Trace a reply

Start the local echo model and send a message using the [HTTP quick start](api/README.md#your-first-conversation). Save the returned `operation_id` and look it up in [Operations and usage](api/operations.md). For interactive input, use `reply_operation_id` from the receipt to follow the reply.

| Question | Where to look |
| --- | --- |
| The request timed out. Did the host save the input? | [Check the status](api/operations.md#status-and-cancellation) using the original operation ID and inspect the timeline before retrying. |
| Which tools and context went into the request? | Check the configuration with [a turn preview](api/turns.md#preview-model-input), then inspect [the actual model call](api/operations.md#individual-model-calls). |
| A tool returned a result. Why is there no message? | Compare [tool execution records](api/operations.md#tool-execution) with the message IDs. A result feeds the next model step. Only committed messages appear in the timeline. |

[Developer guide](development.md) · [Plugin SDK](sdk/README.md) · [Home](../../README.en.md)

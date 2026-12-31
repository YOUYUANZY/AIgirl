# Chat extensions and turn assembly

[简体中文](../../../harness_host/sdk-docs/chat.md)

[Plugin API v2](README.md) / Chat · [Python API](python.md) · [Page messages](pages.md)

[Example tool](#create-a-chat-tool) · [Tool options](#tool-selection-and-construction) · [Interactive chat](#interactive-chat) · [Quotes](#message-quotes) · [Images](#image-libraries) · [Transcription](#speech-transcription) · [Materials](#material-providers) · [Policies](#turn-policies) · [Facts](#structured-turn-facts) · [Window](#context-window)

## Create a chat tool

The [dice button](README.md#add-a-dice-button-to-chat) runs when someone clicks it. This example gives the model a tool it can call. The tool writes a `greeted` event to the operation history and returns a greeting to the model.

Create `plugin.json` under `plugins/sample/`.

```json
{
  "id": "sample",
  "title": "Local example",
  "version": "1.0.0",
  "host_api": 2,
  "requires": ["tool", "event", "interactive_reply"],
  "backend": "plugin.py"
}
```

In the same directory, create `plugin.py`. The factory and preview share one tool description. You can keep longer role instructions or sets of examples in UTF-8 Markdown files and ship them with the plugin.

```python
from langchain_core.tools import tool


def activate(registry):
    description = "Get a greeting for this conversation. Use send_text to send the result."

    def greeting(context):
        @tool(description=description)
        def greet() -> str:
            context.event("greeted", {})
            return "Hello"
        return greet

    registry.tool("greet", greeting, description=description,
                  interactive=True, produces_media=False)
```

Follow the [source setup instructions](README.md#3-install-and-try-it) to start the host with `--fake`. Select a test companion and send the following message.

```text
!tool sample__greet {}
```

The local test model calls `sample__greet` once. Open **操作记录** (Operation history) for that message. You’ll see the `greeted` event and the tool result “Hello”. In chat, the test model replies “工具执行完成。” (Tool execution complete.) In a live chat the model decides when to call a tool and how to use the result. The `!tool` shortcut is specific to the local test model.

## Tool selection and construction

```text
registry.tool(name, factory, *, when=None, description=None, interactive=False,
              available=None, args_schema=None, title=None, definition_mode="factory",
              requires_tools=None, produces_media=None, event=False)
```

1. The host filters tools by enabled state, chat mode, `when` conditions, and tool dependencies.
2. If present, `available` checks conditions in a read-only context. The tool manager, previews, and live selection can all run this check.
3. For a live reply the host calls `factory(ctx)` to construct a LangChain `BaseTool`. Keep construction in the factory and put model calls and usage reporting inside the tool function.
4. The model calls `plugin_id__tool_name`. The model can read ordinary results. You can also return media alongside the result.

| Parameter | Purpose |
| --- | --- |
| `when` | Accepts arrays of `session_ids`, `role_ids`, and `modes`. All specified conditions must match. An empty array matches nothing. |
| `interactive` | Set to `True` to make the tool eligible for interactive chat. Requires `interactive_reply`. |
| `available(ctx)` | Returns a boolean or an explanation such as `{"code":"voice_missing","reason":"Choose a voice for this companion"}`. Here `ctx.mode` is `tool_selection` or `interactive_tool_selection` and `ctx.turn` is empty. |
| `description`, `args_schema` | Previews read the description and argument model. An omitted description appears as `null`. In the default `factory` mode the factory supplies the live description, subject to any saved override. |
| `title`, `definition_mode` | Declare `tool_definitions` for a custom title or `"declared"` mode. A declared definition needs a description and a Pydantic v2 argument model. The host applies global and per-companion overrides to a copy for this turn while preserving validation. |
| `requires_tools` | Requires `tool_definitions`. Declare dependencies by delivery mode, `interactive` or `synchronous`. For example, `{"interactive": ["send_media"]}`. |
| `produces_media` | Set to `True` if the tool can return sendable media and `False` for text-only tools. If omitted, the host assumes the tool may produce media. |

After selection, interactive chat checks whether `send_media` has a media source. It keeps the delivery tool if explicitly enabled or required by another tool. If a factory produces an argument schema inconsistent with the registration, the host records `tool_definition_mismatch` and excludes that tool and its dependents for the turn. Delivery instructions reflect the final set of successfully bound tools.

`ctx.list_tools()` returns the active tools and their model-facing descriptions. Each entry in the `host.tools` v1 fact has `id`, `owner`, and `name`. A page can [preview or edit tool settings](pages.md#tool-and-model-settings).

### Tool cards and input

- `registry.tool_view(tool_id, present_call, present_result)` registers two display functions for a tool owned by this plugin. Each takes a stored call record and returns a JSON object that can override `title, summary, fields`. The host shows a generic card if the plugin is disabled or a callback fails.
- Declare `dispatch_input` to call `ctx.dispatch_input()` while an interactive tool is running. If the host can verify the latest user message against this step’s actual input, it returns `message_id, ordinal, text, created_at, reply_to_message_id`. Otherwise it returns `None`. During interruptions, work from the messages visible to this step. Check the user’s words before inferring intent, since tool arguments and quote selections can reflect the model’s interpretation.

## Interactive chat

The main turn uses the host tools `send_text` and `send_media`. Each send takes a model step of its own. The `finish` argument defaults to `true` for both tools, so the reply ends after successful publication. Pass `false` explicitly to keep working in this turn. Replays of older records preserve the former default of `false` for omitted values.

| Call | Publication |
| --- | --- |
| `send_text(text="Good night")` | One message. Even if the UI displays separate lines, they share one original text, one ID, and one publication event. |
| `send_text(messages=["One moment", "Found it"])` | Transforms and commits each message separately, in order. Supply either `messages` or `text`. The array must be nonempty, each string must contain non-whitespace text, and there is no item limit. A group-level `reply_to` applies to the first item only. |
| `send_media(ref="…")` | Uses a temporary media reference from this reply. After commit, the host assigns a permanent media ID and associates it with the preparation tool and delivery call. |

A successful sequence receipt lists `message_ids` in delivery order. If a transform changed the text, `changed` maps message IDs to the published text. For unchanged messages the receipt only needs the identifiers.

For consecutive user messages or follow-up assistant messages, the host waits according to the instance’s timing settings and checks for interruptions again before sending. After an interruption, the host still accounts for tools already dispatched. Older requests awaiting dispatch receive `input_advanced`. Committed messages remain in history, and subsequent requests see only the delivered part of the sequence.

Each incoming message in interactive chat uses the ID of the operation that received it. Each assistant message uses the reply operation ID. In synchronous chat both messages share the send and reply IDs. Use [publication events](python.md#event-subscriptions) to update indexes after a message commits.

### Event turns

An authorized session job can propose an interactive chat turn without a new user message. To participate, declare `event_turn` in the manifest and pass `event=True` separately to each compatible `tool`, `context`, `fact`, `turn_policy`, or `transform` registration. The default is `False`. Providing tools or materials grants no permission to start a turn. See [Background jobs](python.md#background-jobs) for the proposal interface.

- `ctx.trigger` is available during tool selection and policy resolution. Ordinary chat uses `"normal"`, event turns use `"event"`. Tools and transforms must also support interactive chat. The host checks compatibility, the job's permissions and current settings before resolving dependencies. For example, if the job lacks permission for `send_media`, tools that depend on it drop out of `ctx.list_tools()`.
- A tool that sends data externally calls `ctx.declare_external(target)` for each destination in `available(ctx)`. In an event turn, call `ctx.authorize_external(target, call_id)` with the same destination and a unique call ID immediately before dispatch. Stop if the check fails. Report usage under the same ID after dispatch. Recheck both the selected service and the grant when the user changes providers.
- `ctx.turn.input`, `ctx.turn.input_created_at` and `ctx.dispatch_input()` are all `None`. History ends at the last message confirmed on acceptance. The model can quote visible history. The `current` selector is unavailable. A valid incoming message starts a normal user turn. Already published messages stay in the timeline.
- Before publishing its first message, the model can end the turn by calling the host tool `stay_silent` alone with empty arguments. This also works with mandatory tool delivery. Only an explicit decision to stay silent completes a turn successfully with zero messages. Model and external requests already dispatched still count toward usage.

### Text transforms

Register `registry.transform(name, handler, *, stage="before_store", interactive=False, event=False)`. The callback `handler(ctx, text)` returns a new string.

| Stage | Timing |
| --- | --- |
| `before_store` | Synchronous chat transforms text after execution. For interactive chat also set `interactive=True` and declare `interactive_reply`. The host transforms ordinary final text and each `send_text` message separately before committing it. |
| `display` | Derives a display copy in a read-only context. |
| `speech` | Derives a copy for speech synthesis in a read-only context. |

Each message transform gets a separate context with access to the turn and diagnostic recording. An exception or blank result prevents publication of that message. Earlier commits remain intact. Commands publish the text they return directly.

## Message quotes

Declare `message_quote` and call `registry.message_quote("引用")` in `activate` to register **引用** (Quote). If several plugins register the action, the host takes the first in plugin ID order. The `message_quote` field of `GET /native/status` returns `{owner, title}`. The host stores quote relationships with messages, so they survive uninstallation.

For manual quotes pass `reply_to_message_id` in the HTTP request. The interactive text tool accepts an optional `reply_to` string.

| Value | Selection rule |
| --- | --- |
| `current` | The latest identifiable input visible to this step. |
| `text:fragment` | A nonblank, contiguous, verbatim match against visible text. Delivery requires a unique match. |
| `pick:group:number` | Select from the same candidate snapshot in presentation order, starting at 1. |
| `id:message_id` | Use a `message_id` from a delivery receipt in this reply. |

Multiple matches return `quote_target_ambiguous` with `count, first, last` under `choices`. Once a target leaves the visible window its old number expires and the tool returns `quote_target_unavailable`.

## Image libraries

The host composer accepts regular chat photos. A model that supports images and tools can use `read_chat_image(media_id)` to view a published image in the current session. A `media_id` identifies stored media, while a `ref` is valid for delivery only in the current reply.

To provide a library, declare `page` and `image_library`, supply a frontend entry point, and register `registry.image_library(resolve=..., describe=..., import_file=..., thumbnail=...)`.

| Callback | Result |
| --- | --- |
| `resolve(ctx, id, lore)` | Read only. Returns an image `PartDraft` with a neutral description. |
| `describe(ctx, id, lore)` | Read only. Returns usage notes visible to `ctx.session_id`. |
| `import_file(ctx, filename, data)` | Validates the actual image and returns JSON. Supports PNG, JPEG, WebP, and GIF. |
| `thumbnail(ctx, id)` | Returns `(bytes, mime)`. |

Raise `image_missing` for missing assets. An image part can refer to an item in this plugin with `{owner, id, lore?}` in `payload.image_ref`. This lets the host look up current usage notes after publication. A message command can call `ctx.published_image(media_id)` to retrieve a published image in the current message. See the [image picker](pages.md#image-picker) for frontend interaction.

### Image candidates

An interactive tool can use LangChain’s `content_and_artifact` to return an ordinary result and a list of `PartDraft` images or audio clips. The model receives `media: [{ref, kind, content}]`. For ordinary media parts, it receives descriptions and references only.

To let the model choose images visually, declare `candidate_images` and check `ctx.turn.vision` for this turn’s image capabilities. Unknown capability is `None`. Include `ImageCandidate(asset_id, content, resolve, preview=None)` in the artifact list.

- `preview()` reads thumbnail bytes only when the adapter prepares the model request. Supported formats are PNG, JPEG, WebP, and GIF. The size limit is 8 MiB and the longest side may be at most 224 pixels. The host uses the first frame and removes file metadata.
- `resolve()` returns an image `PartDraft` only when selected for delivery. Both callbacks should recheck access for this session within their own read transaction and return `None` if access has expired.
- Thumbnails and user images share the step’s transport and budget. Pixels accompany only the first request that consumes a result. An interruption cancels pending attachments. The host checks access and remaining budget per image, recording attachment counts and reasons for budget skips. Page previews, drafts, and diagnostics expose text, identifiers, and request metadata only.

## Speech transcription

Declare `transcription` and register `registry.transcriber(name, title, handler)`. When someone submits a recording, the host validates the session and format. The request body is limited to 8 MiB. The handler `handler(ctx, audio: bytes, mime: str)` receives a `transcription` context and returns recognized text. It can check cancellation, write events, and report actual usage.

Blank text ends the operation with `speech_not_recognized`. On success the desktop app appends the text to the draft where recording started. Recording bytes are used only for this transcription.

Keep the three arguments for local recognition. If the handler sends recordings to an external service, declare its destination with the keyword-only `upload_target` argument. Give each service a distinct provider ID and a recognizable name.

```python
registry.transcriber("local", "Local transcription", local_handler)
registry.transcriber("cloud", "Cloud transcription (charges may apply)", cloud_handler,
                     upload_target="speech.example.com/workspace-a")
```

Use a public host or service identifier that includes the region or workspace when relevant. The string must be 1–255 characters long. Each slash-separated segment starts with an ASCII letter or digit and may also contain `.`, `_` and `-`. The identifier appears in the consent prompt, settings and operation details. Keep credentials, full URLs and query parameters out of it. Send the recording only to the registered destination. Register again if the destination changes. For each recording the host checks the provider, destination and [one-time or persistent permission](../api/media.md#transcribe-a-recording) before calling the handler. Persistent permission covers all companions in this instance. Users can switch back to asking each time.

## Turn snapshot

`ctx.turn` is a read-only snapshot of the current chat turn or preview. It exposes `operation_id, session_id, role_id, model_id, mode, trigger, input, tools, limits, now, input_created_at`. A preview has no operation ID. Step information includes `max, used, reserved_for_main, source`. Each model limit records its source, with unknown values left as `None`.

For material providers on the first step, `history()`, `history(message_id)`, and `history_page()` all stop before the initial input. The policy places that input separately. Subsequent inputs are appended in commit order.

## Material providers

Use `registry.context(name, provider, *, when=None, source=None, event=False)` to supply text to a chat. The callback `provider(ctx)` can return a string, `None`, a material object, or a sequence of materials. An ordinary material object supplies `text, position` and optionally `source_message_ids`. Positions are `before_history` and `before_current_input`. In an event turn, the default policy places the latter immediately before the system event.

This example registers a public material source in `activate`. A policy can place the material before history by referencing its ID.

```python
from harness_host.sdk import MaterialSource


def activate(registry):
    def name(ctx):
        return f"The current companion is {ctx.companion_name}."

    registry.context("name", name, when={"preview": True},
                     source=MaterialSource("Companion name"))
```

- The `when` conditions match those for tools. Adding `preview=True` lets the host call the provider in read-only previews. Other materials appear as `pending` in previews.
- To expose a source, declare `material_sources` and pass `MaterialSource(title, position="before_history", readable=True, copyable=False)` as `source`. The host assigns `plugin_id.registration_name`. A public material is a string or object. Any explicit position must match the declared position. You may supply a stable, unique `item_id`.
- With `readable=False`, previews and policies cannot see the text. The host can still pass it to the model by reference. Only readable material can set `copyable=True`.

### Annotate history from a material source

Declare `context`, `material_sources` and `material_projection`. Register a readable source with `registry.context(..., source=..., when={"preview": True}, history_projector=factory)`. For a selected source, the read-only `factory(ctx)` can return `None` or a pure `project(step, placements)` function even when there is no current material.

- Each historical position has an `id`, a `kind` and `source_refs` containing only visible `history:` references. A tool call and its receipts share a position. Current input, events and live interjections have no separate position.
- `step["sources"][ref]` contains `role`, `created_at` and the preceding visible timestamp `previous_at`, initially null. Expect repeated calls as the budget shrinks.
- Return a list or tuple of entries such as `{"target": place["id"], "side": "before", "text": "…"}`. Only supplied positions and `before` or `after` are valid. System annotations use the source title, count against the budget and carry the source ID in previews. Invalid results return 422 `turn_projection_invalid`.

`MaterialUse.history_projection` defaults to `None`, giving `TurnAssembly.project` precedence. Set `True` to combine both, or `False` to disable material annotations while keeping current material. See [Real time](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/real_time/plugin.py).

## Turn policies

Declare `turn_policy` and register `registry.turn_policy(name, resolve, assemble, *, event=False)`. Both callbacks are read-only. Call `ctx.turn_policy_references(name, option=None)` to list companions using this plugin’s policy and, optionally, a particular option.

### Resolve settings

`resolve(ctx, option, draft)` returns `TurnSettings`. Only a temporary preview supplies `draft`. A `title` is required. Use `revision` for the revision number and `data` to pass policy data through this assembly.

| Option | Meaning |
| --- | --- |
| `material_use` | `MaterialUse(sources, positions, excluded_sources, history_projection=None)` selects public sources, general positions, and sources to exclude. The host can skip unselected sources and skips private materials if no general positions are selected. Omit the option to collect all matching materials. |
| `facts` | [Structured facts](#structured-turn-facts) required or requested for this turn. |
| `generation`, `context_window_tokens` | Generation settings and a context window cap, described below. |
| `reply_delivery` | `"auto"` allows direct publication of ordinary text. In `"tools"` mode, interactive replies must use delivery tools. This requires a model with tool support and an enabled `send_text`. |

In `tools` mode the host appends delivery instructions to each step’s request. The model can read tool results and images first. If it finishes normally without sending, the host offers one correction with the unsent draft when the remaining step budget allows. Check published messages and tool receipts to confirm delivery.

### Assemble messages

`assemble(ctx, settings, inputs)` receives a sequence of `TurnInput` objects. Each has a turn-local `ref` and a `kind` of `role`, `material`, `history`, `input`, or `event`. Readable text appears in `text`. Public materials may also include `source, item_id, position, status, copyable`.

Return `TurnAssembly(items, missing_sources=())`. Arrange reference strings and policy-owned `PromptMessage(role, text, title)` objects in `items` in delivery order. Reference `input` exactly once in a normal turn. Event turns have no `input`. Include the string `"event"` exactly once so the host can insert a system message from `host.trigger`. The event cannot be merged into a `PromptMessage`. A missing or duplicate reference raises `turn_assembly_invalid`. An incompatible policy raises `event_policy_unsupported` and stays selected. In a preview, pending materials keep their place and skip conversion to model messages.

On a `PromptMessage`, use `source_refs` to identify history and current input combined into a new message. Use `name` for an API-compatible name. `TurnAssembly.diagnostics` supplies preview diagnostics. Declare both `turn_policy_state` and `plugin_storage` to submit private state with `state=PolicyState(key, expected, value)`. The host compares and writes before the first model request. A conflict returns `turn_state_conflict`. Previews only read state.

### Generation parameters

`generation` accepts finite numeric values for `temperature`, `top_p`, `frequency_penalty`, and `presence_penalty` and a positive integer for `max_output_tokens`. The host’s compatible adapter supports all five. Custom models receive their [registered fields](python.md#provide-a-model). The lower of the policy and model limits caps output. The adapter receives the output limit as `max_tokens`. The remaining field names carry through unchanged. All main-turn steps share these values.

### Structured turn facts

A provider declares `fact_source` and registers `plugin_id.key` with `registry.fact(key, version=1, title=..., schema=..., resolve=..., when=..., event=False)`. Filter by session, role, or mode with `when`. The `chat` mode covers all chats. Use `synchronous` or `interactive` for a specific delivery mode.

Supply an inline, typed JSON Schema in `schema`. Nullable fields, nested objects, and arrays are supported. List object fields in `properties` and set `additionalProperties: false`. The read-only callback `resolve(ctx)` returns existing JSON data suitable for sharing. Adding optional fields can keep the same version. Increment the major version when changing an existing field’s type or meaning.

Consumers declare `turn_facts`. Call `ctx.describe_facts()` for names, major versions, owners, and schemas. Built-in sources include `host.now`, `host.trigger`, `host.current_input`, `host.history`, and `host.tools`.

`host.trigger` v1 provides `kind, local_now, timezone, last_user_at, last_message_at, since_last_user_seconds, since_last_message_seconds`. The host calculates intervals in UTC up to the current input time for user turns and the snapshot time for event turns. An interval is `None` when the corresponding history is missing or the clock moved backward. Trimming history leaves this snapshot unchanged. When rendering `<event>`, the host shows the current time and the last user message in local time. If the assistant spoke last, the event lists that message separately. Each elapsed time comes from its own interval and is omitted when unknown. During event turns, reading `host.current_input` returns `{"status":"unavailable","reason":"source"}`. Marking it as required raises `fact_dependency_unavailable`.

This query reads publication times for the last three messages.

```python
times = ctx.read_facts({
    "id": "host.history",
    "version": 1,
    "slice": {"start": -3},
    "field": "created_at",
})
```

Negative indices count from the end. Slices include the start and exclude the end. Use `"at": -1` for the last item, which returns null on empty history. History follows publication order. The current input appears separately. Missing times remain null. Unpublished input has no publication ID or ordinal.

A policy supplies a tuple of `FactDependency` objects in `TurnSettings.facts`. Each specifies `id, version, required` and can name the consuming entry in `declared_by`. The host resolves each selected source once per turn.

| Status | Fields and handling |
| --- | --- |
| `ready` | The result appears in `value`. |
| `unavailable` | The `reason` is `source` or `version`. |
| `failed` | The `code` is `fact_provider_failed`. |

A missing or failed required source returns 409 `fact_dependency_unavailable` before material collection. The policy decides how to handle optional sources. Reading an undeclared external source returns 422 `fact_undeclared`. Without a turn snapshot the host returns 409 `fact_snapshot_missing`.

Previews can sample public fields. For a policy’s own variables, read the sampling request from `ctx.preview_binding` and return `TurnAssembly.sample={"value": ...}`. The host truncates the result according to preview settings.

### Context window

The host keeps or removes all assistant messages from one event turn as a group. The system event stays out of history. When present, the previous reply’s `<delivery_record>` precedes its first retained part. For window annotations, `event` has no corresponding message in `step["sources"]`. If only system instructions remain after trimming for native Anthropic or Gemini requests, the host returns `event_history_required` before committing policy state or dispatching the main request.

A policy can narrow the window with `TurnSettings.context_window_tokens`. The host takes the smallest known limit across this setting and the model window. It estimates message and tool costs offline with the bundled `cl100k_base` vocabulary, reserves known output space, and removes older history a turn at a time. The preview reports `context_budget`. For tools without `args_schema`, it estimates only the name and description. Live requests use the actual tool definitions.

Declare `window_projection` and set `project=callback` on `TurnAssembly` to insert system annotations such as timestamps into the history selected for the request.

1. `callback(step, placements)` receives ordered positions. Each has a string `id`, a `kind`, and ordered `source_refs`. A tool call and its result form one `tool_group`.
2. Read `role, created_at, previous_at` from `step["sources"][ref]`. New input in later steps uses `live:<message_id>`.
3. Return an ordered list of `{target, side, text, entry_id}` objects. Set `side` to `before` or `after`. Annotations count against the input budget.

The host may shrink the candidate window and call this function several times. Read only data frozen for this turn. Avoid file writes, counter changes, and model requests. Invalid results return 422 `turn_projection_invalid`.

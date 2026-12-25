# Python API reference

[简体中文](../../../harness_host/sdk-docs/python.md)

[Plugin API v2](README.md) / Python · [Chat and models](chat.md) · [Page messages](pages.md) · [Workers](workers.md)

[Registration](#registration-and-execution) · [Commands](#commands-and-buttons) · [Storage](#plugin-data) · [History](#history-queries) · [Events](#event-subscriptions) · [Jobs](#background-jobs) · [Models](#models-and-model-uses) · [Subturns](#tool-subturns) · [Operations](#operations-and-usage) · [Logs](#structured-logs)

## Registration and execution

The plugin entry point receives a [`Registrar`](../../../harness_host/sdk.py). Register callbacks in `activate(registry)`. At runtime the host passes a `Context` to each callback. This guide calls it `ctx`. Keep it local to the operation, since the next invocation may belong to a different companion.

Once a command, action, transcription or job returns or raises, its context loses access to model calls and usage reporting. Chat contexts lose that access when preparation fails or execution ends. Use `ctx.check_cancelled()` at a safe stopping point. It raises `PluginError` with code `operation_cancelled` and status 409 on cancellation. Pass a short message to customize the error. With no operation it returns immediately. Use `ctx.cancel_requested` for a boolean check.

Names must be unique within each registration type in a plugin. Duplicates raise `ValueError`. Registration methods return a function that removes the registration. Calling it more than once is safe. The lookup method `registry.python_worker(name)` returns a [worker handle](workers.md) for an existing component. Use `registry.on_dispose(handler)` for cleanup. The host calls `handler()` without arguments on disposal.

| Callback | Permitted work |
| --- | --- |
| `activate` and tool factories | Register extensions or construct tools. Put model calls and usage accounting in the execution handler. |
| Page data, material previews, availability checks, turn policies, job checks, display and speech transforms | Read only. The host rejects attempts to write private data or events. |
| Live material providers, dispatched tools, ordinary commands, message actions, transcription, ordinary background jobs | Run models within the operation’s budget, report usage, and write data. |
| Pre-storage transforms, publication listeners, and completion listeners | Record events and maintain local state. These callbacks cannot start new model requests or report usage. |

`ctx.mode` identifies the current phase. The host populates `ctx.operation_id`, `ctx.session_id`, and `ctx.message_id` when the corresponding targets exist. During chat and previews, `ctx.turn` provides a [read-only turn snapshot](chat.md#turn-snapshot). It may be `None` during other operations. Long-running handlers can check `ctx.cancel_requested` and stop at the next safe point.

## Commands and buttons

```text
registry.command(name, scope, handler, *, input_schema=None)
registry.placement(placement, name, label, command, *, arguments=None)
registry.action(name, title, invoke)
```

`handler(ctx, arguments)` receives a JSON object. Supply a JSON Schema Draft 2020-12 schema in `input_schema` to validate arguments before the handler runs. For `placement`, use the command’s local name in `command`. The button sends the fixed object in `arguments`, which defaults to `{}`. At activation the host checks that the command exists, its scope matches the placement, and the button’s arguments satisfy the schema.

| `scope` | HTTP request targets | Button placements |
| --- | --- | --- |
| `global` | Omit the session and message IDs | All positions below, plus `settings.entries` in **管理插件** (Manage plugins) |
| `session` | `session_id` | `composer.actions` in **更多工具** (More tools) and `session.panel` in the companion sidebar |
| `message` | `session_id` and `message_id` | `message.actions` under **更多操作** (More actions) on a message |

If the only input you need is the target message ID, register an `action`. The host verifies that the message belongs to the current session, then calls `invoke(ctx, message_id)`. Return a JSON value. To collect additional arguments from the user, submit a command from a [plugin page](pages.md).

### Return values and publication

A command can return any JSON value. The host wraps it in `{"operation_id": "...", "result": ...}`. A session or message command can also include `publish` in a returned dictionary. This command handler expects a photo in the plugin package.

```python
def send_photo(ctx, arguments):
    photo = ctx.media("assets/lake.png", "image", "Sunset by the lake", "image/png")
    return {"publish": {"parts": [photo]}}
```

The host validates `parts` and commits them as one message. In the response, `result.publish` becomes `{message_id, media_ids}`. The host uses the command’s text directly, bypassing chat transforms. Any data your plugin writes itself and any external requests are separate from the message transaction. If publication fails, check those outcomes independently.

| Part | Constructor |
| --- | --- |
| Text | `PartDraft("text", "Message text")`. Import `PartDraft` from `harness_host.sdk`. |
| Packaged media | `ctx.media(filename, kind, content, mime)`. Supply a `filename` relative to the plugin root. |
| Generated media | `ctx.media_from_bytes(kind, content, mime, data)`. The `data` argument must contain nonempty `bytes`. |

For media, supply a readable, nonblank description in `content`. The `image` kind accepts `image/png`, `image/jpeg`, `image/webp`, and `image/gif`. The `audio` kind accepts `audio/wav`, `audio/mpeg`, and `audio/ogg`. After publication, the host retains the media and its permanent ID.

### Command errors

| HTTP | Code | What to check |
| --- | --- | --- |
| 400 | `command_target_invalid` | Do the session and message IDs match the scope? |
| 400 | `invalid_publication` | Is there a session, a nonempty list of parts, and readable content? |
| 404 | `command_missing` | Is the plugin active? Does the path use `plugin_id.command_name`? |
| 404 | `session_missing`, `message_missing` | Does the target still exist? Does the message belong to this session? |
| 409 | `operation_cancelled` | The user requested cancellation. Check what has already run. |
| 422 | `command_arguments_invalid` | Does the arguments object match the registered schema? |

For errors the user can resolve, import `PluginError` with `from harness_host.sdk import PluginError`. For example, `raise PluginError("entry_missing", "This entry was deleted. Refresh the list.", 404)`. Use a stable code and a short message suitable for display. Keep credentials, raw provider exceptions, and full third-party responses out of user-facing errors.

## Plugin data

Declare `plugin_storage` in `requires` to use `ctx.storage`. Missing declarations result in 403 `capability_missing`. The first write creates `plugin_files/<ID>/settings.sqlite3` for this plugin in the current instance. Keys must be nonempty strings. To scope a key to a companion, include `ctx.session_id`. The [page context](pages.md#page-data) reads `page:<session_id>` and returns null without the storage capability.

| Method | Behavior |
| --- | --- |
| `ctx.storage.get(key)` | Reads a value. Returns `None` for a missing key. |
| `ctx.storage.get_many(keys)` | Reads a collection of keys from one database snapshot and returns a dictionary. Missing keys map to `None`. Empty strings, zero and `False` retain their values. |
| `ctx.storage.set(key, value)` | Stores JSON, replacing the previous value. |
| `ctx.storage.compare_set(key, expected, value)` | Compares and writes atomically. Returns a boolean. Use `None` as `expected` when creating a key. |
| `ctx.storage.readonly` | True for a read-only callback. Attempts to write settings then raise `PermissionError`. |

If two windows can edit the same note, pass the original value, including its revision, back to the command handler.

```python
from harness_host.sdk import PluginError


def save_note(ctx, arguments):
    key = f"note:{ctx.session_id}"
    original = arguments["original"]
    revision = original["revision"] if original else 0
    updated = {"revision": revision + 1, "text": arguments["text"]}
    if not ctx.storage.compare_set(key, original, updated):
        raise PluginError("note_conflict", "This note has changed. Reopen it to see the latest version.", 409)
    return updated
```

Use `ctx.storage.data_dir` for databases and persistent files and `ctx.storage.cache_dir` for rebuildable caches. A writable context creates each directory on first access. Read-only callbacks receive paths that might not exist yet. Trusted plugins must open files read-only during previews and queries. The SDK does not sandbox the file system.

Keep data outside the installation slot. Compatible updates and reinstalls under the same ID reuse the same settings and files. Your plugin manages formats, migrations and cleanup. A conditional write covers one key. Use your own database transaction for changes spanning related records.

## History queries

These APIs operate on the current companion’s timeline. During a turn, they also respect the upper bound on visible history.

| API | Result |
| --- | --- |
| `ctx.companion_name` | The current companion’s name, or `None` without a session. |
| `ctx.history(message_id=None)` | Messages with IDs, original text, published parts, and a nullable UTC `created_at`. Passing an ID still returns a list. |
| `ctx.history_page(*, before=None, after=None, limit=20)` | Chronological `{items, next_cursor}`. Use a message UUID as either the forward or backward cursor. Omit both for the latest page. |
| `ctx.search_history(*, keyword=None, start=None, end=None, limit=3)` | Requires `history_search`. Returns `{more, items}` with hits and adjacent messages in chronological order. Each item has `id, role, created_at, content, match`. |

Supply a nonblank keyword of 1–200 characters or at least one time boundary with a time zone. The interval includes `start` and excludes `end`. The `limit` on hits is 1–10. Inspect `match` to distinguish hits from neighboring messages.

## Event subscriptions

Register `listener(ctx, event)` with `registry.on(event_name, listener)`. Each event includes `operation_id` and `session_id`. The host records listener errors separately. Committed messages remain available.

| Event | Timing and extra fields |
| --- | --- |
| `message_published` | After each message commits. Includes `reply_operation_id, message_id, role, ordinal`. A standalone message from a command has no reply operation ID. |
| `reply_published` | Once per normally completed chat reply that published at least one message. The initial input is `user_id` and the last assistant message is `assistant_id`. The arrays `user_ids` and `assistant_ids` follow timeline order. |
| `operation_finished` | When the operation reaches a terminal state. Check `status` and `duration_ms`. |
| `session_deleted` | After companion deletion. Use `session_id` to find the plugin’s own associated records. |

For compatibility, `registry.on_published(name, listener)` passes an event containing only `user_id` and `assistant_id`. Interactive replies can stop halfway through. To index messages individually, subscribe to `message_published`, deduplicate by message ID, and backfill from history after a restart if needed.

## Background jobs

Declare `session_job` and call `registry.session_job("maintain", next_due, run)` in `activate`. Jobs run while the host is open. The host starts the scheduler thread only if at least one job is registered.

1. For each companion the host calls `next_due(ctx, now)`. The context is read-only with `ctx.mode` set to `job_check`. The `now` argument is a timezone-aware UTC datetime. Return the next timezone-aware run time, or `None` to pause.
2. When due, `run(ctx)` receives its own `session_job` operation, model snapshot, usage accounting, and cancellation signal. Process one unit of work and return a short JSON result. Jobs cannot return `publish`.
3. The host rechecks the schedule when work finishes, a message is published, an operation ends, a companion is deleted, or a job becomes due. Save your progress and next run time before returning. A due time that stays in the past will keep triggering the job.

Your plugin maintains progress, authorization, and retry intervals. Foreground chat takes priority. Background requests already in flight can finish, and subsequent model steps wait for foreground chat to go idle. Quitting the app or deleting a companion requests cancellation of the relevant jobs. Check `ctx.cancel_requested` and the data revision before writing. Use actual usage records to determine the cost of requests already sent.

If you also declare `cancellation`, a session command can call `ctx.cancel_job("maintain", operation_id)` to request cancellation of a running job belonging to this plugin and companion. A mismatched or completed job returns 409 `job_inactive`. Check the [target operation’s final status](../api/operations.md#status-and-cancellation).

## Event turns

Declare `session_job` and `event_turn`. Register `registry.session_job(name, next_due, run, turn=TurnOffer(title, basis))`. Use standing for ongoing permission or user_action for a confirmed one-time intent. Checks remain read-only. In turn_job mode the callback can update private progress and return JSON or one typed `TurnRequest(request_id, valid_from, valid_until, expected_last_message_id, grant_revision, basis_id=None)`. It cannot run models, report usage or publish. Ordinary jobs keep their original permissions.

Use UUID.hex identifiers and timezone-aware datetimes. The interval includes its start and excludes its end. A null last message requires an empty history. Save the operation and request before returning. Repeating the same request returns its original decision. Changing parameters under the same ID causes request_conflict.

- `ctx.turn_grants()` returns each granted job's enabled, paused, reason, grant_id, revision, role, tools and limits. Pausing or resuming changes revision. During preview and selection, `ctx.turn_jobs` gives the initiating plugin the relevant job names. In an accepted turn, `ctx.turn_request` provides job and request_id to that plugin.
- Register session commands with `control=True` for local changes during generation. Such commands cannot publish, run models or report usage. Use conditional writes for concurrency.
- A host-confirmed control command or a tool with a verified current dispatch_input can call `ctx.issue_basis(job, intent_id, valid_until)`. Each basis permits one accepted request. Rescheduling needs a new basis. Control commands, dispatched tools and proposal jobs can call `ctx.revoke_turn(job, request_id=None, basis_id=None)` with at least one identifier.
- Read [job and reply receipts](../api/plugins.md#event-turn-permissions) separately through `ctx.operation`. Reconcile committed messages in order. Event turns skip legacy reply_published listeners.
- Register compatible extensions individually with `event=True`. Remote tools call `ctx.declare_external(target)` during availability checks and `ctx.authorize_external(target, call_id)` immediately before dispatch. Report actual usage as usual. Model subturns are restricted to the authorized model.

## Models and model uses

A model use lets users choose a separate model for tasks such as organizing notes or generating summaries. Declare `model_use` and register `registry.model_use("summary", "Summary model")` in `activate`. Your command handler can call `ctx.run_model(messages, use="summary")`. The provider may charge for the request.

| API | Behavior |
| --- | --- |
| `registry.model_use(name, title, *, capabilities=())` | The host creates `plugin_id.use_name` and filters models by the required capabilities. Bindings survive disablement and uninstall. |
| `registry.role(name, Role(title, model=None, system="", model_use=None))` | A role can select either a model or a use registered by the same plugin. Omit both to inherit the default chat binding, `configured`. |
| `ctx.list_models()` | Lists IDs and availability for models configured in the host and registered by this plugin. |
| `ctx.model_use_status(use)` | Also requires `model_use_status`. Looks up a local registered use and returns `use_id, model_id, status, max_steps, step_source, model_name, limits` without creating a client. |
| `ctx.estimate_tokens(text)` | Estimates token count using the host’s offline vocabulary. Consult the usage ledger for actual counts. |
| `ctx.run_model(messages, *, model_id=None, use=None, tools=None, max_steps=None)` | Takes LangChain messages and returns newly generated messages. For `model_id`, specify `configured` or a model from this plugin. For `use`, supply the local use name. Choose one or omit both to use the model already selected for this turn. |

The host fixes the model selection when the operation begins. An unknown use returns `model_use_missing`. Configure a binding before using an unconfigured model use. Check `limits.sources` for the origin of each limit. Unknown values remain `None`. The ledger records the actual `model_id` and any applicable `use_id` under `limits.model`.

### Provide a model

```text
registry.model(name, factory, *, available=True, limits=None, capabilities=None,
               shared=False, title=None, generation=())
```

The zero-argument `factory()` returns a LangChain chat model. With `shared=True`, users can select the model in the binding catalog. The `title` supplies its display name. The `limits` dictionary accepts `input_token_budget`, `max_output_tokens`, and `context_window_tokens`. Values must be positive integers or `None`. List the [generation parameters](chat.md#generation-parameters) the adapter actually supports in `generation`.

Interactive chat requires `tools` in `capabilities`. An explicit empty list means the model has no tool support. Omitting the field preserves legacy tool behavior for synchronous chat. Custom adapters can call `record_model_request(model, request_url=...)` from the SDK at the point of dispatch to record the actual model and endpoint. In-process models can supply just the model name. The host’s built-in adapters handle this automatically.

### Tool subturns

Declare `tool_subturn` to run private tools from a command, a background job, or a chat tool currently executing for this plugin. First register a model use that requires `tools`. In this example, `read` and `edit` are LangChain tool instances with distinct names.

```python
result = ctx.run_model(messages, use="organize", tools=[read, edit], max_steps=4)
```

Supply `use` and a positive integer `max_steps`. Omit `model_id`. The subturn has its own context window. Its tools are visible only to this call and cannot call another model themselves. The step limit accounts for the remaining operation budget, steps reserved for the main reply, and the supplied cap. If the last step produced tool results, the subturn returns them directly. Check the actual saved state to determine whether a file write succeeded.

An invalid call site returns `subturn_unavailable`. Conflicting tool names return `invalid_subturn_tools`.

## Operations and usage

| API | Scope and result |
| --- | --- |
| `ctx.operation(operation_id)` | Events, usage, and totals for an operation in this session. Missing operations return `None`. |
| `ctx.read_call(operation_id, *, owner, call_id)` | Payload, model, and cost of an [individual call](../api/operations.md#individual-model-calls). Defaults to this session. Missing or out-of-scope calls return `None`. |
| `ctx.list_tool_calls(*, operation_id=None, session_id=None, before=None, limit=None)` | A page of [tool calls](../api/operations.md#tool-execution) and their display cards, scoped by default to this session. |
| `ctx.read_operation(operation_id)` | Requires `operation_read`. Reads any operation, or returns `None` if missing. Match `usage[].call_id` with model input and output events. Connection details appear under `usage[].model_call`. |
| `ctx.list_operations(**filters)` | Requires `operation_read`. Filter by `session_id, status, started_from, started_to, before, limit`. Returns `{items, next_cursor}`. An unknown cursor raises `LookupError`. |
| `ctx.list_usage(**filters)` | Requires `operation_read`. Supply `session_id, model, owner, started_from, started_to, before, limit` to get individual calls and totals across all matches. |

Reading model or tool calls across sessions also requires `operation_read`. The host already meters requests it executes. If your plugin calls an external service directly, use the following method in a context with execution privileges.

```text
ctx.report_usage(call_id, *, kind, cost_usd=None, reported=False,
                 input_tokens=None, output_tokens=None)
```

Set `kind` to `chat`, `embedding`, or `external`. Supply known costs in USD as decimal strings and keep unknown costs as `None`. The host records the first report for each combination of operation, plugin, and `call_id`. Repeated reports return that first record.

## Structured logs

For a simple event, use `ctx.event(name, details)`. To search by level, tags, and summary fields, declare `structured_logs` and `event` in the manifest. Register tags and event types in `activate`.

```python
registry.log_tag("index", label="Index", description="Track progress while rebuilding the local index")
registry.log_event(
    "rebuilt",
    level="INFO",
    details_schema={
        "type": "object",
        "properties": {"count": {"type": "integer", "minimum": 0}},
        "required": ["count"],
        "additionalProperties": False,
    },
    tags=["index"],
    summary_fields=["count"],
)
```

During a live operation, call `ctx.log("rebuilt", {"count": 12}, tags=["index"])`. The fully qualified event type is `plugin.<plugin_id>.rebuilt` and the tag is `plugin.<plugin_id>.index`.

- Set `level` to `DEBUG`, `INFO`, `WARN`, or `ERROR`. The `details_schema` must describe an object. For the scalar summary, `summary_fields` can list up to 16 fields explicitly declared in `properties`.
- Attach only tags registered for this event type. Record state and counts. Keep credentials, raw audio, and complete third-party exceptions out of logs.
- Check `recorded` in the write receipt. Success includes `ordinal`. Failure includes an error `code` such as `log_invalid`. Check whether the business operation committed separately from whether its log was written.

Query logs with `ctx.list_logs(**filters)`, `ctx.read_log(ordinal, **scope)`, and `ctx.list_log_tags(**scope)`. The default scope is the current session. Declare `operation_read` for cross-session access. Missing or out-of-scope entries return `None`. See the [HTTP API](../api/README.md) for filters and [Operations and logs](pages.md#operations-and-logs) for page requests.

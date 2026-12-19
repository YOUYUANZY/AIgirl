# Operations, usage, and diagnostics

[简体中文](../../../api/operations.md)

[HTTP API](README.md) / [Status and cancellation](#status-and-cancellation) · [Operation details](#operation-list-and-details) · [Usage](#per-call-usage) · [Model calls](#individual-model-calls) · [Tools](#tool-execution) · [Events and logs](#events-and-logs) · [Desktop receipts](#desktop-receipts)

A single chat turn can involve accepting input, calling a model, running tools, publishing several messages, and displaying them on the desktop. If the model produced output but nothing appeared in the window, start with the **reply operation**.

1. Use `operation_id` for a synchronous send or `reply_operation_id` for interactive chat.
2. Read `GET /native/operations/{operation}?view=summary`. Check `model_returned`, `publication.committed`, and `publication.rendered` in that order.
3. If publication committed, use `publication.message_id` to retrieve the last accessible assistant message. Otherwise, get `owner` and `call_id` from `calls` and inspect the step's finish reason, the host's next decision, and the tool receipts.

## Status and cancellation

**`GET /native/operations/{operation}/state`** is designed for polling. The 200 response includes the following fields.

| Field | Meaning |
| --- | --- |
| `operation_id`, `session_id` | Operation ID and associated session. |
| `status` | `pending` means queued or running. Terminal states are `completed`, `failed`, and `cancelled`. |
| `result` | Operation result. Committed results are available as soon as publication commits. |
| `latest_ordinal` | Sequence number of the latest event. |
| `can_cancel`, `cancel_requested` | Whether the operation can currently be stopped and whether a stop request has arrived. |

**`POST /native/operations/{operation}/cancel`** requests cooperative cancellation of a chat, plugin command, or background job. The 202 response returns the current state. Continue polling until the operation reaches a terminal state. For interactive chat, use the reply operation ID. Once cancellation commits, the reply can no longer accept input or publish new bubbles. Previously committed bubbles and usage remain available.

Both endpoints return 404 for a missing operation. Attempting to cancel a finished operation or one that cannot be stopped returns 409 `operation_not_cancellable`.

## Operation list and details

**`GET /native/operations`** returns an array in reverse insertion order. This example reuses the variables from [Your first conversation](README.md#your-first-conversation).

```powershell
$op = "$base/native/operations/$($sent.operation_id)"
Invoke-RestMethod "$base/native/operations?session_id=$($session.id)&view=summary&limit=10"
Invoke-RestMethod "$op/state"
```

| Query parameter | Rules |
| --- | --- |
| `session_id`, `status` | Filter by session UUID, operation status, or both. |
| `started_from`, `started_to` | Filter by start time. Use ISO 8601 timestamps with time zones. The range includes the start and excludes the end. |
| `view` | Defaults to `full`. Also accepts `summary`. |
| `limit`, `before` | 1–100 items per page, default 100. If the response contains `X-Next-Cursor`, pass it as the `before` operation UUID on the next request and keep all other filters. A missing cursor operation returns 404. |

**`GET /native/operations/{operation}`** retrieves one record. The default view includes full events, `usage` details linked by call ID, and totals. Ordinary amounts are integer microdollars. Unknown amounts are `null`. Exact provider totals are strings. A missing operation returns 404.

Use `view=summary` for a smaller response.

| Location | Fields |
| --- | --- |
| List and single record | `id`, `source`, `path`, `session`, `session_name`, `started_at`, `status`, `duration_ms`, and `cost`. |
| `cost` | `call_count`, `known_cost_usd`, `unknown_cost_calls`, and `has_estimates`. |
| Single record only | Also includes `error_code`, `calls`, `tool_count`, `model_returned`, and `publication`. Each call lists its owner, ID, purpose, model, tokens, cost, and source. |
| `publication` | `committed`, `message_id`, `rendered`, and `response_recorded`. Interactive replies also include `published_count`. |

### Trace the request destination

For native models, `usage[].model_call` records `model`, `base_url`, and `requests`. Each HTTP request that was started has a `model` and a `url`. The URL keeps the scheme, host, port, and path. The host strips credentials, query strings, and fragments. The `requests` array is empty for local execution or when no HTTP request has started. The `usage[].limits` object captures the step and model limits for that call. Older records may lack either object.

For explicit OpenRouter tool restrictions, inspect `model_call.tool_choice`. The value `required` means the model must choose a tool. The value `send_text` requests a delivery correction using the existing draft.

## Per-call usage

**`GET /native/usage`** returns `items` in descending order of recency, with `summary` and `next_cursor`. It accepts `session_id`, `model`, `owner`, `started_from`, and `started_to`. Time ranges follow the same rules as the operation list.

- `limit` accepts 1–100 and defaults to 100. For the next page, pass the previous positive integer `next_cursor` as `before`.
- `include_summary` defaults to `true`. The `summary` covers the entire filtered range and includes `call_count`, `known_cost_usd`, and `unknown_cost_calls`. Pass `false` to skip totals on later pages. The response then sets `summary` to `null`.
- Each item includes `operation_id`, `session_id`, `started_at`, `owner`, `call_id`, `model`, `kind`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `reported`, and any available model diagnostics and limits.

This endpoint represents USD amounts as decimal strings. `"0"` means the known cost is zero. A value of `null` means the cost is unknown. The host records valid `usage.cost` values from OpenRouter chat responses as `provider_reported`.

Claude input includes regular input, cache writes and cache reads. Native Gemini input includes prompt and tool-use prompt tokens. Output includes visible candidate and thinking tokens. Reasoning is a breakdown of output. Missing counts remain `null`. Usage reported for truncated or refused responses is still recorded.

## Individual model calls

**`GET /native/operations/{operation}/call`** requires both `owner` and `call_id` as query parameters. Take them from the same usage record. A missing call returns 404. Unrecorded scalar fields are `null`.

| Field | Meaning |
| --- | --- |
| `operation_id`, `owner`, `call_id`, `step` | Parent operation, owner, call ID, and step number. |
| `input`, `output` | Native message arrays. They may contain private conversations. Review the contents before sharing diagnostics. |
| `history_ranges` | Contiguous history segments in the input. The `start` index is zero-based and `count` is the number of items. An empty array means the input contained no history. An absent or `null` value means the host lacks provenance records. |
| `model`, `base_url`, `requests`, `usage`, `limits` | Model, connection, actual requests, usage, and call limits. |
| `tools`, `tool_executions` | Names of tools offered for this step and records of actual executions. |
| `finish_reason`, `step_decision` | Why the model stopped and what the host decided next. The latter contains `decision` (`continue`, `finish`, or `stop`) and a nullable `reason`. It is `null` until a decision is made. |
| `published_messages` | IDs of messages published by this host model call, in publication order. |

The `tool_executions` array lists `id`, `tool_call_id`, `tool`, `status`, `duration_ms`, `receipt_summary`, and `error_code` in request registration order. Missing durations, receipts, and errors are `null`. With no tool records, the array is empty. Each detail response uses a single database snapshot. Refresh to see progress.

### Reasoning output

Individual call details and full `host.model.output` events may include `reasoning`. The `blocks` array preserves the order of returned blocks, each with a `kind` (`text` or `summary`) and `text`. The `encrypted` flag indicates whether the provider returned encrypted reasoning. If no readable text is available, `blocks` is empty. Older calls and calls without output yet have `reasoning` set to `null`.

For reasoning token counts, read `usage.model_call.reasoning_tokens`. Operation summaries, event lists, and log summaries omit the original reasoning text.

## Tool execution

**`GET /native/tool-calls`** requires at least one of `operation_id` and `session_id`. If supplied together, both filters apply. The `limit` range is 1–100, default 100. Use the returned `next_cursor` as the positive integer `before` for the next page.

Each entry in `items` includes the host ID, model call ID, provider-side tool request ID, owner, tool name, argument summary, status, duration, and result or error. The default `view=display` includes plugin-derived `call_view` and `view` cards. Use `view=stored` to retrieve persisted fields.

A tool's status is `requested`, `running`, `completed`, `failed`, `rejected`, `cancelled`, or `unknown`. The last state means the host dispatched the tool before exiting and its outcome still needs to be checked. The publication transaction fills in references to media produced by tools.

## Events and logs

Both lists support `operation_id` and `session_id` filters. Start `after_ordinal` at 0. The `limit` range is 1–100, default 100. Responses include `items`, `next_ordinal`, and `has_more`. Keep the same filters and pass `next_ordinal` as `after_ordinal` in the next request. The ordinal stays unchanged when there are no new events.

**`GET /native/events`** returns `ordinal`, `operation`, `session_id`, `owner`, `name`, `at`, and `details`. Model events retain the call ID so you can look up the original content by call.

**`GET /native/logs`** returns structured summaries. Each entry includes `schema_version`, `ordinal`, `at`, `operation_id`, `session_id`, `owner`, `name`, `emitter`, `kind`, `type`, `level`, `refs`, `tags`, and `details`.

| Additional filter | Rules |
| --- | --- |
| `kind`, `type`, `emitter`, `owner` | Filter by category, event type, emitter, or owner. |
| `level`, `min_level` | Match an exact level or specify a minimum level. |
| `tag` | Repeat up to 16 times. All supplied tags must match. |
| `at_from`, `at_to` | Filter by event time using timestamps with time zones. The range includes the start and excludes the end. |

**`GET /native/logs/tags`** returns tags that have been used, sorted by ID. Each item contains `id`, `label`, `description`, and `owner`.

**`GET /native/logs/{ordinal}`** retrieves the full `details` by positive integer ordinal. Both the tag list and the individual log endpoint accept `operation_id` and `session_id`. A missing record or one outside the supplied scope returns 404 `log_missing`.

### Reconstruct a turn

1. Preparation records `turn_input_accepted`, `turn_model_bound`, `turn_tools_resolved`, `turn_materials_collected`, and `turn_messages_assembled` in order.
2. Join the input, output, and `model_step_finished` events using `execution_id`, `call_id`, and `step`. The main turn and subturns have separate execution IDs and share a step sequence within one operation.
3. A `decision=continue` leads to another step. The final step records `finish` or `stop` with a reason. The `turn_execution_finished` event records `execution_id`, `status`, and `reason`. Later events record publication and HTTP outcomes separately. Historical events may lack these fields.

## Desktop receipts

**`POST /native/operations/{operation}/desktop-events`** attaches an event to an existing operation. Submit `name` and `item`. Success returns 204 with no body. A missing operation returns 404.

| `name` | `item` and recording behavior |
| --- | --- |
| `history_rendered` | Message UUID. The host records only the first display per operation and message. Repeated submissions also return 204. |
| `playback_ended`, `playback_failed` | Media UUID. Each playback event gets its own record. |
| `session_removed` | Companion UUID. |

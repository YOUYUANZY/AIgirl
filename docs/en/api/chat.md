# Sessions and chat

[简体中文](../../../api/chat.md)

[HTTP API](README.md) / [Sessions](#manage-sessions) · [Synchronous sends](#synchronous-sends) · [Interactive chat](#interactive-chat) · [Read messages](#read-messages) · [Quotes](#quote-a-message)

Use a synchronous send when a script needs one complete reply. For a chat window that supports follow-up input, cancellation, or individual message bubbles, first check `current.interactive` on the [companion's chat model](models.md#companion-chat-model). Interactive chat requires tool support. Both modes use the same timeline.

## Manage sessions

| Method and path | Request | Success |
| --- | --- | --- |
| `GET /native/sessions` | None | 200. Each array item has an `id` and a `name`. |
| `POST /native/sessions` | `{"name":"小夏"}`. The name must be nonempty. | 201 with `id`, `name`, and `operation_id`. Replaying a completed operation returns its original result. |
| `PATCH /native/sessions/{session}` | `{"name":"夏夏"}` | 200 with `id`, `name`, and `operation_id`. |
| `DELETE /native/sessions/{session}` | No body | 200 with `session_id`, `operation_id`, and `model_calls: 0`. You can retrieve the result with the original operation ID. |

A missing session returns 404.

**Permanent deletion** removes the companion's avatar, custom background, entire timeline, historical media held by the host, and reply associations. Once the deletion commits, in-flight replies can no longer publish. The host keeps the global background, avatars and backgrounds for the user and other companions, cost records, diagnostics, and private plugin data.

## Message fields

These fields apply to synchronous sends, interactive inputs, and [turn previews](turns.md#preview-model-input).

| Field | Type | Description |
| --- | --- | --- |
| `text` | String | Must contain non-whitespace text unless you include an image. Optional with an image. |
| `role` | String | Role ID. Defaults to `native` for a new turn and the current role when adding input to an active reply. |
| `reply_to_message_id` | UUID | Optional reference to a [published message](#quote-a-message). |
| `photo`, `image` | String, object | Optionally supply one [original photo or library image](media.md#send-an-image). |

## Synchronous sends

**`POST /native/sessions/{session}/messages`**

Submit `{"text":"你好"}` and wait for the host to finish and commit the turn. The 200 response includes `operation_id`, `user_id`, and `assistant_id`. The last two are message IDs you can use to read the original text. Each model step has its own usage record. See [Your first conversation](README.md#your-first-conversation) for a working example.

Add `"expect_basic":true` if the client requires a basic text model. If the effective model supports interactive chat, the host returns 409 `chat_delivery_changed` before execution. A basic text model paired with a preset that requires tool-based delivery returns 409 `reply_delivery_unavailable`.

Reusing a completed operation ID on the same path retrieves the original result. A missing session or role returns 404. A busy session returns 409 `session_busy`. Missing configuration and operation conflicts also return 409. An empty reply returns 502. Execution errors and exhausted step budgets return 500.

## Interactive chat

**`POST /native/sessions/{session}/inputs`**

Each request submits one input. For example, while waiting for a reply, the user might add “By the way, I'm only free on Saturday afternoon.”

```json
{"text":"对了，周六我只有下午有空。","expect_interactive":true}
```

**202 Accepted** means the host has saved the user message. A typical receipt looks like this.

```json
{
  "operation_id": "9c5b5005875644708dea0422ac5e291e",
  "message_id": "a9d08402eb5b442eafe2eb0f8840b85e",
  "reply_operation_id": "07183cdbfa8d474c81f0aa76b42f8ec3",
  "ordinal": 3
}
```

1. Use `operation_id` to confirm the input and `message_id` and `ordinal` to locate the new message.
2. The host routes the input to an active reply that can accept it or starts a background reply using the current selection. Multiple inputs may share one `reply_operation_id`. Use that ID to [check progress and cost or request cancellation](operations.md#status-and-cancellation).
3. Append the last message ID the client has read to `messages?after=` and display newer bubbles in order. One `send_text(messages=[...])` call can publish several independent messages. The order of database commits determines whether a follow-up input or the next bubble takes effect first.

`expect_interactive` defaults to `false`. If set to `true` and the model for a new reply has switched to basic text, the host returns 409 `chat_delivery_changed` before writing the message. A synchronous send using the session returns 409 `session_busy`. A role mismatch with the active reply returns 409 `active_role_conflict`. A missing session or role returns 404, invalid parameters return 422, and an unavailable model or missing tool support returns 409.

**Retrying an input or resumption request** requires the same operation ID, endpoint, session, and payload. The host compares the full original text. If a replay omits the role, the host uses the role it first accepted. A match returns the original receipt. A different target or payload returns 409 `operation_conflict`.

### Polling and resuming

**`GET /native/sessions/{session}/reply-state`**

For `trigger: "event"`, last_seen_input_id is null. A valid new input cancels pending actions and starts a normal reply. Committed assistant messages carry `event_turn: true`. A stopped or failed event returns to idle and cannot be resumed. See [event turn permissions](plugins.md#event-turn-permissions).

| `phase` | Client behavior |
| --- | --- |
| `idle` | Check `synchronous_operation_id` for a synchronous send. Poll less often when nothing is running. |
| `running` | `queued=true` means the reply is still in the queue. After a stop request, this phase continues until the host finishes settling the operation. |
| `needs_action` | Inspect `error_code`, show committed messages, and offer a way to resume the reply. |

`reply_operation_id` and `role_id` identify the current reply and role. `cancel_requested` indicates that the host received a stop request. `last_message_id` identifies the newest message. `last_seen_input_id` identifies the last user input included when the primary interactive model finalized its reply. `active_model` captures `operation_id`, `id`, `name`, `interactive`, and `reasoning` for the current turn. Unset IDs, errors, and snapshots are `null`. A missing session returns 404.

**`POST /native/sessions/{session}/reply-resumptions`**

```json
{"previous_reply_operation_id":"07183cdbfa8d474c81f0aa76b42f8ec3"}
```

Resume from the most recent resumable terminal state and the committed timeline. The new execution uses the current selection. A text-only model continues without tools. The 202 response includes new `operation_id` and `reply_operation_id` values. A missing session or a reply belonging to another session returns 404. An ongoing execution, a stale target, or a reply that cannot resume returns 409 `reply_not_resumable`. An unavailable model or reasoning level also returns 409.

### Check reply delivery

The `reply_delivery` field in an [interactive preview](turns.md#preview-model-input) determines how to deliver a reply. In `auto` mode, if the model finishes normally with plain text alone, the host treats the full nonblank text as one candidate bubble. After checking the input sequence, cancellation state, and session, the host commits the bubble and the completion result together.

`tools` requires the model to send through a tool. If the text-sending tool is disabled for a tool-capable model, previews and new inputs return 409 `reply_delivery_unavailable`. An active reply keeps its original snapshot. If the step budget allows, the host can request one correction for the current input. The preceding step records `reply_delivery_correction` as the reason for continuing. The correction has its own usage record.

| `error_code` | Meaning |
| --- | --- |
| `reply_action_missing` | The most recent input still has no visible response. |
| `reply_output_limit` | The model hit its output limit with reasoning enabled and returned no reply text. |
| `reply_delivery_missing` | The host accepted the input, but the model did not use the required tool to deliver a reply. |

The [reply operation result](operations.md#status-and-cancellation) contains `user_id`, `user_ids`, `assistant_id`, `assistant_ids`, and `published_count`. On failure, inspect `code`. If the step budget ran out and `successor_reply_operation_id` is present, follow that ID for the next reply. In tool records, `sent` counts committed messages, `total` counts intended messages, and `delivery_status` explains why delivery ended.

## Read messages

**`GET /native/sessions/{session}/messages`** returns an array in publication order. Start with `?limit=20` to avoid fetching the entire history.

| Query parameter | Behavior |
| --- | --- |
| `limit` | 1–100. Used alone, it fetches the latest page. With a cursor, the default is 20. Omitting both the limit and cursor returns the full history. |
| `before`, `after` | Supply at most one. Fetch messages before or after a message UUID. When more results exist, `X-Next-Cursor` gives the cursor for the next request in the same direction. |
| `view` | The default `stored` view returns published parts. `display` derives the display text and `needs_display_receipt`. |

**`GET /native/sessions/{session}/messages/{message}`** returns one message. It also supports `view=speech` to derive text for reading aloud. A missing session or message, or a cursor from another session, returns 404.

```json
{
  "ordinal": 2,
  "id": "09cba8322bc84d7eb7795effd55ecaf5",
  "session": "e91cd57a51974f0683232c9c4ef91e88",
  "operation": "6ae4af50870b418d938ec133f578df92",
  "role": "assistant",
  "original": "收到：你好",
  "parts": [{"kind":"text","content":"收到：你好"}],
  "created_at": "2026-12-19T09:55:38.569+00:00"
}
```

Here, `收到：你好` is the echo model's reply (“Received: Hello”). `created_at` is in UTC. For user messages it records receipt time. For assistant messages it records when each message was published. Older records may lack a timestamp. Media parts also include `media_id`. Only assistant messages awaiting a [display receipt](operations.md#desktop-receipts) return `needs_display_receipt: true`. A user photo can include a [first-request receipt](media.md#check-photo-delivery).

The desktop compares adjacent local `created_at` values to place time labels. Adjacent assistant messages share an avatar only when they have the same nonempty `operation`. The rule also applies across time labels, media types and proactive replies. Each user send has its own avatar. Recompute the boundary when loading an earlier page.

## Quote a message

```json
{"text":"你说的是这天吗？","reply_to_message_id":"09cba8322bc84d7eb7795effd55ecaf5"}
```

The example asks “Is this the day you meant?” The target must already be published in this session. The send receipt includes the resolved target ID. Disabled quoting returns 409 `quote_unavailable`. A missing target or a target from another session returns 404 `quote_target_missing`. Invalid input returns 422. Changing the target while reusing the original operation ID returns 409 `operation_conflict`.

List and single-message responses include one level of quoted content in `reply_to`, with `id`, `role`, and `parts`. Each part has `kind` and `content`. The `display` view transforms quoted text using the target's own context. Unquoted messages omit this field. Quote relationships persist with the session and are deleted with it.

Previews preserve the regular message text and one level of quoted content. When a message appears as a system message or a replayed tool call, its quote may appear separately as user-provided material. For Claude, Gemini and reasoning-enabled or default-mode DeepSeek and Kimi tool calls, the preview shows earlier bubbles in the public history format used by the connection. If the model tries to quote an ambiguous target, it receives a tool result explaining the ambiguity. The host publishes the reply and saves the relationship only after it resolves the target.

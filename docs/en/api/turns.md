# Turn assembly and tools

[简体中文](../../../api/turns.md)

[HTTP API](README.md) / [Preview](#preview-model-input) · [Policy selection](#choose-an-assembly-policy) · [Tool configuration](#tool-configuration) · [Errors](#error-handling)

When editing a preset, preview the assembled request to check whether a particular message, instruction, or tool reaches the model. You can review the result before saving.

## Preview model input

**`POST /native/sessions/{session}/turn-preview`**

Use the same [message fields](chat.md#message-fields) as a send. This request previews an interactive turn for the current companion without publishing the user message “Do you remember what time we agreed on last time?”

```json
{"text":"还记得上次我们约了几点吗？","delivery":"interactive"}
```

| Optional field | Value |
| --- | --- |
| `delivery` | The default `synchronous` previews a basic send. `interactive` checks tool support and lists host instructions, actual message order, and candidate tools for interactive chat. |
| `assembly` | Omit to use the saved selection. Pass `{}` to try the base policy temporarily. To select a specific policy, provide `policy` and `option`. |
| `assembly.draft` | Draft object for the selected policy to resolve. Applies to this preview only. |
| `assembly.inspect`, `assembly.inspect_binding` | Once you specify a policy, you can choose one of these two sampling methods. |

### Read the 200 response

| Field | What to look for |
| --- | --- |
| `history_ids`, `materials` | Published history and materials included in this turn. |
| `messages` | Message order after applying the budget and grouping by time. Entries may include `ref`, `kind`, `role`, `text`, `title`, `source`, `item_id`, `position`, `status`, and `copyable`. The `text` field is empty when execution is pending or access to the content is restricted. |
| `model`, `limits` | Effective model and limits. See `limits.generation.values` for generation parameters supplied by the policy. The `sources` field identifies the `policy` or `model` as the source. |
| `tools`, `tool_definitions`, `tool_config_revision` | Selected tools, actual definitions, and configuration revision. |
| `policy`, `missing_sources` | When a policy is active, these identify it and any missing sources. |
| `reply_delivery` | An interactive preview returns `auto` or `tools`. Strict tool delivery adds a final system instruction with `ref=host:reply_delivery`. This instruction counts toward the input budget. |

Interactive history replay may list an assistant tool call and its adjacent receipts (`kind: "tool_result"`, `role: "tool"`) as separate entries. It may also return a reference to published history with delivery information. Each group uses one published history ID.

### Check the context budget

In `context_budget`, `window_tokens` is the effective context window and `reserved_output_tokens` is the known output reservation. Check `over_by` first. A positive value gives the excess. A value of `null` means the window is unknown.

- `estimated_input_tokens` and `estimated_tool_tokens` estimate input and tool tokens, respectively. The total estimate accounts for the full tool array and request envelope.
- `message_tokens_by_title` groups retained materials and history by title. `tool_tokens_by_name` lists the estimate for each tool.
- `first_history_id` and `first_history_at` identify the earliest retained message. `unknown_tool_schemas` lists definitions whose cost in tokens could not be estimated.

### Sample variables

`assembly.inspect` accepts `id` and `version`, plus optional `field`, `at`, and `slice`. A `field` can be a single name or a path through nested fields. Choose either `at` for a position or `slice` for a range.

The selected policy interprets `assembly.inspect_binding`. The presets plugin can read a local or global variable using `scope` and `key`, look up a bound field using `path`, or evaluate a `macro` or `helper` with a registered example.

A successful response includes `sample`. The `status` field reports the sampling outcome. Optional fields include `value`, `truncated`, `count`, `reason`, and `code`. The `count` is the number of items in the source array. The limits come from `fact_sample_items` and `fact_sample_chars`. Reading a field that has not been exposed returns 422 `fact_field_invalid`. A missing required dependency returns 409 `fact_dependency_unavailable`.

## Choose an assembly policy

**`GET /native/sessions/{session}/turn-policy`** returns the current selection. The base policy has the title `基础编排` (“Base assembly”).

```json
{"policy":null,"option":null,"title":"基础编排","status":"base"}
```

A status of `ready` means the policy is available. Once resolved, the response includes `revision` and `draft`. The `unavailable` status preserves the original option and includes an error `code`.

**`PUT /native/sessions/{session}/turn-policy`** takes `policy` and `option`. The policy ID follows the format `plugin_id.policy_id`. The policy interprets the option. Set both fields to `null` to switch back to base assembly. Success returns `operation_id`, `model_calls: 0`, `policy`, `option`, and `title`. If resolution fails, the previous selection stays in place.

### Discover available materials

| Endpoint | Query and result |
| --- | --- |
| `GET /native/turn-catalog` | Accepts optional `session` (companion UUID), `role` (default `native`), and `delivery` (default `synchronous`, also accepts `interactive`). Returns `facts`, `materials`, `generation`, and `delivery`. Each fact descriptor includes `id`, `owner`, `version`, `title`, and `schema`. |
| `GET /native/sessions/{session}/material-sources` | Accepts optional `role`, defaulting to `native`. Each source includes `id`, `title`, `position`, `preview`, `readable`, and `copyable`. |

Both catalogs include `history_projection: true` for sources that can annotate visible history. In `turn-preview`, check `messages` for annotations with the same `source` even when `materials` contains no current text. For example, `real_time.local_time` can mark a previous conversation without repeating the current time. Invalid annotations return 422 `turn_projection_invalid`.

Catalog reads return descriptors without resolving the policy or invoking material callbacks. Omit the companion to inspect the general schema. The `generation` field is `null` when the model parameters are unknown.

## Tool configuration

### 1. Read the baseline

**`GET /native/tool-catalog`** accepts `session_id`, `role`, and `delivery`. The role defaults to `native`. Delivery defaults to `interactive` and also accepts `synchronous`. You can omit the companion when editing global defaults.

| Response field | Purpose |
| --- | --- |
| `base` | The `global`, `session`, and `catalog` fields together identify the configuration and catalog at read time. Return this object unchanged when previewing and saving. |
| `providers`, `tools`, `offered` | Provider runtime status, tool details, and names offered to the model. |
| `estimated_tool_tokens`, `estimated_tool_and_instruction_tokens` | Token estimate for tools alone and subtotal for tools plus effective interactive chat instructions. |
| `unconfirmed` | Items awaiting confirmation at execution time. |

In `tools`, compare the `default` declaration with the `wire` definition sent to the model. The `editable`, `sources`, `overrides`, and `stale` fields identify editable fields, sources, overrides by scope, and outdated items to review. Check `requires`, `available`, `code`, and `reason` for dependencies and availability.

### 2. Preview edits

**`POST /native/tool-config/preview`** returns `before`, `after`, and `changed`. This example previews a global change to the text tool's description using `$base` and `$json` from [Your first conversation](README.md#your-first-conversation).

```powershell
$catalog = Invoke-RestMethod "$base/native/tool-catalog"
$change = @{
    scope = 'global'
    base = $catalog.base
    changes = @(@{ tool = 'send_text'; set = @{ description = 'Send a text message' } })
} | ConvertTo-Json -Depth 8
Invoke-RestMethod "$base/native/tool-config/preview" -Method Post -ContentType $json -Body $change
```

Set `scope` to `global` or `session`. The latter requires `session_id`. The `role` and `delivery` fields are optional. Supply up to 128 entries in `changes`. Each names a `tool`. Use `set` to override writable fields such as `enabled`, `description`, and `param.text`. Use `clear` to list fields already overridden at this scope that should revert to inheritance. Each of `set` and `clear` allows up to 128 fields. Descriptions must contain 1–8000 characters each.

### 3. Commit and verify

**`POST /native/tool-config`** takes the same body and saves all edits for one scope in a single transaction. It returns `operation_id`, `base`, `changed`, and `model_calls: 0`. Repeat the request with the same ID to retrieve the committed result. You can clear old overrides even after a provider goes offline. Whether a tool can run depends on the version currently loaded by the host.

A stale baseline or reuse of an ID with a different request returns 409. Keep your edits and compare them with a fresh catalog. Unknown settings, read-only fields, and invalid structures return 422. To inspect a past turn, look up `definitions` and `revision` in the [event](operations.md#reconstruct-a-turn) named `turn_tools_resolved`.

## Error handling

| Status and code | Action |
| --- | --- |
| 404, 422 | Check that the session exists, validate parameter formats, and inspect the policy's error code. |
| 409 `turn_policy_unavailable` | Check that the selected policy plugin is running. |
| 409 `turn_policy_invalid`, `turn_assembly_invalid` | Review the resolved policy, materials, and message references. |
| 409 `generation_unsupported` | Remove generation parameters the selected model cannot use. |
| 409 `tool_capability_required`, `reply_delivery_unavailable` | Check model tool support and the text tool required for strict delivery. |
| 422 `context_window_exceeded` | Fixed input plus known output reservation exceeds the context window. Previews show the excess. A synchronous send returns the error directly. Interactive chat reports it through the background reply operation. The host makes no model call for this step. |

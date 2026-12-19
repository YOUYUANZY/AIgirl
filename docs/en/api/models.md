# Model connections, assignments, and tests

[简体中文](../../../api/models.md)

[HTTP API](README.md) / [Default model](#set-the-default-model) · [Catalog](#read-the-model-configuration) · [Changes](#edit-the-model-configuration) · [Providers](#check-a-connection-and-fetch-the-catalog) · [Inference test](#run-an-inference-test) · [Companion model](#companion-chat-model)

Use `/native/settings/model` to set a default chat model. Use `/native/model-config` to manage multiple connections or assign different models to plugins.

- A **connection** stores the API base URL, credential source, and timeout. Several models can share one connection.
- A **model** links a provider's model ID to a local display name, capabilities, and limits.
- A **use** determines which model handles a type of task. The basic chat use is `default_chat`. Each companion can also have its own selection.

Reading and saving configuration makes no model calls. Querying a provider's catalog may require network access. **Submitting an inference test makes at most one model call and may incur a charge.**

## Set the default model

**`GET /native/settings/model`** returns `revision`, `base_url`, `model`, `tools`, `timeout_seconds`, `vision`, `has_key`, `connection_id`, `default_model`, and `error`. You can edit a registered default model directly. For other sources, the host prefills the values from startup configuration and sets `connection_id` to `null`.

**`PUT /native/settings/model`** saves the connection, model registration, and default binding together.

| Request field | Rules |
| --- | --- |
| `revision` | Nonnegative integer revision from GET. |
| `base_url` | HTTP or HTTPS API base URL, up to 2048 characters. Embedded credentials, queries, and fragments are forbidden. |
| `model` | Provider model name, 1–240 characters. |
| `tools` | Boolean declaring tool-call support. |
| `timeout_seconds` | Positive integer in seconds. |
| `api_key` | A new key must be nonempty printable ASCII without spaces. Omit the field or pass `null` to reuse an existing key for the same URL only. |
| `vision` | Optional [image capability declaration](#vision-and-reasoning). May be `null`. |

The 200 response includes `operation_id`, `id`, `revision`, and `model_calls: 0`. Receipts and operation logs retain only the result. Check `has_key` on GET to verify credential status. Changing the URL without providing a new key, or missing credentials, returns 422 `credential_required`. Other invalid fields return 422 `settings_input_invalid`.

## Read the model configuration

**`GET /native/model-config`** returns the instance's current revision and available options.

| Field | Contents |
| --- | --- |
| `revision`, `error` | Nonnegative integer revision. An invalid startup configuration sets `error` to `model_config_invalid`. |
| `connections`, `models` | Registered connections and models. Models may include `vision` and `reasoning`. The `reasoning_status` is `ready`, `unknown`, `unsupported`, or `unadapted`. |
| `uses` | Each use has `id`, `owner`, `title`, `kind`, `capabilities`, `status`, `model_id`, and `candidates`. The last field lists compatible model IDs. |
| `inactive_bindings` | The `id` and `model_id` retained for each inactive use. |
| `companion_models` | Model IDs the user added to the list of companion candidates, in selection order. |

A use can be `ready`, `unconfigured` when no model has been selected, `unavailable` when the selected model cannot be used, or `incompatible` when its capabilities do not match.

## Edit the model configuration

**`POST /native/model-config`** accepts one `action` at a time with the latest `revision` you read. This request creates a connection named `聊天服务` (“Chat service”). Set `api_key_env` to the name of an environment variable. The example URL is a placeholder.

```json
{
  "revision": 0,
  "action": "save_connection",
  "connection": {
    "name": "聊天服务",
    "base_url": "https://example.com/v1",
    "api_key_env": "CHAT_API_KEY",
    "timeout_seconds": 60,
    "reasoning_protocol": "auto"
  }
}
```

The 200 response includes `operation_id`, `revision`, `id`, and `model_calls: 0`. When registering a model, use the returned `id` as `connection_id` and send the new revision. Reusing a completed operation ID retrieves the original result.

| `action` | Additional parameters |
| --- | --- |
| `save_connection` | Supply `connection` as above. The URL and timeout follow the same rules as the default model. Optional `reasoning_protocol` accepts `auto` (default), `compatible`, `openai`, `deepseek`, `openrouter`, `glm`, `kimi`, `qwen`, `gemini`, `gemini_openai`, or `anthropic`. Supply `id` to edit a connection. An omitted or empty ID creates a new one. |
| `save_model` | The `model` object requires `name`, `connection_id`, and `provider_model`. Optional fields include positive integers `max_output_tokens` and `context_window_tokens`, a Boolean `tools`, and the `vision` and `reasoning` declarations. Supply `id` to edit a model. An omitted or empty ID creates a new one. |
| `bind` | Supply `use_id` and `model_id`. Set `model_id` to `null` to clear the selection for an active use or remove an inactive binding. |
| `save_companion_models` | Supply `model_ids` in the user's preferred order. Newly added models must be available. Duplicates return 422 `chat_model_duplicate`. Removing a model still in use by a companion returns 409 `model_in_use` if it would cease to be a valid candidate. |
| `delete_model`, `delete_connection` | Supply `id`. If the item is still in use, the host returns 409 and identifies the references. |

### Conflicts and validation errors

Configuration saves, connection catalog reads, and tests check the revision. A conflict returns 409 `model_config_conflict`. Reload the configuration and merge your changes. Invalid parameters under `/native/model-config` return 422 `model_config_input_invalid`. Missing objects return 404. Incompatible bindings and configuration files in need of repair return 409. A damaged catalog has code `model_config_invalid`. Write failures return 500.

## Check a connection and fetch the catalog

**`POST /native/model-config/connection-catalog`** takes a saved `connection_id`, the `revision`, and a `mode`. The `test` mode checks whether the host can retrieve a valid list. The `list` mode also returns a `models` array. An empty list counts as success.

The `reasoning_protocol` field controls request format and authentication at the saved base URL. See the [model guide](../models.md) for automatic HTTPS detection. Native Gemini posts to `/models/{model}:generateContent`, Claude to `/messages`, and Gemini's OpenAI endpoint and the other five providers to `/chat/completions`. Unknown hosts use the generic compatible client. Claude uses `harness_host.anthropic_max_output_tokens` when a registration omits the limit. With older configurations, set a model limit explicitly. Memory uses its assigned model's reasoning defaults.

For a real connection, the host makes one catalog request using the saved timeout and process proxy settings. Native and compatible connections use `GET <base_url>/models`. OpenRouter uses `GET <base_url>/models/user`. Fake mode returns a local catalog. Reading the catalog leaves model registrations and bindings unchanged.

The 200 response includes `operation_id`, `connection_id`, `revision`, `model_count`, `has_more`, `model_calls: 0`, `fake`, and `duration_ms`. When `has_more` is true for native Gemini or Claude, the response and count cover the first page. Register missing models manually. Other connections return false. The operation record keeps only a summary. Reusing an operation ID returns 409.

| Field in `models[]` | Meaning |
| --- | --- |
| `id`, `name`, `chat` | Model ID, name, and chat capability. |
| `context_window_tokens`, `max_completion_tokens` | Context capacity and maximum output tokens. |
| `input_usd_per_million`, `output_usd_per_million` | Input and output prices in USD per million tokens. |
| `request_usd`, `has_price_overrides` | Fixed fee per request and a flag for price overrides. |
| `tools`, `reasoning`, `vision` | Tool, reasoning, and image capabilities advertised by the provider. |

Prices are decimal strings. Unknown prices, capacities, and chat capabilities are `null`. The host converts [OpenRouter pricing fields](https://openrouter.ai/docs/guides/overview/models). For generic catalogs, it accepts price fields only when the units explicitly indicate USD. See also the [OpenAI model list](https://developers.openai.com/api/reference/resources/models/methods/list).

A missing connection returns 404. Missing credentials or a revision conflict returns 409. Authentication failures, an unavailable catalog, provider rejection, or an invalid response return 502. Timeouts return 504.

## Run an inference test

1. Read the plan with **`GET /native/model-config/test`** and the query parameters `model_id` and `revision`. The `model_id` must be a registered model ID of 32 lowercase hexadecimal digits. The startup identifier `configured` cannot be tested directly.
2. Show `model_id`, `revision`, `model`, `base_url`, `text`, `max_output_tokens`, `timeout_seconds`, `max_calls`, `fake`, and `estimated_cost_usd`. The plan includes `reasoning` when reasoning settings apply. Reading the plan makes no inference request.
3. After confirmation, send the same `model_id` and `revision` with `"confirmed":true` to **`POST /native/model-config/test`**. The host uses the fixed short message and limits from the plan and records usage separately.

Success returns `operation_id`, `model_id`, `revision`, `model_calls`, `has_text`, `cost_usd`, `input_tokens`, `output_tokens`, and `duration_ms`. Unknown costs and usage are `null`. Replaying a completed operation ID returns the original result.

A missing model returns 404. An unavailable test returns 409. Authentication failures, connection failures, and provider rejections return 502. Timeouts return 504. Rate limiting returns 502 `model_test_rate_limit`. Truncation, refusal and malformed output return 502 `reply_output_limit`, `model_response_blocked` and `model_response_invalid`, respectively. Requests do not retry or follow redirects. Older Qwen models may count reasoning separately from the `max_tokens` visible output limit.

## Vision and reasoning

A `null` **`vision`** declaration means the capability is unknown. A declaration contains `base_url`, `provider_model`, `mode` (`text`, `tool`, or `user`), `source` (`manual` or `directory`), and `tokens_per_image`, a positive integer or null. A URL or model ID mismatch makes the capability unknown. Changing the connection URL clears the previous declaration. For actual photo delivery, check the [first-request receipt](media.md#check-photo-delivery).

A `null` **`reasoning`** declaration also means the capability is unknown. A registration uses the following fields.

| Field | Rules |
| --- | --- |
| `mode` | `unavailable`, `optional`, or `required`. |
| `levels` | List of provider-supported levels without duplicates. |
| `default_effort`, `provider_default_effort` | Each default must be in the list of levels if specified. |
| `source` | `manual` or `directory`. |

The effective reasoning configuration includes `enabled`, `effort`, `source`, and `protocol`. The source is `companion`, `registration`, or `provider`. In previews and call limits, `generation.reasoning` returns the effective settings and `generation.ignored` lists sampling parameters known to be ignored. For provider-reported `reasoning_tokens`, see [Reasoning output](operations.md#reasoning-output).

## Companion chat model

**`GET /native/sessions/{session}/chat-model`** returns `revision`, `catalog_revision`, `model_id`, `default_model_id`, `effort`, `current`, `reasoning`, `error`, and `candidates`. Effective reasoning and error values can be `null` when unknown or inapplicable.

Each model entry includes `id`, `name`, `connection`, `available`, `interactive`, and `reasoning`. It may also include `vision` and `photo_input`. The host automatically adds the global default model to the candidates when it is available.

**`PUT /native/sessions/{session}/chat-model`** requires both the companion revision and the catalog revision. This example assumes both are 0 and selects the global model with its default reasoning level.

```json
{"revision":0,"catalog_revision":0,"model_id":null,"effort":null}
```

When reasoning can be disabled, use `"effort":"off"`. Otherwise, choose a declared level. The host saves the selection atomically. The 200 response includes the GET view, `operation_id`, and `model_calls: 0`. New replies use the new selection. Replies in progress keep the original snapshot.

A missing companion returns 404. A revision conflict returns 409 `chat_model_conflict`. An unavailable model or reasoning level returns 409 `chat_model_unavailable` or `chat_reasoning_unavailable`.

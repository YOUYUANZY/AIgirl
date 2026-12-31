# Harness host HTTP API v1

[简体中文](../../../api/接口文档.md)

The AIgirl desktop app sends and receives messages over a local HTTP service. Each companion has one session with a continuous timeline. To build a client, create a companion and use the returned `id` to access that timeline.

[Sessions and chat](chat.md) · [Images and recordings](media.md) · [Operations and usage](operations.md) · [Plugins](plugins.md) · [Turns and tools](turns.md) · [Settings](settings.md) · [Models](models.md)

Use [event turn permissions](plugins.md#event-turn-permissions) for per-companion authorization, tray settings, pausing and read markers. See [chat](chat.md) for interruption and delivery.

## Your first conversation

Set up Python as described in the [development guide](../development.md). In PowerShell, start the host from the repository root. This example uses a local echo model and saves messages to an isolated test directory. No API key is required.

```powershell
$data = Join-Path 'runtime' ('http-demo-' + [guid]::NewGuid().ToString('N'))
./runtime/dev/Scripts/python.exe -B -m harness_host --fake --data-root $data --port 0
```

Wait for the terminal to print `HARNESS_URL http://127.0.0.1:<port>`. Run the following commands in a second PowerShell window. At the prompt, paste the address starting with `http://`.

```powershell
$base = (Read-Host 'HARNESS_URL').TrimEnd('/')
$status = Invoke-RestMethod "$base/native/status"
if ($status.fake -ne $true) { throw 'Check the URL. This instance is not using the local echo model.' }

$json = 'application/json; charset=utf-8'
$session = Invoke-RestMethod "$base/native/sessions" -Method Post -ContentType $json -Body '{"name":"小夏"}'
$messages = "$base/native/sessions/$($session.id)/messages"
$sent = Invoke-RestMethod $messages -Method Post -ContentType $json -Body '{"text":"你好"}'
# Decode UTF-8 explicitly because Windows PowerShell 5.1 may use the system encoding for JSON.
$response = Invoke-WebRequest "$messages/$($sent.assistant_id)" -UseBasicParsing
$answer = [Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray()) | ConvertFrom-Json
$answer.original
```

You should see `收到：你好` (“Received: Hello”). The synchronous send returns an operation ID and two message IDs. The final GET uses `assistant_id` to retrieve the reply.

```json
{
  "operation_id": "6ae4af50870b418d938ec133f578df92",
  "user_id": "1b0ad33cc62b4119afbb1346b188972d",
  "assistant_id": "09cba8322bc84d7eb7795effd55ecaf5"
}
```

Open `/docs` on the same host to try other requests, or download `/openapi.json` for parameter definitions. Press Ctrl+C in the first window to stop the host. Your test data stays in the directory specified by `$data`.

## Request conventions

The desktop host listens on `127.0.0.1`. The `[harness_host]` section of `config.toml` specifies the default port. Browser writes require an `Origin` matching the host's scheme, hostname, and port. Local command-line clients can send requests directly. The default format is UTF-8 JSON. Individual endpoints document binary uploads, downloads, and empty responses.

Session, message, media, and operation IDs are UUIDs. Responses usually encode them as 32 lowercase hexadecimal digits. Models, plugins, and tools use IDs from their respective catalogs. Replace path parameters in braces with actual values.

| Optional request header | Format and purpose |
| --- | --- |
| `X-Operation-ID` | UUID for a write operation. The host generates one if omitted. |
| `X-Operation-Request` | Integer from 1 to 2147483647 identifying a request within the operation. |
| `X-Operation-Source` | 1–80 characters. Use ASCII letters, digits, underscores, periods, and hyphens. Defaults to `native_api`. |

If a write times out, [check the operation status](operations.md#status-and-cancellation) using the original ID. Some endpoints return the original result when you repeat the same request with the same ID. Others reject duplicates. Using a new ID may send a second message or incur another charge.

### Handling errors

For example, reading messages from a deleted session returns HTTP 404.

```json
{"code":"session_missing","detail":"时间线不存在","operation_id":null}
```

Here, `时间线不存在` means “The timeline does not exist.” Branch on the HTTP status and `code`. Use `detail` for the user-facing message. If the operation has yet to start, `operation_id` may be null or absent. Validation errors may contain only an array of errors under `detail`.

| Status | Suggested action |
| --- | --- |
| 400, 413, 415, 422 | Check the request structure, file size, media type, and field constraints. |
| 403 `origin_invalid` | Submit from a page with the same origin as this host instance. |
| 404 | Check which session owns the resource and whether the plugin providing the feature is running. |
| 409 | Use the error code to decide whether to refresh the revision, the reply state, or the result of an existing operation. |
| 500, 502, 503, 504 | Look up the operation ID to see where execution failed and which results the host already committed. |

## Host entry points

`GET /` serves the desktop page. `GET /native/ui/{path}` serves static assets. At startup, read `GET /native/status` to decide which features to show.

| Field | Meaning |
| --- | --- |
| `host_api`, `capabilities`, `fake` | Plugin API version (currently `2`), supported capabilities and whether the local fake model is active. Check `capabilities` for `draft_insert` before using [cursor insertion](../sdk/pages.md#image-picker). The HTTP API remains at v1. |
| `model_ready`, `model_config_error`, `default_model` | Availability of the global default model binding, any configuration error, and the default model's display name or `null`. |
| `roles`, `models`, `tools` | Roles may include `model_name` and `interactive`. The latter contains `available`, `model_id`, and `reason`. Look up the effective model for the built-in `native` role per companion. |
| `pages`, `actions`, `commands`, `placements` | Pages, actions, commands, and UI locations successfully registered at startup. |
| `timeline_gap_minutes` | Minutes between adjacent messages that trigger a same-day time label. See [Chat pacing](settings.md). |
| `reply_poll_interval_ms`, `reply_idle_poll_interval_ms`, `split_chat_lines` | Polling intervals during generation and while idle, in milliseconds, and whether to split chat text into lines. |
| `message_quote`, `image_libraries`, `transcribers` | Current quoting capability, image libraries, and transcription providers. Each transcriber has an `id` and a `title`. External services also expose `upload_target` (destination) and `upload_allowed` (persistent permission). |
| `photo_max_bytes`, `recording_max_bytes` | Maximum bytes per photo and per recording. Both limits are currently 8 MiB. |

See [Manage sessions](chat.md#manage-sessions) to create, rename, or permanently delete a companion. [Plugin management](plugins.md#installation-and-activation) explains how installed packages, running versions, and restarts interact. For release verification, downloads and trial restarts, see [Marketplace and desktop updates](plugins.md#marketplace-and-desktop-updates). For Python plugins and UI extensions, see the [plugin SDK](../sdk/README.md).

## Common tasks

| Task | How it works |
| --- | --- |
| <a id="message-quotes"></a>[Quote a message](chat.md#quote-a-message) | On a send, interactive input, or preview, set `reply_to_message_id` to the ID of a message already published in the same session. |
| <a id="tool-catalog"></a>[Enable or disable tools](turns.md#tool-configuration) | Read the tool catalog, then use the same baseline to preview and commit changes. |
| <a id="turn-orchestration"></a>[Preview model input](turns.md#preview-model-input) | Inspect the history, preset, and tools for a request without running inference. |
| <a id="host-settings"></a>[Change the theme or avatar](settings.md) | The host manages appearance, avatars, the sidebar, and chat preferences even when no plugins are installed. |
| [Transcribe a recording](media.md#transcribe-a-recording) | Allow a single cloud upload or [grant and revoke persistent permission](settings.md#recording-upload-permission). |
| <a id="model-configuration"></a>[Configure connections, models, and uses](models.md) | Reading a test plan and running an inference test are separate requests. |
| <a id="companion-model"></a>[Switch chat models](models.md#companion-chat-model) | Select a model and reasoning level per companion. Changes take effect with the next new reply. |
| <a id="photos-and-libraries"></a>[Send a photo or library image](media.md#send-an-image) | Historical messages use `media_id` to retrieve the copy saved at send time. |
| <a id="photo-delivery"></a>[Check photo delivery](media.md#check-photo-delivery) | Read a message with `view=display` and inspect `photo_delivery`. See [individual model calls](operations.md#individual-model-calls) for later image reads. |

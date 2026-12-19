# Images, recordings, and media

[简体中文](../../../api/media.md)

[HTTP API](README.md) / [Send an image](#send-an-image) · [First-request receipts](#check-photo-delivery) · [Image libraries](#manage-library-assets) · [Transcription](#transcribe-a-recording) · [Playback](#retrieve-and-play-media)

Chat photos go in the `photo` field of a JSON request. Upload library images and recordings as raw file bytes. Read `GET /native/status` for upload limits.

## Send an image

[Synchronous sends, interactive inputs](chat.md#message-fields), and [turn previews](turns.md#preview-model-input) support one image each. Supply either `photo` or `image`. You can send the image alone or include `text` and `reply_to_message_id`.

### Local photos

Run this example in the PowerShell window from [Your first conversation](README.md#your-first-conversation). Choose a local picture to preview. The host leaves the timeline unchanged and makes no inference request.

```powershell
$file = Read-Host 'Path to image file'
$body = @{
    text = 'Take a look at this'
    photo = [Convert]::ToBase64String([IO.File]::ReadAllBytes($file))
} | ConvertTo-Json -Compress
$url = "$base/native/sessions/$($session.id)/turn-preview"
Invoke-RestMethod $url -Method Post -ContentType $json -Body $body
```

Encode the original bytes as standard Base64 for `photo`. Omit any data URL prefix. The host checks the file contents for PNG, JPEG, WebP, or GIF. The original file can be up to 8 MiB (`photo_max_bytes`). The pixel count is limited by `harness_host.photo_max_pixels`.

| Status | Interpretation |
| --- | --- |
| 200, 202 | A successful preview or synchronous send returns 200. Saving an interactive input returns 202. |
| 409 | When you reuse an operation ID, the host checks `image.sha256` in the receipt. Submit a new operation to change the picture. |
| 413 `photo_too_large` | Reduce the file size or resolution. |
| 422 | `invalid_photo` means the picture is invalid. Check the encoding and file contents, and make sure you omitted `image`. |

### Library images

```json
{
  "text": "我现在的表情",
  "image": {"owner":"stickers","id":"素材标识","lore":"本次使用的梗标识"}
}
```

The caption means “My face right now.” Set `owner` to a provider from `image_libraries` in `GET /native/status`. Replace `素材标识` with an asset `id` from that library. The optional `lore` field takes the ID of the joke or reference associated with this use of the image. A retry must use the same image, lore, quote, and caption. A conflict returns 409. For new sends, a disabled provider returns 409 and a missing asset returns 404.

On publication the host saves a copy of the media with the message. Retrieve the original file for an ordinary photo using the part's `media_id`. Newly published stickers have a longest edge of 224 pixels. Historical messages keep the copy saved when they were published.

## Check photo delivery

First, query the [companion's chat model](models.md#companion-chat-model). Both `current` and the entries in `candidates` include `photo_input` with `mode` and `missing_budget`. Given the known context window and effective connection, `missing_budget` indicates whether the upper token bound per photo is missing.

| `mode` | Expected behavior |
| --- | --- |
| `user` | The first request can include new photos directly. |
| `tool` | The model can call `read_chat_image` on demand. Display `text` if the model declares no tool support. |
| `text` | The request carries only text. |
| `unknown` | There is too little information about the model's capabilities. |

After sending, call `GET /native/sessions/{session}/messages/{message}?view=display` or request the same view in the message list. An ordinary user photo may include `photo_delivery`. In this example, the first request skipped the picture because it did not fit the context budget.

```json
{"photo_delivery":{"mode":"user","status":"skipped","reason":"context_budget"}}
```

- `pending` means the first reply is still in progress. If an outbound request is on record, the receipt returns the `mode` in effect at that time.
- For direct input, `attached` means the request included the image. A `skipped` receipt gives a `reason` of `unknown_image_tokens`, `context_budget`, `request_limit`, `unavailable`, or `input_unavailable`.
- For on-demand access, the tool list on the first request determines the result. Without the image-reading tool, the receipt shows `text`. If the tool is available but the per-image budget is known to be missing, the receipt keeps `tool` with `reason: unknown_image_tokens`. Check [later calls](operations.md#individual-model-calls) to see whether the model subsequently read the picture.

The host uses the new photo's media ID to match it to `model_call.photo_delivery` on the first primary model call. The receipt documents what the host sent. It cannot tell you whether the provider accepted the request or the model understood the image. Quotes, candidates, later tool reads, and resumed replies leave the first result intact. Older messages and messages without request evidence may omit the field. Reading a receipt is free and leaves the `stored` content and candidate counts unchanged.

## Manage library assets

**`POST /native/plugins/{name}/images`**

The required `filename` query parameter takes a file name of 1–255 characters. Optionally specify a companion with `session_id`. Send raw image bytes, up to 8 MiB. The 200 response contains `operation_id` and the provider's `result`. A disabled provider returns 409, an oversized file returns 413, and an invalid image returns 422.

**`GET /native/plugins/{name}/images/{asset}/thumbnail`**

Retrieve the thumbnail bytes of a registered asset. A missing image returns 404.

## Transcribe a recording

**`POST /native/sessions/{session}/transcriptions/{provider}`**

Choose a provider ID from `transcribers` in `GET /native/status`. Send up to 8 MiB (`recording_max_bytes`) of raw audio with `Content-Type: audio/webm` or `audio/wav`.

Local providers keep the original path. If the provider has an `upload_target`, explain the destination and possible charges to the user, then include the exact URL-encoded target in the query.

- For a single recording, append `?upload_target=speech.example.com%2Fworkspace-a&confirm_upload=true`. The host does not store this permission. Skip the request if the user cancels.
- With [persistent permission](settings.md#recording-upload-permission), append only `?upload_target=speech.example.com%2Fworkspace-a`. The host checks every request. Ask again if the destination changes or permission is revoked. Each cloud transcription makes at most one request with no automatic retries.

The 200 response includes `operation_id` and `text`. The desktop client puts the transcript in a draft. Sending it as a message requires a separate request. The audio is used only for this transcription. The operation result retains the text. The voice plugin can report usage for the calls it makes.

| Status | Cause |
| --- | --- |
| 404 | Missing session or provider. |
| 409 | Missing destination or consent (`transcription_confirmation_required`), changed destination (`transcription_target_changed`), duplicate operation ID, or a stopped operation. Failed consent checks block the handler. |
| 413, 415 | File too large or format unsupported. |
| 422 | Empty audio, no recognized text or duplicate or invalid consent parameters. `confirm_upload` accepts only `true` and `false`, defaulting to `false`. |
| 500, 502, 504 | Permission read error, cloud service failure or timeout. Processing and charges may be unknown after a timeout. |

## Retrieve and play media

| Endpoint | Success |
| --- | --- |
| `GET /native/media/{media}` | 200 with the original MIME type and published media bytes. |
| `POST /native/media/{media}/play` | 200. Records the start of playback for an existing item and returns `media_id` and `operation_id`. |

Missing or unregistered media returns 404. When playback finishes or fails, send a [desktop receipt](operations.md#desktop-receipts) with the playback operation ID.

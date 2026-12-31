# Appearance and chat settings

[简体中文](../../../api/settings.md)

[HTTP API](README.md) / [Backgrounds](#themes-and-backgrounds) · [Avatars](#avatars) · [Sidebar](#sidebar) · [Prompt](#system-prompt) · [Pacing](#reply-pacing) · [Default model](models.md#set-the-default-model)

The host stores settings per instance. Each PUT commits separately. Reuse a completed operation's ID to retrieve its receipt. After a timeout, [check the operation status](operations.md#status-and-cancellation) and read the settings again.

For settings with a `revision`, start with a GET. Return the original revision with your edits in the PUT. If revisions conflict, reload the settings and merge your changes. Preserve the type and value of each revision because revision types vary across settings.

## Themes and backgrounds

**`GET /native/settings/appearance`** returns the current appearance. A new instance starts with these values.

```json
{
  "revision": 0,
  "theme": "starfield",
  "accent": null,
  "transparency": 68,
  "blur": 18,
  "backgrounds": {}
}
```

**`PUT /native/settings/appearance`** requires all five fields preceding `backgrounds`. Omit `backgrounds` or supply only the images you want to change.

| Field | Accepted values |
| --- | --- |
| `revision` | Nonnegative integer. Increments on a successful save or deletion of a companion with a custom background. |
| `theme` | `starfield`, `pine`, `mist`, or `rose`. |
| `accent` | Six-digit RGB value, such as `#2867a4`. Returned in lowercase. Pass `null` to follow the theme. |
| `transparency` | Transparency of the global image outside chat pages. Integer from 0 to 100. A value of 100 hides the image. |
| `blur` | Blur radius in pixels. Integer from 0 to 40. |
| `backgrounds` | Keys are `global` or a companion ID of 32 lowercase hexadecimal digits. Reads list only existing images, with the SHA-256 digest of each WebP. On writes, supply the original image as Base64 or `null` to remove it. One request can change the global image and the background of at most one companion. |

At revision 2, the following request switches to the Mist theme and removes the global image. It preserves all companion backgrounds.

```json
{
  "revision": 2,
  "theme": "mist",
  "accent": null,
  "transparency": 68,
  "blur": 18,
  "backgrounds": {"global": null}
}
```

The host commits all changes together. The 200 response includes the saved view, `operation_id`, and `model_calls: 0`. To retrieve a success receipt, use the same operation ID, path, and companion. A stale revision returns 409 `appearance_conflict`.

**`GET /native/settings/appearance/background/{owner}`** returns `image/webp` with caching disabled. Chat uses the companion's image, then the global image, then the built-in Starfield background. Backgrounds stay on the local machine and are excluded from model inputs, plugin context, and logs. A missing image returns 404 `background_missing`. An invalid owner format returns 422 `settings_input_invalid`. Read and write failures return 500 `appearance_read_failed` or `appearance_write_failed`.

## Avatars

The `owner` is either `user`, shared across this instance's conversations, or a companion UUID. Responses encode companion IDs as 32 lowercase hexadecimal digits. The host retains only the current avatar, which also appears on historical messages. Avatars are local UI assets. The host excludes them from model input, chat media, and operation results.

| Endpoint | Request and response |
| --- | --- |
| `GET /native/settings/avatars` | Returns `{"versions":{}}` or a map of configured avatars. Each `owner` maps to the hexadecimal SHA-256 digest of a PNG. |
| `GET /native/settings/avatars/{owner}` | Returns a 256×256 `image/png` with caching disabled. Unset or removed avatars return 404 `avatar_missing`. |
| `PUT /native/settings/avatars/{owner}` | Supply only `photo`, the original image as a Base64 string. Pass `{"photo":null}` to restore the default. Returns `operation_id`, `owner`, `version`, and `model_calls: 0`. Resetting the avatar clears `version`. |

Read and write failures return 500 `avatar_read_failed` or `avatar_write_failed`. If a receipt is missing, read `versions` again to check the current image.

### Image upload limits

Avatars and backgrounds accept PNG, JPEG, WebP, and GIF. Each original file can be up to 8 MiB and must respect `photo_max_pixels`. The host corrects the orientation of the first frame and removes metadata. It center-crops avatars to a square and scales backgrounds proportionally to fit `background_max_edge`.

Cross-origin writes return 403 `origin_invalid`. A missing companion returns 404 `session_missing`. An operation conflict returns 409 `operation_exists`. Images exceeding the limit return 413 `photo_too_large`. Malformed fields and invalid images return 422 `settings_input_invalid` or `invalid_photo`.

## Sidebar

**`GET /native/settings/sidebar`** returns plugin IDs for pinned pages, for example `{"pinned":["memory"]}`. The array defaults to empty. Display only pinned pages also present in `GET /native/status`. Preferences survive disabling or uninstalling a plugin.

**`PUT /native/settings/sidebar`** updates one entry per request and accepts only the two fields shown below. Pass `false` to unpin a page.

```json
{"page":"memory","pinned":true}
```

The host updates each entry in `settings/sidebar.json` atomically. The last successful save for a given entry wins. The 200 response includes the full `pinned` array, `operation_id`, and `model_calls: 0`. An inactive plugin or a missing page returns 404 `sidebar_page_missing`. Read and write failures return 500 `sidebar_read_failed` or `sidebar_write_failed`.

## Recording upload permission

**`PUT /native/settings/transcriptions/{provider}`**

Get the provider `id` and `upload_target` from `transcribers` in `GET /native/status`. Send this JSON when the user selects **Always allow**. Set `allowed` to `false` to ask each time again. For **Just once**, use the confirmation parameter on [the transcription request](media.md#transcribe-a-recording).

```json
{"upload_target":"speech.example.com/workspace-a","allowed":true}
```

The 200 response contains `operation_id`, `provider`, `upload_target`, `upload_allowed` and `model_calls: 0`. Saving permission uploads no audio. The host stores one target per provider in the instance's `settings/transcriptions.json`. All companions share this setting. Restarting, disabling or uninstalling the plugin preserves it. Reinstalling with the same provider and target restores access. Revocation affects future requests and cannot recall recordings already sent.

A missing provider returns 404. Local providers and changed destinations return 409. Missing, extra or mistyped fields and malformed targets return 422. A read or write failure returns 500. Do not upload the recording if saving fails.

## System prompt

**`GET /native/settings/chat-prompt`** returns the interactive chat instructions as `text`, the content `revision`, and the `source`. The source is `builtin` for the bundled prompt or `instance` for a local override.

**`PUT /native/settings/chat-prompt`** requires `revision` and `text`. Supply nonblank text or explicit `null` to restore the built-in instructions. The 200 response contains `operation_id`, `revision`, and `model_calls: 0`. A revision conflict returns 409 `prompt_conflict`. New previews and replies use the updated instructions.

## Reply pacing

**`GET /native/settings/chat-pacing`** returns `settings`, `source` (`config` or `instance`), and `revision`.

**`PUT /native/settings/chat-pacing`** takes the original `revision` and the complete `settings` object. Use `"settings":null` to restore the values in `config.toml`. The maximum integer is 2147483647.

| Field in `settings` | Type |
| --- | --- |
| `input_wait_ms`, `continue_wait_ms`, `max_typing_ms` | Nonnegative integers in milliseconds. |
| `characters_per_second` | Positive integer in characters per second. |
| `timeline_gap_minutes` | Positive integer, default 10. On the same local day, the chat window shows `HH:mm` when consecutive messages are at least this many minutes apart. |
| `simulate_typing`, `split_lines` | Booleans controlling typing simulation and line splitting, respectively. |

With both options enabled, the chat window shows each nonblank line of a new companion reply in sequence. The first bubble has no extra delay. Each subsequent text bubble uses its own visible character count and `characters_per_second`, capped at `max_typing_ms` per bubble. Lines within one message share the same ID, original text and quote target. They incur no additional `continue_wait_ms` delay. History displays immediately.

The first timestamped message and the first message of a new local day show the full date and time. Time labels leave reply groups intact. The interval applies immediately to chat history and affects only the display. Older instance files without `timeline_gap_minutes` inherit the configured value. Older clients that omit it on update preserve the current value.

The 200 response includes the effective view, `operation_id`, and `model_calls: 0`. Replies in progress keep their original pacing. A revision conflict returns 409 `pacing_conflict`. A write failure returns 500 `pacing_write_failed`.

Across settings forms, field validation failures return 422 `settings_input_invalid`, cross-origin writes return 403 `origin_invalid`, and conflicting reuse of an operation ID returns 409 `operation_exists`.

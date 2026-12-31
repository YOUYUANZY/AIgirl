# Plugin management and commands

[简体中文](../../../api/plugins.md)

[HTTP API](README.md) / [Installation and activation](#installation-and-activation) · [Pages](#read-pages) · [Commands](#run-commands) · [Background jobs](#background-jobs)

`GET /native/plugins` lists both the saved configuration and the version running in the current host process. To decide which features to show, use the pages, commands, and actions registered in `GET /native/status`.

## Installation and activation

**`GET /native/plugins`** returns an array. This entry shows the chat history plugin (`查聊天记录`) loaded from project source.

```json
{
  "id": "chat_history",
  "title": "查聊天记录",
  "version": "1.1.1",
  "installed": false,
  "source": "project",
  "origin": "project",
  "running_origin": "project",
  "running_source": "project",
  "enabled": true,
  "running_version": "1.1.1",
  "pending_restart": false,
  "failure": null
}
```

| Field | Meaning |
| --- | --- |
| `id`, `title`, `version` | Plugin ID, title, and configured version. Use the ID for `{name}` in paths. |
| `source`, `installed` | The source is `project` or `zip`. `installed` indicates a saved ZIP installation. A source plugin can have both `installed=false` and `enabled=true`. |
| `enabled`, `pending_restart` | Whether the plugin is enabled in the configuration and whether a restart is still required. |
| `running_source`, `running_version`, `failure` | The actual source and version in use, plus any failure information. The running source is `null` when the plugin is inactive. |

### Install a ZIP

**`POST /native/plugins`** accepts `multipart/form-data` with a file field named `package`. Plugins can execute local code. Check the source before installing a package. The following command installs a local ZIP on the [example host](README.md#your-first-conversation).

```powershell
$package = Read-Host 'Path to plugin ZIP'
curl.exe --form "package=@$package" "$base/native/plugins"
```

The host extracts the files under `plugins/` in the data directory and saves the configuration for the next launch using the manifest ID and installation slot. The 201 response includes `operation_id`, `id`, `version`, and `host_api`. Activation on restart requires plugin API v2 and the declared capabilities. The installed list shows why a v1 package could not start.

A damaged ZIP, an invalid manifest, a Python component targeting an incompatible environment, or a missing declared file returns 400 `invalid_package`. The previous configuration stays in place.

### Enable, disable, or uninstall

| Endpoint | Request and result |
| --- | --- |
| `PUT /native/plugins/{name}` | Pass `{"enabled":true}` to enable a discovered source plugin or an installed ZIP. Pass `false` to disable it. |
| `DELETE /native/plugins/{name}` | Queue the ZIP for removal. The response sets `enabled` to `null`. If the project still contains a source plugin with the same ID, the host discovers it on restart. |

Both endpoints return 200 with `operation_id`, `id`, `enabled`, and `restart_required`. Changes take effect on restart. A missing target returns 404. Attempting to uninstall a source-only plugin returns 409 `project_plugin`.

The built-in `market` plugin can be disabled but cannot be replaced or removed. `origin` and `running_origin` distinguish `builtin`, `project`, `official` and `local` (or `null` if absent). Official selections expose `min_app` (inclusive) and `max_app` (exclusive or null). Replacing an official package with a local one returns 409 `source_change` and a `confirmation` value. Ask the user first, then resend the same bytes with this form field under a new operation ID. Plugins with the same ID share private data.

## Marketplace and desktop updates

The following endpoints are under `/native`. `GET /native/status` includes `market_url` (null when inactive), `app_version`, `build_kind` (`development` or `release`), `platform` and `managed`. Only managed instances support application updates. Write requests use the standard operation headers.

| Endpoint | Request and result |
| --- | --- |
| `GET /market` | Cached snapshot with `revision`, `checked_at`, `warning`, and `items`. An empty cache has revision 0. Each item includes ID, version, size in bytes, SHA-256, token, source URL, requirements, running and installed versions, origin, enabled and restart state, action and reason. Actions are `install`, `update`, `installed`, or `blocked`. `release_revision` identifies the original catalog release containing the ZIP. |
| `POST /market/refresh` | No body. Check the latest immutable release in the official plugin repository, verify the size and SHA-256 of `catalog.v1.json`, and return the cached snapshot with `operation_id`. A failed refresh preserves the previous cache. |
| `POST /market/install` | Send `revision`, `confirmed:true` and 1–64 distinct `items`, each containing only `id`, `version`, `sha256`, `token` from the snapshot. Returns `operation_id` and `installed`. The host checks the original release for each `release_revision` and verifies every package before registering the packages in that request atomically. The desktop market sends one request per plugin in sequence. Cancelling or failing a later request preserves previous installations. Activation is per plugin after restart. |
| `GET /distribution/progress/{operation_id}` | Downloaded bytes in `received` and `total` (null when unknown). Use `POST /native/operations/{operation_id}/cancel` before commit to request cancellation. |
| `GET /updates` · `POST /updates/check` | Read local state or check the application repository’s latest immutable release and verify `app.v1.json` and the update package metadata. No body. Returns `managed`, `version`, `latest`, `revision`, `changes`, `bytes`, `ready`, `blockers` and `message`. |
| `POST /updates/download` | Send `revision`, `version`, `confirmed:true` to stage the verified full package and return update state. |
| `POST /updates/restart` | Send `version`, `confirmed:true`. Returns `restarting:true`, `version`, `operation_id`. The launcher backs up data and tries the new version after exit. A failed trial restores the previous application. |
| `POST /updates/ready` | Internal trial window only. Send `X-Update-Session` after initial rendering. Returns `ready:true`, 403 for a wrong session, or 409 for an absent or rejected trial. |

409 indicates a disabled market, changed selection, modified package, replay, incompatible version, busy host or unmanaged update. Refresh and recheck the reason before retrying. During a switch, writes other than trial confirmation return 409. Other failures include 400 for disallowed sources, 413 for size, 422 for invalid manifests or packages and 502 for network failures. Online distribution requires a published GitHub release marked `immutable:true`. Drafts and prereleases are rejected. Local ZIP management works independently of the market.

## Read pages

| Endpoint | Purpose |
| --- | --- |
| `GET /native/plugins/{name}/assets/{slot}/{path}` | Retrieve static assets for the running version. The `slot` is `project` for source plugins and the installation slot for ZIPs. |
| `GET /native/sessions/{session}/pages/{name}` | Retrieve page data for a session. Returns `session_id` and `data`. |
| `GET /native/plugins/{name}/page-data` | Call the running plugin's registered read-only page callback and return its JSON. Accepts an optional `session_id`. When `resource` is present, the host passes it unchanged to the resource callback. Treat the resource ID as opaque. |

A missing asset, page, session, callback, or audio preview returns 404. A slot that does not match the running version also returns 404.

## Run commands

For **`POST /native/commands/{name}`**, set `name` to the fully qualified command name `owner.command`. Put command parameters in the `arguments` object, which defaults to an empty object. Provide the target required by the registered scope, then supply the arguments defined by the command.

| Scope | Required target |
| --- | --- |
| Global | Omit both target fields. |
| Session | `session_id` |
| Message | `session_id` and `message_id` |

The host validates the target and arguments before running the handler. A 200 response includes `operation_id` and `result`. If the result includes content for publication, the host commits the candidate parts to the timeline in one write. `result.publish` returns `message_id` and `media_ids`. Model calls and charges depend on the command.

| Status | Cause |
| --- | --- |
| 400 | Invalid target scope or invalid parts for publication. |
| 404 | Missing command or target. |
| 409 | Duplicate submission of an unfinished operation, a stopped operation, or a released component handle (`worker_closed`). |
| 422 | Arguments do not match the registered schema. |
| 503 `worker_start_failed` | The plugin's Python component failed to start. Check the host's `python_worker` capability and the component in the package. |

**`POST /native/sessions/{session}/actions/{name}`** runs a registered message action. Send `message_id`. Success returns `operation_id` and `result`. Replaying the same completed operation retrieves its original result. A missing session, message, or action returns 404.

### Clock settings

`GET /native/plugins/real_time/page-data` returns `revision`, `settings`, `defaults` and the preview fields `sample`, `required`, `separators`, `current` and `history`. Save with `POST /native/commands/real_time.configure` and pass `arguments` containing that `revision` and the full `settings` object. It applies to all companions. Use booleans for `current_enabled`, `history_enabled` and `tool_enabled`, a nonnegative integer for `minimum_gap_minutes` and the [documented formats](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/real_time.md) for `current_format` and `history_format`.

A 200 response contains the new revision and settings in `result`. Keep the draft and reload on 409 `real_time_conflict`. Check the fields and formats on 422 `real_time_invalid`.

## Background jobs

A `session_job` belongs to the companion bound by the host. Its operation target uses the format `job/{plugin}.{job}`. Check [operation details](operations.md#operation-list-and-details) for results and usage. Use the [stop endpoint](operations.md#status-and-cancellation) to request cancellation. Read the operation record to confirm the final state.

Background jobs cannot publish messages. Requests, tools, and usage from a plugin's model subturns belong to the parent operation. They do not create a separate chat input. A plugin page can use the data and command endpoints above to show progress and drafts.

For plugin development, see the [plugin SDK](../sdk/README.md). For uploads and thumbnails, see [Manage library assets](media.md#manage-library-assets).

## Event turn permissions

**`POST /native/sessions/{session}/event-turns/{plugin}`** manages registered jobs for one companion. You cannot initiate a chat through this endpoint.

- Send `action: "preview"`, short job names in jobs, role (default native), and optionally tools, limits and resident. Omit tools to consider all available tools. The response contains scope, revision, preview, grants and paused. No drafts, variable writes or timeline writes are involved.
- Show the effective scope and limits. Send the same settings with `action: "enable"`, a nonempty jobs array, revision and `confirmed: true`. Setting resident to true also enables tray mode. Reauthorizing replaces the previous permission and evidence. Each job has optional nonnegative daily limits for attempts, contacts and media. Null means unlimited. Count the first dispatch, the first published message and each media message respectively, using local calendar days.
- Use disable with a nonempty jobs array to revoke those permissions. Pause and resume apply to all event permissions on this instance. They change the execution revision while retaining valid unused evidence. Writes use the operation headers and return current grants, paused and a null preview. Check 404 offer_missing and 422 for invalid jobs or arguments. Preview again on 409 grant_conflict. Restart to apply pending changes on plugin_changed.

A session control command at `POST /native/commands/{name}` may pass confirm_basis set to true and a basis_summary of 1 to 500 characters after the user confirms a specific action. Missing confirmation or permission yields basis_required or basis_unavailable. Control commands cannot publish messages.

A `turn-job/{plugin}.{job}` result gives request_id, decision and reply_operation_id. Decisions are accepted, busy, stale, early, expired, revoked, basis_invalid, configuration, limit and interrupted. Follow the accepted operation to `event_reply`. Its result includes trigger, request_id, job, job_operation_id, dispatched, silent, first_message_id, first_ordinal, assistant_ids, published_count and finally finished_at and reason. A dispatch can still have unknown delivery or cost.

**`GET /native/event-turns`** returns resident, paused and unread, with the latest unread event message_id and session_id per companion. **`POST /native/event-turns`** accepts one boolean setting (resident or paused) or a session_id and message_id pair. The read marker only advances. Success returns the same fields as GET. Invalid combinations return 422 and missing or unrelated messages return 404.

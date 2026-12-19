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

The host extracts the files under `plugins/` in the data directory and saves the configuration for the next launch using the manifest ID and installation slot. The 201 response includes `operation_id`, `id`, `version`, and `host_api`.

A damaged ZIP, an invalid manifest, a Python component targeting an incompatible environment, or a missing declared file returns 400 `invalid_package`. The previous configuration stays in place.

### Enable, disable, or uninstall

| Endpoint | Request and result |
| --- | --- |
| `PUT /native/plugins/{name}` | Pass `{"enabled":true}` to enable a discovered source plugin or an installed ZIP. Pass `false` to disable it. |
| `DELETE /native/plugins/{name}` | Queue the ZIP for removal. The response sets `enabled` to `null`. If the project still contains a source plugin with the same ID, the host discovers it on restart. |

Both endpoints return 200 with `operation_id`, `id`, `enabled`, and `restart_required`. Changes take effect on restart. A missing target returns 404. Attempting to uninstall a source-only plugin returns 409 `project_plugin`.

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

## Background jobs

A `session_job` belongs to the companion bound by the host. Its operation target uses the format `job/{plugin}.{job}`. Check [operation details](operations.md#operation-list-and-details) for results and usage. Use the [stop endpoint](operations.md#status-and-cancellation) to request cancellation. Read the operation record to confirm the final state.

Background jobs cannot publish messages. Requests, tools, and usage from a plugin's model subturns belong to the parent operation. They do not create a separate chat input. A plugin page can use the data and command endpoints above to show progress and drafts.

For plugin development, see the [plugin SDK](../sdk/README.md). For uploads and thumbnails, see [Manage library assets](media.md#manage-library-assets).

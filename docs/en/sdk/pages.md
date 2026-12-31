# Plugin pages

[简体中文](../../../harness_host/sdk-docs/pages.md)

The built-in marketplace has a dedicated iframe. Only that window can send catalog selections over its bridge. The host handles confirmation, downloads and registration. Ordinary pages use the API below and cannot supply URLs or replace the application through that bridge.

[Plugin API v2](README.md) / Pages · [Python API](python.md) · [Chat and models](chat.md) · [HTTP API](../api/README.md)

[Example page](#show-the-current-companion) · [Protocol](#message-protocol) · [Page data](#page-data) · [Commands and drafts](#commands-and-drafts) · [Images](#image-picker) · [Tools and models](#tool-and-model-settings) · [Operations and logs](#operations-and-logs) · [Export](#export-json) · [Theming](#themes-and-long-text-editing)

## Show the current companion

A single HTML page is enough to display information. Under `plugins/companion_info/`, create `plugin.json` and `ui/index.html`. Place CSS, classic scripts, and images beside the HTML file or in its subdirectories. Refer to them with relative paths.

**`plugin.json`**

```json
{
  "id": "companion_info",
  "title": "Current companion",
  "version": "1.0.0",
  "host_api": 2,
  "requires": ["page"],
  "frontend": "ui/index.html"
}
```

**`ui/index.html`**

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Current companion</title>
  <link rel="stylesheet" href="/native/ui/theme.css">
  <script src="/native/ui/theme.js"></script>
  <style>
    body { margin: 2rem; color: var(--ui-text); }
    main { padding: 1rem; background: var(--ui-surface); }
  </style>
</head>
<body>
  <main>
    <h1>Current companion</h1>
    <p id="name">Loading…</p>
  </main>
  <script>
    window.addEventListener("message", (event) => {
      if (event.source !== parent || event.data?.type !== "harness:context") return;
      document.getElementById("name").textContent =
        event.data.session_name ?? "Choose a companion";
    });
    parent.postMessage({ type: "harness:ready" }, "*");
  </script>
</body>
</html>
```

[Start the test host](README.md#3-install-and-try-it), select a test companion, and open **插件 → 插件页面** (Plugins → Plugin pages) → **Current companion**. The page should show the companion’s name. With no companion selected it shows “Choose a companion”. Users can pin the page to the sidebar for quick access. Pinning only changes how they open it.

## Message protocol

The host opens your page in a sandboxed iframe. The page cannot access the host directly with `fetch` or submit forms. Install a `message` listener before sending `harness:ready` to the parent window. The host accepts requests only from the active page window. If the page fails to report ready within three seconds, the host records a diagnostic and keeps chat available.

The host sends `harness:context` after the ready notification and updates it when the session, role, or selected message changes. Check `event.source === parent` in your listener. After an asynchronous read, recheck the session before displaying results to avoid overwriting a newer view.

| Context field | Meaning |
| --- | --- |
| `session_id`, `session_name` | The current companion’s ID and name. Both are null if no companion is selected. |
| `role_id`, `message_id` | Role and target message. A page with a registered message command can also open from **更多操作** (More actions) on a message. |
| `requires` | Capabilities declared by this page’s plugin in its manifest. |
| `data` | The plugin’s private JSON for the current session. |
| `theme`, `appearance` | Light or dark mode and appearance settings. See [Themes](#themes-and-long-text-editing). |
| `operation_id` | Target operation for a page that provides the operation history view. |
| `image_mode`, `image_part`, `draft_image` | Current image action and the image reference in the draft. |

### Requests and responses

Except for the notifications `harness:ready` and `harness:locate`, each request below needs a unique string `request_id`. The host echoes it and returns `data` on success or `error` on failure. Failures may also include `code` and `operation_id`. Most response types append `-result` to the request name. Both `harness:operations` and `harness:operation` use `harness:operation-result`.

You can call `parent.postMessage` directly or load `<script src="/native/ui/page-client.js"></script>` before your page script. The shared helper `HarnessPage.request(type, payload, options)` assigns request IDs and checks the parent window, response type, and ID. For example, after adding `page` and a frontend entry point to the [dice plugin](README.md#add-a-dice-button-to-chat), a click handler could use this function.

```javascript
async function roll(sessionId) {
  const { result } = await HarnessPage.request("harness:command", {
    command: "roll",
    arguments: {},
    session_id: sessionId
  });
  return result.value;
}
```

Use `options.response` for a custom response type. The default `options.timeout` is 10000 milliseconds. If you provide `onWaiting`, the client notifies your page at the deadline and keeps waiting for the same response. Otherwise the timeout rejects the Promise with `page_request_timeout`. Closing the page ends pending waits. After a timeout check the operation result before retrying to avoid duplicate publication or charges.

## Page data

| Use case | Write | Read |
| --- | --- | --- |
| Persistent settings per companion | Declare `plugin_storage` and call `ctx.storage.set(f"page:{ctx.session_id}", value)` | `harness:context.data` |
| Unsaved edits in this window only | `harness:page-state` with `action: "set"` and `state` | Same message with `action: "get"` |
| Read details only when an item opens | The backend maintains the data | `harness:page-data` with an optional `resource` |

The `page_state` capability provides one value per plugin ID in each window. It survives navigation within the app but clears on refresh or close. A `set` replaces the entire value and returns `null`. Pass `state: null` to clear it. A `get` with no stored value returns `null`. Include the item ID and original revision when saving, then check the session on restore. Use data that `postMessage` can copy. Keep credentials and entire databases out of temporary state. It leaves the database and chat draft untouched.

The `page_data` capability requires a frontend and Python backend. Register `registry.page_data(reader, resource=None)`. A regular request calls `reader(ctx)`. With `resource` set, it calls `resource(ctx, key)`. Both callbacks are read-only, receive an optional host-validated `ctx.session_id`, and return plugin-defined JSON. Raise `PluginError` for an expected application error.

## Commands and drafts

| Request | Capability | Payload and behavior |
| --- | --- | --- |
| `harness:command` | `command` | Use the local command name in `command` and supply an `arguments` object. Include `session_id` and `message_id` as required by the scope. The host determines the plugin identity and validates the session and target. |
| `harness:draft-insert` | `draft_insert` | Insert text from the current chat’s [image picker](#image-picker). |
| `harness:draft` | `draft` | Include the current `session_id`. Read with `action: "get"` or set the draft body with `action: "set"` and `text`. |
| `harness:turn-preview` | `turn_preview` | Pass `session_id, text` and optionally `reply_to_message_id, role_id, delivery`. Defaults to the current role and delivery mode. |
| `harness:turn-policy` | Depends on the action | Pass `session_id, action`. The table below lists the actions. |
| `harness:locate` | `operation_read` to switch companions | Ask the host to locate `message_id`. Optionally include `session_id`. The host verifies ownership before switching to chat and alerts the user if the lookup fails. |

A page with both `draft` and `turn_preview` can omit `text` to preview the current draft with its own quote target. In that case omit `reply_to_message_id` as well. Explicit text without a quote target previews an ordinary message.

A plugin with `turn_policy` can preview its own draft by including `assembly: {policy, option, draft?}`. With `turn_facts`, it can also include `inspect` or the policy’s own `inspect_binding`. See [Turn policies](chat.md#turn-policies) and [Preview model input](../api/turns.md#preview-model-input).

| `harness:turn-policy` action | Required capability | Request |
| --- | --- | --- |
| `get`, `set` | `turn_policy` | Read or write the selection for this companion. When writing, include the plugin’s local policy name in `policy` and supply `option`. |
| `sources` | `material_sources` | Query the current companion’s material sources. |
| `catalog` | `turn_facts` | Request the general structure even without a selected companion. When one is selected, pass its matching `session_id`. The materials catalog additionally requires `material_sources`. |

## Image picker

First [register the image library](chat.md#image-libraries) in the backend. Read `image_mode` from `harness:context`. The normal management view uses `manage`. The chat picker uses `picker`. Opening **更多操作 → 收藏与用法** (More actions → Favorites and usage) on an image message uses `message` and also supplies `image_part` and `message_id`.

| Request | Payload and result |
| --- | --- |
| `harness:draft-insert` | Pass `request_id`, the current `session_id` and a nonempty string `text`. On success, `data` contains only `{inserted: true}`. |
| `harness:image-import` | Pass the current `session_id`, `filename`, and `file` (a `File` or `Blob`). Returns the import result. |
| `harness:image-choose` | In the chat picker, supply `session_id, id, name` and optional `lore`. Both `id` and `lore` accept 1–80 ASCII letters, digits, underscores, or hyphens. The host fills in `owner`, returns the image reference, and switches back to chat. |

A picker with `draft_insert` opens above the composer. The host accepts insertion only from the open `picker` in the current chat when the composer is editable. Other pages, mismatched sessions and invalid text receive `error`. Text replaces any selection, leaving the cursor after the insertion. The image and quote stay in place. The picker stays open until dismissed or the user sends the message. This capability exposes neither the draft text nor the selection. Other libraries keep the modal picker.

Load thumbnails from `/native/plugins/{owner}/images/{id}/thumbnail`. The `draft_image` field contains a draft reference only if the image belongs to this provider.

## Tool and model settings

### harness:tool-config

Declare `tool_catalog`. Pass `action, scope, session_id` and optionally `delivery`. Set `scope` to `global` or `session`. Even when editing global settings, pass the current session ID or `null` if no companion is selected.

| `action` | Parameters and result |
| --- | --- |
| `catalog` | Read the tool catalog. |
| `preview` | Pass `base, changes` to preview edits. |
| `save` | Also requires `tool_config`. Pass `base, changes`. Retries can include `operation_id`. |
| `draft-read`, `draft-set` | Keep a temporary draft in this window, keyed by plugin and global or companion scope. Writing also requires `tool_config`. Pass `draft: null` to clear. |

### harness:model-config

| `action` | Parameters and result |
| --- | --- |
| `read` | Read the model catalog, uses, and available choices. |
| `save` | Pass `change` to ask the host to save configuration. |
| `test` | Pass `model_id, revision`. The host asks the user to confirm the request and estimated cost. Cancellation returns `{cancelled: true}`. Confirming can incur provider charges. |
| `connection_catalog` | Also requires `model_connection_catalog`. Pass `connection_id, revision, mode`, with `mode` set to `test` or `list`. The host makes one request for the provider’s model catalog using the saved connection and credentials. |

All these model actions require `model_config`. See the [HTTP API](../api/README.md) for request objects, revisions, and errors.

## Operations and logs

The default scope for `harness:events`, `harness:tool-calls`, and the three log requests below is the current session. Declare `operation_read` for cross-session access. All other operation history requests require `operation_read` and can read global records without a selected companion.

| Request | Payload and result |
| --- | --- |
| `harness:operations` | Accepts `session_id, status, started_from, started_to, before, limit`. Returns `{items, next_cursor}`. Supports `view: "summary"`. |
| `harness:operation` | Pass `operation_id`. Returns details by default. Supports `view: "summary"`. |
| `harness:events` | Accepts `operation_id, session_id, after_ordinal, limit`. |
| `harness:tool-calls` | Accepts `operation_id, session_id, before, limit`. Pass `view: "stored"` for persisted records. |
| `harness:usage` | Accepts `session_id, model, owner, started_from, started_to, before, limit, include_summary`. |
| `harness:call` | Pass `operation_id, owner, call_id` to read reasoning details, available tools, finish reason, step-level tool results, and the host’s decision for one model call. |
| `harness:logs` | Use the HTTP filters with `event_type` for the event type and a `tag` array for multiple tags. The list contains summaries only. |
| `harness:log` | Pass a positive integer `ordinal`. Optionally include `operation_id, session_id`. Returns the full log entry. |
| `harness:log-tags` | Optionally pass `operation_id, session_id`. Returns a dictionary of tags found within the scope. |

When requesting the operation list, supply the response type to the shared client.

```javascript
const page = await HarnessPage.request(
  "harness:operations",
  { limit: 10, view: "summary" },
  { response: "harness:operation-result" }
);
```

To provide the host’s **操作记录** (Operation history) view, declare `operation_view` alongside `page` and `operation_read`. The host delegates to the plugin only when exactly one active page declares this capability. Read `operation_id` from `harness:context` for the target operation. Opening the page normally supplies `null`. The host shows the native view when there is no unique provider or the page fails to report ready.

## Export JSON

Declare `page_download` and send `harness:download-json` with `filename` and a `content` object. The filename stem must contain 1–80 ASCII letters, digits, underscores, or hyphens, followed by `.json`. Successful receipts include `started: true`. Older hosts may supply only that field.

| `status` | Meaning |
| --- | --- |
| `completed` | The Windows desktop app confirmed completion. Read the file name and actual save location from `filename` and `path`. |
| `unconfirmed` | No desktop confirmation arrived within 30 seconds. Check the downloads folder. If the desktop reports an interruption, the response contains `error`. |
| `browser` | A regular browser started the download. Check its downloads list for progress and location. |

To wait for desktop confirmation with `HarnessPage.request`, use a timeout longer than 30 seconds or provide `onWaiting`.

## Themes and long text editing

Load `theme.css` and `theme.js` before custom styles, as in the example. The script listens only to the parent window and sets `data-theme`, `data-mode`, and color variables on the root element. The `theme` field is `dark` or `light`. The optional `appearance` object holds the theme and accent color, for example `{"theme":"mist","accent":"#2867a4"}`. The `starfield` and `pine` themes are dark. The `mist` and `rose` themes are light. Set `accent: null` to use the theme’s default color.

| Purpose | CSS variables |
| --- | --- |
| Body, secondary text, emphasis and focus | `--ui-text`, `--ui-muted`, `--ui-accent` |
| Solid buttons | `--ui-fill` and `--ui-on-fill` |
| Backgrounds and borders | `--ui-bg`, `--ui-base`, `--ui-panel`, `--ui-surface`, `--ui-input`, `--ui-edge` |
| States and overlays | `--ui-active`, `--ui-hover`, `--ui-danger`, `--ui-warning`, `--ui-success`, `--ui-shadow`, `--ui-scrim` |

The host paints the background behind the page and keeps the background image and its path private. You can leave `html` and `body` transparent and use a solid surface for reading areas. For older hosts, provide fallbacks such as `var(--ui-text, #f3f7ff)`.

For long text, use the host’s shared expanded editor. Set `for` to the ID of an existing `textarea` or read-only `pre` on your page. The expanded view preserves input events, the selection, and the original save controls. The text stays inside the plugin page.

```html
<link rel="stylesheet" href="/native/ui/expand-field.css">
<script defer src="/native/ui/expand-field.js"></script>
<textarea id="body"></textarea>
<expand-field for="body" label="Entry text"></expand-field>
```

### Event permissions

Pages declaring `event_turn` can call `HarnessPage.request("harness:event-turn", {session_id, action, jobs, tools, limits})`. The host binds the originating window, current companion, plugin and role. Before enabling jobs it previews the scope and asks the user to confirm the services, potential charges and tray behavior. Declare `turn_preview` to receive full preview contents. Otherwise only preview limits are returned. Pause and resume affect the whole instance.

To confirm a single appointment, send `confirm_basis: true` and a concrete basis_summary through `harness:command` to a session control command. Declining the host prompt skips the command. Discard responses after switching companions.

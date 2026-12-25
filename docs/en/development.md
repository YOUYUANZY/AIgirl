# Run AIgirl from source

[简体中文](../development.md)

A browser and the local Python server are enough to try a UI change or build a plugin. This walkthrough starts an isolated chat with a local echo model and checks the running server over HTTP. You won't need an API key.

## 1. Start the server

Use Windows x64, Python 3.12 x64, and PowerShell. Open a terminal in the project root, where you'll find `config.toml`. The first dependency install requires an internet connection.

```powershell
py -3.12 -m venv runtime/dev
$python = (Resolve-Path .\runtime\dev\Scripts\python.exe).Path
& $python -m pip install -r harness_host/requirements.txt
& $python -B -m harness_host --fake --data-root runtime/harness-native/sandbox --port 0
```

Open the address printed in your terminal. The OS assigns a port, so your URL may differ from this example.

```text
HARNESS_URL http://127.0.0.1:53724
```

Create a companion and send `你好`. The reply `收到：你好` (“Received: hello”) tells you the page, echo model, and message store are working. Refresh the page to check that the conversation is still there.

## 2. Check the server from another terminal

Leave the server running. Open a second PowerShell window, run the following commands, and paste just the URL when prompted.

```powershell
$base = (Read-Host 'HARNESS_URL').TrimEnd('/')
$status = Invoke-RestMethod "$base/native/status"
$status.fake
```

The result should be `True`. If you see `False`, check that you connected to the demo instance. To create a companion, send a message, and read it back over HTTP, continue with the second PowerShell example in the [API quick start](api/README.md#your-first-conversation). Press Ctrl+C in the server window when you're done.

The demo stores data in `runtime/harness-native/sandbox`. Only one running instance can use a given data directory. To compare two builds side by side, give the second process a different `--data-root` and keep `--port 0`.

## 3. Make a small UI change

Append this temporary rule to [style.css](../../harness_host/web/style.css), save the file, and press Ctrl+F5 in the browser.

```css
body { outline: 3px solid #36876a; outline-offset: -3px; }
```

A green border around the page confirms you're editing the files the server is serving. Remove the rule and refresh. Restart the host after changing Python code, prompts, or plugin manifests.

Project plugins live in `plugins/` at the root of the checkout. The app installs ZIPs under the active data directory, so install those plugins again if you switch to a fresh test directory.

## 4. Open the native window

Use the desktop app to test the microphone, shutdown behavior, or WebView2. Install the Rust MSVC toolchain, Visual Studio C++ Build Tools, the Windows SDK, and WebView2. Open a new PowerShell window in the project root and reuse the Python environment from step 1.

```powershell
$env:HARNESS_PYTHON = (Resolve-Path .\runtime\dev\Scripts\python.exe).Path
$env:HARNESS_FAKE = '1'
$env:HARNESS_DATA_ROOT = Join-Path $PWD 'runtime/harness-native/window-demo'
$exe = & .\harness_desktop\build.ps1 -ExecutableOnly
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed' }
& $exe
```

The first build downloads the Rust dependencies. This executable loads the UI, host, and project plugins from your checkout. By default, closing the window stops the host. To test the tray, turn on **关闭窗口时留在托盘** under **设置 → 关于与更新**. Closing the window then leaves the host running with exclusive access to its data directory. Right-click the tray icon and select **彻底退出** (Quit) when you're done. The environment variables remain in the current PowerShell session until you close that terminal.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Python can't find a module | Run `& $python -m pip check` with the interpreter from step 1. Check `HARNESS_PYTHON` if launching the desktop app. |
| The terminal prints `HARNESS_IN_USE` | Another instance owns that data directory. Return to its window or choose a new directory. |
| Chat works in the browser but the desktop app won't open | Check WebView2 and `runtime/harness-native/window-demo/logs/host.log`. |
| A plugin button is missing | Restart this instance, verify that the plugin is enabled, and select a companion or message if the action requires one. |

## Develop and update plugins

The public app source includes the marketplace under `plugins/market`. To work on an [official plugin](https://github.com/YOUYUANZY/AIgirl-plugins), copy its `plugins/<id>/` folder to the same location in the app checkout and restart the host. Presets and Voice need additional dependencies when running from source. To try the packaged versions, use **插件 → 发现** (Plugins → Discover).

- **New plugins and migrations.** Set `"host_api": 2` in `plugin.json`. To read or write settings and files, declare `plugin_storage` in `requires` and use [`ctx.storage`](sdk/python.md#plugin-data). The host cannot activate v1 packages. It leaves existing plugin files in place and doesn't automatically import plugin key-value data from the old host database.
- **Changes don't appear.** Check the running version and source under **插件 → 已安装** (Plugins → Installed). An installed ZIP takes precedence over local source with the same ID. Use a fresh test data directory to rule out an older ZIP. The marketplace leaves active project source alone.
- **Check compatibility.** A source build uses `distribution.development_version` in `config.toml`. The marketplace reads the catalog from the latest immutable release in the official plugin repository. You can also install trusted ZIPs offline. Desktop self-update requires an installed release. See the [distribution API](api/plugins.md#marketplace-and-desktop-updates).

## Where to go next

- [Architecture](architecture.md) explains when the host stores messages and how it handles interruptions and cancellation.
- [Build your first plugin](sdk/README.md#add-a-dice-button-to-chat) turns two files into a dice button you can install.
- To [connect a model](models.md), open a new terminal, choose a new data directory, omit `--fake`, and configure the model in Settings. The selected provider will receive the content you send and may charge for requests.

Before you share changes, exclude `.env`, data directories, recordings, model files, and logs containing real conversations.

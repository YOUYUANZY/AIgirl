# Install AIgirl on Windows

[简体中文](../install.md)

Choose the Windows x64 installer with the built-in market from the [release page](https://github.com/YOUYUANZY/AIgirl/releases/latest). Install in an empty folder. Setup includes Python and may download WebView2. Start **AIgirl.exe**. This edition uses a separate data folder and skips previous installations.

## Install the app and add plugins

Open **插件 → 发现** (Discover) to browse, select and confirm plugins. On first entry and on refresh, the host checks the latest immutable release in the [official plugin repository](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest). It verifies file sizes and SHA-256 digests. If refresh fails, the previous verified catalog remains available. The host validates every selected package before registering the group. Restart and check the running versions in **已安装** (Installed). **更新** lists compatible updates. Disabled plugins stay disabled. Installing packages and checking updates makes no model calls.

In **已安装 → 从本地 ZIP 安装**, select a single trusted ZIP. Extract the outer offline collection first. Plugins can execute code as the current user. Changing sources gives the new code access to the same plugin's data. Removing a package keeps its data and published media. Installed remains available when the market is disabled. Supply your own local voice models. See the [voice guide](voice/README.md).

## Update the app

In **设置 → 关于与更新**, check for updates, review compatibility and download. Save drafts and let active work finish before confirming a restart. Apply pending plugin changes first. The launcher checks and backs up business data under `updates/backups`, then verifies the candidate window and previously active plugins. Allow disk space and protect these private backups. Source builds cannot update themselves. To move from 1.0.x to 1.1.0, run the new installer once. Subsequent updates use the latest immutable release in the application repository.

## Start your first conversation

1. Open **设置 → 默认模型** (Settings → Default model). Enter your [API base URL, key, and model ID](models.md) and save. The new integrations in 1.0.1 are experimental. Try a short text message first.
2. Click **＋ 新建** (New) next to **我的伴侣** (My companions). Enter a name and confirm.
3. Press **Ctrl + Enter** to send a message. By default the app waits 0.8 seconds after your last message so you can send several in quick succession. Adjust the delay in **设置 → 聊天节奏** (Settings → Chat timing).
4. Change the avatar under **设置 → 头像** and the background under **设置 → 外观**. Open **聊天设置** (Chat settings) at the top right of the chat to see which model this companion uses.

## Backup and uninstall

Quit AIgirl completely. Paste this path into File Explorer and copy the entire folder to a safe location.

```text
%LOCALAPPDATA%\AIgirl\storage\desktop
```

The folder includes chats, settings, logs, plugin data, and local media. Copying just `host.sqlite3` leaves out files. Back up any external voice directories separately. Keep backups private because they may contain credentials and personal messages.

Run `卸载 AIgirl.exe` in the installation folder to remove the application and its managed program versions. The uninstaller keeps the data folder above. Reinstalling in another location under the same Windows account uses the same data. For source builds, see [the developer guide](development.md).

[Home](../../README.en.md) · [Model setup](models.md) · [Quick reference](../../QUICKSTART.txt)

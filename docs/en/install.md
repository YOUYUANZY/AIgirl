# Install AIgirl on Windows

[简体中文](../install.md)

For chat, photos, and memory, the Windows x64 installer is the only file you need. Use the download links in the [latest release notes](https://github.com/YOUYUANZY/AIgirl/releases/latest). The installer and app currently use Simplified Chinese.

| File | What's included | What to select |
| --- | --- | --- |
| `AIgirl-<version>-Setup.exe` | Desktop app, Python runtime, and ten standard plugins | Choose an empty folder. Eight plugins are selected by default. |
| `presets-<version>.zip` | Preset editor and template engine | **预设** (Presets) |
| `voice-<version>.zip` | Transcription, speech synthesis, and voice profiles | **语音** (Voice) |

## Upgrading from 1.0.0

1. Quit AIgirl and [back up your data](#backup-and-uninstall). Download `AIgirl-1.0.1-Setup.exe`.
2. If you use Presets, keep your existing `presets-3.2.0.zip`. For Voice, get `voice-1.5.1.zip`. Put the ZIPs next to the new installer without renaming or extracting them.
3. Run the installer, choose an empty folder, and select the plugins you want. Start the new version under the same Windows account to keep your companions, chats, and model settings.
4. Plugins you installed from ZIPs inside the app take priority over bundled copies. Check the running versions in 插件 → 管理插件 (Plugins → Manage plugins). To update one, choose 安装或更新 (Install or update), select its ZIP, and restart AIgirl.

## Install the app and add plugins

Keep each optional ZIP next to the EXE with its original filename. Leave the ZIP compressed. The wizard checks the filename and SHA-256 digest of each selected package. Use the files linked in the release notes for your installer.

To check a download yourself, run this command in PowerShell from your downloads folder. Substitute the filename you downloaded and compare the result with `SHA256SUMS.txt` on the release page.

```powershell
Get-FileHash .\AIgirl-1.0.1-Setup.exe -Algorithm SHA256
```

If the wizard reports a missing or mismatched ZIP, download the matching file or clear the checkbox for that plugin. You can move the ZIPs after installation.

The wizard downloads Microsoft WebView2 if it's missing. Launch **AIgirl.exe** from the folder you chose. The app includes Python for chat and transcription. Supply your own models for local speech. Voice includes sherpa-onnx. Only CosyVoice 3 and Qwen3-TTS need separate Python environments. See [Voice setup](voice/README.md).

To install a plugin later, open **插件 → 管理插件 → 安装或更新** (Plugins → Manage plugins → Install or update), select the plugin ZIP, and restart AIgirl. If you downloaded `AIgirl-<version>-plugins.zip`, extract the collection first and select one of the ZIPs inside. Plugins can run code on your computer. Install only plugins you trust.

## Start your first conversation

1. Open **设置 → 默认模型** (Settings → Default model). Enter your [API base URL, key, and model ID](models.md) and save. The new integrations in 1.0.1 are experimental. Try a short text message first.
2. Click **＋ 新建** (New) next to **我的伴侣** (My companions). Enter a name and confirm.
3. Press **Ctrl + Enter** to send a message. By default the app waits 0.8 seconds after your last message so you can send several in quick succession. Adjust the delay in **设置 → 聊天节奏** (Settings → Chat timing).
4. Change the avatar under **设置 → 头像** and the background under **设置 → 外观**. Open **聊天设置** (Chat settings) at the top right of the chat to see which model this companion uses.

## Backup and uninstall

Quit AIgirl completely. Paste this path into File Explorer and copy the entire folder to a safe location.

```text
%LOCALAPPDATA%\AIgirl\storage\harness_host
```

The folder includes chats, settings, logs, plugin data, and local media. Copying just `host.sqlite3` leaves out files. Back up any external voice directories separately. Keep backups private because they may contain credentials and personal messages.

Run `卸载 AIgirl.exe` in the installation folder to remove the application and the components installed by the wizard. The uninstaller keeps the data folder above. Reinstalling in another location under the same Windows account uses the same data. For source builds, see [the developer guide](development.md).

[Home](../../README.en.md) · [Model setup](models.md) · [Quick reference](../../QUICKSTART.txt)

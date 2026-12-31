# Install AIgirl on Windows

[简体中文](../install.md)

[First installation](#first-installation) · [Upgrading](#upgrade-from-an-earlier-version) · [Plugins](#install-plugins) · [Tray and check-ins](#keep-aigirl-running-when-you-close-the-window) · [Backups](#backup-and-uninstall)

## First installation

1. Download the Windows x64 installer `AIgirl-<version>-Setup.exe` from the [release page](https://github.com/YOUYUANZY/AIgirl/releases/latest). Run it and choose an empty folder. Setup includes Python and the plugin marketplace. It downloads WebView2 from Microsoft if needed.
2. Open **AIgirl.exe** in the installation folder. Under **设置 → 默认模型** (Settings → Default model), enter your [API base URL, key and model ID](models.md). Click **保存为默认模型** (Save as default). If you use a cloud service, review which provider receives your chat and how it charges for requests.
3. Click **＋ 新建** (New) next to **我的伴侣** (My companions) and enter a name. Try sending a text message with **Ctrl + Enter**. Press **Enter** for a new line. With a picture attached, use **Enter** to send and **Shift + Enter** for a new line.

Open **聊天设置** (Chat settings) in the upper right of the conversation to see this companion's model and preset. Change the avatar under **设置 → 头像** and the background under **设置 → 外观**.

## Upgrade from an earlier version

### Upgrading from 1.2.x

Save drafts, quit completely and back up the data folder. Reopen AIgirl and update the app under **设置 → 关于与更新** (Settings → About and updates). Then install compatible updates under **插件 → 更新** (Plugins → Updates) and restart. Both versions use plugin API v2. You can leave your v2 plugins enabled.

Presets 3.10.0 uses a token budget and ignores old message counts. Input costs may increase. Check **预览请求** (Preview request) in Presets. If you need to return to an earlier version, use your pre-upgrade backup.

### Upgrading from 1.1.x or earlier

**AIgirl 1.2.0 and later use plugin API v2. They cannot run v1 plugins.** Files that plugins saved in their own directories stay in place. The new version doesn't automatically import settings and other key-value data that plugins stored in the old host database. **Before disabling any plugins**, do the following in the old app.

- In **预设** (Presets), select each custom preset, click **导出 JSON** (Export JSON) and check that the file was saved. The export excludes persistent variables. Save any current values you want to keep separately.
- Copy your custom text from **技能** (Skills) to a local file.
- In **语音** (Voice), note the transcription model, each companion's voice and the synthesis settings.

Then upgrade in this order.

1. Save your work, let active tasks finish and quit AIgirl completely. [Back up the entire data folder](#backup-and-uninstall) and any external resources you use.
2. Reopen the old version. Disable older plugins under **插件 → 已安装** (Plugins → Installed). Leave the built-in marketplace enabled. It updates with the app. Quit and reopen AIgirl to apply the changes.
3. **From 1.1.x**, open **设置 → 关于与更新** (Settings → About and updates). Click **检查更新** (Check for updates), **下载更新** (Download), then **重启并更新** (Restart and update). Resolve any compatibility warnings first. **From 1.0.x**, quit the old version, run the [new installer](https://github.com/YOUYUANZY/AIgirl/releases/latest) and choose an empty folder.
4. In the new app, update the official plugins you need under **插件 → 更新** (Plugins → Updates). For a local ZIP, get a v2-compatible package from the author and import it under **已安装**. Disabled plugins stay disabled after an update. Turn the ones you need back on, then quit and reopen AIgirl.
5. Check the running versions under **已安装**. Leave plugins disabled if no compatible version is available.
6. In Presets, use **导入 JSON** (Import JSON) to load each draft, save it and select it again for each companion. Restore your saved variables and custom skill text, configure Voice again and review your plugin settings.

If a chat still points to a missing preset, open 聊天设置 (Chat settings) and click 切回基础编排 (Use the basic layout) to keep chatting. Apply the saved preset again after importing it.

For future app updates, use **设置 → 关于与更新**. The updater backs up app data under `updates/backups` in your data folder, then checks the new window and previously active plugins. Allow disk space and keep those backups private. Source builds cannot update themselves.

## Install plugins

- **Online.** Search under **插件 → 发现** (Plugins → Discover), review the requirements, select plugins and click **安装所选** (Install selected). AIgirl downloads and installs one plugin at a time. A cancellation or failure stops later downloads. Packages already saved stay in place. You can retry the items still selected.
- **Offline.** Select one ZIP under **插件 → 已安装 → 从本地 ZIP 安装** and click **安装或更新** (Install or update). If you downloaded a collection, extract the outer archive first. For local speech models, see [Voice setup](voice/README.md).
- **Enable, disable or uninstall.** Quit and reopen AIgirl to apply changes. Under **已安装**, check the source, running version and status. Disabling or removing a plugin keeps its data and published media, immediately revokes its permission to initiate conversations and asks dependent proactive replies to stop. Grant permission again if you re-enable it.

Plugins can execute code with your Windows account's permissions. A package from a different source with the same ID can read the previous plugin's data. Only install packages you trust.

On your first visit to Discover or Updates after launch, AIgirl fetches the catalog from the [official plugin repository](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest) and checks that GitHub has locked the release. It verifies download sizes and SHA-256 digests during installation. A failed refresh leaves the previous verified catalog in place. You can still manage local plugins under **已安装** with the marketplace disabled.

## Keep AIgirl running when you close the window

Closing the window exits by default. In **设置 → 关于与更新**, enable **关闭窗口时留在托盘** to keep AIgirl in the Windows notification area. Closing the window then keeps chat drafts, discards recordings you haven't submitted, pauses playback and clears unsaved API keys. Transcriptions already submitted, replies and authorized background tasks may continue and incur charges.

Click the tray icon to restore the window. A fresh installation also lets you double-click AIgirl.exe to reopen it. Online updates keep the original launcher, so use the tray icon if you have an older installation. To quit completely, save your drafts, right-click the tray icon and choose **彻底退出** (Quit). Unsaved drafts are lost on exit.

### Proactive conversations (experimental)

Install [Proactive conversations](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/proactive.md), select a companion and open **插件 → 主动会话**. Choose an interactive chat model with tool support. Occasional check-ins and contact at agreed times require separate permissions. Both are off by default. Click **预览并开启** (Preview and enable) to check the model, tools and services that will receive data. You can set daily limits on attempts, conversations started and media sent. Blank means unlimited.

- Granting permission also keeps AIgirl in the tray when you close the window. At the scheduled time, the model uses your conversation to decide whether to speak. You may still be charged if it stays silent.
- If you miss the silent alert, a red dot stays on the tray icon. The sidebar badge counts companions with unread check-ins. Right-click the tray icon or open the sidebar and select **查看新消息** (View new messages) to jump to the latest one. You can also select a companion marked with a dot. Restoring the window or restarting AIgirl keeps messages unread.
- Set quiet hours for a companion or right-click the tray icon and select **暂停主动会话** (Pause proactive conversations) to pause all companions' check-ins and appointments. The pause survives restarts. Ordinary chats and other tasks continue.
- A companion can miss an appointment if busy, if the app has quit or if the computer is asleep or off. Expired appointments are skipped. Set a separate alarm for important reminders.

## Backup and uninstall

Quit AIgirl completely. Paste this path into File Explorer and copy the entire folder to a safe location.

```text
%LOCALAPPDATA%\AIgirl\storage\desktop
```

The folder includes chats, settings, logs, plugin data, and local media. Copying just `host.sqlite3` leaves out files. Back up any external voice directories separately. Keep backups private because they may contain credentials and personal messages.

Run `卸载 AIgirl.exe` in the installation folder to remove the application and its managed program versions. The uninstaller keeps the data folder above. Reinstalling in another location under the same Windows account uses the same data. For source builds, see [the developer guide](development.md).

[Home](../../README.en.md) · [Model setup](models.md) · [Quick reference](../../QUICKSTART.txt)

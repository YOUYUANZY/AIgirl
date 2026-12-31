# ![AIgirl](docs/images/cover.svg)

<p align="center"><a href="README.md">简体中文</a></p>

<p align="center"><strong>Chat with AI companions on Windows</strong></p>

<p align="center">
  <a href="https://github.com/YOUYUANZY/AIgirl/releases/latest">Download for Windows</a>　<a href="#quick-start">Quick start</a>　<a href="#model-support">Models</a>　<a href="#design">Design</a>　<a href="docs/en/development.md">Developer guide</a>　<a href="docs/en/sdk/README.md">Plugin SDK</a>
</p>

Each companion has a continuous chat history. Send a few short messages in a row, jump in halfway through a reply, or switch models and pick up where you left off.

All you need for text chat is a model connection. Add plugins to quote an old message, keep a journal together, or hear a reply in a voice you choose.

<p align="center">
  <a href="docs/images/chat.jpg"><img src="docs/images/chat.jpg" width="49%" alt="A chat in the Starry Night theme, quoting a promise from earlier that morning"></a>
  <a href="docs/images/memory.png"><img src="docs/images/memory.png" width="47.4%" alt="The memory library with the same promise and a note about food preferences"></a>
</p>

<p align="center"><sub>“First one to ask about the interview picks up the tab.” The same promise in chat and in the memory library. Click either screenshot to enlarge it, or see the <a href="docs/images/rose.jpg">Floral theme</a>.</sub></p>

## Quick start

**Upgrading from 1.2.x**

Save drafts, quit completely and back up the data folder. Reopen AIgirl and update the app under **设置 → 关于与更新** (Settings → About and updates). Then install compatible updates under **插件 → 更新** (Plugins → Updates) and restart. Both versions use plugin API v2. You can leave your v2 plugins enabled.

**Upgrading from 1.1.x or earlier**

Export your custom content first. AIgirl does not automatically import plugin settings from the old host database.

- Before disabling plugins, use **导出 JSON** in **预设** (Presets) for each custom preset. Save persistent variables separately because the JSON excludes them. Copy your custom skill text and note your voice settings.
- Quit, [back up the entire data folder and follow the upgrade steps](docs/en/install.md#upgrade-from-an-earlier-version). Then import and select presets again, restore skills and variables, and reconfigure Voice.

### First installation

The interface is in Simplified Chinese. The guides include the labels you'll see on screen.

1. Download `AIgirl-<version>-Setup.exe` from the [latest release](https://github.com/YOUYUANZY/AIgirl/releases/latest). Run it and choose an empty folder. Setup includes the chat runtime and plugin marketplace.
2. Launch **AIgirl.exe** and open **设置 → 默认模型** (Settings → Default model). Clear **API 根地址** (API base URL) to pick a provider. Enter your **API Key** and the model ID under **模型名称**, then click **保存为默认模型** (Save as default).
3. Click **＋ 新建** (New) next to **我的伴侣** (My companions) and enter a name. For plain text, press **Ctrl + Enter** to send and **Enter** to start a new line.

To jump in while your companion is replying, choose a model that supports tools, check **模型支持工具调用（即时聊天）** (Interactive chat) and save. Try sending two messages back to back. By default AIgirl waits 0.8 seconds after your last message before contacting the model. Adjust the delay, line breaks between bubbles and simulated typing speed in **设置 → 聊天节奏** (Settings → Chat timing).

[Installation and backups](docs/en/install.md) · [Model configuration](docs/en/models.md) · [Voice setup](docs/en/voice/README.md)

<details>
<summary><strong>No API key yet? Run a local demo from source</strong></summary>

Install Python 3.12 and open PowerShell in the project root. The first dependency install requires an internet connection.

```powershell
py -3.12 -m venv runtime/dev
$python = (Resolve-Path ./runtime/dev/Scripts/python.exe).Path
& $python -m pip install -r harness_host/requirements.txt
& $python -B -m harness_host --fake --port 0 --data-root runtime/demo
```

Open the URL printed after `HARNESS_URL`, create a companion, and send `你好`. The local echo model replies `收到：你好` (“Received: hello”). Press Ctrl+C in the terminal to stop the server.

While the server is running, you can [send and read messages over HTTP](docs/en/api/README.md#your-first-conversation) or [build your first plugin](docs/en/sdk/README.md#add-a-dice-button-to-chat).

</details>

## Plugins

Open **插件 → 发现** (Plugins → Discover), select plugins and confirm. Quit and reopen AIgirl after installation. If the window closes but AIgirl stays in the Windows notification area, right-click its icon and choose **彻底退出** (Quit). You can also download ZIPs from the [official plugin repository](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest) and import them under **插件 → 已安装** (Plugins → Installed).

In **插件页面** (Plugin pages), pin a page to the sidebar or click **说明** (Help) on a card to learn how to use it. For plugins without a page, click the name under **其他插件** (Other plugins) to see examples. The switches on the right affect all companions.

| What you can do | Recommended plugins |
| --- | --- |
| Find an old message and quote the exact words | [Chat history](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/chat_history.md) · [Quote reply](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/quote_reply.md) |
| Keep a journal, mark breaks in chat history and let your companion check the time | [Memory](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) · [Real time](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/real_time.md) |
| Send emoji, organize stickers and choose skills for each companion | [Stickers](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/stickers.md) · [Skills](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/skills.md) |
| Choose different models for chat and memory, and inspect the tools they can use | [Model manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/model_manager.md) · [Tool manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/tool_manager.md) |

To see how many model calls went into a reply and how much they cost, select [Logs](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/logs.md) and [Usage](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/usage.md) in Discover.

### Customize a companion's chat style

The instructions in **设置 → 系统提示词** (Settings → System prompt) apply to all companions in interactive chat. To change one companion's style, install [Presets](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/presets.md) and open it from **聊天设置** (Chat settings) in the top right of their chat. Start with **日常相处示例** (Everyday conversation), edit a few lines and enter a sample message. Click **预览请求** (Preview request) to see what the model would read before saving and applying the preset.

### Proactive conversations (experimental)

Install [Proactive conversations](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/proactive.md) to let a companion check in occasionally or only when you agree on a time, such as “Come back in half an hour.” Both options are off by default. Select a companion with an interactive chat model, open **插件 → 主动会话** and click **预览并开启** (Preview and enable) for the option you want. Review the model, tools, daily limits and services that will receive data.

Granting permission also keeps AIgirl running in the tray when you close the window. A check-in can cost money even if the model decides to stay silent. Your companion may miss an agreed time if your computer is asleep, the app has quit or quiet hours are in effect. Set a separate alarm for important reminders. Right-click the tray icon to pause check-ins for all companions. You can still chat as usual.

If you miss a Windows alert, a red dot stays on the tray icon and the sidebar badge counts companions with unread check-ins. Right-click the tray icon or open the sidebar and choose **查看新消息** (View new messages) to jump to the latest one.

## Model support

When you switch models, start with a short message. Then try a task that needs tools, such as looking up an old message. If you use a gateway, choose the protocol it accepts.

| Task | What you'll need |
| --- | --- |
| Chat and memory | Choose OpenAI, DeepSeek, Gemini, Claude, GLM, Qwen, Kimi, OpenRouter, or a compatible service. To use a different model for journal entries, set 记忆整理 (Memory organization) under 模型管理 → 用途 (Model manager → Uses). |
| Images | A model that accepts image input. In **设置 → 默认模型 → 聊天图片输入**, choose whether to send new photos with the message or let the model request them using a tool. |
| Speech recognition | Use a local model such as SenseVoice or Whisper. For cloud transcription, approve one recording or allow future uploads to the selected service. You can edit the transcript before sending it. |
| Speech synthesis | Choose a local or cloud voice, or clone a voice locally from a recording you have permission to use. Controls such as speed and emotion depend on the model. |

At OpenAI's official URL, AIgirl uses Responses by default for selected models. You can also choose Chat Completions manually. The [model guide](docs/en/models.md) covers provider URLs, protocol choices and common errors.

Chats and media are stored on your computer. Cloud providers receive any messages, images, and memories included in a request. Cloud transcription sends the recording, while cloud synthesis sends the text to read and the voice settings. Each request may incur charges. The Voice plugin includes audio decoding and sherpa-onnx. Supply your own local models as described in [Voice setup](docs/en/voice/README.md).

## Design

**Your messages outlive the plugins that created them.** The Voice plugin synthesizes audio. The host stores and plays it. You can still listen to a message you received last year after disabling the plugin.

The host owns sessions, messages, and media. Plugins add tools, commands, and pages through the SDK. For a basic text conversation, a chat model is all you need.

[![AIgirl architecture. Open the design guide for a walkthrough.](docs/en/architecture.svg)](docs/en/architecture.md)

**One reply can span several messages.** The host saves each message as it goes out. If you jump in, it keeps the messages already sent, discards stale drafts, and passes your new input to the model. [See how an interruption works](docs/en/architecture.md#interruptions-and-cancellation).

**Plugins bring their own dependencies.** Presets and speech recognition load their libraries in separate worker processes on demand. If you only use text chat, you can skip both downloads. See [worker processes and packaging](docs/en/sdk/workers.md) to build a plugin with its own libraries.

### Technology and source code

| Component | Built with | Start here |
| --- | --- | --- |
| Desktop and UI | Rust, Tauri 2, WebView2, vanilla JavaScript | [Window and processes](harness_desktop/src/main.rs) · [UI](harness_host/web/app.js) |
| Local server | Python 3.12, FastAPI, Uvicorn, SQLite | [HTTP routes](harness_host/http.py) · [Message storage](harness_host/reply_store.py) |
| Models and tools | LangChain, LangGraph, OpenAI Python SDK | [Execution loop](harness/executor.py) · [Model adapters](harness_host/models.py) · [Usage tracking](harness/metering.py) |
| Plugins | Python SDK, web pages, worker processes | [Plugin loader](harness_host/plugins.py) · [Public API](harness_host/sdk.py) · [Workers](harness_host/plugin_workers.py) |

[Architecture](docs/en/architecture.md) · [Developer guide](docs/en/development.md) · [HTTP API](docs/en/api/README.md) · [Write a plugin](docs/en/sdk/README.md#add-a-dice-button-to-chat)

## Roadmap

- **More model adapters.** Add support for more local models and providers, with a compatibility table for images, tool calling, and reasoning settings.
- **Plugin development.** Provide starter templates and debugging tools for trying out plugins in an isolated conversation.

## License

AIgirl's own code is available under the [MIT License](LICENSE). The Presets plugin ships separately under AGPL-3.0 with its source and license. Third-party libraries, models, and [UI assets](harness_host/web/NOTICE.txt) have their own licenses.

## Acknowledgments

Thanks to GPT for help with the architecture, implementation, debugging, and documentation.

# ![AIgirl](docs/images/cover.svg)

<p align="center"><a href="README.md">简体中文</a></p>

<p align="center"><strong>A plugin-based desktop app for chatting with language models on Windows</strong></p>

<p align="center">
  <a href="https://github.com/YOUYUANZY/AIgirl/releases/latest">Download for Windows</a>　<a href="#quick-start">Quick start</a>　<a href="#model-support">Models</a>　<a href="#design">Design</a>　<a href="docs/en/development.md">Developer guide</a>　<a href="docs/en/sdk/README.md">Plugin SDK</a>
</p>

Send a few short messages in a row, jump in halfway through a reply, or quote something you said months ago. Each companion has a continuous timeline. Switch models and pick up where you left off.

Add memory, character presets, or voice when you want them. Have an idea of your own? It takes [two files to add a dice button](docs/en/sdk/README.md#add-a-dice-button-to-chat) to the chat window.

<p align="center">
  <a href="docs/images/chat.jpg"><img src="docs/images/chat.jpg" width="49%" alt="A chat in the Starry Night theme, quoting a promise from earlier that morning"></a>
  <a href="docs/images/memory.png"><img src="docs/images/memory.png" width="47.4%" alt="The memory library with the same promise and a note about food preferences"></a>
</p>

<p align="center"><sub>“First one to ask about the interview picks up the tab.” The same promise in chat and in the memory library. Click either screenshot to enlarge it, or see the <a href="docs/images/rose.jpg">Floral theme</a>.</sub></p>

## Quick start

### Install on Windows

The current interface is in Simplified Chinese. The guides include the labels you'll see on screen.

1. Download `AIgirl-<version>-Setup.exe` from the [latest release](https://github.com/YOUYUANZY/AIgirl/releases/latest). Choose an empty folder. The installer includes the chat runtime and plugin market.
2. Launch **AIgirl.exe** and open **设置 → 默认模型** (Settings → Default model). Clear the API base URL field to pick a provider, then enter your API key and model ID and save. For interruptions and multi-message replies, choose a model that supports tool calls and enable 即时聊天 (Interactive chat).
3. Click **＋ 新建** (New) next to **我的伴侣** (My companions). Press **Ctrl + Enter** to send a message and **Enter** to start a new line.

Try sending two messages back to back. By default, AIgirl waits 0.8 seconds after your last message before contacting the model. You can change that delay under **设置 → 聊天节奏** (Settings → Chat timing).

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

Open **插件 → 发现** (Plugins → Discover), review the selection and restart after installation. The host reads the latest immutable release in the [official plugin repository](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest) and checks download sizes and SHA-256 digests. **已安装** (Installed) also accepts local ZIP files. Check for desktop updates in **设置 → 关于与更新**.

| What you can do | Recommended plugins |
| --- | --- |
| Find an old message and quote the exact words | [Chat history](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/chat_history.md) · [Quote reply](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/quote_reply.md) |
| Keep a journal and give the model a sense of time between messages | [Memory](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) · [Real time](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/real_time.md) |
| Organize stickers and choose skills for each companion | [Stickers](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/stickers.md) · [Skills](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/skills.md) |
| Choose different models for chat and memory, and inspect the tools they can use | [Model manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/model_manager.md) · [Tool manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/tool_manager.md) |

To see how many model calls went into a reply and how much they cost, select [Logs](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/logs.md) and [Usage](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/usage.md) in Discover.

**Presets** and **Voice** can be installed independently. Presets let you edit character instructions and reorder the context the model sees. Voice can transcribe a recording into an editable draft or generate an audio message in a voice you choose.

## Model support

**The new model integrations in 1.0.1 are experimental.** We tested chat, memory, and voice with simulated responses. We haven't tested the new integrations with live providers or local speech models. Start with a short message, then try a task that needs tools, such as looking up an old message or writing a journal entry.

| Task | What you'll need |
| --- | --- |
| Chat and memory | Choose OpenAI, DeepSeek, Gemini, Claude, GLM, Qwen, Kimi, OpenRouter, or a compatible service. To use a different model for journal entries, set 记忆整理 (Memory organization) under 模型管理 → 用途 (Model manager → Uses). |
| Images | A model that accepts image input. Register that capability in Model manager to attach a photo to a message or let the model inspect one with a tool. |
| Speech recognition | Use a local model such as SenseVoice or Whisper. For cloud transcription, approve one recording or allow future uploads to the selected service. You can edit the transcript before sending it. |
| Speech synthesis | Choose a local or cloud voice, or clone a voice locally from a recording you have permission to use. Controls such as speed and emotion depend on the model. |

Check the [model guide](docs/en/models.md) for provider URLs and example model IDs. If you use a gateway, choose the protocol the gateway accepts.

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

- **Proactive conversations.** A companion could follow up on something you mentioned a few days ago, like asking whether your gardenia has bloomed yet. You would control how often it checks in and set quiet hours.
- **More model adapters.** Add support for more local models and providers, with a compatibility table for images, tool calling, and reasoning settings.
- **Plugin development.** Provide starter templates and debugging tools for trying out plugins in an isolated conversation.

Longer term, the goal is to share one conversation engine, history, and plugin system across multiple clients, so you can switch interfaces and continue yesterday's conversation.

## License

AIgirl's own code is available under the [MIT License](LICENSE). The Presets plugin ships separately under AGPL-3.0 with its source and license. Third-party libraries, models, and [UI assets](harness_host/web/NOTICE.txt) have their own licenses.

## Acknowledgments

Thanks to GPT for help with the architecture, implementation, debugging, and documentation.

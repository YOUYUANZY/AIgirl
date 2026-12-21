# ![AIgirl](docs/images/cover.svg)

<p align="center"><a href="README.en.md">English</a></p>

<p align="center"><strong>一个运行在 Windows 上的插件化大模型对话系统</strong></p>

<p align="center">
  <a href="https://github.com/YOUYUANZY/AIgirl/releases/latest">下载 Windows 版</a>　<a href="#快速开始">快速开始</a>　<a href="#模型支持">模型支持</a>　<a href="#设计理念">设计理念</a>　<a href="docs/development.md">开发指南</a>　<a href="harness_host/插件接口.md">插件 SDK</a>
</p>

在 AIgirl 里，你可以连发几条短消息，在 AI 回复到一半时插话，也可以引用很久以前的对话。每位伴侣都有一条独立的时间线，换了模型也能接着聊。

记忆、角色预设和语音都可以按需添加。想试试自己的点子，也可以用[两个文件写一个插件](harness_host/插件接口.md#给聊天窗口加一个掷骰子按钮)，给聊天框加个掷骰子按钮。

<p align="center">
  <a href="docs/images/chat.jpg"><img src="docs/images/chat.jpg" width="49%" alt="星野主题下的聊天窗口，引用了一条早上的约定"></a>
  <a href="docs/images/memory.png"><img src="docs/images/memory.png" width="47.4%" alt="记忆文库中保存的约定和口味偏好"></a>
</p>

<p align="center"><sub>「谁先问面试，谁买单。」聊天窗口和记忆文库里的同一个约定。示例截图可点击放大，也可以看看<a href="docs/images/rose.jpg">花笺主题</a>。</sub></p>

## 快速开始

### 在 Windows 上用起来

1. 从[最新版本](https://github.com/YOUYUANZY/AIgirl/releases/latest)下载并运行 `AIgirl-版本号-Setup.exe`，选择空文件夹。安装版自带聊天所需的运行环境和内置插件市场。
2. 打开 **AIgirl.exe**，进入「设置 → 默认模型」。清空「API 根地址」就能从列表里选服务商，填好 API Key 和模型 ID 后保存。想试试插话和分条回复，选一个支持工具调用的模型，勾选「即时聊天」。
3. 在「我的伴侣」旁点「＋ 新建」。按 **Ctrl + Enter** 发送，**Enter** 换行。

第一次可以试着连发两句。默认会等最后一条消息发出后 0.8 秒再请求模型，这个间隔可以在「设置 → 聊天节奏」里调。

[安装与备份](docs/install.md) · [模型配置示例](docs/models.md) · [语音安装指南](docs/voice/README.md)

<details>
<summary><strong>还没有 API Key？从源码启动本地演示</strong></summary>

准备 Python 3.12，在项目根目录打开 PowerShell。第一次安装依赖需要联网。

```powershell
py -3.12 -m venv runtime/dev
$python = (Resolve-Path ./runtime/dev/Scripts/python.exe).Path
& $python -m pip install -r harness_host/requirements.txt
& $python -B -m harness_host --fake --port 0 --data-root runtime/demo
```

打开终端打印的 `HARNESS_URL`，新建一位伴侣，发送「你好」。本地回声模型会回复「收到：你好」。按 Ctrl+C 退出服务。

可以接着试试[从 HTTP 接口收发消息](api/接口文档.md#跑通第一次对话)，或者[用两个文件给聊天框加个掷骰子按钮](harness_host/插件接口.md#给聊天窗口加一个掷骰子按钮)。

</details>

## 插件

打开「插件 → 发现」选择插件，确认安装后重新打开应用。宿主从 [官方插件仓](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest) 的最新不可变 Release 获取目录，核对下载大小和 SHA-256。在「已安装」也可导入本地 ZIP。用图钉把常用页面固定在侧栏。正式安装版从「设置 → 关于与更新」检查本体更新。

| 想试试什么 | 推荐插件 |
| --- | --- |
| 在一长串消息里找到那句原话，再引用它 | [查聊天记录](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/chat_history/README.md) · [引用回复](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/quote_reply/README.md) |
| 写日记，让对话里有日期和时间间隔 | [记忆](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/memory/README.md) · [现实时间](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/real_time/README.md) |
| 整理表情包，给不同伴侣启用各自的技能 | [表情](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/stickers/README.md) · [技能](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/skills/README.md) |
| 聊天和记忆整理分开选模型，查看可用工具 | [模型管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/model_manager/README.md) · [工具管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/tool_manager/README.md) |

想知道一次回复调用了几次模型、花了多少钱，可以在「发现」中添加[运行日志](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/logs/README.md)和[费用](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/usage/README.md)。

**预设**和**语音**均独立分发，可按需安装。预设可以编辑角色设定、调整上下文顺序。语音可以把录音转成草稿，也能用选定的音色生成语音消息。

## 模型支持

**1.0.1 新增的模型适配为实验性功能。** 聊天、记忆和语音的新接口都用模拟请求做过检查，还没逐一接入真实服务或加载本机语音模型。第一次换模型，建议先发一句普通消息。能正常回复后，再试试查聊天记录、写日记这些需要调用工具的功能。

| 用途 | 支持情况 |
| --- | --- |
| 聊天和记忆 | 可选 OpenAI、DeepSeek、Gemini、Claude、智谱 GLM、通义千问、Kimi、OpenRouter 和兼容接口。要让另一个模型写日记，打开「模型管理 → 用途」，单独设置「记忆整理」。 |
| 看图 | 模型须支持图片输入。在模型管理里登记后，可以随消息附图，也可以让模型按需调用工具读图。 |
| 录音转文字 | 本机可用 SenseVoice、Whisper 等模型。选择云端转写时，可以只上传这一段，也可以始终允许所选服务。转好的文字先放进草稿。 |
| 语音合成 | 可用本机或云端预置声音，或在本机用获授权的录音克隆音色。语速、情绪等选项随模型变化。 |

找不到要用的模型？[聊天模型配置](docs/models.md)里有各家的服务地址和模型 ID 示例。用中转服务时，请按中转提供的接口选择协议。

聊天和媒体保存在本机。使用云端推理时，所选服务商会收到请求中的消息、图片或记忆。云端转写会上传录音，云端合成会发送朗读文字和声音设置，均可能产生费用。语音插件自带解码和 sherpa-onnx 运行库，本机模型需自备。详见[语音安装指南](docs/voice/README.md)。

## 设计理念

**插件可以卸载，历史消息仍然可用。** 语音插件负责合成音频，主程序负责保存和播放。即使停用插件，去年收到的语音也能照常回放。

AIgirl 把会话、消息和媒体交给宿主管理，插件通过 SDK 添加工具、命令和页面。只配置聊天模型，不装任何插件也能进行文字对话。

[![AIgirl 系统架构，点击阅读设计文档](docs/images/architecture.svg)](docs/architecture.md)

**一次回复，多条消息。** 每条消息发出时单独保存。用户插话时，宿主会检查哪些内容已经发出，拦下还没发布的旧草稿，再把新输入交给模型。[看看插话时发生了什么](docs/architecture.md#插话与停止)

**依赖随插件分发。** 预设引擎和语音识别库由各自的工作进程按需加载。只用文字聊天时，可以省下这两份下载。想写类似的插件，可以参考[工作进程与依赖打包](harness_host/sdk-docs/workers.md)。

### 技术栈与源码

| 模块 | 技术选型 | 代码入口 |
| --- | --- | --- |
| 桌面与界面 | Rust、Tauri 2、WebView2、原生 JavaScript | [窗口与进程](harness_desktop/src/main.rs) · [前端](harness_host/web/app.js) |
| 本机服务 | Python 3.12、FastAPI、Uvicorn、SQLite | [HTTP 路由](harness_host/http.py) · [消息存储](harness_host/reply_store.py) |
| 模型与工具 | LangChain、LangGraph、OpenAI Python SDK | [执行循环](harness/executor.py) · [模型适配](harness_host/models.py) · [用量计量](harness/metering.py) |
| 插件系统 | Python SDK、Web 页面、独立工作进程 | [插件加载](harness_host/plugins.py) · [公开接口](harness_host/sdk.py) · [工作进程](harness_host/plugin_workers.py) |

[系统架构](docs/architecture.md) · [开发指南](docs/development.md) · [HTTP API](api/接口文档.md) · [写第一个插件](harness_host/插件接口.md#给聊天窗口加一个掷骰子按钮)

## 未来工作与展望

- **主动聊天**　让 AI 在合适的时候主动接起以前的话题。比如上周聊过一盆栀子，几天后收到一句「花开了吗？」联系频率和免打扰时段由你设置。
- **模型适配**　接入更多本地模型和服务商，整理看图、工具调用和思考参数的兼容性对照表。
- **插件开发**　提供开箱可用的插件模板和调试工具，方便在独立的测试会话里试用新功能。

更长远的目标是让不同客户端共用同一套对话内核、聊天记录和插件。换个界面，昨天没聊完的话还能接着聊。

## 许可

主项目自有代码采用 [MIT](LICENSE)。预设插件以 AGPL-3.0 独立发行，源码和许可证随插件提供。第三方库、模型及[界面素材](harness_host/web/NOTICE.txt)各有许可。

## 致谢

感谢 GPT 在架构设计、代码实现、问题排查和文档编写中提供的支持与帮助。

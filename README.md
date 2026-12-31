# ![AIgirl](docs/images/cover.svg)

<p align="center"><a href="README.en.md">English</a></p>

<p align="center"><strong>在 Windows 上和 AI 伴侣聊天</strong></p>

<p align="center">
  <a href="https://github.com/YOUYUANZY/AIgirl/releases/latest">下载 Windows 版</a>　<a href="#快速开始">快速开始</a>　<a href="#模型支持">模型支持</a>　<a href="#设计理念">设计理念</a>　<a href="docs/development.md">开发指南</a>　<a href="harness_host/插件接口.md">插件 SDK</a>
</p>

在 AIgirl 里，每位伴侣都有自己的聊天时间线。你可以连发几条短消息，在伴侣回复到一半时插话，换个模型也能接着聊。

只想打字聊天，配好模型就可以开始。装上插件后，还能引用以前的对话、一起写日记，或听伴侣用你选的声音说话。

<p align="center">
  <a href="docs/images/chat.jpg"><img src="docs/images/chat.jpg" width="49%" alt="星野主题下的聊天窗口，引用了一条早上的约定"></a>
  <a href="docs/images/memory.png"><img src="docs/images/memory.png" width="47.4%" alt="记忆文库中保存的约定和口味偏好"></a>
</p>

<p align="center"><sub>「谁先问面试，谁买单。」聊天窗口和记忆文库里的同一个约定。示例截图可点击放大，也可以看看<a href="docs/images/rose.jpg">花笺主题</a>。</sub></p>

## 快速开始

**从 1.2.x 升级**　保存草稿，完全退出并备份数据目录。重新打开后，先在「设置 → 关于与更新」升级应用，再到「插件 → 更新」安装兼容版本，退出并重开。沿用插件 API v2，无需批量停用插件。

**从 1.1.x 或更早版本升级**　请先导出自定义内容。旧版保存在宿主数据库里的插件设置不会自动导入。

- 停用旧插件前，在「预设」页逐个选中自定义预设，点「导出 JSON」。持久变量不会随 JSON 导出，需要的值请另存。另存自定义技能文本，记下语音设置。
- 彻底退出后[备份整个数据目录并按顺序升级](docs/install.md#从旧版升级)。升级后重新导入并选择预设，恢复技能和变量，重新配置语音。

### 第一次安装

1. 从[最新版本](https://github.com/YOUYUANZY/AIgirl/releases/latest)下载 `AIgirl-版本号-Setup.exe`，运行后选择空文件夹。安装包自带聊天所需的运行环境和插件市场。
2. 打开 **AIgirl.exe**，进入「设置 → 默认模型」。清空「API 根地址」可从列表选服务商。在「API Key」填密钥，在「模型名称」填模型 ID，点「保存为默认模型」。
3. 在「我的伴侣」旁点「＋ 新建」，输入名字。纯文字消息按 **Ctrl + Enter** 发送，**Enter** 换行。

想在回复中途插话，选一个支持工具调用的模型，勾选「模型支持工具调用（即时聊天）」并保存。试着连发两句，伴侣默认会等最后一条消息发出后 0.8 秒再接话。在「设置 → 聊天节奏」里可以调整等待时间、分行气泡和模拟打字速度。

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

在「插件 → 发现」选择要安装的插件，确认后彻底退出并重新打开应用。如果关窗后 AIgirl 仍在运行，右键点 Windows 托盘图标，选「彻底退出」。也可以从[官方插件仓](https://github.com/YOUYUANZY/AIgirl-plugins/releases/latest)下载 ZIP，在「插件 → 已安装」中导入。

在「插件页面」点图钉，把常用页面固定到侧栏。点卡片上的「说明」看用法。没有独立页面的插件列在「其他插件」里，点名称就能看示例。右侧开关对所有伴侣生效。

| 想试试什么 | 推荐插件 |
| --- | --- |
| 在一长串消息里找到那句原话，再引用它 | [查聊天记录](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/chat_history/README.md) · [引用回复](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/quote_reply/README.md) |
| 写日记、给聊天记录标时间、让伴侣查时间 | [记忆](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/memory/README.md) · [现实时间](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/real_time/README.md) |
| 发 emoji、整理表情包，给不同伴侣选择技能 | [表情](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/stickers/README.md) · [技能](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/skills/README.md) |
| 聊天和记忆整理分开选模型，查看可用工具 | [模型管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/model_manager/README.md) · [工具管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/tool_manager/README.md) |

想知道一次回复调用了几次模型、花了多少钱，可以在「发现」中添加[运行日志](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/logs/README.md)和[费用](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/usage/README.md)。

### 给伴侣选一种聊天风格

即时聊天时，所有伴侣共用「设置 → 系统提示词」里的规则。想单独调整一位伴侣的语气，安装[预设](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/presets/README.md)，从聊天窗口右上角的「聊天设置」打开。可以从「日常相处示例」开始，改几句对话，填入样例消息，点「预览请求」查看模型会读到的内容。满意后再保存并应用。

### 主动会话（实验版）

安装[主动会话](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/proactive/README.md)后，可以让伴侣偶尔主动找你，也可以只在约好的时间联系，比如「半小时后来找我」。两项默认都关闭。选择一位使用即时聊天模型的伴侣，在「插件 → 主动会话」找到想用的那一项，点「预览并开启」，核对模型、工具、每日上限和接收数据的服务。

授权会同时开启关窗留在托盘。到点后模型可能选择不发消息，仍可能计费。电脑休眠、应用退出或免打扰都可能让你错过约定，重要提醒请另设闹钟。右键点托盘图标可暂停所有伴侣的主动会话，普通聊天照常使用。

错过 Windows 提示后，托盘红点和侧栏角标会保留到你查看消息。右键托盘或打开侧栏，点「查看新消息」就能跳到最新一条。角标数字表示有几位伴侣发来了未读消息。

## 模型支持

换模型时，先发一句普通消息，再试试需要调用工具的功能，例如查一句旧消息。使用中转服务时，按中转支持的接口选择协议。

| 用途 | 支持情况 |
| --- | --- |
| 聊天和记忆 | 可选 OpenAI、DeepSeek、Gemini、Claude、智谱 GLM、通义千问、Kimi、OpenRouter 和兼容接口。要让另一个模型写日记，打开「模型管理 → 用途」，单独设置「记忆整理」。 |
| 看图 | 模型须支持图片输入。在「设置 → 默认模型 → 聊天图片输入」选择新照片随消息发送，或让模型按需调用工具读图。 |
| 录音转文字 | 本机可用 SenseVoice、Whisper 等模型。选择云端转写时，可以只上传这一段，也可以始终允许所选服务。转好的文字先放进草稿。 |
| 语音合成 | 可用本机或云端预置声音，或在本机用获授权的录音克隆音色。语速、情绪等选项随模型变化。 |

OpenAI 官方地址下，部分型号默认使用 Responses，也可以手动指定 Chat Completions。各家服务地址、接口选择和常见报错见[模型配置指南](docs/models.md)。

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

- **模型适配**　接入更多本地模型和服务商，整理看图、工具调用和思考参数的兼容性对照表。
- **插件开发**　提供开箱可用的插件模板和调试工具，方便在独立的测试会话里试用新功能。

## 许可

主项目自有代码采用 [MIT](LICENSE)。预设插件以 AGPL-3.0 独立发行，源码和许可证随插件提供。第三方库、模型及[界面素材](harness_host/web/NOTICE.txt)各有许可。

## 致谢

感谢 GPT 在架构设计、代码实现、问题排查和文档编写中提供的支持与帮助。

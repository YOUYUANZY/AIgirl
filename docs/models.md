# 模型选择与配置

[English](en/models.md)

[安装指南](install.md) · [模型管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/model_manager/README.md) · [语音目录与依赖](voice/README.md)

只想打字聊天，在「设置 → 默认模型」配一个模型就能用。想让伴侣根据聊天写日记，可以用同一个模型，也可以在「模型管理」里单独选一个。整理记忆的模型需要支持工具调用。录音转写和语音合成在[语音插件](#语音模型)里另选。

## 聊天模型

先确认你的账号能用哪个型号。即使同一家服务商，不同地区、账号和模型支持的工具、图片或思考选项也会有差别。

1. 打开「设置 → 默认模型」，清空「API 根地址」可选常用服务，也可以粘贴下表中的地址。AIgirl 会识别官方 HTTPS 地址并补上请求路径。
2. 填入该地址对应的「API Key」。从账号可用的模型中选择支持非流式回复（一次返回完整文字）的型号，把服务商给出的模型 ID 填到「模型名称」。
3. 只试文字对话时，可以先不勾选「模型支持工具调用（即时聊天）」。点「保存为默认模型」，跟随默认模型的伴侣从下一次回复开始使用它。第一次先发一句短消息，看看能否收到回复。

同一地址会保留已指定的协议，密钥留空可沿用原值。换地址会重新识别协议，需要重新填写密钥。

| 服务 | API 根地址 | 模型名称示例或获取方式 |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4) | `https://api.openai.com/v1` | `gpt-5.4`，自动使用 Responses |
| [DeepSeek](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) | `https://api.deepseek.com` | `deepseek-flash`、`deepseek-v4-pro` |
| [Gemini 原生](https://ai.google.dev/api/generate-content) | `https://generativelanguage.googleapis.com/v1beta` | 从[模型目录](https://ai.google.dev/api/models)选支持 `generateContent` 的 ID |
| [Gemini 兼容接口](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | 沿用该入口可用的 Gemini 模型 ID |
| [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) | `https://api.anthropic.com/v1` | 从[模型目录](https://platform.claude.com/docs/en/api/models/list)复制 ID |
| [智谱 GLM](https://docs.bigmodel.cn/api-reference/模型-api/对话补全) / [Z.ai](https://docs.z.ai/api-reference/llm/chat-completion) | `https://open.bigmodel.cn/api/paas/v4` 或 `https://api.z.ai/api/paas/v4` | `glm-5.3` |
| [通义千问 Qwen](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions) | 北京共享地址 `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus`、`qwen4-max`，按密钥所在[地域和业务空间](https://help.aliyun.com/zh/model-studio/base-url)选地址 |
| [Kimi](https://platform.kimi.com/docs/api/chat) | `https://api.moonshot.cn/v1` 或[国际站](https://www.kimi.com/en/help/kimi-api/api-troubleshooting) `https://api.moonshot.ai/v1` | `kimi-k3.1-pro` |
| [OpenRouter](https://openrouter.ai/docs/quickstart) | `https://openrouter.ai/api/v1` | 从账号可用的目录中复制含提供方前缀的完整 ID |
| 本机推理服务或其他兼容服务 | 服务提供的 OpenAI 兼容根地址 | 用该服务实际加载的模型 ID |

Gemini 的 `/v1beta` 和 `/v1beta/openai` 是两个入口，后者使用 Chat Completions。本机服务也需要填写非空密钥。若你使用中转服务，按中转实际支持的接口选择协议。请求失败后，AIgirl 不会自动换地址或换协议重发。

### 选择接口协议

在「设置 → 默认模型 → 接口协议」选择，保存后看「当前使用」。在「模型管理 → 服务连接」中也能为一条连接指定协议，影响使用它的所有模型。需要两种协议时，可为同一地址建立两条连接。

| 选项 | 适用场景 |
| --- | --- |
| 自动识别 | OpenAI 官方 `https://api.openai.com/v1` 下，已列入[识别清单](../harness_host/providers.py)的 GPT-4o、GPT-4.1、GPT-5、GPT-6 和 o 系列型号及其日期快照优先用 Responses。其他 OpenAI 型号用聊天补全。其他服务商按地址识别，未知地址用通用聊天补全。 |
| OpenAI · Responses | 该服务明确支持 `/responses`，但使用了中转地址或尚未收录的模型名。 |
| OpenAI · Chat Completions | 固定使用 `/chat/completions`，例如需要保留原协议或中转只支持聊天补全。 |

通用兼容地址上的模型名即使含 `codex`，客户端也不会自行改用 Responses。中转只接受 Responses 时，请手动指定。两种 OpenAI 协议查询同一个模型目录，目录可用不代表能推理或调用工具。

使用 [Responses](https://developers.openai.com/api/docs/guides/migrate-to-responses) 时，AIgirl 设置 `store=false`，从本机历史组装每轮请求。服务商仍会收到这次请求需要的聊天内容。模型读取[工具结果](https://developers.openai.com/api/docs/guides/function-calling)后继续作答，可能产生额外的模型请求。

### 哪些功能对模型有要求

| 需要的功能 | 选择和设置 |
| --- | --- |
| 基础文字对话 | 先用文字聊天验证连接，模型不支持工具时保持工具选项关闭。 |
| 即时聊天、分多条发言、用插件查资料 | 选择支持工具调用的模型，勾选「模型支持工具调用（即时聊天）」。模型需要能接收工具执行结果并继续回复。 |
| 让伴侣看照片 | 选择支持图片的模型，在「设置 → 默认模型 → 聊天图片输入」选择新照片随消息直传，或允许模型按需读取。后者需要读图工具。其他模型可在「模型管理」中登记。 |
| 调节思考强度 | 在「模型管理 → 模型」按型号登记「推理模式」和「可用强度」。仅支持开关时留空档位。Kimi K3、GLM-5.3 和 Gemini 3 等型号固定开启。保留「未知」时沿用服务商默认行为。 |
| 根据旧聊天补写日记 | 在「模型管理 → 用途」给「记忆整理」选择支持工具调用的模型，点「保存选择」。在「插件 → 记忆 → 记忆设置 → 运行设置」为当前伴侣开启记忆，再从「手动整理」选一天，或从「历史整理」[补写多天](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/memory/README.md)。 |
| [主动会话](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/proactive/README.md)（实验版） | 需要支持工具的即时聊天模型。按伴侣分别授权日常联系和约定联系，先检查允许使用的工具和外发地址。即使模型选择不发消息也可能收费。 |

照片已保存但模型没看到时，先查看照片旁的提示。若启用了上下文上限，AIgirl 需要知道每张图片最多占多少 Token。服务商没有已知上界时，请按型号填写「每张图片的 Token 预算上界」，否则图片会被跳过。

聊天和记忆整理可以用不同的服务。整理时，所选服务可能收到这位伴侣的聊天记录和记忆文稿。整理模型使用登记的「默认强度」，聊天窗口的「思考强度」只影响聊天。

同一轮内，AIgirl 把工具结果与原调用配对，按协议回传必要的思考内容或签名。下一轮沿用公开聊天历史，私有思考和签名不会随历史发给新模型。记忆整理若在提交前遇到输出截断，本次草稿不会写入文库。

### 给不同伴侣换模型

1. 安装[模型管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/model_manager/README.md)，打开「插件 → 模型管理 → 服务连接」。设置里保存的连接可以直接使用。新增连接时，「密钥环境变量名」只填变量名，密钥值放在相应环境变量中，重启应用。保存连接后，点「获取模型」，找到型号后点「带入登记…」。目录不提供某项能力时，根据服务商说明手动登记。
2. 打开「用途」，在「主伴侣可选模型」下选中模型，点「加入清单」。全局默认模型已在清单里。
3. 回到聊天窗口，打开右上角的「聊天设置」。为当前伴侣选择模型和思考强度。下一次新回复生效，已在生成的回复继续使用原选择。

### 检查连接和输出上限

- 先保存连接，再用「检查连接」「测试连通」或「获取模型」读取模型目录。原生 Gemini 和 Claude 仅取首页。目录缺少某个型号或服务商未开放目录时，可在「模型 → 登记模型」手填。
- 在「模型管理 → 模型」点「推理测试…」查看计划。确认后最多调用一次，可能计费。测试只发「请只回复 OK。」，不带工具或聊天记录。随附配置将测试输出限制为 64 Token，模型上限更低时取较小值。若显示「正文为空」，有可能是思考占满了输出额度。
- 想试记忆整理，可以先在「手动整理」选聊天较少的一天，核对将使用的模型和步数再提交。整理成功会写入记忆文库。一轮聊天或一次整理都可能多次调用模型，详见[费用](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/usage/README.md)。
- **Claude** 必须指定最大输出。登记留空时，聊天和记忆使用 `config.toml` 中 `[harness_host]` 的 `anthropic_max_output_tokens`，随附值为 4096。旧配置缺少此项时，请在模型登记中填写上限。
- **百炼千问** 的旧型号使用 `max_tokens`，可能只限制可见正文，思考另计。部分新型号如 `qwen4-max` 使用 `max_completion_tokens`，覆盖思考和正文。部分开源型号[仅支持流式思考](https://help.aliyun.com/zh/model-studio/deep-thinking)，请选可关闭思考或支持非流式思考的型号。

### 发出消息后没有回复

| 界面提示 | 处理方法 |
| --- | --- |
| 模型服务暂不可用（HTTP 503） | 消息已保存时不用重发。稍后点「继续回复」，也可以先在「聊天设置」换一个可用模型。AIgirl 不会因 503 自动重试或切换模型。 |
| 模型请求受限（HTTP 429） | 查看服务商控制台里的请求频率和项目可用额度，确认恢复后再继续。 |
| 密钥或访问权限有问题 | 核对 API 根地址、密钥和模型 ID 是否属于同一服务、地区和账号。 |
| 输入气泡旁显示「查证并重试」 | 这次发送还没确认是否保存。点原气泡旁的按钮，让应用先查原请求的结果。 |

即时聊天里，点「回复记录」可核对失败的那次请求。确认「继续回复」后会按当前选择重新请求，可能产生费用。已经发出的气泡会保留。主动会话中断后不能手动续发。

## 语音模型

录音转写和伴侣发语音可以单独设置。例如，录音在电脑上转成文字，伴侣回复使用云端音色。试用新模型时，先录一句短话核对转写，或生成一段试听。

| 功能 | 可选模型或服务 | 需要准备什么 |
| --- | --- | --- |
| 本机转写 | SenseVoice、Whisper、Paraformer、Zipformer Transducer / CTC、Qwen3-ASR、FunASR Nano | sherpa-onnx 离线包，例如 [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) 的 `model.int8.onnx` 和 `tokens.txt` |
| 本机合成 | VITS、Piper、Kokoro、Kitten、ZipVoice | sherpa-onnx 合成包，ZipVoice 另需参考音色 |
| 本机合成 | CosyVoice 2/3、Qwen3-TTS | 各自的模型包和独立 Python 环境。例如 [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) 还需引擎源码、Matcha-TTS 和参考音色 |
| 云端 | 百炼、火山豆包、Azure Speech、ElevenLabs 可转写和合成。OpenAI 仅转写，MiniMax 中国站仅合成 | 配好对应的 `HARNESS_VOICE_` 专用环境变量并重启 |

语音 ZIP 自带解码和 sherpa-onnx 运行库，本机权重另备。在「插件 → 语音 → 本机模型」查看目录，放好文件后点「重新检查」。检查只核对本机文件和配置，不下载模型、不发请求。首次转写或合成才加载对应引擎。

- **录音输入**　在「录音转写」保存参数，聊天时在麦克风旁选择服务。云端转写可只允许上传本段，也可为当前实例所有伴侣始终允许该服务，随时改回每次询问。转写结果进入草稿，可以先改再发。
- **伴侣语音**　在「声音与试听」选模型和声音，调好语速、风格等选项后试听，再应用给当前伴侣。预置声音可直接使用。克隆只在本机进行，需要有权使用的 3–30 秒单人录音，手填原文可跳过转写。聊天模型需要同时能使用「准备语音」和「发送媒体」工具，它会自行决定何时发语音。

云端试听与应用给伴侣分别确认。应用后，伴侣每次准备语音都会发送朗读文字和声音设置。云端转写及合成可能计费。目录、依赖、凭据和撤回授权步骤见[语音安装指南](voice/README.md)。

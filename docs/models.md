# 模型选择与配置

[English](en/models.md)

[安装指南](install.md) · [模型管理](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/model_manager/README.md) · [语音目录与依赖](voice/README.md)

只想打字聊天，在「设置 → 默认模型」配一个模型就能用。想让伴侣根据聊天写日记，可以用同一个模型，也可以在「模型管理」里单独选一个。整理记忆的模型需要支持工具调用。录音转写和语音合成在[语音插件](#语音模型)里另选。

## 聊天模型

**1.0.1 新增的聊天和记忆整理适配为实验性功能。** 这次适配包括 OpenAI、DeepSeek、Gemini（原生和 OpenAI 兼容两个入口）、Claude、智谱 GLM、通义千问和 Kimi。本地模拟测试覆盖了文字回复、调用工具后继续回复和整理日记，尚未用真实账号逐家验证。你所在的地区、账号权限和具体型号都会影响哪些功能可用。

1. 打开「设置 → 默认模型」，清空「API 根地址」可选常用服务，也可以粘贴下表中的地址。AIgirl 会识别官方 HTTPS 地址并补上请求路径。
2. 填入该地址对应的「API Key」。从账号可用的模型中选择支持非流式回复（一次返回完整文字）的型号，把服务商给出的模型 ID 填到「模型名称」。
3. 只试文字对话时，可以先不勾选「模型支持工具调用（即时聊天）」。点「保存为默认模型」，跟随默认模型的伴侣从下一次回复开始使用它。保存不调用模型。

同一地址会保留已指定的协议，密钥留空可沿用原值。换地址会重新识别协议，需要重新填写密钥。

| 服务 | API 根地址 | 模型名称示例或获取方式 |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4) | `https://api.openai.com/v1` | `gpt-5.4`，选支持 Chat Completions 的型号 |
| [DeepSeek](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) | `https://api.deepseek.com` | `deepseek-flash`、`deepseek-v4-pro` |
| [Gemini 原生](https://ai.google.dev/api/generate-content) | `https://generativelanguage.googleapis.com/v1beta` | 从[模型目录](https://ai.google.dev/api/models)选支持 `generateContent` 的 ID |
| [Gemini 兼容接口](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | 沿用该入口可用的 Gemini 模型 ID |
| [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) | `https://api.anthropic.com/v1` | 从[模型目录](https://platform.claude.com/docs/en/api/models/list)复制 ID |
| [智谱 GLM](https://docs.bigmodel.cn/api-reference/模型-api/对话补全) / [Z.ai](https://docs.z.ai/api-reference/llm/chat-completion) | `https://open.bigmodel.cn/api/paas/v4` 或 `https://api.z.ai/api/paas/v4` | `glm-5.3` |
| [通义千问 Qwen](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions) | 北京共享地址 `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus`、`qwen4-max`，按密钥所在[地域和业务空间](https://help.aliyun.com/zh/model-studio/base-url)选地址 |
| [Kimi](https://platform.kimi.com/docs/api/chat) | `https://api.moonshot.cn/v1` 或[国际站](https://www.kimi.com/en/help/kimi-api/api-troubleshooting) `https://api.moonshot.ai/v1` | `kimi-k3.1-pro` |
| [OpenRouter](https://openrouter.ai/docs/quickstart) | `https://openrouter.ai/api/v1` | 从账号可用的目录中复制含提供方前缀的完整 ID |
| 本机推理服务或其他兼容服务 | 服务提供的 OpenAI 兼容根地址 | 用该服务实际加载的模型 ID |

已有连接、模型登记和用途绑定继续使用。Gemini 的 `/v1beta/openai` 地址仍走 Chat Completions。若使用中转，在「模型管理 → 服务连接」按中转实际支持的接口选择「接口协议」。显式选择优先，保留所填地址。未知地址默认按通用 OpenAI 兼容服务处理，本机服务也要填写非空密钥。请求失败后，AIgirl 不会切换地址或协议重试。

### 哪些功能对模型有要求

| 需要的功能 | 选择和设置 |
| --- | --- |
| 基础文字对话 | 先用文字聊天验证连接，模型不支持工具时保持工具选项关闭。 |
| 即时聊天、分多条发言、用插件查资料 | 选择支持工具调用的模型，勾选「模型支持工具调用（即时聊天）」。模型需要能接收工具执行结果并继续回复。 |
| 让伴侣看照片 | 在「模型管理」里为对应连接和模型登记图片输入能力。随消息附图和用工具读图是两种途径，后一种还需开启读图工具。 |
| 调节思考强度 | 在「模型管理 → 模型」按型号登记「推理模式」和「可用强度」。仅支持开关时留空档位。Kimi K3、GLM-5.3 和 Gemini 3 等型号固定开启。保留「未知」时沿用服务商默认行为。 |
| 根据旧聊天补写日记 | 在「模型管理 → 用途」给「记忆整理」选择支持工具调用的模型，点「保存选择」。在「插件 → 记忆 → 记忆设置 → 运行设置」为当前伴侣开启记忆，再从「手动整理」选一天，或从「历史整理」[补写多天](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/memory/README.md)。手写、编辑和查找无需模型。 |

聊天和记忆整理可以用不同的服务。整理时，所选服务可能收到这位伴侣的聊天记录和记忆文稿。整理模型使用登记的「默认强度」，聊天窗口的「思考强度」只影响聊天。

同一轮内，AIgirl 把工具结果与原调用配对，按协议回传必要的思考内容或签名。下一轮沿用公开聊天历史，私有思考和签名不会随历史发给新模型。记忆整理若在提交前遇到输出截断，本次草稿不会写入文库。

### 给不同伴侣换模型

1. 在「插件 → 模型管理 → 服务连接」保存连接，点「获取模型」，找到型号后点「带入登记…」。目录不提供某项能力时，根据服务商说明手动登记。
2. 打开「用途」，在「主伴侣可选模型」下选中模型，点「加入清单」。全局默认模型已在清单里。
3. 回到聊天窗口，打开右上角的「聊天设置」。为当前伴侣选择模型和思考强度。下一次新回复生效，已在生成的回复继续使用原选择。

### 检查连接和输出上限

- 「检查连接」「测试连通」「获取模型」各请求一次目录，零次推理。原生 Gemini 和 Claude 仅取首页。目录缺少某个型号或服务商未开放目录时，可在「模型 → 登记模型」手填。目录可读只说明能访问清单。
- 在「模型管理 → 模型」点「推理测试…」查看计划。确认后最多调用一次，可能计费。测试只发「请只回复 OK。」，不带工具或聊天记录。随附配置将测试输出限制为 64 Token，模型上限更低时取较小值。若显示「正文为空」，有可能是思考占满了输出额度。
- 想试记忆整理，可以先在「手动整理」选聊天较少的一天，核对将使用的模型和步数再提交。整理成功会写入记忆文库。一轮聊天或一次整理都可能多次调用模型，详见[费用](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/usage/README.md)。
- **Claude** 必须指定最大输出。登记留空时，聊天和记忆使用 `config.toml` 中 `[harness_host]` 的 `anthropic_max_output_tokens`，随附值为 4096。旧配置缺少此项时，请在模型登记中填写上限。
- **百炼千问** 的旧型号使用 `max_tokens`，可能只限制可见正文，思考另计。部分新型号如 `qwen4-max` 使用 `max_completion_tokens`，覆盖思考和正文。部分开源型号[仅支持流式思考](https://help.aliyun.com/zh/model-studio/deep-thinking)，请选可关闭思考或支持非流式思考的型号。

模拟测试无法判断具体型号能否正确使用工具、回复和日记质量如何、实际收费多少。Claude 对签名思考块的[前缀一致性检查](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks)也有待实测。

## 语音模型

已有的 SenseVoiceSmall 本机转写和 CosyVoice 3 本机合成可以继续用。**1.0.1 新增的本机模型和云端语音服务适配为实验性功能。** 测试用模拟引擎和服务检查了转写、试听和聊天发语音的流程。尚未用新增模型的实际权重或云端账号验证识别准确率、音质和耗时。

| 功能 | 可选模型或服务 | 需要准备什么 |
| --- | --- | --- |
| 本机转写 | SenseVoice、Whisper、Paraformer、Zipformer Transducer / CTC、Qwen3-ASR、FunASR Nano | sherpa-onnx 离线包，例如 [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) 的 `model.int8.onnx` 和 `tokens.txt` |
| 本机合成 | VITS、Piper、Kokoro、Kitten、ZipVoice | sherpa-onnx 合成包，ZipVoice 另需参考音色 |
| 本机合成 | CosyVoice 2/3、Qwen3-TTS | 各自的模型包和独立 Python 环境。例如 [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) 还需引擎源码、Matcha-TTS 和参考音色 |
| 云端 | 百炼、火山豆包、Azure Speech、ElevenLabs 可转写和合成。OpenAI 仅转写，MiniMax 中国站仅合成 | 配好对应的 `HARNESS_VOICE_` 专用环境变量并重启 |

语音 ZIP 自带解码和 sherpa-onnx 运行库，本机权重另备。在「插件 → 语音 → 本机模型」查看目录，放好文件后点「重新检查」。检查只核对本机文件和配置，不下载模型、不发请求。首次转写或合成才加载对应引擎。

- **录音输入**　在「录音转写」保存参数，聊天时在麦克风旁选择服务。云端转写可只允许上传本段，也可为当前实例所有伴侣始终允许该服务，随时改回每次询问。转写结果进入草稿，可以先改再发。
- **伴侣语音**　在「语音合成」选模型和声音，调好语速、风格等选项后试听，再应用给当前伴侣。预置声音可直接使用。克隆只在本机进行，需要有权使用的 3–30 秒单人录音，手填原文可跳过转写。聊天模型还需「发送媒体」工具，自行决定是否发送语音。

云端试听与应用给伴侣分别确认。应用后，伴侣每次准备语音都会发送朗读文字和声音设置。云端转写及合成可能计费。目录、依赖、凭据和撤回授权步骤见[语音安装指南](voice/README.md)。

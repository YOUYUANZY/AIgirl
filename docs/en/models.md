# Choose and configure models

[简体中文](../models.md)

[Installation](install.md) · [Model manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/model_manager.md) · [Voice setup](voice/README.md)

For text chat, set up one model under **设置 → 默认模型** (Settings → Default model). To turn conversations into journal entries, use the same model or choose a separate one in Model Manager. The model that organizes memory needs to support tool calls. Select transcription and speech synthesis separately in the [Voice plugin](#voice-models).

## Chat models

**The new chat and memory integrations in 1.0.1 are experimental.** They cover OpenAI, DeepSeek, Gemini (native and OpenAI-compatible APIs), Claude, Zhipu GLM, Qwen, and Kimi. Tests used simulated services for text replies, continuing a conversation after a tool call, and writing journal entries. These integrations still need testing with live accounts. Features may vary by region, account permissions, and model.

1. Open **设置 → 默认模型** (Settings → Default model). Clear **API 根地址** to see common base URLs, or paste one from the table below. AIgirl recognizes official HTTPS addresses and appends the request path.
2. Enter the **API key** for that URL. Choose a model available to your account that supports non-streaming replies (returning the full text in one response). Enter the provider's model ID under **模型名称**.
3. For a first text chat, you can leave **模型支持工具调用（即时聊天）** unchecked. Click **保存为默认模型** (Save as default). Companions that follow the default use it on their next reply. Saving makes no model calls.

Saving at the same URL keeps the selected protocol. Leave the key blank to reuse it. Changing the URL triggers protocol detection and requires you to enter the key again.

| Provider | API base URL | Example model ID or where to find it |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4) | `https://api.openai.com/v1` | `gpt-5.4`. Choose a model that supports Chat Completions. |
| [DeepSeek](https://api-docs.deepseek.com/api/create-chat-completion/) | `https://api.deepseek.com` | `deepseek-flash` or `deepseek-v4-pro` |
| [Gemini native](https://ai.google.dev/api/generate-content) | `https://generativelanguage.googleapis.com/v1beta` | Choose an ID that supports `generateContent` from the [model list](https://ai.google.dev/api/models). |
| [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | Use a Gemini model ID available through this endpoint. |
| [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) | `https://api.anthropic.com/v1` | Copy an ID from the [model list](https://platform.claude.com/docs/en/api/models/list). |
| [Zhipu GLM](https://docs.bigmodel.cn/api-reference/模型-api/对话补全) / [Z.ai](https://docs.z.ai/api-reference/llm/chat-completion) | `https://open.bigmodel.cn/api/paas/v4` or `https://api.z.ai/api/paas/v4` | `glm-5.3` |
| [Qwen on Alibaba Cloud Model Studio](https://help.aliyun.com/en/model-studio/qwen-api-via-openai-chat-completions) | Shared Beijing endpoint `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` or `qwen4-max`. Match the URL to your key's [region and workspace](https://help.aliyun.com/en/model-studio/base-url). |
| [Kimi](https://platform.kimi.com/docs/api/chat) | `https://api.moonshot.cn/v1` or [international](https://www.kimi.com/en/help/kimi-api/api-troubleshooting) `https://api.moonshot.ai/v1` | `kimi-k3.1-pro` |
| [OpenRouter](https://openrouter.ai/docs/quickstart) | `https://openrouter.ai/api/v1` | Copy the full ID, including the provider prefix, from your account's model list. |
| Local server or another compatible service | The server's OpenAI-compatible base URL | The ID of the model the server has loaded. |

Existing connections, model registrations, and assignments stay in place. Gemini URLs ending in `/v1beta/openai` continue to use Chat Completions. For a proxy, set **接口协议** (API protocol) under **模型管理 → 服务连接** to match the proxy's API. An explicit choice overrides detection and keeps the URL you entered. Unknown URLs default to OpenAI compatibility. Local servers also require a nonempty key. AIgirl does not try another endpoint or protocol after a failed request.

### Match the model to the feature

| Goal | What to configure |
| --- | --- |
| Send plain text | Test the connection with a text message. Leave tools off if the model doesn't support them. |
| Interrupt a reply, send multiple bubbles, or use plugin tools | Select a model that supports tool calls, can read the results, and can continue the conversation. Enable **模型支持工具调用（即时聊天）**. |
| Share photos | In Model manager, enable image input for the connection and model. You can attach images to a message or enable the image-reading tool so the model can inspect them on demand. |
| Adjust reasoning effort | Under **模型管理 → 模型**, register the model's reasoning mode and supported levels. Leave levels blank for an on/off switch. Kimi K3, GLM-5.3, and Gemini 3 always reason. **未知** (Unknown) keeps the provider's defaults. |
| Turn past conversations into journal entries | Under **模型管理 → 用途**, choose a model that supports tool calls for **记忆整理** (Memory organization) and click **保存选择**. Enable memory for the companion under **插件 → 记忆 → 记忆设置 → 运行设置**. Choose one day under **手动整理** or [process several days](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) under **历史整理**. Manual writing, editing, and search need no model. |

Chat and memory can use different providers. The memory provider may receive this companion's conversations and saved notes. The organizer uses the model's registered **默认强度** (default reasoning effort). The **思考强度** selection in chat applies only to chat.

Within a turn, AIgirl matches each tool result to its call and returns any required reasoning or signatures. A new turn uses public chat history without passing private reasoning or signatures to the next model. If output cuts off before the organizer commits its draft, the library stays unchanged.

### Choose a different model for each companion

1. Open **插件 → 模型管理 → 服务连接** (Plugins → Model Manager → Connections). Save the connection and click **获取模型** (Fetch models). Find your model and click **带入登记…** (Register from catalog). If a capability is missing from the catalog, check the provider's documentation and register it manually.
2. Under **用途** (Uses), choose a model under **主伴侣可选模型** (Available chat models) and click **加入清单** (Add to list). The list already includes the global default.
3. Open **聊天设置** (Chat settings) in the upper right of the conversation. Choose the model and reasoning effort for this companion. The change takes effect on the next reply. A reply already in progress keeps its current settings.

### Check the connection and output limits

- **检查连接**, **测试连通**, and **获取模型** each make one catalog request and zero inference calls. Native Gemini and Claude return only the first page in AIgirl. Use **模型 → 登记模型** to register an ID manually if the catalog is unavailable or incomplete. A successful listing confirms access to the catalog only.
- Under **模型管理 → 模型**, click **推理测试…** (Test inference) to review the plan. After confirmation, AIgirl makes at most one call, which may incur a charge. It sends only “请只回复 OK。” (Reply only with OK), with no tools or chat history. The bundled test limit is 64 output tokens or the model's limit if lower. An empty reply can mean that reasoning consumed the entire allowance.
- To try memory organization, select a day with a few messages under **手动整理** (Organize manually). Check the model and step limit before submitting. A successful run saves the result to the memory library. Chat and memory tasks can each involve multiple calls. See [Usage](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/usage.md).
- **Claude** requires an output limit. When the registration leaves it blank, chat and memory use `anthropic_max_output_tokens` under `[harness_host]` in `config.toml`. The bundled value is 4096. If your older configuration lacks this setting, enter a limit in the model registration.
- **Qwen** on Model Studio uses `max_tokens` for older models. This may cap only the visible answer, with reasoning counted separately. Newer models such as `qwen4-max` use `max_completion_tokens` for the combined output. Some open models [require streaming for reasoning](https://help.aliyun.com/en/model-studio/deep-thinking). Choose one that supports non-streaming reasoning or lets you turn it off.

Simulated tests cannot tell you how well a particular model uses tools, chats, or writes journal entries, or how much a provider will charge. Claude's [prefix checks on signed thinking blocks](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks) also need live verification.

## Voice models

You can keep using SenseVoiceSmall for local transcription and CosyVoice 3 for local speech synthesis. **The additional local models and cloud voice integrations in 1.0.1 are experimental.** Tests used simulated engines and services to check transcription, voice previews, and sending voice messages in chat. Recognition accuracy, audio quality, and latency still need testing with the new model weights or live cloud accounts.

| Feature | Models or services | Requirements |
| --- | --- | --- |
| Local transcription | SenseVoice, Whisper, Paraformer, Zipformer Transducer / CTC, Qwen3-ASR, FunASR Nano | An offline sherpa-onnx package, such as `model.int8.onnx` and `tokens.txt` from [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) |
| Local synthesis | VITS, Piper, Kokoro, Kitten, ZipVoice | A sherpa-onnx synthesis package. ZipVoice also requires a reference voice. |
| Local synthesis | CosyVoice 2/3 or Qwen3-TTS | Model files and a separate Python environment for each engine. [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) also needs the engine source, Matcha-TTS, and a reference voice. |
| Cloud services | Alibaba Cloud Model Studio, Doubao, Azure Speech, and ElevenLabs support both features. OpenAI provides transcription only and MiniMax China provides synthesis only. | Set the dedicated `HARNESS_VOICE_` environment variables and restart AIgirl. |

The Voice ZIP includes decoding libraries and sherpa-onnx. Supply your own local weights. Check the folders under **插件 → 语音 → 本机模型** (Plugins → Voice → Local models), add your files and click **重新检查** (Check again). This checks local files and configuration without downloading anything or sending requests. The first transcription or synthesis loads the relevant engine.

- **Voice input**. Save settings under **录音转写** (Transcription) and select a service next to the microphone in chat. You can approve a single cloud upload or allow future recordings to go to that service for all companions in this instance. Switch back to asking each time whenever you wish. Edit the transcript in the draft before sending it.
- **Companion voice**. Open **语音合成** (Speech synthesis), choose a model and voice, adjust the available controls and preview the result before applying it. Preset voices are ready to use. Local cloning requires a 3–30 second recording of one speaker that you have permission to use. Enter the transcript yourself to skip recognition. The chat model needs the **发送媒体** (Send media) tool and decides when to use it.

Cloud previews and assigning a cloud voice require separate confirmations. Once assigned, each speech generation sends text and voice settings to the provider. Cloud transcription and synthesis may incur charges. See [Voice setup](voice/README.md) for folder layouts, dependencies, credentials, and how to revoke permission.

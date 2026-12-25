# Choose and configure models

[简体中文](../models.md)

[Installation](install.md) · [Model manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/model_manager.md) · [Voice setup](voice/README.md)

For text chat, set up one model under **设置 → 默认模型** (Settings → Default model). To turn conversations into journal entries, use the same model or choose a separate one in Model Manager. The model that organizes memory needs to support tool calls. Select transcription and speech synthesis separately in the [Voice plugin](#voice-models).

## Chat models

Check which models your account can use. Even with the same provider, available tools, image support and reasoning options can vary by region, account and model.

1. Open **设置 → 默认模型** (Settings → Default model). Clear **API 根地址** to see common base URLs, or paste one from the table below. AIgirl recognizes official HTTPS addresses and appends the request path.
2. Enter the **API key** for that URL. Choose a model available to your account that supports non-streaming replies (returning the full text in one response). Enter the provider's model ID under **模型名称**.
3. For a first text chat, you can leave **模型支持工具调用（即时聊天）** unchecked. Click **保存为默认模型** (Save as default). Companions that follow the default use it on their next reply. Try sending a short message to check that you get a reply.

Saving at the same URL keeps the selected protocol. Leave the key blank to reuse it. Changing the URL triggers protocol detection and requires you to enter the key again.

| Provider | API base URL | Example model ID or where to find it |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4) | `https://api.openai.com/v1` | `gpt-5.4` uses Responses in automatic mode. |
| [DeepSeek](https://api-docs.deepseek.com/api/create-chat-completion/) | `https://api.deepseek.com` | `deepseek-flash` or `deepseek-v4-pro` |
| [Gemini native](https://ai.google.dev/api/generate-content) | `https://generativelanguage.googleapis.com/v1beta` | Choose an ID that supports `generateContent` from the [model list](https://ai.google.dev/api/models). |
| [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | Use a Gemini model ID available through this endpoint. |
| [Claude Messages](https://platform.claude.com/docs/en/api/messages/create) | `https://api.anthropic.com/v1` | Copy an ID from the [model list](https://platform.claude.com/docs/en/api/models/list). |
| [Zhipu GLM](https://docs.bigmodel.cn/api-reference/模型-api/对话补全) / [Z.ai](https://docs.z.ai/api-reference/llm/chat-completion) | `https://open.bigmodel.cn/api/paas/v4` or `https://api.z.ai/api/paas/v4` | `glm-5.3` |
| [Qwen on Alibaba Cloud Model Studio](https://help.aliyun.com/en/model-studio/qwen-api-via-openai-chat-completions) | Shared Beijing endpoint `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` or `qwen4-max`. Match the URL to your key's [region and workspace](https://help.aliyun.com/en/model-studio/base-url). |
| [Kimi](https://platform.kimi.com/docs/api/chat) | `https://api.moonshot.cn/v1` or [international](https://www.kimi.com/en/help/kimi-api/api-troubleshooting) `https://api.moonshot.ai/v1` | `kimi-k3.1-pro` |
| [OpenRouter](https://openrouter.ai/docs/quickstart) | `https://openrouter.ai/api/v1` | Copy the full ID, including the provider prefix, from your account's model list. |
| Local server or another compatible service | The server's OpenAI-compatible base URL | The ID of the model the server has loaded. |

Gemini offers separate `/v1beta` and `/v1beta/openai` endpoints. The latter uses Chat Completions. A local server also requires a nonempty key in AIgirl. If you use a gateway, choose the protocol it supports. AIgirl won't switch endpoints or protocols and try again after a failure.

### Choose an API protocol

Open **设置 → 默认模型 → 接口协议** (Settings → Default model → API protocol). After saving, check **当前使用** to see which protocol is in use. You can also choose one in **模型管理 → 服务连接** (Model manager → Connections). This affects all models on that connection. For two protocols at the same address, create two connections.

| Option | When to use it |
| --- | --- |
| 自动识别 (Automatic) | At `https://api.openai.com/v1`, AIgirl uses Responses for the GPT-4o, GPT-4.1, GPT-5, GPT-6 and o-series IDs in its [model list](../../harness_host/providers.py), including dated snapshots. Other OpenAI IDs use Chat Completions. AIgirl recognizes other providers by URL and defaults to OpenAI-compatible chat for unknown addresses. |
| OpenAI · Responses | Your gateway supports `/responses` or you have a compatible model outside the list. |
| OpenAI · Chat Completions | You want to keep using `/chat/completions` or your gateway only accepts this endpoint. |

For a generic gateway, even a model ID containing `codex` won't trigger Responses automatically. Select Responses manually if the gateway requires it. Both OpenAI protocols use the same model catalog. Access to that catalog doesn't guarantee that a model can reply or use tools.

With [Responses](https://developers.openai.com/api/docs/guides/migrate-to-responses), AIgirl sets `store=false` and builds each turn from local history. The provider still receives the messages included in the request. Continuing after a [tool result](https://developers.openai.com/api/docs/guides/function-calling) may require another model request.

### Match the model to the feature

| Goal | What to configure |
| --- | --- |
| Send plain text | Test the connection with a text message. Leave tools off if the model doesn't support them. |
| Interrupt a reply, send multiple bubbles, or use plugin tools | Select a model that supports tool calls, can read the results, and can continue the conversation. Enable **模型支持工具调用（即时聊天）**. |
| Share photos | Choose a model with image support. In **设置 → 默认模型 → 聊天图片输入**, choose whether to send new photos with the message or let the model request them using the image-reading tool. Register other models in Model manager. |
| Adjust reasoning effort | Under **模型管理 → 模型**, register the model's reasoning mode and supported levels. Leave levels blank for an on/off switch. Kimi K3, GLM-5.3, and Gemini 3 always reason. **未知** (Unknown) keeps the provider's defaults. |
| Turn past conversations into journal entries | Under **模型管理 → 用途**, choose a model that supports tool calls for **记忆整理** (Memory organization) and click **保存选择**. Enable memory for the companion under **插件 → 记忆 → 记忆设置 → 运行设置**. Choose one day under **手动整理** or [process several days](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/memory.md) under **历史整理**. |
| [Proactive conversations](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/proactive.md) (experimental) | Choose an interactive chat model with tool support. Review tools and service destinations before granting each companion permission for occasional check-ins or contact at agreed times. A silent check-in can still incur charges. |

If the model didn't see a saved photo, read the notice next to it. When a context limit applies, AIgirl needs an upper bound for tokens per image. If the provider has no known bound, fill in **每张图片的 Token 预算上界** for that model. Otherwise AIgirl skips the image.

Chat and memory can use different providers. The memory provider may receive this companion's conversations and saved notes. The organizer uses the model's registered **默认强度** (default reasoning effort). The **思考强度** selection in chat applies only to chat.

Within a turn, AIgirl matches each tool result to its call and returns any required reasoning or signatures. A new turn uses public chat history without passing private reasoning or signatures to the next model. If output cuts off before the organizer commits its draft, the library stays unchanged.

### Choose a different model for each companion

1. Install [Model manager](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/model_manager.md) and open **插件 → 模型管理 → 服务连接** (Plugins → Model manager → Connections). You can reuse a connection saved in Settings. For a new connection, enter the environment variable name under **密钥环境变量名**, put the key itself in that variable and restart the app. After saving the connection, click **获取模型** (Fetch models). Find your model and click **带入登记…** (Register from catalog). If a capability is missing from the catalog, check the provider's documentation and register it manually.
2. Under **用途** (Uses), choose a model under **主伴侣可选模型** (Available chat models) and click **加入清单** (Add to list). The list already includes the global default.
3. Open **聊天设置** (Chat settings) in the upper right of the conversation. Choose the model and reasoning effort for this companion. The change takes effect on the next reply. A reply already in progress keeps its current settings.

### Check the connection and output limits

- Save the connection, then use **检查连接**, **测试连通** or **获取模型** to read the provider's model catalog. Native Gemini and Claude return only the first page in AIgirl. Use **模型 → 登记模型** to register an ID manually if the catalog is unavailable or incomplete. Check your chosen model with a short message.
- Under **模型管理 → 模型**, click **推理测试…** (Test inference) to review the plan. After confirmation, AIgirl makes at most one call, which may incur a charge. It sends only “请只回复 OK。” (Reply only with OK), with no tools or chat history. The bundled test limit is 64 output tokens or the model's limit if lower. An empty reply can mean that reasoning consumed the entire allowance.
- To try memory organization, select a day with a few messages under **手动整理** (Organize manually). Check the model and step limit before submitting. A successful run saves the result to the memory library. Chat and memory tasks can each involve multiple calls. See [Usage](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/usage.md).
- **Claude** requires an output limit. When the registration leaves it blank, chat and memory use `anthropic_max_output_tokens` under `[harness_host]` in `config.toml`. The bundled value is 4096. If your older configuration lacks this setting, enter a limit in the model registration.
- **Qwen** on Model Studio uses `max_tokens` for older models. This may cap only the visible answer, with reasoning counted separately. Newer models such as `qwen4-max` use `max_completion_tokens` for the combined output. Some open models [require streaming for reasoning](https://help.aliyun.com/en/model-studio/deep-thinking). Choose one that supports non-streaming reasoning or lets you turn it off.

### When you don't get a reply

| Message | What to do |
| --- | --- |
| 模型服务暂不可用 (HTTP 503) | If your message was saved, you don't need to send it again. Click **继续回复** (Continue reply) later, or choose another model under **聊天设置** first. AIgirl won't retry or switch models automatically after a 503. |
| 模型请求受限 (HTTP 429) | Check request frequency and available project quota in your provider's dashboard before continuing. |
| Key or permission error | Check that your API base URL, key and model ID match the service, region and account. |
| 查证并重试 (Check and retry) next to a message | The app couldn't confirm whether the message was saved. Click the button on the original bubble to check the request first. |

In interactive chat, open **回复记录** (Reply details) to inspect the failed request. Confirming **继续回复** sends a new request with the current model settings and may incur charges. Previous messages stay in the timeline. Interrupted proactive conversations can't be resumed manually.

## Voice models

Configure transcription and speech synthesis separately. For instance, you can dictate messages locally and choose a cloud voice for your companion. Try a short recording or generate a preview before applying a new voice.

| Feature | Models or services | Requirements |
| --- | --- | --- |
| Local transcription | SenseVoice, Whisper, Paraformer, Zipformer Transducer / CTC, Qwen3-ASR, FunASR Nano | An offline sherpa-onnx package, such as `model.int8.onnx` and `tokens.txt` from [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) |
| Local synthesis | VITS, Piper, Kokoro, Kitten, ZipVoice | A sherpa-onnx synthesis package. ZipVoice also requires a reference voice. |
| Local synthesis | CosyVoice 2/3 or Qwen3-TTS | Model files and a separate Python environment for each engine. [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) also needs the engine source, Matcha-TTS, and a reference voice. |
| Cloud services | Alibaba Cloud Model Studio, Doubao, Azure Speech, and ElevenLabs support both features. OpenAI provides transcription only and MiniMax China provides synthesis only. | Set the dedicated `HARNESS_VOICE_` environment variables and restart AIgirl. |

The Voice ZIP includes decoding libraries and sherpa-onnx. Supply your own local weights. Check the folders under **插件 → 语音 → 本机模型** (Plugins → Voice → Local models), add your files and click **重新检查** (Check again). This checks local files and configuration without downloading anything or sending requests. The first transcription or synthesis loads the relevant engine.

- **Voice input**. Save settings under **录音转写** (Transcription) and select a service next to the microphone in chat. You can approve a single cloud upload or allow future recordings to go to that service for all companions in this instance. Switch back to asking each time whenever you wish. Edit the transcript in the draft before sending it.
- **Companion voice**. Open **声音与试听** (Voices and previews), choose a model and voice, adjust the available controls and preview the result before applying it. Preset voices are ready to use. Local cloning requires a 3–30 second recording of one speaker that you have permission to use. Enter the transcript yourself to skip recognition. The chat model needs both **准备语音** (Prepare voice) and **发送媒体** (Send media). It decides when to send a voice message.

Cloud previews and assigning a cloud voice require separate confirmations. Once assigned, each speech generation sends text and voice settings to the provider. Cloud transcription and synthesis may incur charges. See [Voice setup](voice/README.md) for folder layouts, dependencies, credentials, and how to revoke permission.

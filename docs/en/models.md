# Choose and configure models

[简体中文](../models.md)

[Installation](install.md) · [Model manager](plugins/model_manager.md) · [Voice setup](voice/README.md)

Start with a single chat model. The Voice plugin uses separate local models for transcription and speech synthesis. You can set up either one independently.

## Chat models

Open **设置 → 默认模型** (Settings → Default model). Enter the **API base URL**, **API key**, and **model ID**. Use the provider's API identifier for the model name. Keep the provider's base path and leave off the trailing `/chat/completions`.

| Provider | API base URL | Example model ID or where to find it |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/docs/models/gpt-4.1-mini) | `https://api.openai.com/v1` | `gpt-4.1-mini` |
| [DeepSeek](https://api-docs.deepseek.com/) | `https://api.deepseek.com` | `deepseek-flash` or `deepseek-v4-pro` |
| [OpenRouter](https://openrouter.ai/docs/quickstart) | `https://openrouter.ai/api/v1` | Copy the full ID, including the provider prefix, from your account's model list. |
| Local server or another compatible service | The server's OpenAI-compatible base URL | The ID of the model the server has loaded. |

These entries are examples. Model IDs, access, and capabilities can change. AIgirl's client requires a nonempty API key and uses the OpenAI-compatible Chat Completions protocol. For providers with a different native API, look for a compatible endpoint. A successful model listing confirms access to the catalog. Try a chat request to check whether the endpoint handles the request parameters and response format.

### Match the model to the feature

| Goal | What to configure |
| --- | --- |
| Send plain text | Test the connection with a text message. Leave tools off if the model doesn't support them. |
| Interrupt a reply, send multiple bubbles, or use plugin tools | Select a model that supports tool calls, can read the results, and can continue the conversation. Enable **模型支持工具调用（即时聊天）**. |
| Share photos | In Model manager, enable image input for the connection and model. You can attach images to a message or enable the image-reading tool so the model can inspect them on demand. |
| Adjust reasoning effort | AIgirl recognizes the reasoning protocol at the official DeepSeek and OpenRouter endpoints. Choose a level the model supports. For a proxy, use the protocol it actually implements. |
| Turn past conversations into journal entries | Assign a tool-capable model to **记忆整理** (Memory organization) and enable it in the companion's memory settings. You can write, edit, and search entries manually without a model. |

### Choose a different model for each companion

1. Open **插件 → 模型管理 → 服务连接** (Plugins → Model manager → Connections). Save the connection and click **获取模型** (Fetch models). If a capability is missing from the catalog, check the provider's documentation and register it manually.
2. Under **用途** (Use), add the model to **主伴侣可选模型** (Available chat models) or assign it to a task such as memory organization.
3. Open **聊天设置** (Chat settings) in the upper right of the conversation. Choose the model and reasoning effort for this companion. The change takes effect on the next reply. A reply already in progress keeps its current settings.

**测试连通** (Test connection) and **获取模型** each send one catalog request. **推理测试** (Test inference) shows the planned request before you confirm. It makes at most one inference call and may incur a charge. An interactive reply can involve several model calls. See [Usage](plugins/usage.md).

## Voice models

| Feature | How it runs | What to download separately |
| --- | --- | --- |
| Speech to text | sherpa-onnx on the local CPU | `model.int8.onnx` and `tokens.txt` from [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) |
| Text to speech | CosyVoice 3 in a separate Python process | [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512), engine source, Matcha-TTS, PyTorch, and related dependencies |

The Voice ZIP includes decoding and recognition libraries, the synthesis bridge, setup instructions, and dependency lists. Both sets of model weights are separate downloads. Check the directories AIgirl uses under **插件 → 语音 → 本机模型** (Plugins → Voice → Local models).

- **Voice input only.** Put the recognition files in place and click **重新检查** (Check again). When you stop recording in chat, the transcript appears as an editable draft.
- **Speech synthesis only.** Use a 3–30 second recording of one speaker that you have permission to use. Enter an accurate transcript manually when creating the voice profile to skip recognition. Preview the result before assigning the voice to a companion. To send a voice message, the chat model also needs the **发送媒体** (Send media) tool. The model decides when to use it.

**重新检查** checks files. The first transcription or preview loads the relevant engine. For missing files, folder layout, and dependency issues, see [Voice setup](voice/README.md).

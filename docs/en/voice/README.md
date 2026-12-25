# Voice

[简体中文](../../voice/README.md)

Install **语音** (Voice) under **插件 → 发现** (Plugins → Discover) or select a trusted Voice ZIP under **插件 → 已安装** (Plugins → Installed). Quit and reopen AIgirl. If it stays in the tray, right-click the icon and choose **彻底退出** (Quit).

Open **插件 → 语音** (Plugins → Voice). Two shortcuts at the top show your current selections. You can use a local model for one feature and a cloud service for the other. Missing local resources never trigger a switch to the cloud.

- **Dictate a message.** Click **我说话转文字** to jump to **录音转写** (Transcription). Choose a [local model](#transcription-models) or [configure a cloud service](#configure-a-cloud-service). Select the service next to the microphone in chat. Try one short recording and check the draft before sending.
- **Hear a reply.** Click the shortcut with your companion's name followed by **发语音**. Under **声音与试听** (Voices and previews), choose a [synthesis model](#synthesis-models) and a voice. Preview a short sentence before applying it. Voice cloning runs locally and requires a recording of one person that you have permission to use.

The Voice ZIP includes audio decoding, reference recording conversion and the sherpa-onnx 1.13.8 runtime. **Supply your own local models.** Local transcription and synthesis with VITS, Piper, Kokoro, Kitten and ZipVoice run on the CPU. CosyVoice 2/3 and Qwen3-TTS require [separate environments](#install-speech-synthesis-dependencies).

Under **本机模型** (Local models), expand the recording or speech section to see the folders and missing files. Add the files at the paths shown, then click **重新检查** (Check again). This checks local files and settings. AIgirl loads the model the first time you use it.

## Where to put model files

For the Windows installer, paste this location into File Explorer’s address bar.

`%LOCALAPPDATA%\AIgirl\storage\desktop\plugin_files\voice\data\resources`

When running from source, the default is `storage/harness_host/plugin_files/voice/data/resources/`. For a custom data root, use `<data root>/plugin_files/voice/data/resources/` for that instance.

Create the folders you need and preserve each model’s internal structure when extracting it. Use models, configuration files, and source code from trusted sources.

```text
resources/
  models/
    asr/
      sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/
    tts/
      Fun-CosyVoice3-0.5B-2512/
  tools/
    cosyvoice3-env/Scripts/python.exe
    cosyvoice3-source/
      cosyvoice/cli/cosyvoice.py
      third_party/Matcha-TTS/matcha/
    qwen-tts-env/Scripts/python.exe
```

Use a single folder per model. The plugin checks the standard package folders above first, then files directly under `models/asr/` or `models/tts/`, then other immediate subfolders in name order. Avoid an extra layer when extracting an archive. All required files must be present and nonempty. Local transcription can select a complete model automatically. Existing voice profiles continue to use CosyVoice 3. You can choose a specific model from the corresponding list. Check the selection after replacing, moving or deleting its files. Missing resources never trigger a switch to the cloud.

### Share resources across installations

Before starting the host, set `HARNESS_VOICE_RESOURCES` to the absolute path of the shared resource root. The plugin searches only under that root. It also recognizes the older `models/speech/<standard package name>/` and `models/speech/cosyvoice3-source/` layouts. To keep custom synthesis paths across plugin updates, create `paths.toml` in the resource root. It accepts `python`, `source` and `qwen_python` as top-level keys. For example, `python = "tools/my-env/Scripts/python.exe"` resolves relative to the resource root. Only use trusted Python interpreters and restart AIgirl after editing the file. Unset the variable and restart to return to the instance default.

### Transcription models

Choose an [offline sherpa-onnx package](https://github.com/k2-fsa/sherpa-onnx/blob/v1.13.8/sherpa-onnx/c-api/docs/offline-asr.dox). In the tables below, `model` stands for `model.onnx` or `model.int8.onnx`. The same rule applies to other model filenames shown without extensions.

| Model and engine name | Files | Controls |
| --- | --- | --- |
| [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) `sensevoice` | `model` and `tokens.txt` | Language and inverse text normalization |
| Paraformer `paraformer`, Zipformer CTC `zipformer_ctc` | `model` and `tokens.txt` | Package defaults |
| Whisper `whisper` | Matching `<name>-encoder`, `<name>-decoder` and `<name>-tokens.txt` | Language, fixed to English on `.en` models |
| [Zipformer Transducer](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/zipformer-transducer-models.html) `zipformer` | Matching `encoder`, `decoder` and `joiner` plus `tokens.txt` | Package defaults |
| [Qwen3-ASR](https://k2-fsa.github.io/sherpa/onnx/qwen3-asr/pretrained.html) `qwen3_asr` | `conv_frontend`, `encoder`, `decoder` plus `vocab.json`, `merges.txt` and `tokenizer_config.json` in `tokenizer/` | Comma-separated hotwords |
| [FunASR Nano](https://k2-fsa.github.io/sherpa/onnx/funasr-nano/pretrained.html) `funasr_nano` | `encoder_adaptor`, `llm`, `embedding` plus `vocab.json`, `merges.txt` and `tokenizer.json` in `Qwen3-0.6B/` | Language, inverse text normalization and hotwords |

### Synthesis models

VITS, Piper, Kokoro, Kitten and ZipVoice use [sherpa-onnx synthesis packages](https://github.com/k2-fsa/sherpa-onnx/blob/v1.13.8/python-api-examples/offline-tts.py) with `tokens.txt`. Piper, Kokoro, Kitten and ZipVoice also require a complete `espeak-ng-data/` folder including `phondata` and `phontab`. Use the speaker numbers published for your model, starting at 0.

| Model and engine name | Additional files | Voice and controls |
| --- | --- | --- |
| VITS `vits` | `model` and `lexicon.txt` | Speaker, speed, pauses and variation in pronunciation and rhythm. See below for multi-emotion models. |
| Piper `piper` | A single `.onnx` exported for sherpa | Speaker, speed, pauses and variation in pronunciation and rhythm |
| [Kokoro](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html) `kokoro`, Kitten `kitten` | `model.onnx`, `model.fp16.onnx` or `model.int8.onnx` plus `voices.bin`. Multilingual Kokoro also needs `lexicon-zh.txt` and `lexicon-us-en.txt`. | Speaker, speed and pauses |
| [ZipVoice](https://k2-fsa.github.io/sherpa/onnx/tts/zipvoice.html) `zipvoice` | `encoder`, `decoder`, `lexicon.txt` and `vocos_24khz.onnx` | Reference voice, speed, sampling steps and guidance scale |
| [CosyVoice 2](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B/tree/main) `cosyvoice2`, [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) `cosyvoice3` | Full model folder and a separate environment | Reference voice, speed and delivery instructions |
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) `qwen3_tts` | Full model folder and a separate environment | Choose a language. Base uses a reference voice. CustomVoice uses presets and supports delivery instructions on 1.7B. VoiceDesign requires a voice and style description. The voice may vary between generations. |

For CosyVoice 3, include `cosyvoice3.yaml`, `speech_tokenizer_v3.onnx`, `llm.pt`, `flow.pt`, `hift.pt` and `campplus.onnx`. Under `CosyVoice-BlankEN/`, include `config.json`, `model.safetensors`, `merges.txt`, `vocab.json` and `tokenizer_config.json`. You may also keep `generation_config.json`. CosyVoice 2 uses `cosyvoice2.yaml` and `speech_tokenizer_v2.onnx` for its version-specific files.

For Qwen3-TTS, include `config.json`, `generation_config.json`, `preprocessor_config.json`, `tokenizer_config.json`, `model.safetensors`, `merges.txt` and `vocab.json`. Keep `config.json`, `preprocessor_config.json` and `model.safetensors` under `speech_tokenizer/`. The plugin reads the model variant, size and preset speakers from the configuration.

### Specify the engine and emotions

Keep the original folder name if possible. If the plugin identifies the wrong engine, create a UTF-8 file named `voice-model.toml` in the model folder using the engine names above. Paraformer and Zipformer CTC share filenames with SenseVoice. The plugin treats older folders without a clear identifier as SenseVoice. For Paraformer, add `engine = "paraformer"`. A similar declaration can distinguish renamed Kokoro and Kitten packages.

For a VITS package with documented `emotion_id` support, declare the number of emotions in `num_emotions`. The example below enables IDs 0–2. Check the model's documentation for what each ID means.

```toml
engine = "vits"
num_emotions = 3
```

## Install speech synthesis dependencies

Local transcription and sherpa-onnx synthesis use the bundled runtime. The following commands download large dependencies. Run only the instructions for your chosen engine. If you have a compatible environment, check it directly.

### Qwen3-TTS

Open PowerShell in the folder where you extracted the Voice ZIP and check that [requirements-qwen-tts.txt](../../voice/requirements-qwen-tts.txt) is present. This example creates a separate Python 3.12 environment and installs matching builds of PyTorch and torchaudio before `qwen-tts==0.1.1`. Adjust the torch command for your GPU if needed. For a custom data root, change `$resources`.

```powershell
$resources = Join-Path $env:LOCALAPPDATA 'AIgirl/storage/desktop/plugin_files/voice/data/resources'
if ($env:HARNESS_VOICE_RESOURCES) { $resources = $env:HARNESS_VOICE_RESOURCES }
$venv = Join-Path $resources 'tools/qwen-tts-env'
py -3.12 -m venv $venv
$python = Join-Path $venv 'Scripts/python.exe'
& $python -m pip install torch torchaudio
& $python -m pip install -r ./requirements-qwen-tts.txt
& $python -m pip check
```

If the engine reports that SoX is missing, make sure `sox.exe` is available on PATH and restart AIgirl.

### CosyVoice 2 / 3

Both versions use the same `cosyvoice3-env` and `cosyvoice3-source` folders.

You need Windows x64, [Python 3.12 x64](https://www.python.org/downloads/windows/), and [Git](https://git-scm.com/downloads/win). If you already have a compatible environment, go straight to the plugin page to check it.

The example uses PyTorch 2.3.1 for CUDA 12.1. Check your graphics driver and available disk space first. Allow about 4.1 GiB for this PyTorch build, plus space for the model and remaining dependencies.

Open PowerShell in the folder where you extracted the Voice ZIP, or use the matching version of the plugin source. Make sure [requirements-cosyvoice3.txt](../../voice/requirements-cosyvoice3.txt) and [constraints-cosyvoice3.txt](../../voice/constraints-cosyvoice3.txt) are both in your current directory.

### Get the engine source

These commands assume a fresh installation with empty destination folders. Adjust `$resources` if you use another data root or external resource location. The example pairs [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) and [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS) with CosyVoice 3 model revision `9f9c56f2514700ef79d64fd0afb693e0d672373b`.

```powershell
$resources = Join-Path $env:LOCALAPPDATA 'AIgirl/storage/desktop/plugin_files/voice/data/resources'
if ($env:HARNESS_VOICE_RESOURCES) { $resources = $env:HARNESS_VOICE_RESOURCES }
$tools = Join-Path $resources 'tools'
$source = Join-Path $tools 'cosyvoice3-source'
New-Item -ItemType Directory -Force -Path $tools | Out-Null
git clone --no-checkout https://github.com/FunAudioLLM/CosyVoice.git $source
git -C $source checkout --detach 074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
git -C $source submodule update --init -- third_party/Matcha-TTS
```

### Create the environment

The CosyVoice checkout pins Matcha-TTS to `dd9105b34bf2be2230f4aa1e4769fb586a3c824e`. Continue in the same PowerShell window. Whisper’s isolated build needs `pkg_resources`, and ONNX Runtime 1.18 uses NumPy 1.x. The example uses pip 25.0.1 and the [constraints file](../../voice/constraints-cosyvoice3.txt) to keep these dependencies compatible.

```powershell
$venv = Join-Path $tools 'cosyvoice3-env'
py -3.12 -m venv $venv
$python = Join-Path $venv 'Scripts/python.exe'
& $python -m pip install 'pip==25.0.1'
$previous = $env:PIP_CONSTRAINT
try {
    $env:PIP_CONSTRAINT = ([System.Uri](Resolve-Path -LiteralPath './constraints-cosyvoice3.txt').Path).AbsoluteUri
    & $python -m pip install 'torch==2.3.1+cu121' 'torchaudio==2.3.1+cu121' --extra-index-url https://download.pytorch.org/whl/cu121
    & $python -m pip install -r ./requirements-cosyvoice3.txt
} finally {
    $env:PIP_CONSTRAINT = $previous
}
```

Run `& $python -m pip check` in the same window. In **Voice → Local models (语音 → 本机模型)**, click **Check again (重新检查)**. If AIgirl cannot find the separate Python interpreter, the engine entry point, or Matcha-TTS, compare each path with the directory tree above. If all files are present but synthesis fails, check your dependency versions and graphics driver. Generate a preview to load and test the model.

## Configure a cloud service

**Cloud voice support is experimental.** In AIgirl, Alibaba Cloud Model Studio, Doubao, Azure Speech and ElevenLabs offer both transcription and synthesis. OpenAI is available for transcription only and MiniMax China for synthesis only. Cloud transcription uploads your recording. Cloud synthesis sends the text to read and your voice settings. Both may incur charges.

Configure only the services you intend to use. Exit AIgirl. In Windows, open **Edit environment variables for your account** and add the complete names below under user variables. You can also supply them to the process that starts AIgirl. Restart and check for missing settings on the Voice page. Voice reads dedicated environment variables only. Chat model credentials stay separate. Enter the raw key value and keep it out of prompts, voice IDs, model folders and shared configuration files.

| Service | Environment variables | Transcription and synthesis |
| --- | --- | --- |
| Alibaba Cloud Model Studio [STT](https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference) · [TTS](https://help.aliyun.com/zh/model-studio/qwen-audio-tts-http-api) | `HARNESS_VOICE_QWEN_API_KEY`, `HARNESS_VOICE_QWEN_WORKSPACE` (workspace ID) and `HARNESS_VOICE_QWEN_REGION` (`cn-beijing` or `ap-southeast-1`) | `qwen3-asr-flash` supports language selection and number normalization in Chinese and English. `qwen-audio-3.1-tts-flash` accepts a voice ID, delivery instructions, speed, pitch and volume. |
| Doubao [STT](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-lite-recognition-api?lang=zh) · [TTS](https://docs.volcengine.com/docs/doubao-voice/http-chunked-sse-unidirectional-streaming-v3?lang=zh) | `HARNESS_VOICE_VOLC_API_KEY` | Fast transcription supports number normalization and punctuation. `seed-tts-2.0` takes a 2.0 voice ID, delivery instructions, speed and volume. |
| Azure Speech [STT](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-speech-to-text-short) · [TTS](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech) | `HARNESS_VOICE_AZURE_API_KEY` and `HARNESS_VOICE_AZURE_RESOURCE` (the name before `.cognitiveservices.azure.com`) | Choose the language for short recordings. Choose a style for Mandarin voices Xiaoxiao or Yunxi before adjusting its strength. Speed, pitch and volume are available too. |
| ElevenLabs [STT](https://elevenlabs.io/docs/api-reference/speech-to-text/convert) · [TTS](https://elevenlabs.io/docs/api-reference/text-to-speech/convert) | `HARNESS_VOICE_ELEVENLABS_API_KEY` | `scribe_v2` supports language selection. `eleven_multilingual_v2` requires an available voice ID and offers speed, stability, similarity, style exaggeration and speaker boost. |
| [OpenAI](https://developers.openai.com/api/docs/guides/speech-to-text/) | `HARNESS_VOICE_OPENAI_API_KEY` | Transcription only. `gpt-transcribe` supports language and a prompt. |
| [MiniMax China](https://platform.minimax.cn/docs/api-reference/speech-t2a-http.md) | `HARNESS_VOICE_MINIMAX_API_KEY` | Synthesis only. `speech-2.8-hd` supports automatic expression or eight emotions, voice ID, speed, volume and pitch. |

The service list reflects your local settings. If authentication fails, check the key, service resource and your account’s access to the model or voice in that region.

The plugin sends at most one request per cloud transcription or synthesis and never retries automatically. A submitted request may incur charges even if you stop waiting or it times out. After a timeout or rate limit, check your provider’s request history before trying again. If AIgirl shows the cost as unknown, check your provider’s bill.

## Dictate a message

1. Under **Transcription → Transcription model (录音转写 → 转写模型)**, choose a local model and adjust its settings. Click **Save local transcription (保存本机转写)**. These settings apply to all companions in this instance and to transcribing local reference recordings. For a cloud service, **Save cloud settings (保存云端参数)** saves just that provider's parameters. Upload permission and the service selection in chat stay separate.
2. In chat, choose the provider next to the microphone. Click **Record (录音)**, allow microphone access, speak and click **Stop recording (停止录音)**. The default limit is about 60 seconds per recording. Canceling, switching companions, leaving chat or hiding AIgirl in the tray discards any recording you haven't submitted. A transcription already in progress can still finish.
3. For cloud transcription, check the service and destination in the dialog. Approval sends this recording as a 16 kHz mono WAV with the transcription settings, including any prompt you entered. The transcript is appended to the current companion's draft. Edit it and send it when ready.

| Upload choice | Scope |
| --- | --- |
| Only this time (仅这一次) | Approve this recording only. The selection then returns to local transcription. Select the cloud service again when needed. |
| Always allow (始终允许) | Save permission and upload this recording. Future recordings go directly to the same provider and destination when selected for any companion in this instance. Permission persists across restarts, disabling and reinstalling the plugin. A new destination requires fresh approval. |
| Cancel (取消) | Discard this recording without uploading. |

To revoke ongoing permission, select that service next to the microphone and click **Ask every time (改为每次询问)**. This affects future recordings. Requests already sent cannot be recalled.

By default, Whisper, Qwen3-ASR and FunASR Nano divide longer recordings evenly into segments of up to 25 seconds and transcribe each segment separately. Each segment with text appears on its own line. For example, a 60-second recording is split into three parts. Other local models transcribe a recording in one piece. Cloud transcription accepts recordings up to 60 seconds long.

## Create and preview a voice

1. For local cloning, expand **Clone voice (＋ 克隆音色)**. Choose a clear recording of one speaker that you have permission to use. Supported formats are WAV, MP3, M4A, FLAC, OGG and WebM. The default limits are 3–30 seconds and 8 MiB.
2. Play the recording to check it. Enter a name and a transcript that matches the audio, then click **Create voice (创建音色)**. Leaving the transcript blank uses local recognition only. If you have no recognition model, enter it yourself. Use **Expand (展开)** for a larger transcript or preview text editor.
3. Choose a model under **声音与试听 → 合成模型** (Voices and previews → Synthesis model). Select a **Reference voice (参考音色)**, choose a preset or describe a voice as appropriate. Adjust the controls, type a sentence and click **Generate preview (生成试听)** to run synthesis once. Each cloud preview asks for permission to send the preview text and voice settings and may incur charges. You can create and preview voices before selecting a companion.

**Play last preview (播放上次试听)** replays the latest successful preview from this session without running synthesis again. The previous preview expires when you generate a new one.

## Use a voice in chat

Check the name on **应用给…** (Apply to…) before clicking it to save the model, voice and settings. If the button says **仅保存音色** (Save voice only), the automatic model selection is missing files. You can save the voice now and add those files later. For a cloud voice, click **Confirm (确认应用)** separately. After approval, each time this companion prepares speech, the provider receives the text to read and the voice settings without asking again. Even an unsent message can incur synthesis charges. To stop future use, apply a local voice or click **Disable companion voice (关闭伴侣语音)**.

Your companion decides when to send audio. The chat model uses **Prepare voice (准备语音)** to synthesize the audio, then **Send media (发送媒体)** to send it. Each preparation runs synthesis once. Sending a voice message takes at least two chat model calls, billed separately. If **Prepare voice** is unavailable, check the synthesis model, voice settings and **Send media** in [Tool Manager (工具管理)](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/docs/en/plugins/tool_manager.md).

**Proactive conversations (experimental)** require permission for both **准备语音** (Prepare voice) and **发送媒体** (Send media) to send audio. For cloud synthesis, check the destination in the permission preview. If you switch to a service outside the approved list, grant permission again before your companion can use it for check-ins.

Click a voice bubble to play or pause. **转文字** (Show transcript) displays the text saved with the message. You can play old messages even if your synthesis model is missing.

## Storage and removal

Voice creates `plugin_files/voice/settings.sqlite3` in the data folder the first time you save transcription settings or a companion's voice selection. Plugin API v2 doesn't automatically import these choices from the old host database. Check them after upgrading.

AIgirl converts new reference recordings to 24 kHz mono PCM WAV and stores them with the name and transcript in `<data root>/plugin_files/voice/data/voices/`. Companions in one instance share a library and can each use a different voice. Reference recordings stay on your computer. Disabling or uninstalling the plugin leaves published audio playable and retains models and voices in the instance. Reinstall a plugin with the same ID to use them again. See [Backup and uninstall](../install.md#backup-and-uninstall).

# Voice

[简体中文](../../voice/README.md)

To install the plugin, place the matching `voice-<version>.zip` next to the installer and select **Voice (语音)**. Keep the original filename. You can also select the ZIP under **Plugins → Manage plugins → Install or update (插件 → 管理插件 → 安装或更新)** and restart AIgirl.

- **To dictate a message**, download SenseVoiceSmall. The plugin includes the libraries for audio decoding, transcription, and converting reference recordings.
- **To hear your companion speak**, download the speech synthesis model and [set up a separate environment](#install-speech-synthesis-dependencies) with the engine source code. The plugin includes the integration code. You can use transcription while you decide whether to set up synthesis.

Open **Plugins → Voice (插件 → 语音)**. Under **Local models (本机模型)**, expand **Transcription (录音转写)** or **Speech synthesis (语音合成)** to see the selected model, other candidates, and the folders AIgirl checks. Add missing files at the paths shown, then click **Check again (重新检查)**.

Opening the page, checking again, and inspecting tool availability are local file checks. They make no model calls and incur no charges. The engine loads on the first actual transcription or synthesis request. A successful file check only confirms that the required files are present. Try a recording or voice preview to verify that the engine works.

The voice library, voice creation form, and local model list follow **Settings → Appearance (设置 → 外观)**. Update the host and plugin together on installed copies.

## Where to put model files

For the Windows installer, paste this location into File Explorer’s address bar.

`%LOCALAPPDATA%\AIgirl\storage\harness_host\plugin_files\voice\data\resources`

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
```

| Feature | Model and required files |
| --- | --- |
| Transcription | [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) with `model.int8.onnx` and `tokens.txt`. |
| Speech synthesis | [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) with `cosyvoice3.yaml`, `llm.pt`, `flow.pt`, `hift.pt`, `campplus.onnx`, and `speech_tokenizer_v3.onnx`. Under `CosyVoice-BlankEN/`, include `config.json`, `model.safetensors`, `merges.txt`, `vocab.json`, and `tokenizer_config.json`. You may also keep `generation_config.json`. |

The plugin selects recognition and synthesis models independently. All required files must be present and nonempty. Within each model directory, it checks these locations in order.

1. The standard package folder shown above.
2. Model files directly inside `models/asr/` or `models/tts/`.
3. Other immediate subfolders, in name order.

Avoid an extra nested folder when extracting an archive. To switch to another compatible model, move the higher-priority package outside the search directory and click **Check again (重新检查)**. The plugin checks the files again before use and reloads the model when it detects replacements at the same path.

### Share resources across installations

Before starting the host, set `HARNESS_VOICE_RESOURCES` to the absolute path of the shared resource root. The plugin searches only under that root. If the new layout has no complete model, it also checks `models/speech/<standard package name>/`.

The plugin’s `config.toml` specifies the paths for the engine source and separate Python interpreter. If the default source directory is missing under an external root, the plugin also recognizes `models/speech/cosyvoice3-source/`. Unset the variable and restart to return to the instance default.

## Install speech synthesis dependencies

You need Windows x64, [Python 3.12 x64](https://www.python.org/downloads/windows/), and [Git](https://git-scm.com/downloads/win). If you already have a compatible environment, go straight to the plugin page to check it.

The example uses PyTorch 2.3.1 for CUDA 12.1. Check your graphics driver and available disk space first. This PyTorch build alone took about 4.1 GiB on the development machine. Allow additional space for the model and remaining dependencies.

Open PowerShell in your installed voice plugin folder, `<installation folder>\app\plugins\voice`. Make sure [requirements-cosyvoice3.txt](../../voice/requirements-cosyvoice3.txt) and [constraints-cosyvoice3.txt](../../voice/constraints-cosyvoice3.txt) are both in your current directory.

### Get the engine source

These commands assume a fresh installation with empty destination folders. Adjust `$resources` if you use another data root or external resource location. The example pairs [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) and [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS) with model revision `9f9c56f2514700ef79d64fd0afb693e0d672373b`.

```powershell
$resources = Join-Path $env:LOCALAPPDATA 'AIgirl/storage/harness_host/plugin_files/voice/data/resources'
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

## Dictate a message

In the chat composer, click **Record (录音)**, allow microphone access, speak, and click **Stop recording (停止录音)**. If you have several transcription providers, select one beside the microphone first.

Each transcription runs local recognition once and appends the text to the current companion’s draft. Edit the text and send it when ready. The default limit is about 60 seconds per recording. Canceling, switching companions, or leaving chat discards an unsubmitted recording.

## Create and preview a voice

1. Open **Voice → Clone voice (语音 → 克隆音色)**. Choose a clear recording of one speaker that you have permission to use. Supported formats are WAV, MP3, M4A, FLAC, OGG, and WebM. The default limits are 3–30 seconds and 8 MiB.
2. Play the recording to check it. Enter a name and a transcript that matches the audio, then click **Create voice (创建音色)**. Leaving the transcript blank runs local recognition once. If you have no recognition model, enter the transcript yourself. Use **Expand (展开)** for a larger transcript or preview text editor.
3. Select the voice, type a new sentence, and click **Generate preview (生成试听)**. This runs local synthesis once. You can create and preview voices before selecting a companion.

The current process keeps the latest preview. **Play last preview (播放上次试听)** reuses the existing audio. Once you replace it, requests for the old preview ID report that it has expired.

## Use a voice in chat

Click **Apply to current companion (应用给当前伴侣)**. The voice becomes available for the next interactive reply. To turn it off, select **No voice (不使用音色)** in the list and click **Disable companion voice (关闭伴侣语音)**.

**Prepare voice (准备语音)** requires a valid voice, working synthesis resources, and the host’s **Send media (发送媒体)** tool. [Tool Manager (工具管理)](../plugins/tool_manager.md) explains missing requirements. Each generation runs local synthesis once. Sending a voice message takes at least two chat model decisions. The ledger records local voice inference at a known cost of zero. Chat charges depend on the selected model and the steps it takes.

Click a voice bubble to play or pause. **Show transcript (转文字)** displays the text saved with the message. Even without synthesis resources, you can manage voices and play existing previews and previous voice messages. Playback and reading transcripts make no model calls.

## Storage and removal

AIgirl converts new voice recordings to 24 kHz mono PCM WAV and stores them with the name and transcript in `<data root>/plugin_files/voice/data/voices/`. Companions in one instance share a library and can each use a different voice.

Models, the runtime, and reference recordings stay on your computer. Disabling or uninstalling the plugin leaves published audio playable and retains models and voices in the instance. Reinstall a plugin with the same ID to use them again. See [Backup and uninstall](../install.md#backup-and-uninstall).

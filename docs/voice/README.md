# 语音

[English](../en/voice/README.md)

在「插件 → 发现」安装「语音」，也可以从「插件 → 已安装」导入可信的语音 ZIP。彻底退出并重新打开 AIgirl。如果关窗后还在托盘，请右键托盘图标，选「彻底退出」。

打开「插件 → 语音」，顶部两个入口分别显示当前设置。录音转写和伴侣发语音可以分开使用，一项用本机，另一项用云端也行。缺少本机模型时，应用不会自动切换到云端。

- **我说话转文字**。点进去，在「录音转写」里选择[本机模型](#转写模型)，或先[配置云服务](#配置云服务)。回到聊天，在麦克风旁选择服务，试录一句。转写结果会追加到聊天草稿，核对后再发送。
- **听伴侣说话**。点带伴侣名字的入口，例如「小满发语音」。在「声音与试听」选择[合成模型](#合成模型)和声音。先试听一句，满意后再应用给伴侣。克隆音色只在本机进行，请使用获准使用的单人录音。

语音 ZIP 自带录音解码、参考音频转换和 sherpa-onnx 1.13.8 运行库。**本机模型需自备**。本机转写及 VITS、Piper、Kokoro、Kitten 和 ZipVoice 合成用 CPU 运行。CosyVoice 2/3 和 Qwen3-TTS 还需[安装语音合成依赖](#安装语音合成依赖)。

展开「查看配置详情」，核对还缺哪些配置。在「本机模型」展开「录音转写」或「语音合成」，按提示放好文件再点「重新检查」。这一步只检查本机文件和设置，首次转写或合成时才会加载模型。

## 放置本地资源

AIgirl 1.2.0 使用插件 API v2。转写设置和每位伴侣的音色选择保存在数据目录下的 `plugin_files/voice/settings.sqlite3`。首次保存时才会建库。更换插件代码会保留这份设置、个人音色和本地资源。旧版宿主数据库里的选择不会自动导入。[升级前先备份并停用旧插件](../../docs/install.md#从旧版升级)，升级本体并装好新版插件后，请重新核对这些设置。

Windows 安装版在文件资源管理器地址栏输入 `%LOCALAPPDATA%\AIgirl\storage\desktop\plugin_files\voice\data\resources`。项目默认资源根为 `storage/harness_host/plugin_files/voice/data/resources/`。更换数据根时，使用该实例的 `<数据根>/plugin_files/voice/data/resources/`。按需要创建目录，解压模型包后保持每个模型内部的文件结构。使用可信来源提供的模型、配置和源码。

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

每个模型放在一个一级子目录里，必要文件需完整且非空。插件先检查上图所示的标准包名，再检查直接放在 `models/asr/` 或 `models/tts/` 中的文件，最后按名称检查其他一级子目录。避免解压后多套一层目录。本机转写可自动选用完整的模型。旧音色继续使用 CosyVoice 3。要用其他模型，可在对应的模型列表里指定。更换、移动或删除指定模型后请重新检查选择，缺少资源时不会改用云服务。

如需共用外部资源，在启动宿主前将环境变量 `HARNESS_VOICE_RESOURCES` 设为资源根的绝对路径。插件只在指定根下查找，仍兼容 `models/speech/<标准包名>/` 和旧版 `models/speech/cosyvoice3-source/`。在资源根下新建 `paths.toml` 可覆盖 插件的 config.toml 中的合成环境路径。顶层支持 `python`、`source`、`qwen_python`，例如 `python = "tools/my-env/Scripts/python.exe"`。相对路径以资源根为准。使用你信任的本地解释器，修改后重启。这样更新插件时可以保留配置。取消变量后重启可恢复实例默认目录。

### 转写模型

选择适用于 sherpa-onnx 的[离线识别包](https://github.com/k2-fsa/sherpa-onnx/blob/v1.13.8/sherpa-onnx/c-api/docs/offline-asr.dox)。以下表格用 `model` 表示 `model.onnx` 或 `model.int8.onnx`，其他未写扩展名的模型文件同理。

| 模型与引擎名 | 文件 | 参数 |
| --- | --- | --- |
| [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) `sensevoice` | `model`、`tokens.txt` | 语言、数字等文本规范化 |
| Paraformer `paraformer`、Zipformer CTC `zipformer_ctc` | `model`、`tokens.txt` | 按包内配置识别 |
| Whisper `whisper` | 同一前缀的 `<名称>-encoder`、`<名称>-decoder`、`<名称>-tokens.txt` | 语言，`.en` 包固定英语 |
| [Zipformer Transducer](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/zipformer-transducer-models.html) `zipformer` | 同一版本的 `encoder`、`decoder`、`joiner` 和 `tokens.txt` | 按包内配置识别 |
| [Qwen3-ASR](https://k2-fsa.github.io/sherpa/onnx/qwen3-asr/pretrained.html) `qwen3_asr` | `conv_frontend`、`encoder`、`decoder`，以及 `tokenizer/` 下的 `vocab.json`、`merges.txt`、`tokenizer_config.json` | 热词，用英文逗号隔开 |
| [FunASR Nano](https://k2-fsa.github.io/sherpa/onnx/funasr-nano/pretrained.html) `funasr_nano` | `encoder_adaptor`、`llm`、`embedding`，以及 `Qwen3-0.6B/` 下的 `vocab.json`、`merges.txt`、`tokenizer.json` | 语言、数字等文本规范化、热词 |

### 合成模型

VITS、Piper、Kokoro、Kitten 和 ZipVoice 使用 [sherpa-onnx 合成包](https://github.com/k2-fsa/sherpa-onnx/blob/v1.13.8/python-api-examples/offline-tts.py)，均需 `tokens.txt`。Piper、Kokoro、Kitten 和 ZipVoice 还需完整的 `espeak-ng-data/`，包括 `phondata`、`phontab`。预置说话人编号从 0 开始，按所用模型的音色表填写。

| 模型与引擎名 | 其他文件 | 声音和参数 |
| --- | --- | --- |
| VITS `vits` | `model`、`lexicon.txt` | 说话人、语速、句间停顿、发音和节奏变化。多情绪包见下文 |
| Piper `piper` | 一份 sherpa 导出的 `.onnx` | 说话人、语速、句间停顿、发音和节奏变化 |
| [Kokoro](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html) `kokoro`、Kitten `kitten` | `model.onnx`、`model.fp16.onnx` 或 `model.int8.onnx`，另需 `voices.bin`。多语言 Kokoro 再加 `lexicon-zh.txt`、`lexicon-us-en.txt` | 说话人、语速和句间停顿 |
| [ZipVoice](https://k2-fsa.github.io/sherpa/onnx/tts/zipvoice.html) `zipvoice` | `encoder`、`decoder`、`lexicon.txt`、`vocos_24khz.onnx` | 参考音色、语速、采样步数和引导强度 |
| [CosyVoice 2](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B/tree/main) `cosyvoice2`、[Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) `cosyvoice3` | 完整模型目录和独立环境 | 参考音色、语速和语气指令 |
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) `qwen3_tts` | 完整模型目录和独立环境 | 可选语言。Base 用参考音色。CustomVoice 用预置声音，1.7B 还支持语气指令。VoiceDesign 必填音色与风格描述，每次生成的音色可能变化 |

CosyVoice 3 目录需有 `cosyvoice3.yaml`、`speech_tokenizer_v3.onnx`、`llm.pt`、`flow.pt`、`hift.pt`、`campplus.onnx`，以及 `CosyVoice-BlankEN/` 下的 `config.json`、`model.safetensors`、`merges.txt`、`vocab.json`、`tokenizer_config.json`。可一并保留 `generation_config.json`。二代对应文件为 `cosyvoice2.yaml`、`speech_tokenizer_v2.onnx`。

Qwen3-TTS 目录需有 `config.json`、`generation_config.json`、`preprocessor_config.json`、`tokenizer_config.json`、`model.safetensors`、`merges.txt`、`vocab.json`，并保留 `speech_tokenizer/` 中的 `config.json`、`preprocessor_config.json`、`model.safetensors`。插件从配置中读取模型类型、规格和预置声音。

### 指定引擎和情绪

尽量保留原包名。若引擎识别有误，在该模型文件夹内新建 UTF-8 的 `voice-model.toml`，用表中的引擎名指定类型。例如 Paraformer 和 Zipformer CTC 与 SenseVoice 的文件名相同，未标明类型的旧目录会按 SenseVoice 解释。Paraformer 可写 `engine = "paraformer"`。Kokoro 与 Kitten 目录改名后也可这样区分。

仅在 VITS 包明确支持 `emotion_id`，并且知道情绪数量时填写 `num_emotions`。例如下方配置会显示 0–2 三个编号，各编号的含义以该模型的说明为准。

```toml
engine = "vits"
num_emotions = 3
```

## 安装语音合成依赖

本机转写和 sherpa-onnx 合成使用插件内置运行库。以下安装命令会联网下载较大的依赖，只需运行所选引擎的部分。已有兼容环境可直接检查。

### Qwen3-TTS

在插件包解压目录打开 PowerShell，确认 [requirements-qwen-tts.txt](requirements-qwen-tts.txt) 在当前目录。以下示例用 Python 3.12 新建独立环境，先安装相互兼容的 PyTorch 和 torchaudio，再安装 `qwen-tts==0.1.1`。如需特定显卡版本，请替换安装 torch 的那一行。自定义数据根请改 `$resources`。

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

若运行时报找不到 SoX，请确认本机的 `sox.exe` 在 PATH 中，重新启动应用。

### CosyVoice 2 / 3

两代共用以下 `cosyvoice3-env` 和 `cosyvoice3-source` 目录。

准备 Windows x64、[Python 3.12 x64](https://www.python.org/downloads/windows/) 和 [Git](https://git-scm.com/downloads/win)。若已配置兼容环境，直接到插件页检查即可。下面使用 PyTorch 2.3.1 的 CUDA 12.1 构建，请先核对显卡驱动和磁盘空间。这套 PyTorch 约占 4.1 GiB，另需为模型和其余依赖留出空间。

打开包含这份 README 的语音插件文件夹，也可使用与插件版本匹配的源码目录。在这里打开 PowerShell，确认 [requirements-cosyvoice3.txt](requirements-cosyvoice3.txt) 和 [constraints-cosyvoice3.txt](constraints-cosyvoice3.txt) 都在当前目录。

以下命令适用于首次安装时的空目录。若使用其他数据根或外部资源根，请将 `$resources` 改为对应位置。先获取配套的 [CosyVoice 源码](https://github.com/FunAudioLLM/CosyVoice) 和 [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)。示例使用的 CosyVoice 3 模型版本为 `9f9c56f2514700ef79d64fd0afb693e0d672373b`。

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

上述源码固定的 Matcha-TTS 版本为 `dd9105b34bf2be2230f4aa1e4769fb586a3c824e`。在同一个 PowerShell 窗口继续安装独立环境。示例使用 PyTorch 2.3.1 CUDA 12.1 版。Whisper 的隔离构建需要 `pkg_resources`，ONNX Runtime 1.18 使用 NumPy 1.x。示例用 pip 25.0.1 和 [约束文件](constraints-cosyvoice3.txt) 保持这两项依赖与本地环境一致。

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

完成后，用同一窗口运行 `& $python -m pip check`，在「语音 → 本机模型」点「重新检查」。若提示缺少独立 Python、源码入口或 Matcha-TTS，逐项核对上方目录。文件齐全后点「生成试听」加载模型。若合成失败，请核对依赖版本和显卡驱动。

## 配置云服务

**云服务适配为实验性功能。** 在 AIgirl 中，百炼、火山豆包、Azure Speech 和 ElevenLabs 可用于转写和合成，OpenAI 仅用于转写，MiniMax 中国站仅用于合成。云端转写会上传录音，云端合成会发送朗读文字和声音设置，两者都可能收费。

仅配置打算使用的服务。退出应用后，在 Windows「编辑账户的环境变量」的用户变量中添加下表的完整变量名和值，或将变量传入启动应用的进程。重启应用后在语音页核对缺失项。语音服务只读专用环境变量，聊天模型管理中保存的密钥不会自动用于语音。密钥只填原值，勿放进提示词、音色 ID、模型目录或分享的配置文件。

| 服务 | 需要的环境变量 | 转写与合成选项 |
| --- | --- | --- |
| 百炼 [转写](https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference) · [合成](https://help.aliyun.com/zh/model-studio/qwen-audio-tts-http-api) | `HARNESS_VOICE_QWEN_API_KEY`、`HARNESS_VOICE_QWEN_WORKSPACE`（工作空间 ID）、`HARNESS_VOICE_QWEN_REGION`（`cn-beijing` 或 `ap-southeast-1`） | `qwen3-asr-flash` 可选语言，中英文支持数字规范化。`qwen-audio-3.1-tts-flash` 可填音色 ID、语气指令、语速、音调和音量 |
| 火山豆包 [转写](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-lite-recognition-api?lang=zh) · [合成](https://docs.volcengine.com/docs/doubao-voice/http-chunked-sse-unidirectional-streaming-v3?lang=zh) | `HARNESS_VOICE_VOLC_API_KEY` | 极速版转写可调数字规范化、标点。`seed-tts-2.0` 使用 2.0 音色 ID，可调语气、语速和音量 |
| Azure Speech [转写](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-speech-to-text-short) · [合成](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech) | `HARNESS_VOICE_AZURE_API_KEY`、`HARNESS_VOICE_AZURE_RESOURCE`（资源名称，只填 `.cognitiveservices.azure.com` 之前的部分） | 短录音须选语言。普通话晓晓、云希可选风格，再调强度、语速、音调和音量 |
| ElevenLabs [转写](https://elevenlabs.io/docs/api-reference/speech-to-text/convert) · [合成](https://elevenlabs.io/docs/api-reference/text-to-speech/convert) | `HARNESS_VOICE_ELEVENLABS_API_KEY` | `scribe_v2` 可选语言。`eleven_multilingual_v2` 须填账户可用的音色 ID，可调语速、稳定度、相似度、风格夸张度和说话人增强 |
| [OpenAI](https://developers.openai.com/api/docs/guides/speech-to-text/) | `HARNESS_VOICE_OPENAI_API_KEY` | 仅转写，`gpt-transcribe` 可选语言和转写提示 |
| [MiniMax 中国站](https://platform.minimax.cn/docs/api-reference/speech-t2a-http.md) | `HARNESS_VOICE_MINIMAX_API_KEY` | 仅合成，`speech-2.8-hd` 可选自动或八种情绪，调节音色 ID、语速、音量和音调 |

服务列表只反映本机配置。若认证失败，请核对密钥、服务资源和账号在该地域使用模型或音色的权限。

每次云端转写或合成最多发一次请求，插件不会自动重试。超时或取消等待后，已提交的请求仍可能计费。遇到限流或超时，请先查看服务商的请求记录再决定是否重试。AIgirl 显示费用「未知」时，请以服务商账单为准。

## 从录音到伴侣语音

### 录音转写

1. 在「录音转写 → 转写模型」选择本机模型，调好参数后点「保存本机转写」。本机选项对整个实例生效，也用于克隆时补录音原文。选云服务时点「保存云端参数」，只保存该服务的参数，不会授权上传或切换聊天录音的接收方。
2. 回到聊天，在麦克风旁选择转写服务。点「录音」，允许麦克风访问，说完后点「停止录音」。默认每段最多约 60 秒。取消、切换伴侣或离开聊天会丢弃尚未提交的录音。
3. 使用云端转写时，核对弹窗中的服务和接收地址。确认后会发送本段录音（16 kHz 单声道 WAV）和转写参数，包括填写的提示词。转写文字追加到当前伴侣的草稿，编辑后再发送。

| 上传选择 | 生效范围 |
| --- | --- |
| 仅这一次 | 只允许本段，结束后恢复本机转写。有需要时重新选择云服务 |
| 始终允许 | 保存后上传本段。当前实例所有伴侣以后使用同一服务和接收地址时，停止录音即上传。重启或停用、重装插件后仍保留。更换接收地址需重新授权 |
| 取消 | 丢弃本段，不上传 |

要撤回持续授权，在聊天录音处选中对应服务，点「改为每次询问」。这会影响之后的录音，无法撤回已提交的请求。

Whisper、Qwen3-ASR 和 FunASR Nano 默认将长录音均分成每段不超过 25 秒的片段，逐段转写，有文字的片段各占一行。例如，60 秒的录音会分 3 次转写。其他本机模型每段录音转写一次。云端转写只接收 60 秒以内的录音。

### 创建音色和试听

- **克隆**　展开「＋ 克隆音色」，选一段自己有权使用的清晰单人录音。支持 WAV、MP3、M4A、FLAC、OGG 和 WebM，默认 3–30 秒、最多 8 MiB。播放核对后填写名称及与录音一致的原文，点「创建音色」。留空原文时只用本机转写，缺少本机模型可手填原文。录音原文和试听文字都可点「展开」编辑。
- **试听**　在「声音与试听 → 合成模型」选模型，按需选择「参考音色」、预置声音或填写音色描述。调好参数，输入新句子，点「生成试听」调用一次合成。每次云端试听都要单独确认发送试听文字和声音设置，可能收费。创建音色和试听都可在选择伴侣前完成。
- **重播**　「播放上次试听」可重播本次启动后最近一次成功生成的试听，不会再次合成。生成新试听后，旧试听会过期。

### 让伴侣发送语音

核对「应用给」按钮上的伴侣名，点按后保存模型、声音和参数。自动选择的模型缺少资源时，可以点「仅保存音色」，补齐文件后再合成。使用云端声音需另点「确认应用」。确认后，当前伴侣每次「准备语音」都会向该服务发送朗读文字和声音设置，无须逐条确认。即使最终没有发出语音，合成也可能计费。改用本机并应用，或点「关闭伴侣语音」，可停止后续使用。

伴侣会自行决定何时发语音。聊天模型先用「准备语音」合成音频，再用「发送媒体」发出。每次准备会合成一次，发送语音至少需要两次聊天模型调用，聊天费用另计。如果伴侣无法使用「准备语音」，请在「工具管理」里检查合成模型、声音设置和「发送媒体」工具是否可用。

在「主动会话」（实验版）中发语音，需要同时允许「准备语音」和「发送媒体」。使用云端合成时，请在授权预览中核对接收方。切换到未经授权的接收方后，须重新授权才能在这项任务中使用。

点击语音气泡播放或暂停，点「转文字」查看随语音保存的原文。即使缺少合成资源，仍可管理音色、播放已有试听和历史语音。

### 数据保留

新建音色的录音解码为 24 kHz 单声道 PCM WAV，与原文和名称保存在 `<数据根>/plugin_files/voice/data/voices/`。同一实例的伴侣共用音色库，各自选择声音。参考录音只在本机使用。停用或卸载插件后，已发布语音仍可播放，实例内的模型和音色保留。重装同 ID 插件可继续使用。

## 开发者构建

在[官方插件仓库](https://github.com/YOUYUANZY/AIgirl-plugins)根目录用 Windows 版 Python 3.12 x64 准备语音组件。源码调试使用原始 PyAV wheel。语音包不分发本机模型和个人音色。

```powershell
python -m pip install -r plugins/voice/requirements-asr.txt
python -B harness_desktop/plugin_packages.py voice
```

制作发行包时，先用 MSYS2 UCRT64 的 GCC、binutils 和 MSYS 的 bash、make、diffutils、perl 等工具准备精简音频库。下载 [FFmpeg 8.1.2 源码](https://ffmpeg.org/releases/ffmpeg-8.1.2.tar.xz)，将下方示例路径替换为本机路径。构建脚本先核对源码 SHA-256，全程可离线运行。

```powershell
python -B harness_desktop/voice_ffmpeg.py ffmpeg-8.1.2.tar.xz --msys2 C:/msys64 --jobs 8
python -B harness_desktop/plugin_packages.py voice --output runtime/plugin-packages
```

已构建的共享库缓存于 `runtime/release-tools/voice-ffmpeg-8.1.2/`，需要在本机生成。每次打包核对脚本和库文件的摘要。构建配置变动时，先移走旧缓存再构建。详见[来源和构建记录](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/voice/THIRD_PARTY/SOURCES.txt)。

# 语音插件

[English](../en/voice/README.md)

把配套的 `voice-版本号.zip` 与安装程序放在同一文件夹，勾选「语音」。也可在「插件 → 管理插件 → 安装或更新」选择 ZIP 后重启。

- **想对着麦克风说话**，只需另备下方 SenseVoiceSmall 模型。录音解码、转写依赖与参考音频转换都随插件安装。
- **想听伴侣说话**，还需下载合成模型，按[安装语音合成依赖](#安装语音合成依赖)自行准备独立环境和引擎源码。合成框架随包提供。暂时跳过这一步也能使用转写。

从侧栏打开「插件 → 语音」，在「本机模型」展开「录音转写」或「语音合成」，查看选中的模型、候选项和目录。缺文件时，按页面显示的目录补齐后点「重新检查」。打开页面、重新检查和查看工具可用性只检查本地文件，模型调用和费用均为零。首次实际转写或合成才会加载对应引擎。文件齐全后仍需实际运行才能确认依赖和推理正常。

音色库、添加音色和本机模型列表跟随「设置 → 外观」的主题和强调色。使用独立安装版时，请一并更新宿主和本插件。

## 放置本地资源

Windows 安装版在文件资源管理器地址栏输入 `%LOCALAPPDATA%\AIgirl\storage\harness_host\plugin_files\voice\data\resources`。项目默认资源根为 `storage/harness_host/plugin_files/voice/data/resources/`。更换数据根时，使用该实例的 `<数据根>/plugin_files/voice/data/resources/`。按需要创建目录，解压模型包后保持每个模型内部的文件结构。使用可信来源提供的模型、配置和源码。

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

| 用途 | 兼容模型和必要文件 |
| --- | --- |
| 录音转写 | [SenseVoiceSmall int8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) 的 `model.int8.onnx`、`tokens.txt`。 |
| 语音合成 | [Fun-CosyVoice3-0.5B-2512](https://modelscope.cn/models/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) 的 `cosyvoice3.yaml`、`llm.pt`、`flow.pt`、`hift.pt`、`campplus.onnx`、`speech_tokenizer_v3.onnx`，以及 `CosyVoice-BlankEN/` 下的 `config.json`、`model.safetensors`、`merges.txt`、`vocab.json`、`tokenizer_config.json`。可一并保留 `generation_config.json`。 |

识别和合成分别选择模型。必要文件需齐全且非空。各自目录中优先使用上图的标准包名，其次使用直接放在 `models/asr/` 或 `models/tts/` 中的模型文件，最后按名称从其他一级子目录中选择。避免解压后多套一层目录。若要换用另一份兼容模型，可将优先级更高的包移出检测目录，再点「重新检查」核对选中项。正式调用前会再检查一次，替换同路径下的文件后会按变化刷新已加载的模型。

如需共用外部资源，在启动宿主前将环境变量 `HARNESS_VOICE_RESOURCES` 设为资源根的绝对路径。插件只在指定根下查找。此时若新目录没有完整模型，还会查找 `models/speech/<标准包名>/`。引擎源码与独立 Python 的位置由 插件的 config.toml 指定，若外部根缺少默认源码目录，兼容 `models/speech/cosyvoice3-source/`。取消该变量后重启可恢复实例默认路径。

## 安装语音合成依赖

准备 Windows x64、[Python 3.12 x64](https://www.python.org/downloads/windows/) 和 [Git](https://git-scm.com/downloads/win)。若已配置兼容环境，直接到插件页检查即可。下面使用 PyTorch 2.3.1 的 CUDA 12.1 构建，请先核对显卡驱动和磁盘空间。仅这套 PyTorch 在开发机就占约 4.1 GiB，另需模型和其余依赖的空间。

打开包含这份 README 的语音插件文件夹，安装版在 `安装目录\app\plugins\voice`。在这里打开 PowerShell，确认 [requirements-cosyvoice3.txt](requirements-cosyvoice3.txt) 和 [constraints-cosyvoice3.txt](constraints-cosyvoice3.txt) 都在当前目录。

以下命令适用于首次安装时的空目录。若使用其他数据根或外部资源根，请将 `$resources` 改为对应位置。先获取配套的 [CosyVoice 源码](https://github.com/FunAudioLLM/CosyVoice) 和 [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)。本机配套的模型版本为 `9f9c56f2514700ef79d64fd0afb693e0d672373b`。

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

完成后，用同一窗口运行 `& $python -m pip check`，在「语音 → 本机模型」点「重新检查」。若提示缺少独立 Python、源码入口或 Matcha-TTS，逐项核对上方目录。若文件齐全但合成失败，请核对依赖版本和显卡驱动。只有实际试听才会加载模型。

## 从录音到伴侣语音

- **转写**　在聊天输入区点「录音」，授权麦克风后说话，再点「停止录音」。若有多个转写提供方，可先在麦克风旁选择。每次转写调用一次本机识别，文字追加到该伴侣的草稿。编辑后点发送。默认每段最多约 60 秒。取消、切换伴侣或离开聊天会丢弃尚未提交的录音。
- **创建音色**　在「语音 → 克隆音色」选择一段清晰的单人录音。支持 WAV、MP3、M4A、FLAC、OGG 和 WebM，默认 3–30 秒、最多 8 MiB。选好后可先播放，填写名称及与录音一致的原文，再点「创建音色」。留空原文时调用一次本机识别。缺少识别模型时可手写原文。录音原文和试听文字都可点「展开」编辑。
- **试听**　选择音色并输入新句子，点「生成试听」调用一次本机合成。安装版请先用自己有权使用的录音创建音色。试听和创建音色都可以在选择伴侣前完成。同一进程保留最近一次试听，「播放上次试听」直接读取已有音频。替换后，旧标识会提示试听过期。
- **聊天**　点「应用给当前伴侣」后，下次即时回复可使用该音色。要停用时，在列表中选择「不使用音色」，点击「关闭伴侣语音」。聊天中的「准备语音」工具需要有效音色、可用合成资源和原生「发送媒体」工具。缺少条件时可从「工具管理」查看原因。每次生成调用一次本机合成，伴侣发语音至少需要两步聊天模型决策。语音推理按已知零费用记录，聊天费用按所选模型和实际步骤计入。
- **回放**　点击语音气泡播放或暂停，点「转文字」查看随语音保存的原文。缺少合成资源时可继续管理音色、播放已有试听和历史语音。重播和查看文字不调用模型。

新建音色的录音解码为 24 kHz 单声道 PCM WAV，与原文和名称保存在 `<数据根>/plugin_files/voice/data/voices/`，同一实例的伴侣共用音色库，各自选择音色。模型、运行环境和参考录音留在本机。停用或卸载后，已发布语音仍可播放，实例内的模型和音色保留。重装同 ID 插件可继续使用。

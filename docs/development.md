# 从源码运行 AIgirl

[English](en/development.md)

第一次改界面或写插件，用浏览器打开本机宿主就够了。下面会创建一个独立的聊天目录，用回声模型发送一条消息，再用 HTTP 读回结果。整个例子无需 API Key。

## 1. 启动本机服务

准备 Windows x64、Python 3.12 x64 和 PowerShell。在包含 `config.toml` 的项目根目录打开终端。第一次安装 Python 依赖需要联网。

```powershell
py -3.12 -m venv runtime/dev
$python = (Resolve-Path .\runtime\dev\Scripts\python.exe).Path
& $python -m pip install -r harness_host/requirements.txt
& $python -B -m harness_host --fake --data-root runtime/harness-native/sandbox --port 0
```

看到类似下面的输出后，打开终端中实际显示的网址。端口由系统分配，每次可能不同。

```text
HARNESS_URL http://127.0.0.1:53724
```

新建一位伴侣，发送「你好」。收到「收到：你好」就说明页面、模型替身和消息存储都在工作。刷新页面，刚才的对话应该仍在。

## 2. 从另一个终端检查实例

保持上面的服务运行。在另一个 PowerShell 窗口运行以下命令，按提示粘贴网址。

```powershell
$base = (Read-Host 'HARNESS_URL').TrimEnd('/')
$status = Invoke-RestMethod "$base/native/status"
$status.fake
```

应该输出 `True`。如果看到 `False`，请确认连接的是刚才的演示实例。接下来可以照着 [HTTP 快速入门](../api/接口文档.md)跳到第二段 PowerShell 示例，直接用当前服务创建伴侣、发送消息并取回正文。结束时在启动宿主的窗口按 Ctrl+C。

演示数据保存在 `runtime/harness-native/sandbox`。同一数据根只能有一个运行中的实例。要并排比较两次修改，给第二个进程换一个 `--data-root`，保留 `--port 0`。

## 3. 改一处界面

打开 [style.css](../harness_host/web/style.css)，临时在文件末尾加入以下规则，保存后在浏览器里按 Ctrl+F5。

```css
body { outline: 3px solid #36876a; outline-offset: -3px; }
```

窗口内沿出现一圈绿色，说明正在编辑当前宿主提供的页面。删掉这条临时规则再刷新。修改 Python、提示词或插件清单后，请重启宿主。源码根的 `plugins/` 放项目插件，界面安装的 ZIP 存在当前数据根，换测试目录后需要重新安装。

## 4. 打开原生窗口

调试麦克风、窗口退出或 WebView2 时需要桌面版。准备 Rust 的 MSVC 工具链、Visual Studio C++ 生成工具、Windows SDK 和 WebView2。在项目根目录新开一个 PowerShell 窗口，沿用第一步的 Python 环境。

```powershell
$env:HARNESS_PYTHON = (Resolve-Path .\runtime\dev\Scripts\python.exe).Path
$env:HARNESS_FAKE = '1'
$env:HARNESS_DATA_ROOT = Join-Path $PWD 'runtime/harness-native/window-demo'
$exe = & .\harness_desktop\build.ps1 -ExecutableOnly
if ($LASTEXITCODE -ne 0) { throw '桌面构建失败' }
& $exe
```

首次编译会下载 Rust 依赖。这个可执行文件从源码目录加载页面、宿主和项目插件。默认关窗会退出宿主。要调试托盘，在「设置 → 关于与更新」开启「关闭窗口时留在托盘」。关窗后，宿主仍独占数据目录。结束调试时右键点托盘图标，选「彻底退出」。环境变量保留在当前 PowerShell 窗口，关闭这个终端即可结束演示环境。

## 常见问题

| 现象 | 检查位置 |
| --- | --- |
| 提示缺少 Python 模块 | 用 `& $python -m pip check` 确认第一步的解释器和依赖。检查桌面启动时的 `HARNESS_PYTHON`。 |
| 打印 `HARNESS_IN_USE` | 已有实例占用了数据目录。返回那个窗口，或换一个新目录。 |
| 浏览器能聊天，桌面打不开 | 检查 WebView2 和 `runtime/harness-native/window-demo/logs/host.log`。 |
| 安装插件后找不到按钮 | 重开当前实例，确认插件已启用，检查按钮需要的伴侣或消息是否已选中。 |

## 开发和更新插件

本体公开源码带有内置市场 `plugins/market`。要调试某个[官方插件](https://github.com/YOUYUANZY/AIgirl-plugins)，将其 `plugins/<id>/` 复制到本体项目的同名目录，重启宿主。预设和语音的源码还需按插件说明准备专用依赖。只想试用时，可直接通过「插件 → 发现」安装打包好的版本。

- **新插件或迁移旧插件**　在 `plugin.json` 中设 `"host_api": 2`。要读写设置或文件，在 `requires` 声明 `plugin_storage`，通过 [`ctx.storage`](../harness_host/sdk-docs/python.md#插件数据) 访问。宿主无法激活 v1 包，也不会把旧宿主库中的插件键值自动导入新库。已有文件仍在插件目录中。
- **修改代码没有生效**　在「插件 → 已安装」检查运行来源和版本。已安装的 ZIP 优先于同 ID 的项目源码。用新的测试数据目录启动可以排除旧 ZIP 的影响。市场不会直接覆盖正在使用的项目源码。
- **核对分发版本**　源码版按 `config.toml` 的 `distribution.development_version` 判断兼容性。内置市场从官方插件仓的最新不可变 Release 读取目录。也可离线安装可信的 ZIP。本体在线更新只在正式安装版开放。详见[分发接口](../api/plugins.md#市场与本体更新)。

## 接下来可以做什么

- [理解设计](architecture.md)讲解发送、插话、停止和数据保存的先后顺序。
- [开发聊天插件](../harness_host/插件接口.md)从两个文件开始，完成一个能安装的掷骰子按钮。
- [接入模型](models.md)时，另开一个终端，改用新的数据根，去掉 `--fake` 后在设置页配置。发送内容将交给所选服务，可能产生费用。

分享修改前，排除 `.env`、数据目录、录音、模型文件和包含真实对话的日志。

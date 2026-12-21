# 为插件打包专用库

[English](../../docs/en/sdk/workers.md)

[插件 API v1](../插件接口.md) / 工作进程 · [清单](../插件接口.md#清单和入口约定) · [命令](python.md#命令与按钮)

如果后端要用带 DLL 的库，或者两个插件需要同一个库的不同版本，可以把依赖放进插件自己的工作进程。用户只安装一份 ZIP，宿主按需启动组件。`plugin.py` 继续使用宿主 SDK，组件在自己的进程中导入私有库。

这个示例用 MiniRacer 在本地执行 `6 * 7`。用户第一次请求 `mini_calc.compute` 时才会启动 JavaScript 引擎。成功后收到 `42`，不调用模型。

## 目录和清单

```text
mini_calc/
├── plugin.json
├── plugin.py
└── workers/
    └── engine/
        ├── main.py
        └── dependencies/
```

`plugin.json` 需要同时声明 `backend`、`python_worker` 和非空的 `python_workers`。下例对应 Windows x64 上的 CPython 3.12。

```json
{
  "id": "mini_calc",
  "title": "离线计算",
  "version": "1.0.0",
  "host_api": 1,
  "requires": ["command", "python_worker"],
  "backend": "plugin.py",
  "python_workers": {
    "engine": {"target": "cp312-win_amd64", "imports": ["py_mini_racer"]}
  }
}
```

| 字段 | 约束 |
| --- | --- |
| `engine` | 组件名遵循[插件 ID 规则](../插件接口.md#清单和入口约定)，避开 Windows 保留设备名。每个组件有独立的目录。 |
| `target` | 必须匹配运行宿主的 Python 和平台。使用匹配的 Windows 解释器构建。 |
| `imports` | 非空的私有顶层模块名列表，大小写不区分重复。模块名应当可以直接 `import`，避开标准库、关键字和设备名。 |

每个组件只接受 `target` 和 `imports` 两个字段。每个模块都要能在该组件的 `dependencies/` 中找到对应的 `.py` 文件、含 `__init__` 的包或兼容的原生扩展。`pip` 安装名和模块名可能不同，例如 `mini-racer` 对应 `py_mini_racer`。

所有路径都在包内，不能重定向。如果插件还有页面，放在单独的 `ui/` 目录。页面目录和 `workers/` 不能互相包含。

## 工作进程

保存为 `workers/engine/main.py`。示例协议很简单，收到一行请求就输出一行数字。标准输出只用于协议，写完及时刷新。

```python
# workers/engine/main.py
import sys
from py_mini_racer import mini_racer

with mini_racer() as engine:
    for line in sys.stdin.buffer:
        print(engine.eval("6 * 7"), flush=True)
```

宿主把当前工作目录设为组件根目录。模块搜索范围包括标准库及其扩展、此组件的 `dependencies/` 和组件根目录。进程只继承必要的 Windows 系统和临时目录环境，使用二进制管道，标准错误输出被丢弃。需要向用户报告的错误应纳入协议。

## 后端

保存为 `plugin.py`。`worker.start()` 会复用仍在运行的进程，因此用一把锁保护一次完整的请求和响应。示例把等待时间定为 10 秒，超时后终止工作进程，解除阻塞读取。

```python
# plugin.py
from threading import Lock, Timer
from harness_host.sdk import PluginError

def activate(registry):
    worker = registry.python_worker("engine")
    lock = Lock()

    def compute(context, arguments):
        with lock:
            process = worker.start()
            timer = Timer(10, worker.stop)  # 示例的单次调用期限
            timer.start()
            try:
                process.stdin.write(b"compute\n")
                line = process.stdout.readline()
                if not line:
                    raise PluginError("engine_failed", "计算组件已退出", 502)
                return {"value": int(line)}
            except (OSError, ValueError) as error:
                worker.stop()
                raise PluginError("engine_failed", "计算组件通信失败", 502) from error
            finally:
                timer.cancel()
                timer.join()

    registry.command("compute", "global", compute)
```

## 构建与验证

在构建机上进入 `mini_calc/`，从空的 `dependencies/` 开始。保留运行时 DLL、发行元数据和许可证文件。

```powershell
python -m pip install --only-binary=:all: --no-compile --target workers/engine/dependencies mini-racer==0.14.1
python -m zipfile -c ../mini_calc-1.0.0.zip plugin.json plugin.py workers
```

在「插件 → 已安装 → 从本地 ZIP 安装」安装 ZIP，重开宿主。向该实例发送以下请求。

```http
POST /native/commands/mini_calc.compute HTTP/1.1
Content-Type: application/json

{"arguments":{}}
```

预期为 HTTP 200、`result.value` 等于 `42`。再请求一次，验证同一进程可以继续处理命令。安装和激活时只检查目标、入口与直接依赖文件。运行命令才能验证 DLL 加载、间接依赖和路径兼容性。

## 句柄和错误

| 操作 | 结果 |
| --- | --- |
| `registry.python_worker("engine")` | 返回当前插件版本中这个组件的同一个句柄。 |
| `worker.start()` | 启动或复用 `Popen[bytes]`。进程退出后可显式重启。启动失败返回 503 `worker_start_failed`。 |
| `worker.stop()` | 终止当前进程和同一作业中的子进程。 |
| 释放插件 | 先运行插件释放回调，再关闭组件并永久停用句柄。此后调用 `start()` 返回 409 `worker_closed`。 |

协议、并发、超时、取消和业务重试由插件控制。单次命令失败时宿主不会重放命令或回退插件版本。带有写入操作的命令应先检查上次执行结果，再决定是否重试。

工作进程和宿主拥有相同的用户权限。进程隔离解决依赖冲突，仍然需要信任插件和随包分发的库。

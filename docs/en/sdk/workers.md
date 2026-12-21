# Bundle private libraries with a plugin

[简体中文](../../../harness_host/sdk-docs/workers.md)

[Plugin API v1](README.md) / Python workers · [Manifest](README.md#manifest-and-entry-points) · [Commands](python.md#commands-and-buttons)

If your backend needs a library with native DLLs, or two plugins need different versions of the same library, give the plugin its own worker process. Users install one ZIP. The host starts each component on demand. Your `plugin.py` continues to use the host SDK while each worker imports its own private libraries.

This example runs `6 * 7` locally with MiniRacer. The JavaScript engine starts on the first call to `mini_calc.compute`. A successful call returns `42` without calling a model.

## Directory layout and manifest

```text
mini_calc/
├── plugin.json
├── plugin.py
└── workers/
    └── engine/
        ├── main.py
        └── dependencies/
```

In `plugin.json`, specify a `backend`, declare the `python_worker` capability, and provide a nonempty `python_workers` object. This example targets CPython 3.12 on Windows x64.

```json
{
  "id": "mini_calc",
  "title": "Offline calculator",
  "version": "1.0.0",
  "host_api": 1,
  "requires": ["command", "python_worker"],
  "backend": "plugin.py",
  "python_workers": {
    "engine": {"target": "cp312-win_amd64", "imports": ["py_mini_racer"]}
  }
}
```

| Field | Requirements |
| --- | --- |
| `engine` | Each worker has its own directory. Its name must follow the [plugin ID rules](README.md#manifest-and-entry-points) and avoid Windows reserved device names. |
| `target` | Must match the host’s Python runtime and platform. Build with the matching Windows interpreter. |
| `imports` | A nonempty list of private top-level module names. Names must be unique, ignoring case. Choose names you can `import` directly and avoid standard library modules, keywords, and device names. |

The only fields allowed for a worker are `target` and `imports`. For each module, the worker’s `dependencies/` directory must contain a corresponding `.py` file, a package with an `__init__` file, or a compatible native extension. The distribution name used by `pip` can differ from the import name. For example, installing `mini-racer` provides `py_mini_racer`.

All paths must stay inside the package without redirection. If you include a page, put it in a separate `ui/` directory. Neither the page directory nor `workers/` may contain the other.

## Worker process

Save this file as `workers/engine/main.py`. The protocol accepts one line per request and returns a number on its own line. Reserve stdout for protocol messages and flush each response.

```python
# workers/engine/main.py
import sys
from py_mini_racer import mini_racer

with mini_racer() as engine:
    for line in sys.stdin.buffer:
        print(engine.eval("6 * 7"), flush=True)
```

The host sets the working directory to the worker root. The import path includes the standard library and its extensions, the worker’s `dependencies/` directory, and the worker root. The process inherits only essential Windows system and temporary-directory environment variables. It communicates over binary pipes. The host discards stderr, so include any errors you need to show users in your protocol.

## Backend

Save this file as `plugin.py`. Since `worker.start()` reuses a running process, hold a lock for the full request and response. In this example, a ten-second timer stops the worker if the request times out, unblocking the read.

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
            timer = Timer(10, worker.stop)  # Timeout for one request in this example
            timer.start()
            try:
                process.stdin.write(b"compute\n")
                line = process.stdout.readline()
                if not line:
                    raise PluginError("engine_failed", "The calculator exited", 502)
                return {"value": int(line)}
            except (OSError, ValueError) as error:
                worker.stop()
                raise PluginError("engine_failed", "Could not communicate with the calculator", 502) from error
            finally:
                timer.cancel()
                timer.join()

    registry.command("compute", "global", compute)
```

## Build and test

On the build machine, open `mini_calc/` and start with an empty `dependencies/` directory. Keep the runtime DLLs, distribution metadata, and license files.

```powershell
python -m pip install --only-binary=:all: --no-compile --target workers/engine/dependencies mini-racer==0.14.1
python -m zipfile -c ../mini_calc-1.0.0.zip plugin.json plugin.py workers
```

Install the ZIP under **插件 → 已安装 → 从本地 ZIP 安装** (Plugins → Installed → Install from a local ZIP), restart the host, and send this request to the same instance.

```http
POST /native/commands/mini_calc.compute HTTP/1.1
Content-Type: application/json

{"arguments":{}}
```

Expect HTTP 200 with `result.value` equal to `42`. Send a second request to check that the same process can handle another command. Installation and activation only check the target, entry point, and direct dependency files. Running the command exercises DLL loading, transitive dependencies, and path compatibility.

## Worker handles and errors

| Operation | Result |
| --- | --- |
| `registry.python_worker("engine")` | Returns the same handle for this worker throughout the lifetime of the current plugin version. |
| `worker.start()` | Starts or reuses a `Popen[bytes]` process. Call it again to start a new process after the previous one exits. Startup failure returns 503 `worker_start_failed`. |
| `worker.stop()` | Terminates the current process and child processes in the same Windows job. |
| Plugin disposal | The host runs disposal callbacks, shuts down workers, and permanently closes their handles. Subsequent calls to `start()` return 409 `worker_closed`. |

Your plugin controls the protocol, concurrency, timeouts, cancellation, and retries. A single failed command never triggers automatic replay or a plugin rollback. Before retrying a command that writes data, check what the previous attempt actually saved.

A worker runs with the same user privileges as the host. Process isolation helps with dependency conflicts. You still need to trust the plugin and the libraries it ships.

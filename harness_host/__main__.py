"""启动 Windows 桌面所用的本地原生宿主。"""

from argparse import ArgumentParser
import json
import logging
import os
from pathlib import Path
import socket
import sys
from threading import Lock, Thread
from tomllib import load
from traceback import extract_tb

import uvicorn

from .http import create_app
from .instance import InstanceInUse, own_data_root
from .logs import PROCESS_LOG, runtime_log
from .models import model_factory


PROJECT = Path(__file__).resolve().parent.parent


def desktop_controls(host):
    """只有父进程持有控制管道。状态来自已提交的数据，消息只传定位编号。"""
    lock = Lock()

    def send(**fields):
        try:
            sys.stdout.write("HARNESS_TRAY " + json.dumps(fields) + "\n")
            sys.stdout.flush()
        except OSError as error:
            runtime_log("ERROR", "DESKTOP_SIGNAL_FAILED", "桌面通知未送达", component="host.lifecycle",
                        error_type=type(error).__name__, message_id=fields.get("message_id"))

    def settings():
        if host.updates.frozen:
            return
        with lock:
            send(**host.event_turns.state())

    def message(session_id, message_id, first):
        with lock:
            # 从消息提交到获得管道锁之间，可能已有其他伴侣发言，或该消息已读、已删除。
            unread = host.event_turns.state()["unread"]
            if {"session_id": session_id, "message_id": message_id} in unread:
                send(session_id=session_id, message_id=message_id, first=first, unread=unread)

    def command(line):
        if host.updates.frozen or line not in (b"pause\n", b"resume\n"):
            return
        try:
            host.event_turns.pause(line == b"pause\n")
        except Exception as error:
            runtime_log("ERROR", "DESKTOP_CONTROL_FAILED", "切换主动会话暂停状态失败",
                        component="host.lifecycle", error_type=type(error).__name__)
            with lock:
                send(error="无法切换暂停状态，请在设置中核对。")

    host.desktop_settings = settings
    host.desktop_event = message
    settings()
    return command


def stop_with_parent(server, host, command):
    """处理桌面控制请求。关闭管道仍表示彻底退出。"""
    # Windows 的阻塞读取会锁住 CRT 描述符。让监听独占管道，
    # 保持标准输入可供运行时和延迟加载的原生库查询。
    stdin_fd = sys.stdin.fileno()
    with os.fdopen(os.dup(stdin_fd), "rb", buffering=0) as parent_pipe:
        with open(os.devnull, "rb") as empty_input:
            os.dup2(empty_input.fileno(), stdin_fd, inheritable=False)
        while line := parent_pipe.readline(64):
            command(line)
    try:
        host.begin_shutdown()
    finally:
        server.should_exit = True


def main():
    parser = ArgumentParser()
    parser.add_argument("--fake", action="store_true", help="使用零费用本地模型")
    parser.add_argument("--data-root", type=Path, default=None, help="使用独立宿主数据根")
    parser.add_argument("--port", type=int, default=None, help="回环端口，0 表示由系统分配")
    parser.add_argument("--watch-parent", action="store_true", help="标准输入管道关闭时退出")
    args = parser.parse_args()
    with (PROJECT / "config.toml").open("rb") as file:
        config = load(file)["harness_host"]

    env_root = os.environ.get("HARNESS_DATA_ROOT")
    data_root = args.data_root or (Path(env_root) if env_root else PROJECT / config["data_root"])
    try:
        with own_data_root(data_root):
            serve(args, config, data_root)
    except InstanceInUse:
        print("HARNESS_IN_USE", flush=True)
        print("这个数据目录已有运行中的实例，请返回已打开的窗口。", file=sys.stderr)
        sys.exit(2)


def serve(args, config, data_root):
    fake = args.fake or os.environ.get("HARNESS_FAKE") == "1"
    startup_model = config.get("model", {})
    model_tools = startup_model.get("tools", False)
    if type(model_tools) is not bool:
        raise ValueError("harness_host.model.tools 须为布尔值")
    model = model_factory(PROJECT, startup_model, fake)
    model_limits = {} if fake else {key: startup_model.get(key) for key in
                                    ("max_output_tokens", "context_window_tokens")}
    app = create_app(data_root, model, fake=fake, model_ready=fake or bool(startup_model.get("name")),
                     max_steps=config["max_model_steps"], model_limits=model_limits,
                     step_source="config.toml:harness_host.max_model_steps", project_plugins=PROJECT / "plugins",
                     config_root=PROJECT, model_test_max_output_tokens=config.get("model_test_max_output_tokens"),
                     model_tools=model_tools, chat_pacing=config.get("chat_pacing"), reply_poll_interval_ms=config["reply_poll_interval_ms"],
                     reply_idle_poll_interval_ms=config.get("reply_idle_poll_interval_ms"), startup_model=startup_model)

    # 在同一 socket 上保留预分配端口，避免交给服务前被其他实例占用。
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", config["port"] if args.port is None else args.port))
        listener.listen()
        port = listener.getsockname()[1]
        print(f"HARNESS_URL http://127.0.0.1:{port}", flush=True)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port))
        if args.watch_parent:
            command = desktop_controls(app.state.host)
            Thread(target=stop_with_parent, args=(server, app.state.host, command), daemon=True).start()
        try:
            server.run(sockets=[listener])
        finally:
            app.state.host.interactive.close()
            app.state.host.plugins.stop()


if __name__ == "__main__":
    PROCESS_LOG.addHandler(logging.StreamHandler())
    PROCESS_LOG.setLevel(logging.INFO)
    PROCESS_LOG.propagate = False
    try:
        main()
    except Exception as error:
        frames = [{"file": str(source.relative_to(PROJECT)), "line": frame.lineno, "function": frame.name}
                  for frame in extract_tb(error.__traceback__)
                  if (source := Path(frame.filename).resolve()).is_relative_to(PROJECT)]
        runtime_log("ERROR", "HOST_START_FAILED", "宿主进程异常退出", component="host.lifecycle",
                    error_type=type(error).__name__, frames=frames)
        sys.exit(1)

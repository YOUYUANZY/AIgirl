"""宿主存活期间调度会话任务。插件持有进度，宿主只保留本次派发。"""

from datetime import UTC, datetime
from threading import Event, Thread
from uuid import uuid4

from .errors import HostError
from .logs import runtime_log
from .sdk import Context, TurnRequest


class SessionJobs:
    def __init__(self, host, operation_type):
        self.host = host
        self.operation_type = operation_type
        self.changed = Event()
        self.worker = None
        self.current = None
        self.failed = set()

    def start(self):
        self.host.event_turns.reconcile_packages()
        if any(plugin.registry.session_jobs for plugin in self.host.plugins.active.values()):
            self.worker = Thread(target=self._loop, name="harness-jobs", daemon=True)
            self.worker.start()

    def stop(self):
        self.changed.set()
        if self.worker:
            self.worker.join()

    def notify(self, operation, event):
        if not self.worker or operation.source == "session_job":
            return
        if event == "session_deleted":
            with self.host._cancellation_lock:
                if self.current and self.current.session == operation.session:
                    control = self.host._cancel_events.get(self.current.id)
                    if control:
                        control.set()
        if event in ("operation_finished", "message_published", "session_deleted"):
            self.changed.set()

    def _loop(self):
        while not self.host._closing.is_set():
            if self.changed.is_set():
                self.changed.clear()
                self.failed.clear()
            try:
                delay = self._check()
            except Exception as exc:
                runtime_log("ERROR", "JOB_CHECK_FAILED", "任务检查失败", component="host.jobs",
                            reason=type(exc).__name__)
                delay = None
            if not self.host._closing.is_set():
                self.changed.wait(delay)

    def _check(self):
        now = datetime.now(UTC)
        sessions = self.host.store.sessions()
        earliest = None
        live = {row["id"]: row["desired"] for row in self.host.store.plugin_rows() if row["enabled"]}
        for plugin in self.host.plugins.active.values():
            if plugin.registry.turn_offers and live.get(plugin.id) != plugin.slot:
                continue
            for key, pair in tuple(plugin.registry.session_jobs.items()):
                for row in sessions:
                    sid = row["id"]
                    job_id = (plugin.id, key, sid)
                    ctx = Context(self.host, plugin, None, sid, None, "job_check", readonly=True)
                    try:
                        due = pair[0](ctx, now)
                        if due is None:
                            continue
                        if not isinstance(due, datetime) or due.utcoffset() is None:
                            raise ValueError("任务检查须返回有时区的时间")
                        if job_id in self.failed:
                            # 失败后不能立即重跑，但插件已安排的未来工作仍须唤醒。
                            if due <= now:
                                continue
                            self.failed.discard(job_id)
                    except Exception as exc:
                        if job_id not in self.failed:
                            self.host._plugin_failed(plugin.id, exc, "job_check")
                        self.failed.add(job_id)
                        continue
                    if earliest is None or due < earliest[0]:
                        earliest = due, job_id, plugin, pair
        if not earliest:
            return None
        due, job_id, plugin, pair = earliest
        delay = (due - datetime.now(UTC)).total_seconds()
        if delay > 0:
            # 周期校时，处理电脑休眠后的时间变化。
            return min(delay, 60)
        with self.host._operation_lock.changed:
            if self._busy():
                return 1
        owner, key, session = job_id
        if plugin.registry.session_jobs.get(key) is not pair:
            return 0
        proposal = key in plugin.registry.turn_offers
        path = "turn-job" if proposal else "job"
        op = self.operation_type(uuid4().hex, "session_job", None, f"{path}/{owner}.{key}", session)
        launch = []
        try:
            self.current = op
            self.host.operate(op, lambda: self._run(op, plugin, pair[1], key, launch), serial=False, cancellable=True)
        except HostError:
            self.failed.add(job_id)
        finally:
            self.current = None
            for identifier, config in launch:
                replies = self.host.interactive
                try:
                    with replies._lock, self.host.chat_model_lock:
                        if replies._closed:
                            replies.store.fail(identifier, "operation_cancelled", 0)
                            continue
                        replies.bind_reply_model(identifier, config)
                        replies._start(identifier, config)
                except Exception as exc:
                    replies.store.fail(identifier, "thread_start_failed", 0)
                    self.host.failure(identifier, "host", "operation_failed", exc)
        return 0

    def _busy(self):
        slot = self.host._operation_lock
        return slot.busy or slot.waiting or self.host.interactive._workers

    def yield_to_chat(self, operation):
        if not self.current or self.current.id != operation:
            return
        slot = self.host._operation_lock
        while True:
            self.host._check_cancel(operation)
            with slot.changed:
                if not self._busy():
                    return
                slot.changed.wait(.25)

    def _run(self, op, plugin, callback, key, launch):
        host = self.host
        host._session(op.session)
        if key in plugin.registry.turn_offers:
            context = Context(host, plugin, op.id, op.session, None, "turn_job")
            try:
                result = callback(context)
            finally:
                context._readonly = True
            if isinstance(result, TurnRequest):
                return host.event_turns.admit(op, plugin, key, result, launch)
            if isinstance(result, dict) and "publish" in result:
                raise HostError("job_publication_forbidden", "后台任务不能发布消息", 403)
            return {"job": op.path, "result": result}
        with host.chat_model_lock:
            snapshot = host.models.snapshot()
            host.models.hold_reply(op.id, snapshot)
        try:
            with host.plugin_execution(op, plugin, "session_job", snapshot=snapshot) as context:
                result = callback(context)
            if isinstance(result, dict) and "publish" in result:
                raise HostError("job_publication_forbidden", "后台任务不能发布消息", 403)
            return {"job": op.path, "result": result}
        finally:
            with host.chat_model_lock:
                host.models.release_reply(op.id)

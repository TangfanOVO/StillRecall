"""One local lifecycle for the trusted host, existing worker and maintenance.

The host wraps its own reply turn in foreground(). No reply model is installed
here. A provider call already in progress cannot be interrupted.
"""
from contextlib import contextmanager
import threading
import time

from . import workflow,background_status
from .host_memory import HostMemory
from .scheduling import MaintenanceScheduler,utc_now


class MemoryRuntime:
    def __init__(self,store,scope,*,user_id,companion_id,config_path,model_factory,
                 embedder_factory=None,reranker=None,quality_factory=None,reviewer_factory=None,
                 clock=utc_now,quiet_seconds=3,recap_idle_seconds=600):
        self.store,self.scope=store,scope
        self.user_id,self.companion_id=user_id,companion_id
        self.clock,self.quiet_seconds=clock,quiet_seconds
        self.lane=workflow.ModelLane();self.stop_event=threading.Event();self.thread=None
        self._tick_lock=threading.Lock();self._last_activity=time.monotonic();self.last_error=None
        self.embedder_factory,self.reranker=embedder_factory,reranker
        def background(factory):return (lambda:self.lane.wrap(factory(),background=True,cancelled=self.stop_event.is_set)) if factory else None
        self.worker=workflow.BackgroundWorker(store,scope,background(model_factory),quiet_seconds=quiet_seconds,
            embedder_factory=embedder_factory,recap_participants=(user_id,companion_id),include_sources=True,
            recap_idle_seconds=recap_idle_seconds,quality_factory=background(quality_factory or model_factory),
            quality_reviewer_factory=background(reviewer_factory),can_continue=self._available)
        self.scheduler=MaintenanceScheduler(store,scope,config_path,clock=clock,attention_user_id=user_id)

    def _available(self):
        return not self.stop_event.is_set() and not self.lane.host_busy

    def host(self,session_id,**options):
        options.setdefault('surfacing_policy_provider',lambda:self.scheduler.config['policy'])
        return HostMemory(self.store,self.scope,session_id=session_id,user_id=self.user_id,
            companion_id=self.companion_id,embedder=self.embedder_factory() if self.embedder_factory else None,
            reranker=self.reranker,on_activity=self.wake,**options)

    def wake(self):
        self._last_activity=time.monotonic();self.worker.wake()

    @contextmanager
    def foreground(self):
        self.wake()
        with self.lane.foreground():
            try:yield
            finally:self.wake()

    def tick(self,*,force=False):
        if not self._available():return dict(status='foreground_busy' if self.lane.host_busy else 'stopped')
        if not force and time.monotonic()-self._last_activity<self.quiet_seconds:return dict(status='quiet_wait')
        if not self._tick_lock.acquire(blocking=False):return dict(status='already_running')
        try:
            self.worker.cycle()
            maintenance=self.scheduler.tick() if self._available() else dict(status='foreground_busy')
            self.last_error=None
            return dict(status='completed',maintenance=maintenance,stage_errors=dict(self.worker.stage_errors))
        except Exception as exc:
            self.last_error=type(exc).__name__
            return dict(status='error',error_type=self.last_error)
        finally:self._tick_lock.release()

    def _loop(self):
        while not self.stop_event.wait(.5):self.tick()

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop_event.clear();self.worker.stop_event.clear()
        self.thread=threading.Thread(target=self._loop,daemon=True,name='memory-runtime')
        self.thread.start()

    def stop(self):
        self.stop_event.set();self.worker.stop_event.set()
        with self.lane.condition:self.lane.condition.notify_all()
        if self.thread:self.thread.join(timeout=2)
        return (not self.thread or not self.thread.is_alive()) and not self._tick_lock.locked()

    def state(self):
        with self.store._lock:
            background=background_status.state(self.store,self.scope)
        # Scheduler locks before the store: never reverse that order here.
        maintenance=self.scheduler.state()
        return dict(running=bool(self.thread and self.thread.is_alive()),tick_running=self._tick_lock.locked(),
            stop_requested=self.stop_event.is_set(),foreground_busy=bool(self.lane.host_busy),
            last_error=self.last_error,background=background,maintenance=maintenance,
            runtime='local_process_only',reply_generation='host_owned')

"""Local preview scheduler. Persists settings, while memory receipts live in SQLite."""
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import tempfile
import threading
import uuid

from .maintenance import normalize_policy, maintenance_due, run_maintenance, get_maintenance, _run_order
from .store import RevisionConflict, ValidationError, _instant


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class MaintenanceScheduler:
    def __init__(self, store, scope_id, config_path, *, lock=None, clock=utc_now, model_slot=None,
                 attention_user_id=None):
        self.store, self.scope_id = store, scope_id
        self.path, self.clock = Path(config_path), clock
        self.lock = lock or threading.RLock()
        self.model_slot = model_slot
        if attention_user_id is not None and attention_user_id not in {e["id"] for e in store.list_entities(scope_id)}:
            raise ValidationError("Attention user must be a host-selected entity in this scope")
        self.attention_user_id = attention_user_id
        self.stop_event, self.thread = threading.Event(), None
        self.last_error = None
        self.config = {"schema_version": 1, "scope_id": scope_id, "version": 1,
                       "policy": normalize_policy()}
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if (not isinstance(data, dict) or set(data) != set(self.config)
                    or data["schema_version"] != 1 or data["scope_id"] != scope_id
                    or type(data["version"]) is not int or data["version"] < 1):
                raise ValidationError("Invalid scheduler settings; refusing to replace them")
            self.config = {**data, "policy": normalize_policy(data["policy"])}
            if self.config["policy"]["interval_seconds"] < 60:
                raise ValidationError("The preview interval must be at least 60 seconds")

    def _save(self, config):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(config, handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def configure(self, policy, *, expected_version, expected_revision):
        policy = normalize_policy(policy)
        # The browser exposes hourly/daily cadence, never a busy loop.
        if policy["interval_seconds"] < 60:
            raise ValidationError("The preview interval must be at least 60 seconds")
        with self.lock, self.store._lock:
            self.store.assert_revision(self.scope_id, expected_revision)
            if type(expected_version) is not int or expected_version != self.config["version"]:
                raise RevisionConflict("Maintenance settings changed")
            for cid in policy["protected_claim_ids"]:
                claim = self.store.get_claim(self.scope_id, cid)
                if claim is None or claim["status"] == "deleted":
                    raise ValidationError("Only existing records in this scope can be pinned")
            config = {**self.config, "version": self.config["version"] + 1, "policy": policy}
            self._save(config)
            self.config = config
            self.last_error = None
            return self.state()

    def state(self):
        with self.lock:
            from . import paged_maintenance as paged
            sweep = paged.latest(self.store,self.scope_id)
            if sweep:
                view = paged.view(self.store,self.scope_id,now=self.clock())
                attention = (view.get('projection') or {}).get('attention')
                if sweep['policy']!=self.config['policy'] or sweep.get('attention_user_id')!=self.attention_user_id:
                    attention=None
                recent=[]
                for pid in sweep['page_ids'][-12:]:
                    r=self.store.get_review_run(self.scope_id,pid)
                    recent.append({**{k:r.get(k) for k in ('run_id','status','revision','decisions')},'at':r.get('input',{}).get('now')})
                return {**json.loads(json.dumps(self.config)), 'due':self._paged_due(sweep), 'view':view,
                    'pagination':view.get('pagination'), 'attention':attention,
                    'attention_status':'ready' if attention else 'pending_refresh',
                    'attention_user_id':self.attention_user_id,'runs':recent, 'last_error':self.last_error,
                    'worker_running':bool(self.thread and self.thread.is_alive()),'runtime':'local_process_only'}
            runs = self.store.list_review_runs(self.scope_id, kind="maintenance")
            due = maintenance_due(runs, now=self.clock(), policy=self.config["policy"])
            completed = [r for r in runs if r["status"] in {"ready", "decided"}]
            latest = max(completed, key=_run_order, default=None)
            if (latest and due["reason"] == "interval_pending"
                    and latest["input"].get("attention_user_id") != self.attention_user_id):
                due = dict(due, due=True, reason="attention_user_changed")
            view = get_maintenance(self.store, self.scope_id, latest["run_id"], now=self.clock()) if latest else None
            attention = None
            attention_status = "unconfigured" if self.attention_user_id is None else "not_run"
            if self.attention_user_id is not None and view is not None:
                attention_status = "stale" if not view["current"] else "pending_refresh"
                if (view["current"] and latest["input"].get("attention_user_id") == self.attention_user_id
                        and normalize_policy(latest["input"]["policy"]) == self.config["policy"]):
                    attention = view["projection"].get("attention")
                    attention_status = "ready" if attention is not None else "pending_refresh"
            return {**json.loads(json.dumps(self.config)), "due": due, "view": view,
                    "attention": attention, "attention_status": attention_status,
                    "attention_user_id": self.attention_user_id,
                    "runs": [{**{k: r.get(k) for k in ("run_id", "status", "revision", "decisions")},
                              "at": r.get("input", {}).get("now")} for r in
                             sorted(runs, key=_run_order)[-12:]],
                    "last_error": self.last_error, "worker_running": bool(self.thread and self.thread.is_alive()),
                    "runtime": "local_process_only"}

    def _paged_due(self, sweep):
        policy=self.config['policy']
        due=dict(due=False,reason='disabled',last_run_id=sweep['id'],next_due_at=None)
        if not policy['enabled']:return due
        if _instant(self.clock()) < _instant(sweep['started_at']):return dict(due,reason='clock_before_latest_run')
        if sweep['status']=='processing':return dict(due,due=True,reason='next_page')
        if sweep['policy']!=policy or sweep.get('attention_user_id')!=self.attention_user_id:
            return dict(due,due=True,reason='policy_changed')
        next_at=_instant(sweep.get('completed_at',sweep['started_at']))+timedelta(seconds=policy['interval_seconds'])
        elapsed=_instant(self.clock())>=next_at
        return dict(due,due=elapsed,reason='interval_elapsed' if elapsed else 'interval_pending',next_due_at=next_at.isoformat())

    def tick(self, *, force=False, expected_revision=None, run_id=None):
        if self.model_slot and not self.model_slot.acquire(blocking=False):
            return {"executed": False, "status": "busy", "reply": "模型正在核对记忆，整理会等下一次检查。"}
        try:
            return self._tick(force=force, expected_revision=expected_revision, run_id=run_id)
        finally:
            if self.model_slot:
                self.model_slot.release()

    def _tick(self, *, force, expected_revision, run_id):
        with self.lock:
            revision = self.store.revision(self.scope_id) if expected_revision is None else expected_revision
            from . import paged_maintenance as paged
            sweep=paged.latest(self.store,self.scope_id)
            if sweep or paged.needs_paging(self.store,self.scope_id):
                due=self._paged_due(sweep) if sweep else {'due':True,'reason':'first_run'}
                if not due['due'] and (not force or due['reason'] in {'disabled','clock_before_latest_run'}):
                    return {'executed':False,'due':due,'run':None}
                result=paged.advance(self.store,self.scope_id,now=self.clock(),policy=self.config['policy'],
                    expected_revision=revision,run_id=run_id,attention_user_id=self.attention_user_id)
                self.last_error=None
                return {**result,'due':due}
            result = run_maintenance(self.store, self.scope_id, now=self.clock(),
                policy=self.config["policy"], run_id=run_id or "maintenance-" + uuid.uuid4().hex,
                expected_revision=revision, force=force, attention_user_id=self.attention_user_id)
            self.last_error = None
            return result

    def start(self, poll_seconds=30):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        def loop():
            while not self.stop_event.is_set():
                try:
                    self.tick()
                except Exception as exc:
                    # No model retry or hidden mutation fallback. The UI keeps the failure visible.
                    code = str(exc).split(":", 1)[0]
                    self.last_error = {"kind": type(exc).__name__, "at": self.clock(),
                        "reason_code": code if code in {"maintenance_capacity_exceeded", "attention_capacity_exceeded"} else "maintenance_failed"}
                from .paged_maintenance import latest
                sweep=latest(self.store,self.scope_id)
                self.stop_event.wait(1 if sweep and sweep['status']=='processing' and self.config['policy']['enabled'] else poll_seconds)
        self.thread = threading.Thread(target=loop, name="synthetic-memory-maintenance", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

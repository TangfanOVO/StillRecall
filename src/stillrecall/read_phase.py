"""Read memoization inside one synchronous local phase, never authority.

Any database write invalidates the phase. Provider calls explicitly clear it
on both sides. Outside a batch this module is inert; returned objects are
copies so callers cannot mutate the cached facts.
"""
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from contextlib import contextmanager
import json

_JSON_DUMPS = json.dumps

_phase = ContextVar('background_read_phase', default=None)
_blocked = ContextVar('read_phase_suspended', default=False)
_epoch = ContextVar('read_phase_epoch', default=0)


def active():return _phase.get() is not None and not _blocked.get()


def epoch():return _epoch.get()


def clear(*,keep_inputs_for=None):
    _epoch.set(_epoch.get()+1)
    state = _phase.get()
    if state is not None:
        keep={}
        if keep_inputs_for is not None and state.get('stamp')==keep_inputs_for:
            keep={key:value for key,value in state.items()
                  if isinstance(key,tuple) and key and key[0]=='raw-input'}
            keep['stamp']=keep_inputs_for
        state.clear();state.update(keep)


@contextmanager
def suspended(*,local_phases=False):
    """End the caller's snapshot across an external boundary.

    The host callback may assemble its final request with bounded local APIs.
    Those can own a new phase, ended before the actual provider runs. No
    snapshot is retained by this context or restored as valid afterwards.
    """
    clear()
    token=_phase.set(None)
    blocked=_blocked.set(_blocked.get() or not local_phases)
    try:yield
    finally:_blocked.reset(blocked);_phase.reset(token);clear()


def batch(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if _blocked.get() or _phase.get() is not None:return fn(*args, **kwargs)
        from .stored_inputs import operation
        with operation():
            token = _phase.set({})
            try: return fn(*args, **kwargs)
            finally: _phase.reset(token);clear()
    return wrapped


def _memo(fn, copy_result, *, json_result=False, input_only=False):
    @wraps(fn)
    def wrapped(store, *args, **kwargs):
        state = _phase.get()
        if state is None: return fn(store, *args, **kwargs)
        stamp = (id(store), store._db.total_changes, store._db.execute('PRAGMA data_version').fetchone()[0])
        if state.get('stamp') != stamp:
            state.clear(); state['stamp'] = stamp
        try:
            # Keep the original encoded key, including normalization across
            # string subclasses. Only avoid re-encoding ordinary positional
            # identifiers inside this very same phase.
            if not kwargs and all(type(v) is str for v in args) and json.dumps is _JSON_DUMPS:
                argument_key=('json-arguments',args)
                encoded=state.get(argument_key)
                if encoded is None:
                    encoded=json.dumps([args, kwargs],sort_keys=True,default=repr)
                    state[argument_key]=encoded
            else:encoded=json.dumps([args, kwargs],sort_keys=True,default=repr)
            key = (fn.__module__, fn.__qualname__, encoded)
            if input_only:key=('raw-input',*key)
        except (ValueError, TypeError): return fn(store, *args, **kwargs)
        if key in state:
            if json_result:return json.loads(state[key])
            return deepcopy(state[key]) if copy_result else state[key]
        result = fn(store, *args, **kwargs)
        # Nested writes or recursive evidence checks must not seed stale facts.
        if stamp == (id(store), store._db.total_changes, store._db.execute('PRAGMA data_version').fetchone()[0]) and state.get('stamp') == stamp:
            state[key] = (json.dumps(result,ensure_ascii=False,separators=(',',':')) if json_result
                          else deepcopy(result) if copy_result else result)
        return result
    return wrapped


def memo(fn):
    return _memo(fn, True)


def json_memo(fn):
    """SQL-decoded JSON only; each hit is a fresh mutable value of the same types."""
    return _memo(fn, True, json_result=True)


def shared_memo(fn):
    """Private immutable projections only; ordinary mutable results use memo."""
    return _memo(fn, False)


def input_memo(fn):
    """Private pure stored inputs; no current permission, time or identity view.

    May survive only the eligibility-entry reset at the identical DB stamp.
    All writes, rollbacks, provider boundaries and phase exits still clear it.
    Consumers must not modify the privately owned result or expose it publicly.
    """
    return _memo(fn, False, input_only=True)

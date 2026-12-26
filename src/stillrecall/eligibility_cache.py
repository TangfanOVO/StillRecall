"""Completed ordinary selections, confined to the existing synchronous phase.

The cached value is immutable JSON, not an authority supplied by a caller.
Recursive/special proof views always execute the original selection.
"""
from bisect import bisect_left, bisect_right
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import time
import sys
from functools import wraps
from copy import deepcopy

from . import read_phase
from .stored_inputs import memo as stored_memo

_building = ContextVar('eligibility_snapshot_building', default=False)


@read_phase.shared_memo
@stored_memo('claims','guards','controls')
def _boundaries(store, scope):
    from .host_memory import _INPUT_TIMES
    from .store import _instant
    from . import workflow
    points = set()

    def add(row, fields):
        points.update(_instant(row[k]).timestamp() for k in fields if row.get(k))

    from .selection_inputs import metadata_claims
    for row in metadata_claims(store,scope):
        add(row, (*_INPUT_TIMES, 'temporal_confirmation_cutoff'))
        for interval in row.get('historical_exclusions', []):
            add(interval, ('start', 'end'))
    from .source_retention import restriction_metadata
    for _,raw,kind,_ in restriction_metadata(store,scope):
        for row in json.loads(kind if kind in ('true','false') else raw) if kind is not None else []:
            add(row, _INPUT_TIMES)
    for row in workflow.records(store, scope, 'identity_revision'):
        add(row, ('valid_from', 'valid_to', 'observed_at'))
    return tuple(sorted(points))


def _window(points):
    # Evidence readers use both wall-clock APIs. Explicit as_of only fixes the
    # query time, not the current validity of its identity/source evidence.
    indexes = []
    for now in (time.time(), datetime.now(timezone.utc).timestamp()):
        left, right = bisect_left(points, now), bisect_right(points, now)
        if left != right:
            return None  # Preserve both >= and strict > at the exact boundary.
        indexes.append(right)
    return tuple(indexes)


def _ordinary(store, scope):
    from . import assistant_intake
    return (read_phase.active() and not _building.get()
            and assistant_intake._checking.get() is None
            and assistant_intake._ordinary_context(store, scope))


def _version(store):
    # data_version also catches committed writes on another SQLite connection.
    return store._db.total_changes, store._db.execute('PRAGMA data_version').fetchone()[0]


@read_phase.shared_memo
def _direct_boundaries(store, scope):
    # Direct disclosure also observes identity guards that ordinary historical
    # facts may ignore. Reuse cannot outlive either catalogue's next boundary.
    from .provenance import _control_times
    sources, identity = _control_times(store, scope)
    return tuple(sorted(set(_boundaries(store, scope)).union(identity, *sources.values())))


_DIRECT_BOUNDARIES = _direct_boundaries
_WINDOW = _window


def control_memo(fn=None, *, guard_fallback=False, json_result=False):
    """Reuse a direct control within a synchronous ordinary read only.

    This may run inside a selection only while no source is being traversed.
    A direct identity proof can encounter that traversal's cycle guard, whose
    temporary refusal must not escape into the ordinary snapshot. All clock
    boundaries use the selection catalogue. Nothing survives the read phase.
    """
    if fn is None:return lambda target:control_memo(target,guard_fallback=guard_fallback,json_result=json_result)
    @wraps(fn)
    def wrapped(store,scope,*args,**kwargs):
        from .assistant_intake import _ordinary_context, _checking
        from .stored_inputs import native_decoders,native_json_methods
        if json_result:
            if not native_decoders() or not native_json_methods():return fn(store,scope,*args,**kwargs)
        def context():
            checking=_checking.get()
            if checking is None:return (None,)
            if checking.get('visiting'):return None
            return (id(checking),checking.get('deferred',0),checking.get('special',0))
        before_context=context()
        if before_context is None or not read_phase.active() or not _ordinary_context(store,scope):
            return fn(store,scope,*args,**kwargs)
        if (native_decoders() and native_json_methods()
                and _direct_boundaries is _DIRECT_BOUNDARIES and _window is _WINDOW):
            # The saved immutable boundary table belongs to this same stamp.
            # Copy first, then validate DB/clock/context after any copy hooks.
            # A changed stamp or custom boundary reader retains the old route.
            from .store import _dump
            state=read_phase._phase.get()
            key=('direct-control',fn.__module__,fn.__qualname__,id(store),scope,_dump([args,kwargs]),
                 sys.get_int_max_str_digits() if json_result else None)
            cached=state.get(key)
            if (cached is not None and len(cached)==3
                    and cached[0]==(_version(store),_window(cached[2]),read_phase.epoch())):
                value=json.loads(cached[1]) if json_result else deepcopy(cached[1])
                if (read_phase._phase.get() is state and context()==before_context
                        and _ordinary_context(store,scope)
                        and cached[0]==(_version(store),_window(cached[2]),read_phase.epoch())):
                    return value
        try:
            state=read_phase._phase.get();version=_version(store)
            native_points=(native_decoders() and native_json_methods()
                and _direct_boundaries is _DIRECT_BOUNDARIES and _window is _WINDOW)
            points=_direct_boundaries(store,scope);window=_window(points)
            clock_key=('direct-control-clock',id(store),scope)
            if clock_key in state and state[clock_key]!=(version,window):
                native_points &= (native_decoders() and native_json_methods()
                    and _direct_boundaries is _DIRECT_BOUNDARIES and _window is _WINDOW)
                read_phase.clear();points=_direct_boundaries(store,scope);window=_window(points)
            state[clock_key]=(version,window)
            from .store import _dump
            key=('direct-control',fn.__module__,fn.__qualname__,id(store),scope,_dump([args,kwargs]),
                 sys.get_int_max_str_digits() if json_result else None)
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            if not guard_fallback:raise
            return fn(store,scope,*args,**kwargs)
        stamp=(version,window,read_phase.epoch());cached=state.get(key)
        if window is not None and cached is not None and cached[0]==stamp:
            value=json.loads(cached[1]) if json_result else deepcopy(cached[1])
            if (read_phase._phase.get() is state
                and context()==before_context and _ordinary_context(store,scope)
                and stamp==(_version(store),_window(points),read_phase.epoch())):return value
            read_phase.clear()
            return fn(store,scope,*args,**kwargs)
        result=fn(store,scope,*args,**kwargs)
        if (window is not None and read_phase._phase.get() is state
            and context()==before_context and _ordinary_context(store,scope)
            and stamp==(_version(store),_window(points),read_phase.epoch())):
            if json_result:
                # Opt-in private JSON-only readers. Encoded ownership avoids
                # recursive copying; every hit still returns an independent
                # object. A non-JSON result stays on the uncached path.
                try:value=_dump(result)
                except (ValueError,TypeError,RecursionError):return result
            else:value=deepcopy(result)
            if (read_phase._phase.get() is state and context()==before_context
                and _ordinary_context(store,scope)
                and stamp==(_version(store),_window(points),read_phase.epoch())):
                state[key]=((stamp,value,points) if native_points
                    and native_decoders() and native_json_methods()
                    and _direct_boundaries is _DIRECT_BOUNDARIES and _window is _WINDOW
                    else (stamp,value))
        return result
    return wrapped


def select(store, scope, parameters, compute, *, _borrow=False):
    if not _ordinary(store, scope):
        return compute()
    state = read_phase._phase.get()
    version = _version(store)
    database_key = ('eligibility-database', id(store))
    # A prior time-sensitive view may predate this first selection's clock.
    # Discard all such results and advance epoch; only explicitly raw inputs
    # at the identical store/data stamp can survive this entry reset.
    if state.get(database_key) != version:
        read_phase.clear(keep_inputs_for=(id(store),*version))
    points = _boundaries(store, scope)
    window = _window(points)
    clock_key = ('eligibility-clock', id(store), scope)
    if clock_key in state and state[clock_key] != window:
        # Also evict structural indexes that were built on the other side.
        read_phase.clear()
        points = _boundaries(store, scope)
    state[database_key] = version
    state[clock_key] = window
    key = ('eligibility-json', id(store), scope, parameters)
    owned_key = ('eligibility-owned', id(store), scope, parameters,sys.get_int_max_str_digits())
    stamp = version, read_phase.epoch(), window
    cached = state.get(key)
    if window is not None and cached is not None and cached[0] == stamp:
        owned = state.get(owned_key) if _borrow else None
        result = owned[1] if owned is not None and owned[0] == stamp else json.loads(cached[1])
        if stamp == (_version(store), read_phase.epoch(), _window(points)):
            if _borrow:state[owned_key] = (stamp, result)
            return result
        read_phase.clear()
    token = _building.set(True)
    try:
        result = compute()
    finally:
        _building.reset(token)
    if (window is not None and read_phase._phase.get() is state and _ordinary(store, scope)
            and stamp == (_version(store), read_phase.epoch(), _window(points))):
        from .store import _dump
        state[database_key] = version
        state[clock_key] = window
        state[key] = stamp, _dump(result)
        if _borrow:state[owned_key] = (stamp, result)
    return result


def native_readonly(store, scope):
    from .store import MemoryStore, _DEFAULT_CAUSAL_QUERY_READERS
    from .selection_inputs import _enabled
    from .stored_inputs import native_decoders
    return (type(store) is MemoryStore and _enabled.get() and native_decoders() and _ordinary(store, scope)
            and all(getattr(type(store), name) is fn and name not in store.__dict__
                    for name, fn in _DEFAULT_CAUSAL_QUERY_READERS.items()))


def readonly(store, scope, **parameters):
    """Private read-only consumers; publication must copy selected values."""
    if not native_readonly(store, scope):
        return store.eligible_claims(scope, **parameters)
    return store._eligible_claim_inputs(scope, **parameters)

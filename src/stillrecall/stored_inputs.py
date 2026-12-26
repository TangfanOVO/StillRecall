"""Operation-owned stored inputs, never permissions or current clock windows.

Unrelated journal writes need not reparse unchanged cards. TEMP generations
track actual SQLite inputs; transactional values have a separate monotonic
stamp. Public readers never receive these privately owned mutable values.
"""
from collections import OrderedDict
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
import json
import sys
import threading

_pool = ContextVar('stored_input_operation', default=None)
_enabled = ContextVar('stored_input_reuse', default=True)
_LOADS = json.loads
_DUMPS = json.dumps
_DECODER = json._default_decoder
_ENCODER = json.JSONEncoder
_DEFAULT_ENCODER = json._default_encoder
_MAX_SLOTS = 16


@contextmanager
def operation(pool=None):
    # These entry points are synchronous. A copied context on another thread
    # must never borrow the first thread's mutable input pool.
    current = _pool.get()
    if current is not None and current[0] == threading.get_ident():
        yield
        return

    # 同一线程）各步骤的池传进来接着用。池里仍只有原始数据，每次命中照旧核
    # 写入代次、data_version、事务模式和解码器；传入的池只属于本线程。
    if pool is not None and type(pool) is not OrderedDict:pool = None
    token = _pool.set((threading.get_ident(), OrderedDict() if pool is None else pool))
    try:
        yield
    finally:
        _pool.reset(token)


def run(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with operation():
            return fn(*args, **kwargs)
    return wrapped


@contextmanager
def disabled():
    token = _enabled.set(False)
    try:
        yield
    finally:
        _enabled.reset(token)


def install(store):
    """Only called after schema installation, outside a transaction."""
    from .provenance import QUOTE_KINDS, IDENTITY_KINDS
    db = store._db
    assert not db.in_transaction
    db.execute('CREATE TEMP TABLE stored_input_generation(name TEXT PRIMARY KEY,n INTEGER NOT NULL)')
    db.executemany('INSERT INTO stored_input_generation VALUES (?,0)',
                   [(name,) for name in ('claims', 'guards', 'controls', 'aliases')])
    kinds = ','.join("'" + kind + "'" for kind in sorted(QUOTE_KINDS | IDENTITY_KINDS))

    def relevant(table, ref):
        if table == 'sources':
            # Do not make an invalid legacy value fail at a new write boundary.
            return f"(CASE WHEN json_valid({ref}.data) THEN json_type({ref}.data,'$.retired_restrictions') IS NOT NULL ELSE 1 END)"
        return f"({ref}.kind IN ({kinds}) OR {ref}.id LIKE 'person-split-head:%')"

    for table, group in (('claims','claims'), ('sources','guards'),
                         ('workflow_records','controls'), ('aliases','aliases')):
        for action in ('INSERT','UPDATE','DELETE'):
            when = ''
            if table in ('sources','workflow_records'):
                refs = ('NEW',) if action == 'INSERT' else ('OLD',) if action == 'DELETE' else ('OLD','NEW')
                checks = [relevant(table, ref) for ref in refs]
                if action == 'INSERT':
                    # REPLACE's implicit deletion need not fire DELETE triggers.
                    checks.append(f'EXISTS(SELECT 1 FROM {table} AS occupied WHERE occupied.scope_id=NEW.scope_id AND occupied.id=NEW.id AND {relevant(table,"occupied")})')
                elif action == 'UPDATE':
                    # UPDATE OR REPLACE can erase another row at NEW's key.
                    checks.append('OLD.scope_id IS NOT NEW.scope_id OR OLD.id IS NOT NEW.id')
                when = ' WHEN ' + ' OR '.join(checks)
            db.execute(f'CREATE TEMP TRIGGER stored_input_{table}_{action} BEFORE {action} ON main.{table}{when} '
                       f"BEGIN UPDATE stored_input_generation SET n=n+1 WHERE name='{group}'; END")
    store._stored_input_schema = _schema(db)
    store._stored_input_connection = db


def _schema(db):
    return (db.execute('PRAGMA main.schema_version').fetchone()[0],
            db.execute('PRAGMA temp.schema_version').fetchone()[0])


def _stamp(store, groups):
    db = store._db
    expected = getattr(store, '_stored_input_schema', None)
    if expected is None or getattr(store, '_stored_input_connection', None) is not db:
        return None
    if _schema(db) != expected:
        # Schema changes can remove a trigger. Stay on the original path until
        # this connection is reopened, not merely until its next cache miss.
        store._stored_input_schema = None
        return None
    mode = ('transaction', db.total_changes) if db.in_transaction else ('autocommit',)
    generations = tuple(row[0] for row in db.execute('SELECT n FROM stored_input_generation WHERE name IN (' +
                ','.join('?' for _ in groups) + ') ORDER BY name', groups))
    if len(generations) != len(groups) or any(type(n) is not int or n < 0 for n in generations):
        store._stored_input_schema = None
        return None
    return (mode, db.execute('PRAGMA data_version').fetchone()[0],
            generations, sys.get_int_max_str_digits())


def native_decoders():
    from . import store as storage
    return (json.loads is _LOADS and json.dumps is _DUMPS
            and json._default_decoder is _DECODER and json.JSONEncoder is _ENCODER
            and json._default_encoder is _DEFAULT_ENCODER
            and storage._decode_record is storage._STORED_DECODE
            and storage._instant is storage._STORED_INSTANT)


# Result reuse must also reject in-place codec mutation, not just replacement
# of json.loads or the encoder class. Pure input readers keep their own gates.
_DECODE_METHODS = {name:getattr(json._default_decoder,name).__func__ for name in ('decode','raw_decode')}
_DECODE_SCAN = json._default_decoder.scan_once
_ENCODE_METHODS = {name:getattr(json.JSONEncoder,name) for name in ('__init__','encode','iterencode')}


def native_json_methods():
    decoder=json._default_decoder
    return (all(getattr(getattr(decoder,name,None),'__self__',None) is decoder
                and getattr(getattr(decoder,name,None),'__func__',None) is fn
                for name,fn in _DECODE_METHODS.items())
            and decoder.scan_once is _DECODE_SCAN
            and all(getattr(json.JSONEncoder,name) is fn for name,fn in _ENCODE_METHODS.items()))


def _empty_selection(store, scope):
    """Stored fields only: no source is currently being recursively checked."""
    from . import assistant_intake, read_phase
    state = assistant_intake._checking.get()
    return state is None or (state.get('shared') is True and not state.get('visiting')
        and state.get('deferred') == 0 and state.get('special') == 0
        and state.get('stamp') == (id(store), scope, store._db.total_changes, read_phase.epoch()))


def _ordinary(store, scope):
    from . import read_phase, assistant_intake, provenance, selection_inputs
    from .store import MemoryStore, _DEFAULT_PURE_INPUT_READERS
    from . import workflow, source_retention
    return (type(store) is MemoryStore and not read_phase._blocked.get()
            and selection_inputs._enabled.get() and native_decoders()
            and not provenance._projecting_state.get()
            and _empty_selection(store, scope)
            and assistant_intake._ordinary_context(store, scope)
            and all(getattr(type(store), name) is fn and name not in store.__dict__
                    for name, fn in _DEFAULT_PURE_INPUT_READERS.items())
            and workflow.records is workflow._STORED_RECORDS and workflow.read is workflow._STORED_READ
            and source_retention.restriction_metadata is source_retention._STORED_METADATA)


def memo(*groups, scope_check=True):
    """Private read-only consumers only; one latest value per function/scope."""
    def decorate(fn):
        @wraps(fn)
        def wrapped(store, scope):
            current = _pool.get()
            if (not _enabled.get() or current is None or current[0] != threading.get_ident()
                    or not _ordinary(store, scope)):
                return fn(store, scope)
            with store._lock:
                before = _stamp(store, groups)
                if before is None:
                    return fn(store, scope)
                from . import store as storage
                # A custom decoder/date parser must keep its original behavior.
                mode = before[0][0]
                key = (store, scope, fn, mode)
                stamp = (before, storage._decode_record, storage._instant)
                pool = current[1]
                # Only genuinely committed inputs can be borrowed by a later
                # transaction with identical relevant generations. Transaction
                # results never replace or become this committed snapshot.
                committed_key = (store, scope, fn, 'autocommit')
                committed = pool.get(committed_key)
                if (mode == 'transaction' and committed is not None
                        and committed[0][0][1:] == before[1:]
                        and committed[0][1:] == stamp[1:]):
                    if scope_check:
                        store._scope(scope)
                    pool.move_to_end(committed_key)
                    return committed[1]
                cached = pool.get(key)
                if cached is not None and cached[0] == stamp:
                    if scope_check:
                        store._scope(scope)
                    pool.move_to_end(key)
                    return cached[1]
                pool.pop(key, None)
                result = fn(store, scope)
                if before == _stamp(store, groups) and _ordinary(store, scope):
                    pool[key] = (stamp, result)
                    while len(pool) > _MAX_SLOTS:
                        pool.popitem(last=False)
                return result
        return wrapped
    return decorate

"""Rebuildable ledger inputs. No permission or clock decision is stored here.

Complete JSON is validated before projection. Dirty rows, changed decoders and
integer limits keep the original complete reader and its exception boundary.
"""
import json
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from . import read_phase

FIELDS={
    'job':('user_id','companion_id','status','source_versions'),
    'assistant_entry':('user_id','companion_id','status','source_id'),
    'exposure':('id','status','delivered_at','selected_claim_ids','claim_versions','topic_keys'),
    'host_delivery':('id','kind','status','evidence','journaled','companion_id','user_id',
                     'turn_id','body','resolved_at'),
}
_enabled=ContextVar('ledger_input_projection_enabled',default=True)


@contextmanager
def disabled():
    read_phase.clear();token=_enabled.set(False)
    try:yield
    finally:_enabled.reset(token);read_phase.clear()


def install(store):
    db=store._db
    db.executescript('''
        CREATE TABLE IF NOT EXISTS workflow_input_meta(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS workflow_input_dirty(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(scope_id,id));
        CREATE TABLE IF NOT EXISTS workflow_input_projection(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,kind TEXT NOT NULL,
            int_limit INTEGER NOT NULL,data TEXT NOT NULL,PRIMARY KEY(scope_id,id));
    ''')
    kinds=','.join("'"+k+"'" for k in FIELDS)
    for event in ('INSERT','UPDATE','DELETE'):
        refs=('OLD','NEW') if event=='UPDATE' else ('OLD',) if event=='DELETE' else ('NEW',)
        body=' '.join('INSERT OR IGNORE INTO workflow_input_dirty SELECT '+r+'.scope_id,'+r+
            '.id WHERE '+r+'.kind IN ('+kinds+');' for r in refs)
        db.execute('CREATE TRIGGER IF NOT EXISTS workflow_input_'+event.lower()+
            ' AFTER '+event+' ON workflow_records BEGIN '+body+' END')
    if not db.execute('SELECT 1 FROM workflow_input_meta WHERE version=5').fetchone():
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('DELETE FROM workflow_input_projection')
            db.execute('INSERT OR IGNORE INTO workflow_input_dirty SELECT scope_id,id FROM workflow_records WHERE kind IN ('+kinds+')')
            finish(store)
            db.execute('INSERT OR IGNORE INTO workflow_input_meta VALUES(5)')
            db.execute('COMMIT')
        except BaseException:db.execute('ROLLBACK');raise
    store._workflow_inputs_ready=True


def _project(kind,raw):
    from .stored_inputs import native_decoders,native_json_methods
    if not native_decoders() or not native_json_methods():return 'null'
    try:
        # Exactly workflow.read/records' decoder, including last duplicate key.
        # No SQL-first-key projection or alternate JSONDecoder constructor.
        value=json.loads(raw)
        if type(value) is not dict:return 'null'
        return json.dumps({k:value[k] for k in FIELDS[kind] if k in value},
                          ensure_ascii=False,allow_nan=False,separators=(',',':'))
    except (ValueError,TypeError,KeyError,RecursionError):return 'null'


def finish(store):
    db=store._db
    for scope,key in db.execute('SELECT scope_id,id FROM workflow_input_dirty').fetchall():
        row=db.execute('SELECT kind,data FROM workflow_records WHERE scope_id=? AND id=?',(scope,key)).fetchone()
        if row is None or row[0] not in FIELDS:
            db.execute('DELETE FROM workflow_input_projection WHERE scope_id=? AND id=?',(scope,key))
        else:
            raw=_project(*row)
            try:raw.encode('utf-8')
            except UnicodeEncodeError:raw='null'
            db.execute('INSERT OR REPLACE INTO workflow_input_projection VALUES(?,?,?,?,?)',
                       (scope,key,row[0],sys.get_int_max_str_digits(),raw))
    db.execute('DELETE FROM workflow_input_dirty')


def _native(store):
    from .stored_inputs import native_decoders,native_json_methods
    from . import workflow
    return (_enabled.get() and getattr(store,'_workflow_inputs_ready',False)
        and native_decoders() and native_json_methods()
        and workflow.records is workflow._STORED_RECORDS and workflow.read is workflow._STORED_READ)


def records(store,scope,kind):
    from . import workflow
    if kind not in FIELDS or not _native(store):return workflow.records(store,scope,kind)
    return _records(store,scope,kind,sys.get_int_max_str_digits())


@read_phase.json_memo
def _records(store,scope,kind,int_limit):
    with store._lock:
        store._scope(scope)
        return [json.loads(r[0]) for r in _rows(store,scope,kind,int_limit)]


def _rows(store,scope,kind,int_limit):
    """Private cursor; caller owns the lock, scope check and decoder boundary."""
    return store._db.execute('''SELECT CASE WHEN p.kind=w.kind AND p.int_limit=?
            AND p.data!='null' AND d.id IS NULL THEN p.data ELSE w.data END
            FROM workflow_records w
            LEFT JOIN workflow_input_projection p ON p.scope_id=w.scope_id AND p.id=w.id
            LEFT JOIN workflow_input_dirty d ON d.scope_id=w.scope_id AND d.id=w.id
            WHERE w.scope_id=? AND w.kind=? ORDER BY w.rowid''',(int_limit,scope,kind))


def delivery(store,scope,key):
    """Validation-only private fields; public host_proof still returns its receipt."""
    from . import workflow
    if not _native(store):return workflow.read(store,scope,key)
    with store._lock:
        store._scope(scope)
        row=store._db.execute('''SELECT CASE WHEN w.kind='host_delivery' AND p.kind=w.kind
            AND p.int_limit=? AND p.data!='null' AND d.id IS NULL THEN p.data ELSE w.data END
            FROM workflow_records w
            LEFT JOIN workflow_input_projection p ON p.scope_id=w.scope_id AND p.id=w.id
            LEFT JOIN workflow_input_dirty d ON d.scope_id=w.scope_id AND d.id=w.id
            WHERE w.scope_id=? AND w.id=?''',(sys.get_int_max_str_digits(),scope,key)).fetchone()
        return json.loads(row[0]) if row else None


def event_fields(store,scope,key):
    """Typed actual-send inputs only; absence means use the complete old path."""
    from . import workflow
    if (not _native(store) or not read_phase.active()
            or workflow.read_fields is not workflow._STORED_FIELD_READ):return None
    return _event_fields(store,scope,key,sys.get_int_max_str_digits())


@read_phase.input_memo
def _event_fields(store,scope,key,int_limit):
    with store._lock:
        store._scope(scope)
        row=store._db.execute('''SELECT p.data FROM workflow_records w
            JOIN workflow_input_projection p ON p.scope_id=w.scope_id AND p.id=w.id
            WHERE w.scope_id=? AND w.id=? AND w.kind='host_delivery' AND p.kind=w.kind
            AND p.int_limit=? AND p.data!='null'
            AND NOT EXISTS(SELECT 1 FROM workflow_input_dirty d WHERE d.scope_id=w.scope_id AND d.id=w.id)''',
            (scope,key,int_limit)).fetchone()
        if row is None:return None
        value=json.loads(row[0]);fields=('status','journaled','evidence','companion_id','body','resolved_at')
        # These types have identical JSON/SQLite comparison semantics. Unusual
        # numeric/object fields retain the existing SQL projection and errors.
        if any(k in value and value[k] is not None and type(value[k]) is not
               (bool if k=='journaled' else str) for k in fields):return None
        return MappingProxyType({k:value[k] for k in fields if k in value})

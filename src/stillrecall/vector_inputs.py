"""Rebuildable coarse vectors for source navigation, never evidence.

The JSON record stays the only authority. Each valid vector also keeps a
unit-length float32 copy, so a question need not decode and re-validate every
stored vector. The copy only narrows the field: every row that could reach the
requested top is scored again from its JSON record by the original function.
Dirty or unusual rows, changed decoders and foreign stores use that complete
scan, including its exceptions.
"""
import json
import math
import operator
import struct
from contextlib import contextmanager
from contextvars import ContextVar
from . import retrieval

KIND='source_embedding'
# |float32 unit - float64 unit| <= 2**-24 for a unit vector, plus summation.
MARGIN=1e-6
_VECTOR=retrieval._vector
_enabled=ContextVar('vector_inputs_enabled',default=True)
_dot=getattr(math,'sumprod',None) or (lambda a,b:sum(map(operator.mul,a,b)))


@contextmanager
def disabled():
    token=_enabled.set(False)
    try:yield
    finally:_enabled.reset(token)


def install(store):
    db=store._db
    # An old version flag alone does not prove the projection is complete.
    # Check before IF NOT EXISTS silently recreates a lost table or trigger.
    required={'vector_input_'+name for name in ('meta','dirty','units','insert','update','delete')}
    existing={r[0] for r in db.execute(
        "SELECT name FROM main.sqlite_master WHERE type IN ('table','trigger') AND name GLOB 'vector_input_*'")}
    rebuild=not required.issubset(existing)
    db.executescript('''
        CREATE TABLE IF NOT EXISTS vector_input_meta(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS vector_input_dirty(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(scope_id,id));
        CREATE TABLE IF NOT EXISTS vector_input_units(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,valid INTEGER NOT NULL,
            source_id TEXT,model_id TEXT,unit BLOB,PRIMARY KEY(scope_id,id));
        CREATE INDEX IF NOT EXISTS vector_input_model
            ON vector_input_units(scope_id,model_id);
        CREATE INDEX IF NOT EXISTS vector_input_invalid
            ON vector_input_units(scope_id) WHERE valid=0;
    ''')
    for event in ('INSERT','UPDATE','DELETE'):
        refs=('OLD','NEW') if event=='UPDATE' else ('OLD',) if event=='DELETE' else ('NEW',)
        body=' '.join('INSERT OR IGNORE INTO vector_input_dirty SELECT '+r+'.scope_id,'+r+'.id WHERE '+
            r+".kind='"+KIND+"' OR EXISTS(SELECT 1 FROM vector_input_units u WHERE u.scope_id="+r+
            '.scope_id AND u.id='+r+'.id);' for r in refs)
        db.execute('CREATE TRIGGER IF NOT EXISTS vector_input_'+event.lower()+
                   ' AFTER '+event+' ON workflow_records BEGIN '+body+' END')
    if rebuild or not db.execute('SELECT 1 FROM vector_input_meta WHERE version=1').fetchone():
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('DELETE FROM vector_input_units')
            db.execute('INSERT OR IGNORE INTO vector_input_dirty SELECT scope_id,id FROM workflow_records WHERE kind=?',(KIND,))
            finish(store)
            db.execute('INSERT OR IGNORE INTO vector_input_meta VALUES(1)')
            db.execute('COMMIT')
        except BaseException:db.execute('ROLLBACK');raise
    store._vector_inputs_ready=True


def _native():
    from . import local_lookup, workflow
    from .stored_inputs import native_decoders, native_json_methods
    return (native_decoders() and native_json_methods()
        and retrieval._vector is _VECTOR and local_lookup._vector is _VECTOR
        and local_lookup._cosine is local_lookup._STORED_COSINE
        and workflow.records is workflow._STORED_RECORDS)


def _project(raw):
    """(valid, source, model, unit). A valid row without unit never scores."""
    if not _native():return 0,None,None,None
    try:
        row=json.loads(raw)
        sid,model=row.get('source_id'),row.get('model_id')
        if type(sid) is not str or type(model) is not str:return 0,None,None,None
        sid.encode('utf-8');model.encode('utf-8')
        try:unit=_VECTOR(row.get('vector'))
        except (ValueError,TypeError):return 1,sid,model,None
        return 1,sid,model,struct.pack('<%df'%len(unit),*unit)
    except Exception:return 0,None,None,None


def finish(store):
    db=store._db
    for scope,key in db.execute('SELECT scope_id,id FROM vector_input_dirty').fetchall():
        db.execute('DELETE FROM vector_input_units WHERE scope_id=? AND id=?',(scope,key))
        row=db.execute('SELECT data FROM workflow_records WHERE scope_id=? AND id=? AND kind=?',(scope,key,KIND)).fetchone()
        if row is not None:
            db.execute('INSERT INTO vector_input_units VALUES(?,?,?,?,?,?)',(scope,key,*_project(row[0])))
    db.execute('DELETE FROM vector_input_dirty')


def nearest(store,scope,direction,model_id,order,limit):
    """The original best-first source IDs, complete through limit, or None.

    direction is already a unit vector. None means: use the complete reader.
    """
    from .store import MemoryStore
    from .stored_inputs import _schema
    if (not _enabled.get() or type(store) is not MemoryStore or type(scope) is not str
            or type(model_id) is not str or not getattr(store,'_vector_inputs_ready',False)
            or _schema(store._db)!=getattr(store,'_stored_input_schema',None) or not _native()):
        return None
    try:scope.encode('utf-8');model_id.encode('utf-8')
    except UnicodeError:return None
    from .local_lookup import _cosine
    with store._lock:
        store._scope(scope);db=store._db
        version=(db.total_changes,db.execute('PRAGMA data_version').fetchone()[0])
        if (db.execute('SELECT 1 FROM vector_input_dirty WHERE scope_id=? LIMIT 1',(scope,)).fetchone()
                or db.execute('SELECT 1 FROM vector_input_units WHERE scope_id=? AND valid=0 LIMIT 1',(scope,)).fetchone()):
            return None
        shape=struct.Struct('<%df'%len(direction));unpack=shape.unpack;size=shape.size
        coarse=[(_dot(direction,unpack(unit)),key,sid) for key,sid,unit in db.execute(
                'SELECT id,source_id,unit FROM vector_input_units WHERE scope_id=? AND model_id=? AND unit IS NOT NULL',
                (scope,model_id)) if len(unit)==size and sid in order]
        coarse.sort(reverse=True)
        # Any row of the true top is within two margins of the coarse cut.
        # Count sources, not rows: a second record of one source fills no slot.
        floor=-MARGIN;seen=set()
        for score,_,sid in coarse:
            seen.add(sid)
            if len(seen)>=limit:floor=max(floor,score-2*MARGIN);break
        exact=[]
        for score,key,sid in coarse:
            if score<floor:break
            # Another connection can retire a candidate between the two reads.
            row=db.execute('SELECT data FROM workflow_records WHERE scope_id=? AND id=? AND kind=?',
                           (scope,key,KIND)).fetchone()
            if row is None:return None
            value=json.loads(row[0])
            if not isinstance(value,dict) or value.get('source_id')!=sid or value.get('model_id')!=model_id:
                return None
            score=_cosine(direction,value.get('vector'))
            if score>0:exact.append((score,value['source_id']))
        if version!=(db.total_changes,db.execute('PRAGMA data_version').fetchone()[0]):return None
    return [sid for _,sid in sorted(exact,key=lambda x:(-x[0],order[x[1]]))]

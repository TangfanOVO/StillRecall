"""Rebuildable canonical source inputs, never a permission result.

Large model/material receipts are hashed once when their source bytes change.
The caller still compares current event, controls, versions and disclosure state.
Persistent dirty keys also cover administrative SQL and other connections.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
import sys

from . import read_phase
from .store import _decode_record, _dump

_enabled = ContextVar('canonical_source_inputs_enabled', default=True)
_LARGE = frozenset(('host_material_receipts', 'material_dependencies',
    'host_source_fingerprints', 'source_versions', 'claim_versions',
    'context_claim_versions', 'causal_dependencies'))


@contextmanager
def disabled():
    """Reference execution for offline parity, not a weaker permission mode."""
    read_phase.clear();token=_enabled.set(False)
    try:yield
    finally:_enabled.reset(token);read_phase.clear()


def install(store):
    db=store._db
    db.executescript('''
        CREATE TABLE IF NOT EXISTS source_input_meta(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS source_input_dirty(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(scope_id,id));
        CREATE TABLE IF NOT EXISTS source_input_projection(
            scope_id TEXT NOT NULL,id TEXT NOT NULL,data TEXT NOT NULL,
            PRIMARY KEY(scope_id,id));
    ''')
    for event in ('INSERT','UPDATE','DELETE'):
        aliases=('OLD','NEW') if event=='UPDATE' else ('OLD',) if event=='DELETE' else ('NEW',)
        inserts=' '.join('INSERT OR IGNORE INTO source_input_dirty VALUES('+a+'.scope_id,'+a+'.id);' for a in aliases)
        db.execute('CREATE TRIGGER IF NOT EXISTS source_input_'+event.lower()+
                   ' AFTER '+event+' ON sources BEGIN '+inserts+' END')
    if not db.execute('SELECT 1 FROM source_input_meta WHERE version=5').fetchone():
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('DELETE FROM source_input_projection')
            db.execute('INSERT OR IGNORE INTO source_input_dirty SELECT scope_id,id FROM sources')
            db.execute('INSERT OR IGNORE INTO source_input_meta VALUES(5)')
            db.execute('COMMIT')
        except Exception:db.execute('ROLLBACK');raise
    store._source_inputs_ready=True


def _project(raw, sid):
    """Only immutable, source-local inputs; abnormal/legacy shapes use old code."""
    from .provenance import material_digest, special
    try:
        s=_decode_record('sources',raw)
        _dump(s).encode('utf-8')  # Validate omitted large fields as the full reader does.
        proof=s.get('provenance')
        if (s.get('id')!=sid or s.get('status')!='active' or s.get('role')!='assistant'
                or s.get('delivery_stage')!='written_to_socket' or s.get('migration_original')
                or type(proof) is not dict or not proof):return None
        # No truncated caller input is passed to historical()/supported().
        fields={k:v for k,v in s.items() if k not in _LARGE and k!='_disclosure_state'}
        # The existing clock reads IDs/truthiness, never permission bodies.
        # Keep every such input, while the hash still binds the COMPLETE proof.
        clock_proof=dict(direct_sources=[{'source_id':e['source_id']} for e in proof.get('direct_sources',[])],
                         direct_objects=[{'id':e['id']} for e in proof.get('direct_objects',[])],
                         identity_views=bool(proof.get('identity_views')),identity=bool(proof.get('identity')))
        fields['provenance']={k:proof[k] for k in ('schema_version','processing_version','materials_digest') if k in proof}
        if not fields['provenance']:return None
        material=s.get('material_dependencies')
        return dict(source=fields,decode_int_limit=sys.get_int_max_str_digits(),proof_digest=sha256(_dump(proof).encode()).hexdigest(),
                    clock_proof=clock_proof,material_digest=material_digest(s),special=special(s),
                    recap_early_block=bool(material and any(material.get(k) for k in
                        ('quiet_grant','note_grant','historical_views'))))
    except (ValueError,KeyError,TypeError,AttributeError,RecursionError):
        return None  # Preserve original decoder/check errors at the old reader.


def _projection_json(raw,sid):
    # A source-local index must not make an unrelated malformed source break
    # every read in the scope. Serialization belongs to the same boundary.
    try:
        value=_dump(_project(raw,sid))
        value.encode('utf-8')  # SQLite TEXT must also be representable.
        return value
    except (ValueError,TypeError):return 'null'


def finish(store):
    db=store._db
    for scope,sid in db.execute('SELECT scope_id,id FROM source_input_dirty').fetchall():
        row=db.execute('SELECT data FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone()
        if row is None:db.execute('DELETE FROM source_input_projection WHERE scope_id=? AND id=?',(scope,sid))
        else:db.execute('INSERT OR REPLACE INTO source_input_projection VALUES(?,?,?)',
                       (scope,sid,_projection_json(row[0],sid)))
    db.execute('DELETE FROM source_input_dirty')


@read_phase.input_memo
def _raw(store,scope,sid):
    # Reads must not mutate even a derived index: preparation callers bind
    # their result to the unchanged database stamp. A restore/direct SQL may
    # leave dirty inputs; overlay their CURRENT bytes without clearing keys.
    with store._lock:
        # The previous Python ID map did not apply SQLite's TEXT affinity:
        # integer 123 must not match source "123". Unhashable IDs retain the
        # old map error; an unencodable string cannot be a stored SQLite ID.
        hash(sid)
        if not isinstance(sid,str):return None
        try:sid.encode('utf-8')
        except UnicodeEncodeError:return None
        # One SQLite statement also gives a single snapshot if a separate
        # connection commits while this process holds only its local lock.
        row=store._db.execute('''
            SELECT p.data,0 FROM source_input_projection p WHERE p.scope_id=? AND p.id=?
                AND NOT EXISTS(SELECT 1 FROM source_input_dirty d
                    WHERE d.scope_id=p.scope_id AND d.id=p.id)
            UNION ALL
            SELECT s.data,1 FROM source_input_dirty d
            LEFT JOIN sources s ON s.scope_id=d.scope_id AND s.id=d.id
            WHERE d.scope_id=? AND d.id=?''',(scope,sid,scope,sid)).fetchone()
        if row is None or row[0] is None:return None
        return _projection_json(row[0],sid) if row[1] else row[0]


def applicable(store,scope):
    from .assistant_intake import _ordinary_context
    from .provenance import _projecting_state
    return (_enabled.get() and read_phase.active() and _ordinary_context(store,scope)
            and not _projecting_state.get())


def current(store,scope,sid):
    if not applicable(store,scope):return None
    raw=_raw(store,scope,sid)
    return json.loads(raw) if raw is not None else None


_NATIVE_CURRENT = current


def has_projection(store,scope,sid):
    """Negative routing only, never permission; malformed shapes aren't null."""
    if not applicable(store,scope):return False
    raw=_raw(store,scope,sid)
    return raw is not None and raw!='null'

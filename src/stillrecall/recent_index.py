"""Rebuildable projection of existing recent-source ownership and completion.

Only changed records/sources are re-evaluated. This index schedules nothing and
never grants permission; the final source projection remains in recent_context.
Persistent dirty handles share the original transaction, including raw SQL edits.
"""
import json
from contextlib import nullcontext

from . import source_recall
from .store import _instant

KINDS = "'job','assistant_entry','source_recall'"


def install(store):
    db=store._db
    db.executescript('''
        CREATE TABLE IF NOT EXISTS recent_projection_meta(version INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS recent_projection_dirty(
            scope_id TEXT NOT NULL,kind TEXT NOT NULL,id TEXT NOT NULL,
            PRIMARY KEY(scope_id,kind,id));
        CREATE TABLE IF NOT EXISTS recent_projection_owners(
            scope_id TEXT NOT NULL,record_id TEXT NOT NULL,source_id TEXT NOT NULL,
            kind TEXT NOT NULL,user_id TEXT NOT NULL,companion_id TEXT NOT NULL,sequence INTEGER NOT NULL,
            PRIMARY KEY(scope_id,record_id,source_id));
        CREATE INDEX IF NOT EXISTS recent_owner_source ON recent_projection_owners(scope_id,source_id,kind,sequence);
        CREATE TABLE IF NOT EXISTS recent_projection_sources(
            scope_id TEXT NOT NULL,user_id TEXT NOT NULL,companion_id TEXT NOT NULL,id TEXT NOT NULL,
            version INTEGER NOT NULL,channel TEXT NOT NULL,scene TEXT NOT NULL,
            occurred_at TEXT NOT NULL,instant REAL NOT NULL,gap INTEGER NOT NULL,
            PRIMARY KEY(scope_id,user_id,companion_id,id));
        CREATE INDEX IF NOT EXISTS recent_source_order ON recent_projection_sources(
            scope_id,user_id,companion_id,scene,instant DESC,id DESC,channel);
        CREATE INDEX IF NOT EXISTS recent_source_gaps ON recent_projection_sources(
            scope_id,user_id,companion_id,gap,scene,instant DESC,id DESC,channel);
        CREATE INDEX IF NOT EXISTS recent_source_reverse ON recent_projection_sources(scope_id,id);
    ''')
    # Changes are collected by key only; no Python callbacks or recursive
    # permission evaluation run inside a trigger.
    for table,kind in (('sources','source'),('workflow_records','record')):
        for event in ('INSERT','UPDATE','DELETE'):
            aliases=('OLD','NEW') if event=='UPDATE' else ('OLD',) if event=='DELETE' else ('NEW',)
            condition=(' WHEN '+ ' OR '.join(f'{a}.kind IN ({KINDS})' for a in aliases)) if kind=='record' else ''
            inserts=' '.join(f"INSERT OR IGNORE INTO recent_projection_dirty VALUES({a}.scope_id,'{kind}',{a}.id);" for a in aliases)
            db.execute(f'CREATE TRIGGER IF NOT EXISTS recent_projection_{table}_{event.lower()} AFTER {event} ON {table}{condition} BEGIN {inserts} END')
    store._recent_projection_ready=True
    if not db.execute('SELECT 1 FROM recent_projection_meta WHERE version=1').fetchone():
        with store._transaction():
            if not db.execute('SELECT 1 FROM recent_projection_meta WHERE version=1').fetchone():
                _reset(store)
                db.execute('INSERT INTO recent_projection_meta VALUES(1)')


def _reset(store):
    db=store._db
    for table in ('recent_projection_sources','recent_projection_owners','recent_projection_dirty'):
        db.execute('DELETE FROM '+table)
    db.execute(f"INSERT INTO recent_projection_dirty SELECT scope_id,'record',id FROM workflow_records WHERE kind IN ({KINDS})")


def rebuild(store):
    """Reconstruct solely from canonical records; no calls or source mutation."""
    with store._transaction():_reset(store)


def finish(store):
    """Caller owns the transaction. Drain invalidations before commit/read."""
    db=store._db
    dirty=db.execute('SELECT scope_id,kind,id FROM recent_projection_dirty').fetchall()
    if not dirty:return
    touched={(scope,key) for scope,kind,key in dirty if kind=='source'}
    for scope,kind,key in dirty:
        if kind!='record':continue
        touched.update((scope,r[0]) for r in db.execute(
            'SELECT source_id FROM recent_projection_owners WHERE scope_id=? AND record_id=?',(scope,key)))
        db.execute('DELETE FROM recent_projection_owners WHERE scope_id=? AND record_id=?',(scope,key))
        record=db.execute('SELECT rowid,kind,data FROM workflow_records WHERE scope_id=? AND id=?',(scope,key)).fetchone()
        if not record:continue
        order,record_kind,data=record;row=json.loads(data)
        if record_kind=='job' and row.get('status')!='deleted':
            ids=row.get('source_versions',{});user=row.get('user_id');companion=row.get('companion_id')
        elif record_kind=='assistant_entry' and row.get('status')=='sent':
            ids=[row.get('source_id')];user=row.get('user_id');companion=row.get('companion_id')
        elif record_kind=='source_recall':
            ids=[row.get('source_id')];user=companion=''
        else:continue
        if user is None or companion is None:continue
        for sid in ids:
            if not isinstance(sid,str):continue
            db.execute('INSERT INTO recent_projection_owners VALUES(?,?,?,?,?,?,?)',
                       (scope,key,sid,record_kind,user,companion,order))
            touched.add((scope,sid))
    for scope,sid in sorted(touched):
        db.execute('DELETE FROM recent_projection_sources WHERE scope_id=? AND id=?',(scope,sid))
        owners=db.execute('''SELECT o.kind,o.user_id,o.companion_id,w.data FROM recent_projection_owners o
            JOIN workflow_records w ON w.scope_id=o.scope_id AND w.id=o.record_id
            WHERE o.scope_id=? AND o.source_id=? ORDER BY o.sequence''',(scope,sid)).fetchall()
        if not owners:continue
        raw=db.execute('SELECT data FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone()
        source=json.loads(raw[0]) if raw else None
        if not source or source.get('status')!='active':continue
        pairs={};assessment=None
        for kind,user,companion,data in owners:
            if kind=='source_recall':assessment=json.loads(data)
            elif kind=='job':pairs[user,companion]=json.loads(data)
            else:pairs.setdefault((user,companion),{})
        for (user,companion),job in pairs.items():
            gap=not source_recall.processing_complete(source,assessment,job)
            gap=gap and job.get('status')!='special_access_not_extractable'
            db.execute('INSERT INTO recent_projection_sources VALUES(?,?,?,?,?,?,?,?,?,?)',
                (scope,user,companion,sid,source['version'],source.get('channel') or 'default',
                 source.get('scene') or 'daily',source['occurred_at'],_instant(source['occurred_at']).timestamp(),int(gap)))
    db.execute('DELETE FROM recent_projection_dirty')


def refresh(store):
    # Normal writes already drained at commit. Raw administrative/fixture SQL
    # can leave durable invalidations; refresh those without scanning history.
    with store._lock:
        if store._db.execute('SELECT 1 FROM recent_projection_dirty LIMIT 1').fetchone():
            with (nullcontext() if store._db.in_transaction else store._transaction()):finish(store)


def candidates(store,scope,user,companion,channels,scene,*,ids=None,gaps=False):
    """Small metadata only. Iterating the default baseline can stop early."""
    if not channels:return
    where='scope_id=? AND user_id=? AND companion_id=? AND scene=? AND channel IN ('+','.join('?' for _ in channels)+')'
    args=[scope,user,companion,scene,*sorted(channels)]
    if gaps:where+=' AND gap=1'
    if ids is not None:
        # Host baselines are bounded upstream; split to stay below SQLite's
        # parameter limit without silently dropping explicit handles.
        values=list(ids)
        for offset in range(0,len(values),256):
            part=values[offset:offset+256]
            yield from _rows(store,where+' AND id IN ('+','.join('?' for _ in part)+')',args+part)
    else:yield from _rows(store,where,args)


def _rows(store,where,args):
    for sid,version,occurred in store._db.execute(
            'SELECT id,version,occurred_at FROM recent_projection_sources WHERE '+where+
            ' ORDER BY instant DESC,id DESC',args):
        yield dict(id=sid,version=version,occurred_at=occurred)

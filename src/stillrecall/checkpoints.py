"""Scope-local checkpoints and ordered incremental recovery, without providers.

Restore is a host-only operation into an EMPTY store. The host must supply its
independently retained latest head, not a head copied from an untrusted backup.
This module does not schedule backups or erase old copies outside the database.
"""
from copy import deepcopy
from hashlib import sha256
import json
from .store import ValidationError,RevisionConflict,_dump

TABLE_KEYS={
    'entities':('id',),'sources':('id',),'claims':('id',),
    'aliases':('alias','entity_id','source_id'),'embeddings':('claim_id','model_id'),
    'operations':('revision',),'review_runs':('id',),'intake_batches':('id',),
    'memory_levels':('claim_id',),'workflow_records':('id',),
    'recall_holds':('claim_id','source_id'),'maintenance_members':('sweep_id','claim_id'),'migration_archive':('table_name','id')}


def _digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def _seal(value):return {**value,'digest':_digest(value)}


def _key(table,row):return _dump([row[k] for k in TABLE_KEYS[table]])


def _checked(value,kind):
    expected={'format','version','scope','tables','digest'} if kind=='checkpoint' else {'format','version','scope','parent_digest','target_digest','changes','digest'}
    if (not isinstance(value,dict) or set(value)!=expected or value['format']!='companion-memory-'+kind
        or type(value['version']) is not int or value['version']!=1):raise ValidationError('Unknown checkpoint format')
    try:
        if value['digest']!=_digest({k:v for k,v in value.items() if k!='digest'}):raise ValidationError('Checkpoint integrity mismatch')
        if set(value['scope'])!={'scope_id','owner_id','revision'} or type(value['scope']['revision']) is not int or value['scope']['revision']<0:
            raise ValidationError('Invalid checkpoint scope')
        if any(not isinstance(value['scope'][k],str) or not value['scope'][k] for k in ('scope_id','owner_id')):raise ValidationError('Invalid checkpoint owner')
        tables=value['tables'] if kind=='checkpoint' else value['changes']
        if set(tables) not in (set(TABLE_KEYS),set(TABLE_KEYS)-{'migration_archive'}):raise ValidationError('Checkpoint table coverage incomplete')
        for table,part in tables.items():
            if kind=='checkpoint':
                if set(part)!={'columns','rows'}:raise ValidationError('Invalid checkpoint table')
                columns=part['columns'];rows=part['rows']
                if not isinstance(columns,list) or len(set(columns))!=len(columns) or not set(TABLE_KEYS[table])|({'rowid'} if table=='migration_archive' else {'scope_id','rowid'})<=set(columns):raise ValidationError('Invalid checkpoint columns')
            else:
                if set(part)!={'columns','upserts','deleted'}:raise ValidationError('Invalid checkpoint delta')
                columns=part['columns'];rows=part['upserts']
                if not isinstance(part['deleted'],list) or any(not isinstance(k,str) for k in part['deleted']) or len(set(part['deleted']))!=len(part['deleted']):raise ValidationError('Invalid delta deletions')
            if not isinstance(rows,list):raise ValidationError('Invalid checkpoint rows')
            keys=set();positions=set()
            for row in rows:
                if not isinstance(row,dict) or set(row)!=set(columns) or (table!='migration_archive' and row['scope_id']!=value['scope']['scope_id']):raise ValidationError('Checkpoint contains an out-of-scope row')
                key=_key(table,row)
                if key in keys:raise ValidationError('Duplicate checkpoint row')
                keys.add(key)
                if type(row.get('rowid')) is not int or row['rowid']<1 or row['rowid'] in positions:raise ValidationError('Invalid or repeated storage order')
                positions.add(row['rowid'])
    except (TypeError,KeyError,ValueError) as exc:
        if isinstance(exc,ValidationError):raise
        raise ValidationError('Malformed checkpoint') from exc
    return value


_ARCHIVE_COLUMNS = ('rowid', 'table_name', 'id', 'data')


def _native_tables(tables):
    """The v1 archive slot is wire metadata, never a native SQLite table."""
    native = dict(tables)
    archive = native.pop('migration_archive', None)
    if archive is not None and (archive['rows'] or archive['columns'] != list(_ARCHIVE_COLUMNS)):
        raise ValidationError('External archive requires its original adapter')
    if any(r.get('id') == 'migration-install' for r in native['workflow_records']['rows']):
        raise ValidationError('External installation requires its original adapter')
    for row in native['sources']['rows']:
        try:
            data = json.loads(row['data'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError('Invalid checkpoint source') from exc
        if not isinstance(data, dict) or data.get('migration_original'):
            raise ValidationError('Invalid or external checkpoint source')
    return native


def capture(store,scope):
    """One consistent read snapshot, including holds, task receipts and tombstones."""
    with store._lock:
        own=not store._db.in_transaction
        if own:store._db.execute('BEGIN')
        try:
            info=dict(store._scope(scope));tables={}
            for table,keys in TABLE_KEYS.items():
                if table=='migration_archive':
                    from .workflow import read
                    columns=list(_ARCHIVE_COLUMNS);rows=[]
                    if read(store,scope,'migration-install') and store._db.execute("SELECT 1 FROM sqlite_master WHERE name='migration_archive'").fetchone():
                        rows=[dict(r) for r in store._db.execute('SELECT rowid,* FROM migration_archive')]
                    rows.sort(key=lambda r:_key(table,r));tables[table]=dict(columns=columns,rows=rows)
                    continue
                columns=['rowid']+[r['name'] for r in store._db.execute('PRAGMA table_info('+table+')')]
                rows=[dict(r) for r in store._db.execute('SELECT rowid,* FROM '+table+' WHERE scope_id=?',(scope,))]
                rows.sort(key=lambda r:_key(table,r));tables[table]=dict(columns=columns,rows=rows)
            result=_seal(dict(format='companion-memory-checkpoint',version=1,scope=info,tables=tables))
            if own:store._db.execute('COMMIT')
            return result
        except Exception:
            if own:store._db.execute('ROLLBACK')
            raise


def head(checkpoint):
    """A head is integrity/version metadata; its trust comes from the host."""
    value=_checked(checkpoint,'checkpoint')
    return dict(value['scope'],digest=value['digest'])


def delta(store,scope,parent):
    parent=_checked(parent,'checkpoint');current=capture(store,scope)
    if (current['scope']['scope_id']!=parent['scope']['scope_id'] or current['scope']['owner_id']!=parent['scope']['owner_id']
        or current['scope']['revision']<parent['scope']['revision']):raise RevisionConflict('Checkpoint lineage mismatch')
    if set(parent['tables'])!=set(current['tables']):raise ValidationError('Schema changed; make a new base checkpoint')
    changes={}
    for table in parent['tables']:
        old=parent['tables'][table];new=current['tables'][table]
        if old['columns']!=new['columns']:raise ValidationError('Schema changed; make a new base checkpoint')
        prior={_key(table,r):r for r in old['rows']};latest={_key(table,r):r for r in new['rows']}
        changes[table]=dict(columns=new['columns'],upserts=[r for k,r in latest.items() if prior.get(k)!=r],deleted=sorted(set(prior)-set(latest)))
    return _seal(dict(format='companion-memory-delta',version=1,scope=current['scope'],
        parent_digest=parent['digest'],target_digest=current['digest'],changes=changes))


def apply(parent,change):
    """Apply deletions and replacements in memory before materializing a store."""
    parent=_checked(parent,'checkpoint');change=_checked(change,'delta')
    if (change['parent_digest']!=parent['digest'] or any(change['scope'][k]!=parent['scope'][k] for k in ('scope_id','owner_id'))
        or change['scope']['revision']<parent['scope']['revision']):raise RevisionConflict('Missing, reordered or foreign recovery delta')
    if set(parent['tables'])!=set(change['changes']):raise ValidationError('Recovery table coverage mismatch')
    tables={}
    for table in parent['tables']:
        old=parent['tables'][table];part=change['changes'][table]
        if old['columns']!=part['columns']:raise ValidationError('Recovery schema mismatch')
        rows={_key(table,r):deepcopy(r) for r in old['rows']}
        if any(k not in rows for k in part['deleted']):raise ValidationError('Recovery deletion missing from parent')
        for key in part['deleted']:del rows[key]
        for row in part['upserts']:rows[_key(table,row)]=deepcopy(row)
        tables[table]=dict(columns=old['columns'],rows=[rows[k] for k in sorted(rows)])
    result=_seal(dict(format='companion-memory-checkpoint',version=1,scope=deepcopy(change['scope']),tables=tables))
    if result['digest']!=change['target_digest']:raise ValidationError('Recovered checkpoint does not match target')
    return _checked(result,'checkpoint')


def restore(empty_store,checkpoint,*,expected_head):
    """Restore the exact host-approved head; stale bases cannot revive old facts."""
    value=_checked(checkpoint,'checkpoint')
    if head(value)!=expected_head:raise RevisionConflict('Latest recovery head required; missing correction/deletion deltas')
    native = _native_tables(value['tables'])
    with empty_store._lock:
        empty_store._db.execute('BEGIN IMMEDIATE')
        try:
            if empty_store._db.execute("SELECT 1 FROM sqlite_master WHERE lower(name)='migration_archive'").fetchone():
                raise ValidationError('Restore requires a native store')
            if any(empty_store._db.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone() for table in ('scopes',*native)):
                raise ValidationError('Restore requires an empty isolated store')
            for table,part in native.items():
                columns=['rowid']+[r['name'] for r in empty_store._db.execute('PRAGMA table_info('+table+')')]
                if part['columns']!=columns:raise ValidationError('Checkpoint schema does not match this backend')
            info=value['scope']
            empty_store._db.execute('INSERT INTO scopes VALUES (?,?,?)',(info['scope_id'],info['owner_id'],info['revision']))
            for table,part in native.items():
                columns=part['columns']
                # Table and column names are checked against the local schema,
                # never accepted as arbitrary SQL from backup contents.
                sql='INSERT INTO '+table+' ('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')'
                empty_store._db.executemany(sql,([r[k] for k in columns] for r in part['rows']))
            if empty_store._db.execute('PRAGMA foreign_key_check').fetchone():raise ValidationError('Recovery foreign-key check failed')
            recovered=capture(empty_store,info['scope_id'])
            if 'migration_archive' not in value['tables']:
                recovered['tables'].pop('migration_archive');recovered=_seal({k:v for k,v in recovered.items() if k!='digest'})
            if recovered['digest']!=value['digest']:
                raise ValidationError('Restored storage differs from the approved checkpoint')
            # Reverse exposure handles are derived, not recovery authority.
            from .provenance import index_record,finish
            for row in empty_store._db.execute("SELECT id,kind,data FROM workflow_records WHERE scope_id=? AND kind IN ('reflection','recap_item')",(info['scope_id'],)).fetchall():
                index_record(empty_store,info['scope_id'],row['id'],row['kind'],json.loads(row['data']))
            finish(empty_store)
            empty_store._db.execute('DELETE FROM knowledge_dirty')
            empty_store._db.execute('COMMIT')
        except Exception:
            empty_store._db.execute('ROLLBACK');raise
    return dict(scope_id=info['scope_id'],revision=info['revision'],head=head(value),
        status='restored_offline',worker_started=False,model_calls=0)

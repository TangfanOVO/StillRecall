"""Restartable, deterministic library sweeps. No model or semantic rewriting.

Each page reuses the existing source/version/archival gates. Membership is a
persistent ID ledger, not an OFFSET into a changing collection. Cross-page
relations remain references to canonical records, never page-local winners.
"""
from hashlib import sha256
import json
import re
import uuid

from . import workflow
from .maintenance import normalize_policy, plan_maintenance, _projection
from .retrieval import _slot
from .store import RevisionConflict, ValidationError, ScopeError, _dump, _time

PAGE_SIZE = 32


def _hash(value):
    return sha256(_dump(value).encode()).hexdigest()


def _entry(store, scope, claim):
    level = store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?', (scope,claim['id'])).fetchone()
    revision = claim.get('revises') or {}
    slot = _slot(claim)
    duplicate = None
    if claim['status'] == 'candidate':
        duplicate = _hash({k:claim.get(k) for k in ('kind','assertion','payload','source_refs','basis','domain',
            'valid_from','valid_until','expires_at','dependencies','archived','no_proactive')})
    return (_hash([claim,level[0] if level else None]), _hash(slot) if slot else None, duplicate,
            revision.get('claim_id'),revision.get('mode'))


def _sync(store, scope, sweep):
    """Caller holds a transaction. Stream records; do not build one huge view.

    ponytail: one local scan per page for change detection. A write-side dirty
    index is the upgrade if measured very-large-library CPU warrants it.
    """
    sid = sweep['id']
    erased_pages = {r[0] for r in store._db.execute("SELECT id FROM review_runs WHERE scope_id=? AND json_extract(data,'$.kind')='maintenance' AND json_extract(data,'$.status') IN ('deleted','stale','verification_error')",(scope,))}
    for row in store._db.execute('SELECT data FROM claims WHERE scope_id=? ORDER BY id',(scope,)):
        claim=json.loads(row[0]);cid=claim['id']
        if claim['status']=='deleted':
            store._db.execute('DELETE FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND claim_id=?',(scope,sid,cid))
            continue
        digest,slot,duplicate,previous,mode=_entry(store,scope,claim)
        prior=store._db.execute('SELECT digest,status,page_id FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND claim_id=?', (scope,sid,cid)).fetchone()
        if not prior or prior['digest'] != digest or prior['page_id'] in erased_pages:
            store._db.execute('INSERT OR REPLACE INTO maintenance_members VALUES (?,?,?,?,?,?,?,?,?,?)',
                (scope,sid,cid,digest,'pending',None,slot,duplicate,previous,mode))
    counts={r[0]:r[1] for r in store._db.execute('SELECT status,count(*) FROM maintenance_members WHERE scope_id=? AND sweep_id=? GROUP BY status',(scope,sid))}
    sweep.update(total=sum(counts.values()),processed=counts.get('done',0),pending=counts.get('pending',0),blocked=counts.get('blocked',0))


def needs_paging(store, scope):
    with store._lock:
        row=store._db.execute("SELECT count(*),coalesce(sum(length(data)),0) FROM claims WHERE scope_id=? AND json_extract(data,'$.status')!='deleted'",(scope,)).fetchone()
        return row[0]>128 or row[1]>24000


def latest(store, scope):
    sweeps=workflow.records(store,scope,'maintenance_sweep')
    return sweeps[-1] if sweeps else None


def coverage_current(store,scope,sweep):
    if sweep['status']!='completed':return False
    count=0
    for row in store._db.execute("SELECT data FROM claims WHERE scope_id=? AND json_extract(data,'$.status')!='deleted'",(scope,)):
        claim=json.loads(row[0]);count+=1
        member=store._db.execute('SELECT digest,status,page_id FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND claim_id=?',(scope,sweep['id'],claim['id'])).fetchone()
        if not member or member['status']!='done' or _entry(store,scope,claim)[0]!=member['digest']:return False
        saved=store._db.execute("SELECT json_extract(data,'$.status') FROM review_runs WHERE scope_id=? AND id=?",(scope,member['page_id'])).fetchone()
        if not saved or saved[0] not in {'ready','decided'}:return False
    return count==sweep['total']


def advance(store, scope, *, now, policy, expected_revision, run_id=None, attention_user_id=None, page_size=PAGE_SIZE):
    """At most one bounded page per call; restart resumes the same active page."""
    now,policy=_time(now,'now'),normalize_policy(policy)
    if run_id is not None and (not isinstance(run_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',run_id)):
        raise ValidationError('Invalid maintenance sweep ID')
    if type(page_size) is not int or not 1<=page_size<=64:
        raise ValidationError('Page size must be 1..64')
    with store._lock:
        store.assert_revision(scope,expected_revision)
        if not policy['enabled']:
            return {'executed':False,'completed':False,'status':'disabled','run':None}
        sweep=latest(store,scope)
        if not sweep or sweep['status']!='processing' or sweep['policy']!=policy or sweep.get('attention_user_id')!=attention_user_id:
            key=run_id or 'sweep-'+uuid.uuid4().hex
            if workflow.read(store,scope,key):
                raise ValidationError('Sweep ID is already used')
            if sweep and sweep['status']=='processing':
                with store._transaction(scope):
                    sweep['status']='superseded'
                    workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
            sweep=dict(id=key,kind='maintenance_sweep',status='processing',started_at=now,policy=policy,
                       attention_user_id=attention_user_id,page_ids=[],active_page=None,page_size=page_size,
                       source_versions={},claim_versions={},generation_called=False)
        with store._transaction(scope):
            _sync(store,scope,sweep)
            workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
        active=sweep.get('active_page')
        if not active:
            rows=store._db.execute("SELECT claim_id FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND status='pending' ORDER BY claim_id LIMIT ?",(scope,sweep['id'],page_size)).fetchall()
            ids=[r[0] for r in rows]
            if ids:
                active={'id':'page-'+uuid.uuid4().hex,'claim_ids':ids}
                sweep['active_page']=active
                with store._transaction(scope):workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
        page=None
        if active:
            try:
                page=store.get_review_run(scope,active['id'])
            except ScopeError:pass
            if page and page['status'] in {'deleted','stale','verification_error'}:
                sweep['active_page']=None
                with store._transaction(scope):workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
                return {'executed':False,'completed':False,'status':'page_invalidated','sweep':sweep,'run':None}
            if page is None:
                ids=active['claim_ids']
                while ids:
                    try:
                        plan=plan_maintenance(store,scope,now=sweep['started_at'],policy=policy,
                            attention_user_id=attention_user_id,claim_ids=ids)
                        plan['input'].update(sweep_id=sweep['id'],archive_plan=plan['proposals'])
                        if len(_dump(plan['input']))>65536:
                            raise ValidationError('maintenance_capacity_exceeded: page projection')
                        break
                    except ValidationError as exc:
                        if isinstance(exc,RevisionConflict) or 'capacity_exceeded' not in str(exc):raise
                        if len(ids)>1:
                            ids=ids[:max(1,len(ids)//2)]
                            continue
                        # One unbounded imported quotation cannot stall every
                        # other record. Mark it explicitly incomplete, not done.
                        with store._transaction(scope):
                            store._db.execute("UPDATE maintenance_members SET status='blocked' WHERE scope_id=? AND sweep_id=? AND claim_id=?",(scope,sweep['id'],ids[0]))
                        ids=[]
                active['claim_ids']=ids
                if ids:
                    page,_=store.begin_review_run(scope,active['id'],'maintenance',plan['input'],ids,store.revision(scope))
            if page:
                if page['status']=='processing':
                    try:
                        for cid,c in page['claims'].items():
                            if store.get_claim(scope,cid)!=c:raise RevisionConflict('Interrupted page changed')
                        workflow.live_sources(store,scope,page['source_versions'])
                        store.finish_review_run(scope,page['run_id'],page['attempt'],page['input']['archive_plan'],
                            {'planner':'deterministic_paged','generation_called':False,'projection_complete':False},store.revision(scope))
                    except RevisionConflict:
                        store.fail_review_run(scope,page['run_id'],page['attempt'],'stale',{'reason':'interrupted_page_changed'})
                        sweep['active_page']=None
                        with store._transaction(scope):workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
                        return {'executed':False,'completed':False,'status':'page_invalidated','sweep':sweep,'run':None}
                page=store.get_review_run(scope,page['run_id'])
                try:
                    if page['proposals']:
                        store.apply_maintenance_run(scope,page['run_id'],expected_revision=store.revision(scope))
                    page=store.get_review_run(scope,page['run_id'])
                    store.assert_review_run_current(scope,page['run_id'])
                except (RevisionConflict, ValidationError):
                    with store._transaction(scope):
                        current=store._required_review_run(scope,page['run_id'])
                        if current['status']!='deleted':
                            current['status']='stale'
                            store._write_review_run(current)
                        sweep['active_page']=None
                        workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
                    return {'executed':False,'completed':False,'status':'page_invalidated','sweep':sweep,'run':None}
                with store._transaction(scope):
                    for cid in page['claims']:
                        claim=store.get_claim(scope,cid)
                        digest,slot,duplicate,previous,mode=_entry(store,scope,claim)
                        store._db.execute('INSERT OR REPLACE INTO maintenance_members VALUES (?,?,?,?,?,?,?,?,?,?)',
                            (scope,sweep['id'],cid,digest,'done',page['run_id'],slot,duplicate,previous,mode))
                    if page['run_id'] not in sweep['page_ids']:sweep['page_ids'].append(page['run_id'])
            sweep['active_page']=None
        with store._transaction(scope):
            _sync(store,scope,sweep)
            if not sweep['pending']:
                sweep.update(status='partial' if sweep['blocked'] else 'completed',completed_at=now)
            workflow.write(store,scope,sweep['id'],'maintenance_sweep',sweep)
        return {'executed':page is not None,'completed':sweep['status']=='completed','status':sweep['status'],'sweep':sweep,'run':page}


def view(store,scope,*,sweep_id=None,page_index=-1,now):
    """Read one page and cross-page links, never present a partial timeline as whole."""
    now=_time(now,'now')
    with store._lock:
        sweep=workflow.read(store,scope,sweep_id) if sweep_id else latest(store,scope)
        if not sweep or sweep.get('kind')!='maintenance_sweep':raise ValidationError('Unknown maintenance sweep')
        sweep={**sweep,'library_snapshot_current':coverage_current(store,scope,sweep)}
        pages=sweep['page_ids']
        if type(page_index) is not int or not pages or not -len(pages)<=page_index<len(pages):
            return {'run':None,'current':False,'projection':None,'pagination':{**sweep,'page_count':len(pages)}}
        index=page_index%len(pages)
        run=store.get_review_run(scope,pages[index])
        try:
            store.assert_review_run_current(scope,run['run_id'])
            ids=list(run['claims'])
            plan=plan_maintenance(store,scope,now=now,policy=sweep['policy'],attention_user_id=sweep.get('attention_user_id'),claim_ids=ids)
            projection=plan['input']['projection']
            links,link_pages=[],[]
            for cid in ids:
                member=store._db.execute('SELECT * FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND claim_id=?',(scope,sweep['id'],cid)).fetchone()
                if not member:raise RevisionConflict('Page membership changed')
                for kind,column in (('same_slot','slot_key'),('same_source_duplicate_candidate','duplicate_key')):
                    if not member[column]:continue
                    # ID-only links are paged separately if a topic has many
                    # records; no assertion about a winner/latest is inferred.
                    related=relations(store,scope,sweep['id'],cid,kind=kind,limit=16)
                    links.extend(related['items'])
                    if related['has_more'] or not related['current']:
                        link_pages.append({'claim_id':cid,'kind':kind,**{k:related[k] for k in ('has_more','next_after','current')}})
                claim=store.get_claim(scope,cid)
                previous=(claim.get('revises') or {}).get('claim_id')
                old=store.get_claim(scope,previous) if previous else None
                if old and old.get('superseded_by')==cid:
                    links.append({'kind':claim['revises']['mode'],'from_claim_id':previous,'to_claim_id':cid})
                successor=claim.get('superseded_by')
                new=store.get_claim(scope,successor) if successor else None
                if new and (new.get('revises') or {}).get('claim_id')==cid:
                    links.append({'kind':new['revises']['mode'],'from_claim_id':cid,'to_claim_id':successor})
            for card in projection['stance_cards']:
                card['latest_recorded_claim_ids']=[]
                card['latest_order_basis']='not_selected_from_partial_page'
                card['page_fragment']=True
            projection.update(complete=False,cross_page_links=links,cross_page_link_pages=link_pages,checked_at=now)
            return {'run':run,'current':True,'stale_reason':None,'projection':projection,
                    'pagination':{**sweep,'page_index':index,'page_count':len(pages)}}
        except RevisionConflict as exc:
            return {'run':run,'current':False,'stale_reason':str(exc),'projection':None,
                    'pagination':{**sweep,'page_index':index,'page_count':len(pages)}}


def relations(store,scope,sweep_id,claim_id,*,kind='same_slot',after='',limit=32):
    """Bounded stable-ID pages of cross-page pointers, with current digest checks."""
    columns={'same_slot':'slot_key','same_source_duplicate_candidate':'duplicate_key'}
    if kind not in columns or type(limit) is not int or not 1<=limit<=64 or not isinstance(after,str):
        raise ValidationError('Invalid relation page')
    with store._lock:
        store._scope(scope)
        member=store._db.execute('SELECT * FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND claim_id=?',(scope,sweep_id,claim_id)).fetchone()
        if not member:raise ValidationError('Unknown scoped relation member')
        claim=store.get_claim(scope,claim_id)
        current=bool(claim and claim['status']!='deleted' and _entry(store,scope,claim)[0]==member['digest'])
        column=columns[kind]
        rows=store._db.execute(f'SELECT claim_id,page_id,digest FROM maintenance_members WHERE scope_id=? AND sweep_id=? AND {column}=? AND claim_id!=? AND claim_id>? ORDER BY claim_id LIMIT ?',
            (scope,sweep_id,member[column],claim_id,after,limit+1)).fetchall() if current and member[column] else []
        items=[]
        for row in rows[:limit]:
            peer=store.get_claim(scope,row['claim_id'])
            if not peer or peer['status']=='deleted' or _entry(store,scope,peer)[0]!=row['digest']:
                current=False
                continue
            items.append({'kind':kind,'from_claim_id':claim_id,'to_claim_id':row['claim_id'],'page_id':row['page_id']})
        return {'items':items,'current':current,'has_more':len(rows)>limit,
                'next_after':rows[limit-1]['claim_id'] if len(rows)>limit else None}

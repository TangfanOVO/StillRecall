"""Shared, bounded fact/note indexing. Cached vectors are never permissions.

Receipts count embed-method attempts, not HTTP requests or tokens. A process
loss leaves an uncertain receipt and a lease; recovery never calls it free.
"""
from copy import deepcopy
from hashlib import sha256
from itertools import zip_longest
import math
import json
import time
from uuid import uuid4
from . import workflow
from .store import ValidationError, RevisionConflict, _dump

MAX_ATTEMPTS=3
LEASE_SECONDS=180
CHAR_BUDGET=24000


def vector(value,dimensions=None):
    if (not isinstance(value,(list,tuple)) or not 1<=len(value)<=32768
            or dimensions is not None and len(value)!=dimensions
            or any(type(v) not in (int,float) or not math.isfinite(v) for v in value)):
        raise ValidationError('Invalid embedding shape or values')
    norm=math.hypot(*value)
    if not norm or not math.isfinite(norm):raise ValidationError('Invalid embedding direction')
    return list(value)


def _key(kind,*parts):return kind+':'+sha256(_dump(parts).encode()).hexdigest()


def note_text(row):
    # Priority proofs, quiet/archive modes and later usage are not note content.
    return row['note_kind']+'\n'+row['text']


def note_digest(row):
    return sha256(_dump([row[k] for k in ('id','author_id','user_id','about_id','note_kind','text','source_versions')]).encode()).hexdigest()


def source_view(store,scope,sid,*,_projection=None):
    """Index only the current quotation view, never the extraction-only view."""
    from .recaps import generation_source
    from .freshness import source_policy_digest
    source=store.get_source(scope,sid)
    if (not source or source.get('status')!='active' or source.get('domain')!='reality'
            or source.get('origin')!='message' or source.get('role') not in {'user','assistant'}
            or not source.get('index_allowed',True) or not source.get('raw_index_allowed',True)):return None
    view=generation_source(store,scope,sid,_projection=_projection)
    if not view:return None
    return dict(view,index_policy_digest=source_policy_digest(store,scope,[sid],
        _claims=_projection['by_source'].get(sid,[]) if _projection is not None else None))


def source_digest(view):return sha256(_dump(view).encode()).hexdigest()


def source_embedding(store,scope,view,model_id):
    cache=workflow.read(store,scope,_key('source-vector',view['id'],model_id))
    if not cache or cache.get('status')!='indexed' or cache.get('content_digest')!=source_digest(view):return None
    return cache


def _source_view_from_canonical(store,scope,source,projection,*,_canonical_history=None):
    """Only source_views owns this just-read record and its enclosing stamp."""
    from .recaps import _generation_source
    from .freshness import _source_policy_digest
    if (not source or source.get('status')!='active' or source.get('domain')!='reality'
            or source.get('origin')!='message' or source.get('role') not in {'user','assistant'}
            or not source.get('index_allowed',True) or not source.get('raw_index_allowed',True)):return None
    view=_generation_source(store,scope,source,set(),projection,_canonical_history=_canonical_history)
    if not view:return None
    sid=source['id']
    return dict(view,index_policy_digest=_source_policy_digest(store,scope,{sid},((sid,source),),
        _claims=projection['by_source'].get(sid,[])))


def source_views(store,scope,*,source_ids=None):
    # Optional local navigation handles narrow projection, never its controls.
    # Indexing callers omit them and still visit the full allowed catalogue.
    result=[]
    from .recaps import projection_context
    from . import read_phase,eligibility_cache as ec,provenance
    with store._lock:
        phase=read_phase._phase.get();points=stamp=None
        if (ec._ordinary(store,scope) and not provenance._projecting_state.get()
                and phase.get(('eligibility-database',id(store)))==ec._version(store)):
            points=ec._direct_boundaries(store,scope)
            window=ec._window(points)
            if window is not None:stamp=(ec._version(store),window,read_phase.epoch())
        projection=projection_context(store,scope,_borrow=True)
        from .selection_inputs import source_rows
        preload=source_ids if isinstance(source_ids,(set,frozenset,list,tuple)) else None
        plain=source_rows(store,scope,source_ids=preload) if stamp is not None else {}
        for row in store._db.execute('SELECT id FROM sources WHERE scope_id=? ORDER BY rowid',(scope,)):
            if source_ids is not None and row['id'] not in source_ids:continue
            if row['id'] in plain:
                view=_source_view_from_canonical(store,scope,json.loads(plain[row['id']]),projection)
                if view:result.append(view)
                continue
            indexed=provenance.canonical_history(store,scope,row['id'],_for_index=True) if stamp is not None else None
            if indexed is not None:
                view=_source_view_from_canonical(store,scope,indexed[0],projection,_canonical_history=indexed[1])
            elif stamp is not None:
                view=_source_view_from_canonical(store,scope,store.get_source(scope,row['id']),projection)
            else:view=source_view(store,scope,row['id'],_projection=projection)
            if view:result.append(view)
        if stamp is not None and (read_phase._phase.get() is not phase or not ec._ordinary(store,scope)
                or provenance._projecting_state.get()
                or stamp!=(ec._version(store),ec._window(points),read_phase.epoch())):
            raise RevisionConflict('Source projection changed within its synchronous read')
    return result


def note_embedding(store,scope,row,model_id):
    from .reflections import available
    with store._lock:
        current=workflow.read(store,scope,row['id'])
        if not current or current.get('kind')!='reflection' or not available(store,scope,current,proactive=False):return None
        if note_digest(current)!=note_digest(row):return None
        cache=workflow.read(store,scope,_key('note-vector',row['id'],model_id))
        if not cache or cache.get('status')!='indexed' or cache['content_digest']!=note_digest(current):return None
        return cache


def query_vector(store,scope,model,message,*,metrics=None):
    """One read-only query call, including private conversations."""
    model_id,dimensions=_model(model)
    family=workflow.read(store,scope,_key('embedding-family',model_id))
    if family and dimensions is not None and dimensions!=family['dimensions']:raise ValidationError('Embedding model dimensions changed')
    if metrics is not None:metrics['embedding_calls']+=1
    from .read_phase import suspended
    with suspended():result=model.embed([message])
    if not isinstance(result,(list,tuple)) or len(result)!=1:raise ValidationError('Query embedding count mismatch')
    return vector(result[0],family['dimensions'] if family else dimensions),model_id


def _model(model):
    mid=getattr(model,'model_id',None);dims=getattr(model,'dimensions',None)
    if not isinstance(mid,str) or not 1<=len(mid)<=256:raise ValidationError('Invalid embedding model ID')
    if dims is not None and (type(dims) is not int or not 1<=dims<=32768):raise ValidationError('Invalid embedding dimensions')
    return mid,dims


def claim_views(store,scope,claims=None,*,_candidate_ids=None):
    """Reuse the reply material boundary; publication alone grants no quotation."""
    from . import retrieval,causal_links
    from .eligibility_cache import readonly
    from .admission import View
    if isinstance(claims,View):

        # 资格与来源限制照原公式；按池顺序，跟原来跳过非候选一样。
        eligible=claims
        rows=(claims.within(_candidate_ids) if _candidate_ids is not None else claims.full()).values()
    else:
        eligible={c['id']:c for c in (readonly(store,scope,proactive=False) if claims is None else claims)}
        rows=eligible.values()
    restricted=causal_links.source_restrictions(store,scope,eligible)
    result={}
    for c in rows:
        # Navigation limits projections, never the controls behind a result.
        # Index maintenance omits this argument and retains the full catalogue.
        if _candidate_ids is not None and c['id'] not in _candidate_ids:continue
        if not _can_index(store,scope,c):continue
        sources=retrieval._claim_sources(store,scope,c,restricted=restricted,eligible=eligible)
        if not sources:continue
        display=retrieval._display_claim(c,store=store,scope=scope,eligible=eligible,sources=sources)
        text=display['assertion']+'\n'+_dump(display['payload'])
        digest=sha256(_dump([c['id'],c['version'],text]).encode()).hexdigest()
        result[c['id']]={**deepcopy(c),'_index_text':text,'_index_digest':digest}
    return result


def claim_embedding(store,scope,view,model_id):
    cached=store.get_embedding(scope,view['id'],model_id)
    if not cached:return None
    receipt=workflow.read(store,scope,_key('claim-vector',view['id'],model_id))
    if not receipt:
        # Unchanged legacy full-text vectors remain usable. A reduced view
        # must be re-embedded; a raw vector cannot certify hidden fields.
        raw=view['assertion']+'\n'+_dump(view['payload'])
        return cached if view['_index_text']==raw else None
    if (receipt.get('status')=='indexed' and receipt.get('content_digest')==view['_index_digest']
        and receipt.get('vector_digest')==sha256(_dump(cached['vector']).encode()).hexdigest()):return cached
    return None


def _record_claim_embedding(store,scope,view,model_id,value):
    """Caller owns the transaction and has rechecked the current projection."""
    store._set_embedding(scope,view['id'],model_id,value,view['version'])
    key=_key('claim-vector',view['id'],model_id)
    row=dict(id=key,kind='claim_embedding',status='indexed',claim_id=view['id'],model_id=model_id,
        content_digest=view['_index_digest'],vector_digest=sha256(_dump(value).encode()).hexdigest(),
        claim_versions={view['id']:view['version']},
        source_versions={r['source_id']:store.get_source(scope,r['source_id'])['version'] for r in view['source_refs']})
    workflow.write(store,scope,key,'claim_embedding',row)


def _item(kind,row,model_id):
    digest=source_digest(row) if kind=='source' else note_digest(row) if kind=='note' else row['_index_digest']
    return dict(id=_key('embedding-task',kind,row['id'],model_id,digest),item_kind=kind,item_id=row['id'],model_id=model_id,
        content_digest=digest,source_versions=({row['id']:row['version']} if kind=='source' else deepcopy(row['source_versions']) if kind=='note' else {}),
        claim_versions={row['id']:row['version']} if kind=='claim' else {})


def _can_index(store,scope,row):
    ids=set(row.get('source_versions',{}))|{r['source_id'] for r in row.get('source_refs',[])}
    seen=set()
    while ids-seen:
        sid=next(iter(ids-seen));seen.add(sid);source=store.get_source(scope,sid)
        if not source or not source.get('index_allowed',True):return False
        ids.update(source.get('source_versions',{}))
    return True


def _pending(store,scope,model_id,first='note',include_sources=False):
    from .reflections import available
    claims=[('claim',c) for c in claim_views(store,scope).values() if claim_embedding(store,scope,c,model_id) is None]
    notes=[('note',r) for r in workflow.records(store,scope,'reflection')
           if available(store,scope,r,proactive=False) and _can_index(store,scope,r) and note_embedding(store,scope,r,model_id) is None]
    # Both kinds get a slot even with a continuously growing fact backlog.
    queues=[notes,claims] if first=='note' else [claims,notes]
    if include_sources:
        views={s['id']:s for s in source_views(store,scope)}
        # Only materialize vector payloads that need invalidation. This is
        # scoped to the current transaction, including another writer's changes.
        metadata=store._db.execute(
            "SELECT id,json_extract(data,'$.source_id'),json_extract(data,'$.content_digest') "
            "FROM workflow_records WHERE scope_id=? AND kind='source_embedding' "
            "AND json_extract(data,'$.status')='indexed' AND json_extract(data,'$.model_id')=?",
            (scope,model_id)).fetchall()
        have=set()
        for key,sid,stamp in metadata:
            view=views.get(sid)
            if view and source_digest(view)==stamp:
                if key==_key('source-vector',sid,model_id):have.add(sid)
            else:
                cache=workflow.read(store,scope,key)
                cache.update(status='stale');cache.pop('vector',None)
                workflow.write(store,scope,key,'source_embedding',cache)
        sources=[('source',s) for s in views.values() if s['id'] not in have]
        queues=([sources]+queues) if first=='source' else queues+[sources]
    return [item for pair in zip_longest(*queues) for item in pair if item]


def run_once(store,scope,factory,*,now=None,limit=32,include_sources=False):
    if type(limit) is not int or not 1<=limit<=32:raise ValidationError('Invalid embedding batch limit')
    now=time.time() if now is None else now
    model=factory();mid,dimensions=_model(model);selected=[];size=0
    with store._transaction(scope):
        family=workflow.read(store,scope,_key('embedding-family',mid))
        if family:
            if dimensions is not None and dimensions!=family['dimensions']:raise ValidationError('Embedding model dimensions changed')
            dimensions=family['dimensions']
        # Recover the state as well as the lease. In particular, a process loss
        # on attempt three must expose an explicit retryable exhaustion state.
        for task in workflow.records_in_states(store,scope,'embedding_task',('running',)):
            if task.get('model_id')==mid and task.get('status')=='running' and task.get('lease_until',0)<=now:
                task.update(status='exhausted' if task['attempts']>=MAX_ATTEMPTS else 'error',
                    error_type='LeaseExpired',next_attempt_at=now)
                workflow.write(store,scope,task['id'],'embedding_task',task)
        schedule_key=_key('embedding-schedule',mid)
        first=(workflow.read(store,scope,schedule_key) or {}).get('first','note')
        for kind,row in _pending(store,scope,mid,first,include_sources):
            from . import attention_policy
            if (attention_policy.sources_withheld(store,scope,[row['id']]) if kind=='source'
                    else attention_policy.outbound_blocked(store,scope,row)):
                continue
            task=_item(kind,row,mid);old=workflow.read(store,scope,task['id']) or {}
            if old.get('status')=='running' and old.get('lease_until',0)>now:continue
            if old.get('attempts',0)>=MAX_ATTEMPTS or old.get('status') in ('oversized','deleted'):continue
            if old.get('next_attempt_at',0)>now:continue
            text=(row['role']+' '+row['speaker_id']+'\n'+row['text']) if kind=='source' else note_text(row) if kind=='note' else row['_index_text']
            if len(text)>20000:
                workflow.write(store,scope,task['id'],'embedding_task',dict(task,status='oversized',attempts=old.get('attempts',0)))
                continue
            if len(selected)>=limit or size+len(text)>CHAR_BUDGET:continue
            task.update(status='running',attempts=old.get('attempts',0)+1,lease_until=now+LEASE_SECONDS)
            selected.append((task,text));size+=len(text)
        if not selected:return dict(status='idle',calls=0,indexed=0,error_type=None)
        order=['note','claim','source'] if include_sources else ['note','claim']
        workflow.write(store,scope,schedule_key,'embedding_schedule',dict(first=order[(order.index(selected[0][0]['item_kind'])+1)%len(order)]))
        bid='embedding-call:'+uuid4().hex
        for task,_ in selected:
            task['batch_id']=bid;workflow.write(store,scope,task['id'],'embedding_task',task)
        receipt=dict(id=bid,status='running',model_id=mid,item_count=len(selected),input_chars=size,
            method_calls_started=1,http_requests=None,token_usage=None,started_at=now,lease_until=now+LEASE_SECONDS,indexed=0,failed=0,stale=0)
        workflow.write(store,scope,bid,'embedding_call',receipt)
    started=time.monotonic();results=None;error=None
    try:
        results=model.embed([text for _,text in selected])
        if not isinstance(results,(list,tuple)) or len(results)!=len(selected):raise ValidationError('Embedding count mismatch')
    except Exception as exc:error=type(exc).__name__
    with store._transaction(scope):
        # Another worker may have recovered our expired lease. Never overwrite it.
        from .reflections import available
        live_claims=claim_views(store,scope)
        family=workflow.read(store,scope,_key('embedding-family',mid))
        if family:dimensions=family['dimensions']
        for index,(task,_) in enumerate(selected):
            current=workflow.read(store,scope,task['id'])
            if not current or current.get('status')!='running' or current.get('batch_id')!=bid:
                receipt['stale']+=1;continue
            row=source_view(store,scope,task['item_id']) if task['item_kind']=='source' else workflow.read(store,scope,task['item_id']) if task['item_kind']=='note' else live_claims.get(task['item_id'])
            live=bool(row and _can_index(store,scope,row) and (task['item_kind'] in {'claim','source'} or available(store,scope,row,proactive=False)))
            if not live or _item(task['item_kind'],row,mid)['content_digest']!=task['content_digest']:
                current.update(status='stale');receipt['stale']+=1
            else:
                failure=error
                try:
                    if error:raise ValidationError('Embedding batch failed')
                    v=vector(results[index],dimensions)
                    if not family:
                        dimensions=len(v);family=dict(model_id=mid,dimensions=dimensions)
                        workflow.write(store,scope,_key('embedding-family',mid),'embedding_family',dict(model_id=mid,dimensions=dimensions))
                    if task['item_kind']=='claim':_record_claim_embedding(store,scope,row,mid,v)
                    elif task['item_kind']=='source':
                        cache=dict(id=_key('source-vector',row['id'],mid),kind='source_embedding',status='indexed',source_id=row['id'],model_id=mid,
                            content_digest=task['content_digest'],vector=v,dimensions=len(v),source_versions={row['id']:row['version']})
                        workflow.write(store,scope,cache['id'],'source_embedding',cache)
                        store._bump(scope,'source_embedding',row['id'],'indexed')
                    else:
                        cache=dict(id=_key('note-vector',row['id'],mid),kind='note_embedding',status='indexed',note_id=row['id'],model_id=mid,
                            content_digest=task['content_digest'],vector=v,dimensions=len(v),source_versions=deepcopy(row['source_versions']))
                        workflow.write(store,scope,cache['id'],'note_embedding',cache)
                        store._bump(scope,'note_embedding',row['id'],'indexed')
                    current.update(status='indexed',error_type=None);receipt['indexed']+=1
                except Exception as exc:
                    failure=failure or type(exc).__name__;receipt['failed']+=1
                    current.update(status='exhausted' if current['attempts']>=MAX_ATTEMPTS else 'error',error_type=failure,
                        next_attempt_at=now+30*2**(current['attempts']-1))
            workflow.write(store,scope,task['id'],'embedding_task',current)
        receipt.update(status='completed' if not receipt['failed'] and not receipt['stale'] else 'partial',
            elapsed_seconds=round(time.monotonic()-started,6),error_type=error)
        workflow.write(store,scope,bid,'embedding_call',receipt)
    return dict(receipt,calls=1)


def retry(store,scope,task_id,*,expected_revision):
    """Explicit host retry for an exhausted input; never an endless timer loop."""
    with store._transaction(scope):
        store.assert_revision(scope,expected_revision);task=workflow.read(store,scope,task_id)
        if not task or task.get('status')!='exhausted':raise RevisionConflict('Embedding task is not exhausted')
        task.update(status='pending',attempts=0,next_attempt_at=0)
        workflow.write(store,scope,task_id,'embedding_task',task);store._bump(scope,'embedding_retry',task_id,'pending')


def state(store,scope,*,now=None):
    now=time.time() if now is None else now
    tasks=workflow.records(store,scope,'embedding_task');calls=workflow.records(store,scope,'embedding_call');counts={}
    for t in tasks:counts[t['status']]=counts.get(t['status'],0)+1
    return dict(task_counts=counts,method_calls_started=sum(c['method_calls_started'] for c in calls),
        indexed=sum(c['indexed'] for c in calls),uncertain_calls=sum(c['status']=='running' and c['lease_until']<=now for c in calls),
        http_requests=None,token_usage=None,coverage='scheduled_items_only',runner=workflow.read(store,scope,'embedding-runner'),
        recent_calls=[{k:c.get(k) for k in ('id','status','model_id','item_count','indexed','failed','stale','error_type')} for c in calls[-10:]])

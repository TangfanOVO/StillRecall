"""Allowed host baseline plus source-version gaps, across relationship windows."""
from . import workflow, recaps, ephemeral, recent_index
from .store import ValidationError, _dump, _instant


def collect(adapter,tid,*,limit=6,baseline_source_ids=None,budget=24000):
    if type(limit) is not int or limit<0 or type(budget) is not int or budget<1:
        raise ValidationError('Explicit recent-context budget required')
    row=adapter._turn(tid);store=adapter.store;scope=adapter.scope
    if row.get('storage')=='pending':
        row['recent_coverage']=dict(status='decision_pending',provided_count=0,input_characters=0,
            budget=budget,complete=True,meaning='current_turn_only_no_history_read')
        return []
    if baseline_source_ids is not None and (
            not isinstance(baseline_source_ids,(list,tuple)) or any(not isinstance(s,str) for s in baseline_source_ids)
            or len(set(baseline_source_ids))!=len(baseline_source_ids)):
        raise ValidationError('Host baseline must use unique source handles')
    recent_index.refresh(store)
    policy=row['source_context']
    channels={name for name,p in adapter.channels.items()
              if p['storage']=='persist' and p['allow_recall']}
    args=(store,scope,adapter.user_id,adapter.companion_id,channels,policy['scene'])
    def existing(**kwargs):
        return (s for s in recent_index.candidates(*args,**kwargs) if s['id']!=row.get('source_id'))
    temporary=([s for s in ephemeral.sources(adapter._private,store,scope) if s['id']!=row.get('source_id')]
               if row['storage']=='ephemeral' else [])
    gap_rows=sorted(existing(gaps=True),key=lambda s:(_instant(s['occurred_at']),s['id']))
    metadata={s['id']:s for s in [*gap_rows,*temporary]}
    gap_ids=[s['id'] for s in gap_rows]
    # The explicit host baseline and every gap are the complete source set
    # used below. A lazy unknown baseline keeps the original full projection.
    projection=(None if baseline_source_ids is None else
        recaps.projection_context(store,scope,source_ids=set(baseline_source_ids)|set(gap_ids),_borrow=True))
    by_id={};checked=set()
    def allowed(sid):
        if sid not in checked:
            checked.add(sid)
            raw=metadata.get(sid)
            view=(raw if raw and raw.get('ephemeral') else
                  recaps.generation_source(store,scope,sid,_projection=projection)) if raw else None
            if view:by_id[sid]=view
        return sid in by_id
    if baseline_source_ids is None:
        baseline=[]
        if limit:
            # Merge the small in-memory private window with the indexed
            # persistent stream, stopping as soon as enough allowed rows exist.
            from heapq import merge
            key=lambda s:(_instant(s['occurred_at']),s['id'])
            stream=merge(existing(),sorted(temporary,key=key,reverse=True),key=key,reverse=True)
            from itertools import islice
            while chunk:=tuple(islice(stream,max(16,limit))):
                metadata.update((source['id'],source) for source in chunk)
                projection=recaps.projection_context(store,scope,
                    source_ids={source['id'] for source in chunk}|set(gap_ids),_borrow=True)
                for source in chunk:
                    if allowed(source['id']):baseline.append(source['id'])
                    if len(baseline)>=limit:break
                if len(baseline)>=limit:break
            baseline.reverse()
    else:
        metadata.update((s['id'],s) for s in existing(ids=baseline_source_ids))
        baseline=[sid for sid in baseline_source_ids if allowed(sid)]
    requested_baseline=list(baseline_source_ids) if baseline_source_ids is not None else list(baseline)
    missing_baseline=[sid for sid in requested_baseline if sid not in by_id]
    baseline_set=set(baseline)
    if projection is None:projection=recaps.projection_context(store,scope,source_ids=set(gap_ids),_borrow=True)
    gaps=[sid for sid in gap_ids if allowed(sid)]
    chosen=[];size=0;omitted=[]
    # Host baseline is not silently traded for a new library window.
    for sid in baseline+[sid for sid in reversed(gaps) if sid not in baseline_set]:
        payload=workflow.source_payload(by_id[sid]);amount=len(_dump(payload))
        if size+amount>budget:omitted.append(sid);continue
        chosen.append(payload);size+=amount
    chosen.sort(key=lambda s:(_instant(s['occurred_at']),s['id']))
    from .host_memory import source_fingerprint
    for s in chosen:row['host_sources'][s['id']]=source_fingerprint(store,scope,s['id'])
    row.setdefault('recent_source_ids',set()).update(s['id'] for s in chosen)
    row['recent_coverage']=dict(relationship_scope=dict(user_id=adapter.user_id,companion_id=adapter.companion_id),
        channels=sorted(channels),scene=policy['scene'],baseline_source_ids=baseline,
        baseline_count=len(requested_baseline),requested_baseline_source_ids=requested_baseline,
        unavailable_baseline_source_ids=missing_baseline,baseline_preserved=not missing_baseline and not (baseline_set&set(omitted)),
        unprocessed_count=len(gaps),provided_source_ids=[s['id'] for s in chosen],
        provided_count=len(chosen),input_characters=size,budget=budget,
        omitted_source_ids=omitted,omitted_count=len(omitted),complete=not omitted and not missing_baseline,
        meaning='allowed_original_context_not_current_fact_approval')
    # Provider diagnostics are bounded independently of the amount of backlog.
    # Full identities remain in the local jobs and source-completion ledger.
    coverage=row['recent_coverage']
    for name in ('baseline_source_ids','requested_baseline_source_ids','unavailable_baseline_source_ids',
                 'provided_source_ids','omitted_source_ids'):
        values=coverage[name];coverage[name]=values[:24]
        coverage[name+'_count']=len(values)
    coverage['sample_limit']=24
    coverage['unprocessed_range']=(dict(first=metadata[gaps[0]]['occurred_at'],last=metadata[gaps[-1]]['occurred_at']) if gaps else None)
    return chosen

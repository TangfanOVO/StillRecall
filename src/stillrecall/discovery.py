"""Host candidate discovery. Ranking and quiet hints never grant evidence."""
from copy import deepcopy
from hashlib import sha256
import math
import re
from collections import Counter

from . import semantic_index,workflow,introductions,recaps,rerank_admission
from .retrieval import _tokens,_vector
from .freshness import source_policy_digest,source_causal_fingerprints
from .store import ValidationError,_dump


def _literal_matches(query, views, names=(), *, explicit_anchors=True, term_index=None):
    """Exact original strings only; rarity is a lookup hint, not an identity."""
    explicit={n for n in names if isinstance(n,str) and len(n)>=2 and n in query}
    explicit.update(q for q in re.findall(r'[“「『"\']([^”」』"\']{2,80})[”」』"\']',query))
    if not explicit_anchors:explicit=set()
    words=set(re.findall(r'[A-Za-z0-9_/-]{3,80}',query))
    for run in re.findall(r'[\u3400-\u9fff]+',query):
        words.update(run[i:i+n] for n in (2,3,4) for i in range(len(run)-n+1))
    words.difference_update({'最近','还有','还有吗','有吗','什么','怎么','怎样','现在','今天','昨天',
        '那天','这个','那个','一下','一些','事情','时候','记得','记得吗','知道','知道吗','我们','你们','他们'})
    if term_index is None:
        hits={v['id']:{w for w in words|explicit if w in v['text']} for v in views}
    else:
        # One allowed-view snapshot owns this index; never reuse as permission.
        hits={v['id']:set() for v in views}
        for w in words|explicit:
            if w not in term_index:term_index[w]=tuple(v['id'] for v in views if w in v['text'])
            for sid in term_index[w]:hits[sid].add(w)
    counts=Counter(w for terms in hits.values() for w in terms)
    rare=max(1,math.ceil(len(views)*.1))
    return {sid:sorted((w for w in terms if w in explicit or counts[w]<=rare),key=lambda w:(-len(w),w))[:12]
            for sid,terms in hits.items()}


def sources(store,scope,query,*,vector=None,model_id=None,limit=40,exclude=(),literal_terms=()):
    query_terms=_tokens(query);direction=_vector(vector) if vector is not None else None
    from . import local_lookup
    selected,recent=local_lookup.source_ids(store,scope,query,vector=vector,model_id=model_id,exclude=exclude)
    views=[s for s in semantic_index.source_views(store,scope,source_ids=None if selected is None else set(selected)) if s['id'] not in exclude];rows=[];indexed=0;stale=0
    literals=_literal_matches(query,views,literal_terms)
    for view in views:
        terms=_tokens(view['text']);overlap=query_terms&terms
        score=len(overlap)/max(1,len(query_terms));routes=['lexical'] if overlap else []
        if literals[view['id']]:routes.append('literal')
        cache=semantic_index.source_embedding(store,scope,view,model_id) if model_id else None
        if cache:
            indexed+=1
            if direction is not None:
                other=_vector(cache['vector'])
                if len(direction)==len(other):
                    cosine=sum(a*b for a,b in zip(direction,other))
                    if cosine>0:score+=cosine;routes.append('vector')
        elif model_id:
            previous=workflow.read(store,scope,semantic_index._key('source-vector',view['id'],model_id))
            if previous and previous.get('status') not in {'deleted'}:stale+=1
        if not routes:continue
        safe=deepcopy(view);safe.pop('index_policy_digest',None)
        rows.append(dict(id=view['id'],view=safe,score=score,matched_by=routes,matched_query_terms=sorted(overlap),literal_anchors=literals[view['id']]))
    order={sid:i for i,sid in enumerate(selected if selected is not None else [s['id'] for s in views])}
    rows.sort(key=lambda r:(-r['score'],r['id'] not in recent,order[r['id']]))
    reserved=[r for r in rows if r['literal_anchors']][:min(4,limit)]
    chosen=(reserved+[r for r in rows if r['id'] not in {x['id'] for x in reserved}])[:limit]
    return dict(items=chosen,coverage=dict(eligible=len(views),indexed=indexed,literal_reserved=len(reserved),
        missing=len(views)-indexed,stale=stale,model_id=model_id,matched=len(rows),returned=min(limit,len(rows)),
        complete=len(rows)<=limit,scope='checked_local_candidates_not_entire_memory',
        recent_searched=True,navigation_limit=local_lookup.SOURCE_LIMIT,
        index_status='not_configured' if model_id is None else 'complete' if indexed==len(views) else 'partial'))


def attach(store,scope,prepared,items):
    """Old source hits get exactly the provenance gates used by recent text."""
    p=prepared;forms=introductions._name_forms(store,scope,store.list_entities(scope),p['identity_catalog'])
    bindings=introductions.live(store,scope,temporary=p.get('temporary_mentions',()))
    for item in items:
        view=item['view'];sid=view['id'];p['source_views'][sid]=view
        p['source_versions'].update(workflow.context_source_versions(store,scope,{sid:view['version']}))
        people=set(p['source_people'].get(sid,[]))
        for start,end,name in introductions.view_name_spans(view,forms):
            bound={r['entity_id'] for r in bindings.values() if r['source_id']==sid and r['start']==start and r['end']==end}
            people.update(bound or forms[name])
        p['source_people'][sid]=sorted(people)
    p['source_policy_digest']=source_policy_digest(store,scope,p['source_versions'])
    p['source_causal_fingerprints']=source_causal_fingerprints(store,scope,p['source_versions'])


def neighbors(store,scope,source_id,*,session_id,user_id,companion_id,channel,scene):
    """Immediate host-message neighbors, never jump across an unknown boundary.

    Durable host turns define stable conversation order; their sent assistant
    message follows that user turn. Arbitrary imported rows cannot infer it.
    """
    sequence=[]
    for turn in workflow.records(store,scope,'host_turn'):
        roots=list(turn.get('source_versions',{}))
        if len(roots)!=1:continue
        for sid in (roots[0],'assistant-source:'+turn['id'].removeprefix('host:')):
            if store.get_source(scope,sid):sequence.append((sid,turn))
    positions=[i for i,(sid,_) in enumerate(sequence) if sid==source_id]
    if len(positions)!=1:return [],dict(status='unavailable_order',denied=0)
    owner=sequence[positions[0]][1];center_source=store.get_source(scope,source_id)
    if owner.get('status')!='active' or (owner.get('user_id'),owner.get('companion_id'))!=(user_id,companion_id) or (
        center_source.get('channel')!=channel or center_source.get('scene')!=scene):
        return [],dict(status='denied',denied=1)
    # Ordering belongs to the source conversation, not the querying window.
    # Keep room boundaries within that conversation; omit other windows only.
    origin_session=owner.get('session_id')
    if not origin_session:return [],dict(status='unavailable_order',denied=0)
    sequence=[entry for entry in sequence if entry[1].get('session_id')==origin_session]
    center=next(i for i,(sid,_) in enumerate(sequence) if sid==source_id);items=[];denied=0
    for index in (center-1,center+1):
        if not 0<=index<len(sequence):continue
        sid,turn=sequence[index];source=store.get_source(scope,sid)
        if (turn.get('status')!='active' or
            (turn.get('session_id'),turn.get('user_id'),turn.get('companion_id'))!=(origin_session,user_id,companion_id)
            or source.get('channel')!=channel or source.get('scene')!=scene):
            denied+=1;continue
        view=semantic_index.source_view(store,scope,sid)
        if not view:denied+=1;continue
        view.pop('index_policy_digest',None)
        items.append(dict(id=sid,view=view))
    return items,dict(status='partial' if denied and items else 'denied' if denied else 'ready',denied=denied)


def candidates(p,raw):
    rows=[]
    for cid,package in p['evidence_packages'].items():
        claim=package['claim'];match=p.get('retrieval_matches',{}).get(cid,{})
        rows.append(dict(id='claim:'+cid,kind='claim',item_id=cid,text=_dump(claim),score=match.get('score',0),
            pinned='correction_route' in match.get('matched_by',[]),background=cid in p['background_ids']))
    for item in raw['items']:
        s=item['view']
        rows.append(dict(id='source:'+s['id'],kind='source',item_id=s['id'],
            text=s['role']+' '+s['speaker_id']+'\n'+s['text'],score=item['score'],pinned=False,background=False,
            literal=bool(item.get('literal_anchors'))))
    for hook in p['quiet_hooks']:
        # No quiet value, stance or event description before the current grant.
        rows.append(dict(id='quiet:'+hook['id'],kind='quiet',item_id=hook['id'],
            text='安静记录 '+hook['kind']+' '+' '.join(hook.get('matched_query_mentions',[])+hook['matched_query_terms']),
            score=hook.get('retrieval_score',0),pinned=False,background=False))
    return rows


def rank(query,rows,*,reranker=None,cache=None,limit=12,admission_rule=None):
    """Provider protocol: rerank(query, [{id,text,kind}]) -> [{id,score}].

    Scores rank candidates, not truth. Zero/negative scores mean no relevance.
    Invalid/failed results use the visible retrieval fallback, never another call.
    """
    unique={r['id']:r for r in rows};rows=list(unique.values())
    documents=[{k:r[k] for k in ('id','kind','text')} for r in rows]
    key=sha256(_dump([query,documents,[(r['id'],r.get('literal',False)) for r in rows],getattr(reranker,'model_id',None)]).encode()).hexdigest()
    calls=0;error=None;ranked=None
    if reranker and rows:
        old=(cache or {}).get(key)
        if old is not None:ranked,error=deepcopy(old['ranked']),old['error']
        else:
            calls=1
            try:
                from .read_phase import suspended
                with suspended():result=reranker.rerank(query,deepcopy(documents))
                if not isinstance(result,list) or len(result)>len(rows):raise ValidationError('Invalid rerank result')
                seen=set();ranked=[]
                for item in result:
                    if (not isinstance(item,dict) or set(item)!={'id','score'} or item['id'] not in unique or item['id'] in seen
                            or type(item['score']) not in (int,float) or not math.isfinite(item['score'])):
                        raise ValidationError('Unbound rerank score')
                    seen.add(item['id'])
                    # Keep even zero scores until gap measurement; dropping
                    # them early changes the fifth candidate and the rule.
                    ranked.append({**unique[item['id']],'rerank_score':item['score']})
                ranked.sort(key=lambda r:(-r['rerank_score'],r['id']))
            except Exception as exc:error=type(exc).__name__;ranked=None
            if cache is not None:cache[key]=dict(ranked=deepcopy(ranked),error=error)
    valid_ranking=ranked is not None
    admission={'status':'retrieval_fallback','calibrated':False}
    if valid_ranking:
        calibrated_provider=getattr(reranker,'model_id',None)==rerank_admission.CALIBRATION['model']
        # Scores from another provider are not on the calibrated scale. Keep
        # its legacy positive-score contract visibly uncalibrated; the formal
        # Voyage adapter carries the model + task profile identifier above.
        effective_rule=admission_rule if admission_rule is not None else (
            rerank_admission.DEFAULT_RULE if calibrated_provider else {'kind':'absolute','minimum':0.0})
        ranked,admission=rerank_admission.admit(ranked,effective_rule)
        admission.update(status='applied',calibrated=(admission_rule is None and
            rerank_admission.CALIBRATION['status']=='frozen' and
            calibrated_provider))
    if ranked is None:
        ranked=sorted((r for r in rows if r['score']>0),key=lambda r:(-r['score'],r['id']))
    picked={r['id']:r for r in rows if r['pinned']}
    # Literal slots protect candidate discovery, not the final rank order.
    # With valid scores the same gate and top-N apply to every ordinary item.
    literal_pool=[] if valid_ranking else rows
    for r in sorted((r for r in literal_pool if r.get('literal')),key=lambda r:(-r['score'],r['id']))[:2]:
        if len(picked)<limit:picked[r['id']]=r
    for r in ranked:
        if len(picked)>=limit:break
        picked[r['id']]=r
    # User boundaries and the present people remain a separate background lane.
    background=[r for r in rows if r['background'] and r['id'] not in picked]
    for r in background[:12]:picked[r['id']]=r
    return list(picked.values()),dict(status='degraded' if error else 'ranked' if reranker else 'retrieval_order',
        rerank_calls=calls,error_type=error,candidate_count=len(rows),selected_count=len(picked),
        background_omitted=max(0,len(background)-12),complete=len(picked)==len(rows),ranking_is_not_truth=True,
        literal_reserved=sum(bool(r.get('literal')) for r in picked.values()),admission=admission)

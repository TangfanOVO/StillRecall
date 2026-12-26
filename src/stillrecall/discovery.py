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


def sources(store,scope,query,*,vector=None,model_id=None,limit=40,exclude=(),literal_terms=(),lookup=False):
    query_terms=_tokens(query);direction=_vector(vector) if vector is not None else None
    from . import local_lookup
    selected,recent=local_lookup.source_ids(store,scope,query,vector=vector,model_id=model_id,exclude=exclude)
    views=[s for s in semantic_index.source_views(store,scope,source_ids=None if selected is None else set(selected)) if s['id'] not in exclude];rows=[];indexed=0;stale=0
    literals=_literal_matches(query,views,literal_terms)
    missing_exact=set()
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
            if lookup and (overlap or literals[view['id']]):missing_exact.add(view['id'])
            previous=workflow.read(store,scope,semantic_index._key('source-vector',view['id'],model_id))
            if previous and previous.get('status') not in {'deleted'}:stale+=1
        if not routes:continue
        safe=deepcopy(view);safe.pop('index_policy_digest',None)
        rows.append(dict(id=view['id'],view=safe,score=score,matched_by=routes,matched_query_terms=sorted(overlap),literal_anchors=literals[view['id']]))
    order={sid:i for i,sid in enumerate(selected if selected is not None else [s['id'] for s in views])}
    rows.sort(key=lambda r:(-r['score'],r['id'] not in recent,order[r['id']]))
    reserved=[r for r in rows if r['literal_anchors']][:min(4,limit)]
    if missing_exact and indexed and limit:
        # Keep unembedded literal matches in the provider pool, not above its ranking.
        uncovered=[r for r in rows if r['id'] in missing_exact][:min(2,limit)]
        ids={r['id'] for r in uncovered}
        reserved=uncovered+[r for r in reserved if r['id'] not in ids]
    chosen=(reserved+[r for r in rows if r['id'] not in {x['id'] for x in reserved}])[:limit]
    return dict(items=chosen,coverage=dict(eligible=len(views),indexed=indexed,literal_reserved=len(reserved),
        missing=len(views)-indexed,stale=stale,model_id=model_id,matched=len(rows),returned=min(limit,len(rows)),
        complete=len(rows)<=limit,scope='checked_local_candidates_not_entire_memory',
        recent_searched=True,navigation_limit=local_lookup.SOURCE_LIMIT,
        index_status='not_configured' if model_id is None else 'complete' if indexed==len(views) else 'partial'))


def _people(store,scope,p,items):
    """Resolve mentions without attaching unoffered material to the turn."""
    forms=introductions._name_forms(store,scope,store.list_entities(scope),p['identity_catalog'])
    bindings=introductions.live(store,scope,temporary=p.get('temporary_mentions',()))
    result={}
    for item in items:
        view=item['view'];sid=item['id']
        people=set(p['source_people'].get(sid,[]))
        for start,end,name in introductions.view_name_spans(view,forms):
            bound={r['entity_id'] for r in bindings.values() if r['source_id']==sid and r['start']==start and r['end']==end}
            people.update(bound or forms[name])
        result[sid]=sorted(people)
    return result


def attach(store,scope,prepared,items):
    """Old source hits get exactly the provenance gates used by recent text."""
    p=prepared
    items=list(items)
    p['source_people'].update(_people(store,scope,p,items))
    for item in items:
        view=item['view'];sid=item['id'];p['source_views'][sid]=view
        p['source_versions'].update(workflow.context_source_versions(store,scope,{sid:view['version']}))
    p['source_policy_digest']=source_policy_digest(store,scope,p['source_versions'])
    p['source_causal_fingerprints']=source_causal_fingerprints(store,scope,p['source_versions'])


def literal_readings(store,scope,p,items,homonyms):
    """A host can flag ambiguous words, never authorize an identity.

    Only raw, independently eligible user text without bound roles qualifies.
    This annotation is not used for facts, context, write or correction grants.
    """
    if not homonyms or not items or p.get('identity_mandatory_people'):return {}
    from .selection_inputs import listed_claims
    from .identity import _normal
    from .retrieval import _claim_entities
    forms=introductions._name_forms(store,scope,store.list_entities(scope),p['identity_catalog'])
    query_names={name for a,b,name in introductions._name_spans(p['query'],forms,include_quoted=True)}
    names={_normal(x) for x in homonyms}&query_names
    blocked=set(p.get('person_link_blocked_people',[]))
    blocked.update(u['requested_entity_id'] for u in p.get('identity_updates',())
                   if u.get('requested_entity_id') and u.get('status')=='unresolved')
    participants=set(p['participants'].values())
    usable={n for n in names if len(forms[n])==1 and not forms[n]&(blocked|participants)}
    if not usable:return {}
    # A vocative can name either participant. A shared alias remains ambiguous.
    local={name for name,ids in forms.items() if len(ids)==1 and ids<=participants}
    protected={r['source_id'] for r in introductions.live(store,scope,temporary=p.get('temporary_mentions',())).values()}
    for claim in listed_claims(store,scope):
        if claim.get('payload') and _claim_entities(claim)-participants:
            protected.update(r['source_id'] for r in claim.get('source_refs',[]))
    out={}
    for item in items:
        view=item['view'];sid=item['id']
        if sid in protected or view.get('role')!='user' or view.get('ephemeral'):continue
        # A second, unrelated name or another bound role keeps the full gate.
        terms={name for _,_,name in introductions.view_name_spans(view,forms)}-local
        if not terms or not terms<=usable:continue
        ids={eid for term in terms for eid in forms[term]}
        if set(p['source_people'].get(sid,()))-participants!=ids:continue
        out[sid]=sorted(terms)
    return out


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


def rank(query,rows,*,reranker=None,cache=None,limit=12,admission_rule=None,lookup=False):
    """Provider protocol: rerank(query, [{id,text,kind}]) -> [{id,score}].

    Scores rank candidates, not truth. A directed lookup uses order alone.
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
    # Cache only provider output. An automatic search and a deliberate lookup
    # in this turn may share scores but must make distinct admission decisions.
    if lookup and rows and ranked==[]:
        ranked=None
        error='EmptyRanking'
    valid_ranking=ranked is not None
    admission={'status':'retrieval_fallback','calibrated':False}
    if lookup and valid_ranking:
        admission=dict(status='order_only',scored=len(ranked),admitted=len(ranked),calibrated=False)
    elif valid_ranking:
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


def lookup_slots(store,scope,p,ordered,raw,limit,homonyms,refs,suppressed,ranking):
    """Allocate the directed lookup budget after ranking, never grant a read.

    Keep the same quiet and suppressed hints the old top-N would offer.
    Preserve correction routes and the independent background lane. When
    choices compete, prefer usable material over a pending identity check.
    """
    from .delivery import _package_people
    from .store import RevisionConflict
    eligible={r['item_id'] for r in ordered if r['kind']=='source'}-suppressed
    items=[item for item in raw if item['id'] in eligible]
    people=_people(store,scope,p,items) if items else {}
    readings=literal_readings(store,scope,dict(p,source_people=people),items,homonyms)
    views={item['id']:item['view'] for item in items}
    status={}
    def ready(ids):
        required=frozenset(introductions.required_people(p,ids))
        if not required:return True
        if required not in status:
            handles={k:v for k,v in refs.items() if k in required} if isinstance(refs,dict) else {}
            try:introductions.authorize(store,scope,p,ids,handles)
            except RevisionConflict:raise
            except ValidationError:status[required]=False
            else:status[required]=True
        return status[required]

    take=set();background=[]
    usable=[];pending=[];seen={};counts=Counter()
    for i,r in enumerate(ordered):
        sid=r['item_id'];key=r['id']
        if r['pinned']:
            take.add(key)
        elif r['background']:
            background.append(key)
        elif r['kind']=='quiet' or (r['kind']=='source' and sid in suppressed):
            if i<limit:take.add(key)
        elif r['kind']=='claim':
            (usable if ready(_package_people(p['evidence_packages'][sid])) else pending).append(key)
        elif sid in readings or ready(people[sid]):
            # Match exact visible words only. One hook still points to exactly
            # one original, with its own date, identity, scope and permissions.
            view=views[sid]
            label=(view['role'],view['speaker_id'],view['text'],tuple(people[sid]),
                   tuple(readings.get(sid,())),view.get('channel'),view.get('scene'))
            if label not in seen:
                seen[label]=sid
                usable.append(key)
            counts[seen[label]]+=1
        else:pending.append(key)
    take.update((usable+pending)[:max(0,limit-sum(r['pinned'] for r in ordered))])
    take.update(background[:12])
    ranking['background_omitted']+=max(0,len(background)-12)
    selected=[r for r in ordered if r['id'] in take]
    ranking.update(selected_count=len(selected),complete=len(selected)==ranking['candidate_count'],
                   literal_reserved=sum(bool(r.get('literal')) for r in selected))
    return selected,{sid:n for sid,n in counts.items() if n>1 and 'source:'+sid in take}

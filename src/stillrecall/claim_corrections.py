"""Bounded correction-only lookup and source-bound claim hold receipts.

Navigation does not prove an event match. These views cannot become a normal
memory answer. Ordinary replacements still use the joint independent review.
"""
from copy import deepcopy
from hashlib import sha256
from . import workflow
from .store import ValidationError,RevisionConflict,_dump


def anchor(prepared,quote):
    from .person_links import correction_anchor
    sid=prepared.get('current_source_id');source=prepared.get('source_views',{}).get(sid)
    return bool(source and source.get('role')=='user' and source.get('speaker_id')==prepared['participants']['user_id']
        and source.get('domain')=='reality' and correction_anchor(prepared['query'],quote))


def recent(store,scope,prepared):
    from .surfacing import _delivered
    live={c['id']:c for c in store.eligible_claims(scope,proactive=True)};out=[];seen=set()
    for receipt in sorted(_delivered(store,scope),key=lambda r:(r['delivered_at'],r['id']),reverse=True)[:4]:
        for cid in receipt.get('selected_claim_ids',[]):
            c=live.get(cid)
            if c and cid not in seen and receipt.get('claim_versions',{}).get(cid)==c['version']:
                out.append(dict(claim_id=cid,version=c['version'],sent_receipt_id=receipt['id'],kind=c['kind']));seen.add(cid)
                if len(out)==6:return out
    return out


def validate(request,prepared):
    if (not isinstance(request,dict) or not {'quote'}<=set(request) or set(request)-{'quote','recent_ids','identity_refs'}
            or not anchor(prepared,request['quote'])):raise ValidationError('Correction lookup needs a current user assertion')
    ids=request.get('recent_ids',[]);offered={r['claim_id'] for r in prepared.get('recent_correction_targets',[])}
    if (not isinstance(ids,list) or len(ids)>6 or any(not isinstance(cid,str) for cid in ids)
            or len(ids)!=len(set(ids)) or not set(ids)<=offered):raise ValidationError('Correction lookup target was not actually sent')
    refs=request.get('identity_refs',{})
    if not isinstance(refs,dict) or len(refs)>8 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in refs.items()):
        raise ValidationError('Invalid correction identity references')


def lookup(store,scope,prepared,request,*,limit=6):
    from . import delivery,introductions,person_links,ephemeral,correction_views
    from .retrieval import retrieve,_claim_entities
    validate(request,prepared)
    if type(limit) is not int or not 1<=limit<=6:raise ValidationError('Correction lookup read budget exhausted')
    with store._lock:
        revision=store.revision(scope)
        packet=retrieve(store,scope,request['quote'],proactive=True,limit=24,defer_identity=True,
            query_vector=prepared.get('query_vector'),model_id=prepared.get('embedding_model_id'),person_equivalence=True)
        if packet['status']=='backend_error':raise RevisionConflict('Correction search unavailable')
        current={c['id']:c for c in store.eligible_claims(scope,proactive=True)}
        ids=list(dict.fromkeys(request.get('recent_ids',[])+[r['claim']['id'] for r in packet['items']]))
        held=correction_views.direct_hold_ids(store,scope)
        old={c['id']:c for c in store.list_claims(scope) if c.get('status')=='published' and (c['id'] in held or correction_views.restricted(store,scope,c))
            and correction_views.matches(c,request['quote'])}
        ids=list(dict.fromkeys(ids+sorted(old)))
        refs=request.get('identity_refs',{});focus=person_links.expand(prepared.get('person_links',{}),set(refs))
        claims={};packages={};blocked=[];size=0
        for cid in ids:
            c=current.get(cid) or old.get(cid)
            if not c or not ephemeral.claim_allowed(store,scope,c,prepared.get('temporary_session')):continue
            people=_claim_entities(c)
            if focus and not focus&people:continue
            try:
                introductions.authorize(store,scope,prepared,people,refs)
                package=(delivery.evidence(store,scope,c,revision) if cid in current
                    else correction_views.package(store,scope,c,held=cid in held))
                if not ephemeral.package_allowed(store,scope,package,prepared.get('temporary_session')):continue
            except RevisionConflict:raise
            except ValidationError:blocked.append(cid);continue
            amount=len(_dump(package))
            if len(packages)>=limit or size+amount>12000:continue
            claims[cid]=c;packages[cid]=package;size+=amount
            if cid not in current:
                prepared.setdefault('correction_read_grants',{})[cid]=correction_views.grant(store,scope,prepared,c,package,request['quote'])
        coverage=dict(status='candidates' if packages else 'unresolved',offered=len(packages),ranked=len(ids),blocked_ids=blocked,
            ranked_window_complete=len(packages)==len(ids),whole_library_searched=False,
            interpretation='correction_review_only_not_event_identity_proof',quiet_or_expired_not_opened=False,
            restricted_targets_topic_bound=True)
        delivery._merge_context(store,scope,prepared,claims,packages,None)
        prepared.setdefault('correction_only_ids',set()).update(packages)
        prepared['correction_lookup_request']=deepcopy(request)
        prepared['correction_lookup_coverage']=coverage
        # Evidence packages become visible only through the correction view.
        prepared['correction_lookup_ids']=list(packages)
        if not prepared.get('ephemeral'):
            sid=prepared['current_source_id'];source=store.get_source(scope,sid)
            key='correction-lookup:'+prepared['turn_id']
            with store._transaction(scope):
                workflow.write(store,scope,key,'correction_lookup',dict(id=key,status='offered' if packages else 'unresolved',
                    source_versions={sid:source['version']},claim_versions={cid:c['version'] for cid,c in claims.items()},
                    quote=request['quote'],coverage=coverage,turn_id=prepared['turn_id'],participants=prepared['participants'],
                    correction_read_grants=deepcopy(prepared.get('correction_read_grants',{}))))
                # A worker may have scanned between journal ingress and this
                # foreground result. New work must invalidate that empty scan.
                store._bump(scope,'correction_lookup_queued',key,'pending')
        return list(packages)


def record_hold(store,scope,claim,source,quote=None):
    """Called inside the existing hold transaction; no generated old prose."""
    key='claim-hold:'+sha256(_dump([claim['id'],claim['version'],source['id']]).encode()).hexdigest()
    prior=workflow.read(store,scope,key)
    if prior:
        if prior.get('status')!='held':raise RevisionConflict('Old correction attempt was already resolved')
        return key
    workflow.write(store,scope,key,'claim_hold',dict(id=key,status='held',claim_id=claim['id'],claim_version=claim['version'],
        source_id=source['id'],source_versions={source['id']:source['version']},claim_versions={claim['id']:claim['version']},
        quote=quote if quote is not None else source['text'],anchor_scope='assertion' if quote is not None else 'whole_source',
        user_id=source['speaker_id'],resolution=None))
    for lookup in workflow.records(store,scope,'correction_lookup'):
        if lookup.get('status') in ('offered','unresolved','held') and source['id'] in lookup.get('source_versions',{}):
            lookup.update(status='held',target_ids=sorted(set(lookup.get('target_ids',[]))|{claim['id']}))
            workflow.write(store,scope,lookup['id'],'correction_lookup',lookup)
    return key


def pin_targets(store,scope,sources):
    """Give known repair targets space before incidental lexical neighbours."""
    source_ids=set(sources)
    pinned={cid for cid,sid in workflow.holds(store,scope) if sid in source_ids}
    from .temporal_revisions import pin_targets as pin_time_targets
    pinned.update(pin_time_targets(store,scope,sources))
    for row in workflow.records(store,scope,'correction_lookup'):
        if row.get('status') in ('offered','unresolved') and source_ids & set(row.get('source_versions',{})):
            for cid,version in row.get('claim_versions',{}).items():
                c=store.get_claim(scope,cid)
                from .historical_corrections import is_target
                if c and c['version']==version and (c['status']=='published' or is_target(store,scope,c)):pinned.add(cid)
    return pinned


def require_all_holds(store,scope,claim_id,sources):
    required={sid for cid,sid in workflow.holds(store,scope) if cid==claim_id}
    if not required<=set(sources):raise ValidationError('Replacement must account for every outstanding correction source')
    return set(sources)


def settled(store,scope,old_id,new_id,sources,batch_id):
    for row in workflow.records(store,scope,'claim_hold'):
        if row.get('status')=='held' and row['claim_id']==old_id and row['source_id'] in sources:
            row.update(status='resolved_by_revision',resolution=dict(replacement_id=new_id,batch_id=batch_id))
            workflow.write(store,scope,row['id'],'claim_hold',row)
    for lookup in workflow.records(store,scope,'correction_lookup'):
        if lookup.get('status')!='held' or old_id not in lookup.get('target_ids',[]):continue
        lookup['resolved_target_ids']=sorted(set(lookup.get('resolved_target_ids',[]))|{old_id})
        lookup.setdefault('replacement_ids',{})[old_id]=new_id
        lookup['source_versions'].update({sid:store.get_source(scope,sid)['version'] for sid in sources})
        lookup['claim_versions'][new_id]=store.get_claim(scope,new_id)['version']
        if set(lookup['target_ids'])<=set(lookup['resolved_target_ids']):lookup['status']='resolved'
        workflow.write(store,scope,lookup['id'],'correction_lookup',lookup)


def state(store,scope):
    counts={};active=set(effective_holds(store,scope))
    for row in workflow.records(store,scope,'claim_hold'):
        status=row['status']
        if status=='held' and (row['claim_id'],row['source_id']) not in active:status='released_false_trigger'
        counts[status]=counts.get(status,0)+1
    lookups=workflow.records(store,scope,'correction_lookup');lookup_counts={}
    for r in lookups:lookup_counts[r['status']]=lookup_counts.get(r['status'],0)+1
    return dict(counts=counts,lookup_counts=lookup_counts,
        lookup_pending=sum(r.get('status') in ('offered','unresolved','scanning','held','needs_context','capacity_blocked') for r in lookups),
        missing_hold_sources=[dict(claim_id=cid,source_id=sid) for cid,sid in effective_holds(store,scope)
            if (store.get_source(scope,sid) or {}).get('status')!='active'],
        complete_hold_resolution_count=sum(r.get('status')=='reviewed' for r in workflow.records(store,scope,'claim_hold_resolution')),
        false_trigger_release_implemented=True)


def raw_holds(store,scope):
    return sorted(tuple(r) for r in store._db.execute('SELECT claim_id,source_id FROM recall_holds WHERE scope_id=?',(scope,)))


def _context(store,scope,cid,versions):
    """Full original review context; never a general recall authorization."""
    from . import introductions,source_views
    sources=workflow.live_sources(store,scope,versions)
    if any(s['role']!='user' or s['domain']!='reality' for s in sources.values()):raise ValidationError('Release needs original user context')
    restricted=introductions._restricted(store,scope)
    from .historical_corrections import is_target
    target=store.get_claim(scope,cid)
    versioned=any(r.get('status')=='held' and r['claim_id']==cid and r['claim_version']==(target or {}).get('version')
        and r['source_id'] in sources for r in workflow.records(store,scope,'claim_hold'))
    if is_target(store,scope,target) or target and target['status']=='published' and versioned:
        # A disputed old interval is readable only as this review's object;
        # other restricted claims sharing its source remain excluded.
        restricted=[c for c in restricted if c['id']!=cid]
    other_holds={c for c,_ in raw_holds(store,scope) if c!=cid}
    restricted += [c for c in store.list_claims(scope) if c['id'] in other_holds or c['status'] in ('needs_review','retracted','deleted')]
    refs=[dict(source_id=sid,quote=s['text']) for sid,s in sources.items()]
    if not source_views.for_claim({'source_refs':refs},sources,restricted_claims=restricted)['complete']:
        raise RevisionConflict('Correction review context no longer readable')
    return sources


def effective_holds(store,scope):
    raw=raw_holds(store,scope);released=set()
    for r in workflow.records(store,scope,'claim_hold_release'):
        if r.get('status')!='approved':continue
        c=store.get_claim(scope,r['claim_id']);pairs=[tuple(p) for p in r['holds']]
        from .historical_corrections import is_target
        if not c or (c['status']!='published' and not is_target(store,scope,c)) or c['version']!=r['claim_version']:continue
        if pairs!=[p for p in raw if p[0]==c['id']]:continue
        try:_context(store,scope,c['id'],r['source_versions'])
        except (ValidationError,RevisionConflict,KeyError):continue
        released.update(pairs)
    return [p for p in raw if p not in released]


def fingerprints(store,scope,claim_ids):
    """A restored fact must not make an answer from before its dispute fresh."""
    raw=raw_holds(store,scope);releases=workflow.records(store,scope,'claim_hold_release')
    out={}
    families={target:store._expand_held_claim_ids(scope,{target}) for target,_ in raw}
    for cid in claim_ids:
        targets={target for target,family in families.items() if cid in family}
        pairs=[p for p in raw if p[0] in targets]
        if pairs:
            out[cid]=sha256(_dump([pairs,[(r['id'],r.get('status')) for r in releases if r.get('claim_id') in targets]]).encode()).hexdigest()
    return out


def assert_receipts(store,scope,material):
    ids=set(material.get('support_claim_versions',{}))|set(material.get('seen_claim_versions',{}))
    expected=material.get('claim_hold_fingerprints',{})
    if fingerprints(store,scope,ids|set(expected))!=expected:raise RevisionConflict('Claim correction history changed')
    active=set(effective_holds(store,scope))
    for hid in material.get('claim_hold_ids',[]):
        r=workflow.read(store,scope,hid)
        if not r or r.get('status')!='held' or (r['claim_id'],r['source_id']) not in active:
            raise RevisionConflict('Correction acknowledgement no longer current')


def release_catalog(store,scope,existing,*,user_id):
    raw=effective_holds(store,scope);items=[];versions={};omitted=[];size=0
    for cid in sorted({c for c,_ in raw}&set(existing)):
        claim=existing[cid];pairs=[p for p in raw if p[0]==cid]
        sids={sid for _,sid in pairs}|{r['source_id'] for r in claim['source_refs']}
        try:
            sources={sid:store.get_source(scope,sid) for sid in sids}
            if any(not s or s['speaker_id']!=user_id for s in sources.values()):raise ValidationError('Missing correction context')
            sv={sid:s['version'] for sid,s in sources.items()}
            sources=_context(store,scope,cid,sv)
            row=dict(claim_id=cid,claim_version=claim['version'],holds=pairs,
                sources=[workflow.source_payload(s) for s in sources.values()],source_versions=sv,
                historical_hold_versions_known=all(any(r.get('source_id')==sid and r.get('claim_id')==cid and r.get('status')=='held'
                    for r in workflow.records(store,scope,'claim_hold')) for _,sid in pairs))
            if len(items)>=6 or size+len(_dump(row))>16000:raise ValidationError('Release review context budget')
        except (ValidationError,RevisionConflict,KeyError):omitted.append(cid);continue
        items.append(row);versions.update(sv);size+=len(_dump(row))
    return dict(items=items,source_versions=versions,omitted_ids=omitted,complete=not omitted)


def releases(data,catalog,sources,*,user_id):
    from .person_links import correction_anchor
    offered={r['claim_id']:r for r in catalog['items']};out=[];errors=[];seen=set()
    rows=data.get('false_trigger_releases',[])
    if not isinstance(rows,list) or len(rows)>6:raise ValidationError('Invalid false-trigger review proposals')
    for row in rows:
        refs=[]
        try:
            if not isinstance(row,dict) or set(row)!={'key','claim_id','source_refs'} or not isinstance(row['key'],str):raise ValidationError('Invalid release fields')
            target=offered[row['claim_id']]
            if row['claim_id'] in seen:raise ValidationError('Duplicate release target')
            seen.add(row['claim_id'])
            refs=row['source_refs']
            if not isinstance(refs,list) or not refs or len(refs)>8:raise ValidationError('Release needs evidence')
            all_sources={s['id']:s for s in target['sources']}|sources
            versions=dict(target['source_versions'])
            for ref in refs:
                if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Invalid release source')
                s=all_sources[ref['source_id']]
                if s['role']!='user' or s['speaker_id']!=user_id or s['domain']!='reality' or not correction_anchor(s['text'],ref['quote']):
                    raise ValidationError('Unbound release evidence')
                if ref['source_id'] not in sources and ref['source_id'] not in {sid for _,sid in target['holds']}:
                    raise ValidationError('Old fact cannot prove its own release')
                versions[s['id']]=s['version']
            out.append(dict(deepcopy(target),key='claim_release:'+row['key'],kind='claim_hold_release',
                source_refs=deepcopy(refs),source_versions=versions))
        except (ValidationError,KeyError,TypeError):
            errors.append(dict(reason_code='invalid_false_trigger_release',source_refs=[dict(source_id=sid,quote=s['text']) for sid,s in sources.items()]))
    return out,errors


def apply_release(store,scope,row,batch_id):
    c=store.get_claim(scope,row['claim_id'])
    from .historical_corrections import is_target
    if not c or c['version']!=row['claim_version'] or (c['status']!='published' and not is_target(store,scope,c)):raise RevisionConflict('Release target changed')
    pairs=[p for p in raw_holds(store,scope) if p[0]==c['id']]
    if pairs!=[tuple(p) for p in row['holds']]:raise RevisionConflict('Complete hold set changed')
    _context(store,scope,c['id'],row['source_versions'])
    rid='claim-release:'+sha256(_dump([c['id'],c['version'],pairs,row['source_versions']]).encode()).hexdigest()
    workflow.write(store,scope,rid,'claim_hold_release',dict(deepcopy(row),id=rid,status='approved',batch_id=batch_id,
        claim_versions={c['id']:c['version']}))
    for held in workflow.records(store,scope,'claim_hold'):
        if held.get('status')=='held' and (held['claim_id'],held['source_id']) in pairs:
            held['resolution']=dict(release_id=rid,batch_id=batch_id)
            workflow.write(store,scope,held['id'],'claim_hold',held)
    store._bump(scope,'false_trigger_release',c['id'],'independently_reviewed')
    return rid


def acknowledgement(store,scope,prepared,*,unresolved=False):
    from .freshness import source_policy_digest
    sid=prepared['current_source_id'];temporary=prepared.get('ephemeral')
    versions={} if temporary else {sid:store.get_source(scope,sid)['version']}
    return dict(status='correction_unresolved' if unresolved else 'temporary_correction' if temporary else 'correction_pending',
        reply=('我收到你的更正了，但还没定位准是哪条旧记录。这轮先不引用这件旧事。' if unresolved else
            '这处更正我收到了，这段临时会话会先停用相关旧说法，没有改写长期记忆。' if temporary else
            '这处更正我收到了，相关旧说法已经先停用，后台会核对原话再整理。'),
        selected_claim_ids=[],snapshot_revision=store.revision(scope),
        correction_lookup_coverage=deepcopy(prepared.get('correction_lookup_coverage',{})),
        material_dependencies=dict(schema_version=1,source_versions=versions,support_claim_versions={},
            support_source_versions=versions,support_source_fingerprints={},source_causal_fingerprints={},
            source_policy_digest=source_policy_digest(store,scope,versions)))

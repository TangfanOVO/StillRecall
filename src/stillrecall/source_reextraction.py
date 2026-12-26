"""Fresh extraction from surviving utterances after identity-proof erasure.

Navigation contains no erased assertion, name or role assignment. The original
utterance and a newly admitted owner proof must independently support a new ID.
"""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import json

from . import workflow,intake,introductions,source_views,source_retention,person_recovery
from .store import ValidationError,RevisionConflict,_dump,_instant


def records(store,scope):return workflow.records(store,scope,'source_reextraction')


def capture_erasure(store,scope,claims,erased,mentions):
    held=workflow.holds(store,scope)
    for claim in claims:
        if (claim.get('status') not in {'published','needs_review'} or claim.get('domain')!='reality'
            or claim.get('person_assignment_id') or claim.get('retraction') or claim.get('dependencies')):continue
        lost=[d['field'] for d in claim.get('identity_dependencies',[]) if erased.intersection(
            mentions.get(d['mention_id'],{}).get('source_versions',{}))]
        refs=claim.get('reextraction_original_refs',claim.get('source_refs',[]))
        if not lost or not refs or any(r['source_id'] in erased for r in refs):continue
        ranges=[];versions={}
        try:
            for ref in refs:
                source=store.get_source(scope,ref['source_id'])
                if not source or source.get('status')!='active' or source.get('role')!='user' or source.get('domain')!='reality':raise ValidationError('Original unavailable')
                for a,b,part in source_views._locate(ref,source,source_views._parts(source)):
                    a,b=source_views._context(part,a,b,reported=claim.get('basis')=='reported')
                    ranges.append(dict(source_id=source['id'],start=a,end=b))
                versions[source['id']]=source['version']
        except (ValueError,source_views._Blocked):continue
        rid='source-reextract:'+sha256(_dump([scope,claim['id'],claim['version']]).encode()).hexdigest()[:24]
        level=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(scope,claim['id'])).fetchone()
        level=json.loads(level[0]) if level else {}
        holds=sorted(sid for cid,sid in held if cid==claim['id'])
        row=dict(id=rid,kind='source_reextraction',status='pending',version=1,scope_id=scope,
            deleted_claim_id=claim['id'],deleted_claim_version=claim['version']+1,
            original_versions=versions,source_spans=ranges,claim_kind=claim['kind'],basis=claim['basis'],
            lost_roles=sorted(set(lost)),role_fields=sorted(introductions._roles(claim)),
            evidence_after_revision=store.revision(scope),fact_hold_ids=holds,
            needs_fact_review=claim['status']=='needs_review' or bool(holds) or bool(claim.get('reason_gaps')),
            importance={k:level[k] for k in ('level','category') if k in level},
            limits={k:deepcopy(claim.get(k)) for k in ('archived','no_proactive','expires_at','valid_from','valid_until')})
        workflow.write(store,scope,rid,'source_reextraction',row)


def _hard_restriction(limits):
    now=datetime.now(timezone.utc)
    return bool(limits.get('archived') or limits.get('nonreality')
        or limits.get('valid_from') and _instant(limits['valid_from'])>now
        or any(limits.get(k) and _instant(limits[k])<=now for k in
            ('expires_at','valid_until','current_superseded_at','historical_uncertain_after')))


def _material(store,scope,row):
    erased=store.get_claim(scope,row['deleted_claim_id'])
    if (not erased or erased.get('status')!='deleted' or erased['version']!=row['deleted_claim_version']
        or _hard_restriction(row['limits'])):raise RevisionConflict('Erasure navigation unavailable')
    raw=workflow.live_sources(store,scope,row['original_versions']);views={};guards=[];limits=deepcopy(row['limits'])
    restricted=introductions._restricted(store,scope,include_quiet=False)
    all_holds=workflow.holds(store,scope);held={cid for cid,_ in all_holds}
    restricted+=[c for c in store.list_claims(scope) if c['id'] in held and c['id'] not in {r['id'] for r in restricted}]
    hold_ids=set(row['fact_hold_ids'])
    for sid,source in raw.items():
        ranges=[(r['start'],r['end']) for r in row['source_spans'] if r['source_id']==sid]
        if not ranges or source.get('role')!='user' or source.get('domain')!='reality':raise RevisionConflict('Original domain changed')
        for g in source.get('retired_restrictions',[]):
            if not any(a<g['end'] and g['start']<b for a,b in ranges):continue
            if _hard_restriction(g):raise RevisionConflict('Original is archived, expired or non-real')
            guards.append(deepcopy(g));limits['no_proactive']=bool(limits.get('no_proactive') or g.get('no_proactive'))
            if g.get('expires_at'):
                dates=[x for x in (limits.get('expires_at'),g['expires_at']) if x];limits['expires_at']=min(dates,key=_instant)
        for c in restricted:
            if c.get('id')==row.get('replacement_id'):continue
            for ref in c.get('source_refs',[]):
                if ref['source_id']!=sid:continue
                located=source_views._locate(ref,source,source_views._parts(source),restricted=True)
                if not any(a<y and x<b for x,y,_ in located for a,b in ranges):continue
                if _hard_restriction(c) or c.get('domain')!='reality':raise RevisionConflict('Overlapping live restriction')
                guards.append(dict(id='live:'+c['id'],version=c['version'],fact_hidden=c.get('status')!='published' or c['id'] in held or bool(c.get('reason_gaps')),
                    no_proactive=bool(c.get('no_proactive')),expires_at=c.get('expires_at')))
                hold_ids.update(sid for cid,sid in all_holds if cid==c['id'])
                limits['no_proactive']=bool(limits.get('no_proactive') or c.get('no_proactive'))
                if c.get('expires_at'):
                    limits['expires_at']=min([d for d in (limits.get('expires_at'),c['expires_at']) if d],key=_instant)
        # Bounded REVIEW ONLY: no change to canonical source or normal views.
        view=source_views._view(source,source_views._parts(source),ranges)
        if len(view['text'])>2000:raise RevisionConflict('Original review span exceeds intake bound')
        views[sid]=view
    limits['needs_fact_review']=row['needs_fact_review'] or any(g.get('fact_hidden') for g in guards)
    limits['fact_hold_ids']=sorted(hold_ids)
    return views,limits,guards


def catalog(store,scope,sources):
    from .retrieval import _tokens
    query=set(_tokens('\n'.join(s['text'] for s in sources.values() if s['role']=='user')))
    items=[];blocked=0;size=0;complete=True;versions={}
    for row in records(store,scope):
        if row.get('status') not in {'pending','consumed'}:continue
        if row['status']=='consumed' and not set(row.get('proof_versions',{}))<=set(sources):continue
        try:
            views,limits,guards=_material(store,scope,row)
            person_recovery.require_fresh_proof(store,scope,row,[dict(source_id=sid) for sid,s in sources.items() if s['role']=='user'])
        except (ValueError,source_views._Blocked):blocked+=1;continue
        # Matching is navigation only; review must establish same event/person.
        if not query.intersection(_tokens('\n'.join(s['text'] for s in views.values()))):continue
        cost=sum(len(s['text']) for s in views.values())
        if len(items)>=8 or size+cost>12000:complete=False;continue
        size+=cost;versions.update(row['original_versions'])
        items.append(dict(navigation=deepcopy(row),sources=[workflow.source_payload(s) for s in views.values()],
            limits=limits,guard_digest=sha256(_dump(guards).encode()).hexdigest()))
    return dict(items=items,source_versions=versions,blocked=blocked,coverage_complete=complete)


def assert_item(store,scope,item):
    row=item['navigation'];current=workflow.read(store,scope,row['id'])
    if current!=row:raise RevisionConflict('Re-extraction navigation changed')
    views,limits,guards=_material(store,scope,row)
    if (item['sources']!=[workflow.source_payload(s) for s in views.values()] or limits!=item['limits']
        or item['guard_digest']!=sha256(_dump(guards).encode()).hexdigest()):raise RevisionConflict('Re-extraction material changed')
    return views


def proposals(store,scope,data,sources,catalogue,*,participants,fresh_source_ids):
    rows=data.get('source_reextractions',[]);offered={x['navigation']['id']:x for x in catalogue['items']}
    fallback=[dict(source_id=sid,quote=s['text']) for sid,s in sources.items()];valid=[];errors=[];seen=set()
    if not isinstance(rows,list) or len(rows)>4:return [],[dict(reason_code='invalid_source_reextractions',source_refs=fallback)]
    for raw in rows:
        refs=fallback
        try:
            if not isinstance(raw,dict) or set(raw)!={'navigation_id','candidate'}:raise ValidationError('Invalid re-extraction proposal')
            item=offered[raw['navigation_id']];nav=item['navigation'];views=assert_item(store,scope,item)
            if nav['id'] in seen:raise ValidationError('Duplicate navigation')
            seen.add(nav['id']);candidate=deepcopy(raw['candidate']);all_sources=views|sources
            refs=intake._refs(candidate.get('source_refs'),all_sources)
            proof=[r for r in refs if r['source_id'] in fresh_source_ids and r['source_id'] not in views]
            if not proof or any(sources[r['source_id']]['role']!='user' or sources[r['source_id']]['speaker_id']!=participants[0] for r in proof):raise ValidationError('Current owner proof required')
            for r in proof:person_recovery.require_fresh_proof(store,scope,nav,[r])
            original=[r for r in refs if r['source_id'] in views]
            required={(sid,span['text']) for sid,s in views.items() for span in s['spans']}
            if {(r['source_id'],r['quote']) for r in original}!=required:raise ValidationError('Cite every complete original event span')
            if set(r['source_id'] for r in refs)!=(set(views)|{r['source_id'] for r in proof}):raise ValidationError('Unrelated source in re-extraction')
            input_digest=sha256(_dump(candidate).encode()).hexdigest()
            if nav['status']=='consumed':
                c=store.get_claim(scope,nav['replacement_id'])
                workflow.live_sources(store,scope,nav['source_versions'])
                if (nav.get('input_digest')!=input_digest or not c or c.get('status')=='deleted'
                    or not introductions.claim_live(store,scope,c,include_quiet=True)):raise RevisionConflict('Old re-extraction not replayable')
                valid.append(dict(key='reextraction:'+candidate['key'],kind='source_reextraction_proposal',candidate=candidate,
                    source_refs=refs,proof_refs=proof,item=item,original_refs=original,proposal_digest=nav['proposal_digest'],input_digest=input_digest,replay=True))
                continue
            bindings={};candidate=introductions.bind_candidate(store,scope,candidate,bindings=bindings,participants=participants)
            extracted=intake._extract(_dump(dict(schema_version=1,candidates=[candidate],issues=[])),store,scope,'reextract-review',
                all_sources,{e['id'] for e in store.list_entities(scope)},identity_bindings=bindings)
            if len(extracted['candidates'])!=1 or extracted['issues']:raise ValidationError('Unresolved re-extraction')
            candidate=extracted['candidates'][0]
            if (candidate['kind']!=nav['claim_kind'] or candidate['basis']!=nav['basis'] or candidate['domain']!='reality'
                or sorted(introductions._roles(candidate))!=nav['role_fields']):raise ValidationError('Record shape changed')
            if candidate['payload'].get('reason_keys') or candidate['payload'].get('reason_ids'):raise ValidationError('Cause requires separate review')
            dependencies={d['field']:d for d in candidate.get('_identity_dependencies',[])}
            current=introductions.live(store,scope)
            for field in nav['lost_roles']:
                mention=current[dependencies[field]['mention_id']]
                if mention['source_id'] not in {r['source_id'] for r in proof}:raise ValidationError('Lost role needs new source-local proof')
            fingerprint=sha256(_dump([nav['id'],candidate,proof]).encode()).hexdigest()
            valid.append(dict(key='reextraction:'+candidate['key'],kind='source_reextraction_proposal',candidate=candidate,
                source_refs=refs,proof_refs=proof,item=item,original_refs=original,proposal_digest=fingerprint,input_digest=input_digest,replay=False))
        except (ValueError,KeyError,TypeError,source_views._Blocked,intake._BadFormat) as exc:
            errors.append(dict(reason_code='invalid_source_reextraction',error_type=type(exc).__name__,source_refs=refs))
    return valid,errors


def apply(store,scope,row,batch_id):
    views=assert_item(store,scope,row['item']);nav=row['item']['navigation']
    if row['replay']:return nav['replacement_id']
    proof=workflow.live_sources(store,scope,{r['source_id']:store.get_source(scope,r['source_id'])['version'] for r in row['proof_refs']})
    for ref in row['proof_refs']:person_recovery.require_fresh_proof(store,scope,nav,[ref])
    source_map=views|proof;candidate=row['candidate'];limits=row['item']['limits']
    claim=intake._claim(candidate,scope,batch_id,source_map)
    claim.update(id='reextracted:'+row['proposal_digest'][:24],
        reextraction_id=nav['id'],reextraction_original_refs=deepcopy(row['original_refs']))
    # Old occurrence is not dated from the new explanation. Unstated temporal
    # boundaries stay unknown; source timestamps remain their original values.
    if limits['needs_fact_review']:
        claim['status']='needs_review';claim['review_required_by']={'source_reextraction_id':nav['id'],'reason':'independent_fact_review'}
    else:claim['status']='candidate'
    c=store._validate_claim(claim)
    if store.get_claim(scope,c['id']):raise RevisionConflict('Re-extraction ID already exists')
    store._db.execute('INSERT INTO claims VALUES (?,?,?)',(scope,c['id'],_dump(c)))
    if not limits['needs_fact_review']:c=store._publish_reviewed(c)
    c.update(no_proactive=bool(limits.get('no_proactive')),expires_at=limits.get('expires_at'))
    store._write_claim(c)
    for sid in limits['fact_hold_ids']:
        store._db.execute('INSERT OR IGNORE INTO recall_holds VALUES (?,?,?)',(scope,c['id'],sid))
    level=nav['importance'] or dict(level='L2',category='ordinary')
    store._db.execute('INSERT INTO memory_levels VALUES (?,?,?)',(scope,c['id'],_dump(dict(claim_id=c['id'],claim_version=c['version'],
        level=level.get('level','L2'),category=level.get('category','ordinary'),source_versions={sid:s['version'] for sid,s in source_map.items()},inherited_importance_from=nav['deleted_claim_id']))))
    nav=deepcopy(nav)
    _,_,guards=_material(store,scope,row['item']['navigation'])
    nav.update(status='consumed',version=nav['version']+1,replacement_id=c['id'],proposal_digest=row['proposal_digest'],
        input_digest=row['input_digest'],quote_guard_ids=[g['id'] for g in guards if g['id'].startswith('retired-span:')],
        source_versions={sid:s['version'] for sid,s in source_map.items()},proof_versions={sid:s['version'] for sid,s in proof.items()})
    workflow.write(store,scope,nav['id'],'source_reextraction',nav)
    store._bump(scope,'source_reextraction',c['id'],'reviewed_new_record')
    return c['id']


def quote_sources(store,scope,claim,sources,quiet_grant):
    """A current host quiet grant may read this reviewed replacement's span.

    No proactive permission is created and other/future restrictions remain.
    The same projection is used at generation and send-time freshness checks.
    """
    from .attention_policy import read_contexts
    sources=read_contexts(store,scope,claim,sources,quiet_grant)
    if not quiet_grant or not claim.get('reextraction_id'):return sources
    from .recall_view import pool
    granted={r['claim_id'] for r in quiet_grant.get('requests',[])}
    if claim['id'] not in granted or claim['id'] not in pool(store,scope,quiet_grant):return sources
    row=workflow.read(store,scope,claim['reextraction_id']) or {}
    if row.get('status')!='consumed' or row.get('replacement_id')!=claim['id']:return sources
    workflow.live_sources(store,scope,row['source_versions'])
    allowed=set(row.get('quote_guard_ids',[]));result=deepcopy(sources)
    for s in result.values():
        for guard in s.get('retired_restrictions',[]):
            if guard['id'] in allowed:guard['no_proactive']=False
    return result

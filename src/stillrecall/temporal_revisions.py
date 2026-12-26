"""Reviewed changes to date fields, without manufacturing a new expression.

The host keeps stable claim IDs and unchanged content. Each atomic group has
its own proof and version receipt; an erased proof never restores old dates.
Missing fields mean unchanged; explicit null means unknown, not open-ended.
"""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import re

from . import workflow,source_views,introductions,claim_lineage
from .store import ValidationError,RevisionConflict,_dump,_instant

FIELDS={'valid_from','valid_until'}
INHERITED=('temporal_heads','temporal_unknown_fields','temporal_confirmation_cutoff','temporal_parent_approval')


def records(store,scope):return workflow.records(store,scope,'temporal_revision')


def state(store,scope):
    claims=[c for c in store.list_claims(scope) if c.get('temporal_heads')]
    heads={rid for c in claims for rid in c['temporal_heads'].values()}
    unavailable={rid for rid in heads if not proof_live(store,scope,workflow.read(store,scope,rid))}
    return dict(active_group_count=len(heads),proof_unavailable_count=len(unavailable),
        targets_awaiting_time_proof=sum(bool(set(c['temporal_heads'].values())&unavailable) for c in claims),
        targets_with_explicit_unknown_date=sum(bool(c.get('temporal_unknown_fields')) for c in claims))


def inherit(before,after):
    """Content correction does not undo a previously reviewed time boundary."""
    for field in INHERITED:
        if field in before:after[field]=deepcopy(before[field])


def pin_targets(store,scope,sources):
    """Successful date groups stay reachable while a sibling job is retried."""
    result=set()
    for row in records(store,scope):
        if not row.get('source_refs') or not {r['source_id'] for r in row['source_refs']}<=set(sources) or not proof_live(store,scope,row):continue
        for item in row['items']:
            c=store.get_claim(scope,item['claim_id'])
            if c and all(c.get('temporal_heads',{}).get(field)==row['id'] for field in item['boundaries']):result.add(c['id'])
    return result


def proof_live(store,scope,row):
    if not row or row.get('status')!='reviewed':return False
    try:
        sources=workflow.live_sources(store,scope,row['source_versions'])
        from .freshness import assert_identity_bindings,source_policy_digest
        assert_identity_bindings(store,scope,row.get('identity_material',{}))
        if source_policy_digest(store,scope,sources)!=row['source_policy_digest']:return False
        return source_views.for_claim({'source_refs':row['source_refs']},sources,
            restricted_claims=introductions._restricted(store,scope))['complete']
    except (ValidationError,RevisionConflict):return False


def time_live(store,scope,claim,*,moment=None):
    """Time-dependent readers call this; raw storage and management keep facts."""
    if any(not proof_live(store,scope,workflow.read(store,scope,rid))
           for rid in set(claim.get('temporal_heads',{}).values())):return False
    parent_ref=claim.get('historical_repair_of')
    if parent_ref:
        parent=store.get_claim(scope,parent_ref['claim_id']) or {}
        approved=claim.get('temporal_parent_approval',{}).get(parent_ref['claim_id'],parent_ref['version'])
        for rid in set(parent.get('temporal_heads',{}).values()):
            row=workflow.read(store,scope,rid)
            if not row or row.get('status')!='reviewed' or row.get('after_versions',{}).get(parent['id'],0)>approved:return False
    if moment is not None and 'valid_until' in claim.get('temporal_unknown_fields',[]):
        cutoff=claim.get('temporal_confirmation_cutoff')
        if not cutoff or moment>_instant(cutoff):return False
    return True


def source_versions(store,scope,claim):
    return {sid:version for rid in set(claim.get('temporal_heads',{}).values())
            for sid,version in (workflow.read(store,scope,rid) or {}).get('source_versions',{}).items()}


def project_content(claim):
    """Old quotations may contain corrected dates; do not edit their words."""
    result=deepcopy(claim)
    result['assertion']='这条记录的时间已另行核准，原话不在此展开。'
    result['source_refs']=[{k:v for k,v in r.items() if k!='quote'} for r in result['source_refs']]
    result['quotation_withheld']=True
    return result


def assert_proposals(store,scope,rows):
    for row in rows:
        if not proof_live(store,scope,{**row,'status':'reviewed'}):raise RevisionConflict('Time correction proof changed')


def _proofs(refs,sources,user):
    if not isinstance(refs,list) or not 1<=len(refs)<=8:raise ValidationError('Time correction needs owner evidence')
    result=[]
    for ref in refs:
        if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Invalid time correction reference')
        source=sources.get(ref['source_id']) if isinstance(ref['source_id'],str) else None
        if (not source or source['role']!='user' or source['speaker_id']!=user or source['domain']!='reality'
            or not isinstance(ref['quote'],str) or not ref['quote'] or source['text'].count(ref['quote'])!=1):
            raise ValidationError('Time correction is not the current owner assertion')
        result.append(deepcopy(ref))
    return result


def _project(claim,bounds,receipts):
    result=deepcopy(claim);unknown=set(result.get('temporal_unknown_fields',[]))
    for field,value in bounds.items():
        result[field]=value
        if value is None:
            unknown.add(field);result.pop(field+'_calendar',None)
        else:
            unknown.discard(field);result[field+'_calendar']=deepcopy(receipts[field])
    result['temporal_unknown_fields']=sorted(unknown)
    if 'valid_until' in bounds:
        if bounds['valid_until'] is None:
            # The old actual start (or an already known confirmation cutoff)
            # remains a point of knowledge. Unknown end proves no continuity.
            candidates=[result[k] for k in ('historical_uncertain_after','valid_from') if result.get(k)]
            result['temporal_confirmation_cutoff']=max(candidates,key=_instant) if candidates else None
            if claim.get('valid_until') or claim['status']=='superseded':result['historical_only']=True
        else:
            if claim.get('historical_uncertain_after') and _instant(bounds['valid_until'])<=_instant(claim['historical_uncertain_after']):
                raise ValidationError('Corrected end cannot precede the previous confirmation')
            result.pop('temporal_confirmation_cutoff',None)
            # An independently reviewed explicit end resolves this particular
            # unknown end, but never removes the later observed-expression cap.
            result.pop('historical_uncertain_after',None)
    if result.get('valid_from') and result.get('valid_until') and _instant(result['valid_from'])>=_instant(result['valid_until']):
        raise ValidationError('Corrected interval is empty or reversed')
    if result.get('current_superseded_at') and result.get('valid_until') and _instant(result['valid_until'])>_instant(result['current_superseded_at']):
        raise ValidationError('Time correction exceeds a later observed expression')
    return result


def _chain(store,scope,proposed):
    """Only trusted change/repair relationships connect atomic date edits."""
    adjacency={cid:set() for cid in proposed}
    for edge in claim_lineage.records(store,scope):
        if edge.get('mode')!='change' or not claim_lineage._trusted(store,scope,edge):continue
        child_id=edge['child_id'];child=proposed.get(child_id) or store.get_claim(scope,child_id)
        if not child or child.get('status')=='deleted':continue
        for parent_id in edge['parent_versions']:
            if not {parent_id,child_id}&proposed.keys():continue
            parent=proposed.get(parent_id) or store.get_claim(scope,parent_id)
            if not parent or parent.get('status')=='deleted':continue
            if parent_id in proposed and child_id in proposed:
                adjacency[parent_id].add(child_id);adjacency[child_id].add(parent_id)
            if parent.get('valid_until') and child.get('valid_from') and _instant(parent['valid_until'])>_instant(child['valid_from']):
                raise ValidationError('A turning-point correction must account for the adjacent interval')
            original_parent=store.get_claim(scope,parent_id)
            if child_id in proposed and child.get('valid_from') and original_parent.get('historical_uncertain_after'):
                if _instant(child['valid_from'])<=_instant(original_parent['historical_uncertain_after']):
                    raise ValidationError('Known change cannot precede the previous confirmation')
    for cid,c in proposed.items():
        parent=c.get('historical_repair_of',{}).get('claim_id')
        if parent in proposed:adjacency[cid].add(parent);adjacency[parent].add(cid)
    if len(proposed)>1:
        seen=set();pending=[next(iter(proposed))]
        while pending:
            cid=pending.pop()
            if cid not in seen:seen.add(cid);pending.extend(adjacency[cid]-seen)
        if seen!=set(proposed):raise ValidationError('Unrelated time corrections need separate groups')


def proposals(store,scope,data,sources,existing,*,user_id,participants=()):
    raw=data.get('temporal_revisions',[]);valid=[];errors=[]
    fallback=[dict(source_id=s['id'],quote=s['text']) for s in sources.values() if s['role']=='user']
    if not isinstance(raw,list) or len(raw)>8:return [],[dict(reason_code='invalid_temporal_revisions',source_refs=fallback)]
    keys=[r.get('key') for r in raw if isinstance(r,dict)]
    for r in raw:
        refs=fallback
        try:
            if (not isinstance(r,dict) or set(r)!={'key','items','source_refs'} or not isinstance(r['key'],str)
                or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',r['key']) or keys.count(r['key'])!=1
                or not isinstance(r['items'],list) or not 1<=len(r['items'])<=8):raise ValidationError('Invalid time revision group')
            refs=_proofs(r['source_refs'],sources,user_id)
            if not source_views.for_claim({'source_refs':refs},sources,restricted_claims=introductions._restricted(store,scope))['complete']:
                raise RevisionConflict('Time proof context unavailable')
            items=[];bindings={};targets={};versions={ref['source_id']:sources[ref['source_id']]['version'] for ref in refs}
            for item in r['items']:
                if (not isinstance(item,dict) or not {'claim_id','boundaries'}<=set(item) or set(item)-{'claim_id','boundaries','identity_refs'}
                    or item['claim_id'] not in existing or item['claim_id'] in targets):raise ValidationError('Invalid time target')
                c=existing[item['claim_id']]
                if c['status'] not in {'published','superseded'} or c.get('archived'):
                    raise ValidationError('Time target is not an offered live record')
                if c['kind']=='stance' and c.get('basis')=='direct' and c['payload']['holder_id']!=user_id:
                    raise ValidationError('Cannot revise another speakers direct expression time')
                bounds=item['boundaries']
                if not isinstance(bounds,dict) or not bounds or set(bounds)-FIELDS:raise ValidationError('Invalid boundary fields')
                evidence={k:workflow.time_boundary(value,refs,sources) for k,value in bounds.items() if value is not None}
                normalized={k:evidence[k]['instant'] if value is not None else None for k,value in bounds.items()}
                # A model must bind every third-party role in the new proof,
                # even though this operation cannot move that role to anyone.
                identity=item.get('identity_refs',{})
                if not isinstance(identity,dict):raise ValidationError('Invalid time identity references')
                for eid in set(introductions._roles(c).values())-set(participants):
                    selected=identity.get(eid)
                    if not isinstance(selected,str):raise ValidationError('Time correction needs current person binding')
                    bound=introductions.bind_candidate(store,scope,dict(key=c['id']+':'+eid,payload={'subject_id':selected},source_refs=refs),
                        bindings=bindings,participants=participants)
                    if bound['payload']['subject_id']!=eid:raise ValidationError('Time correction names a different person')
                targets[c['id']]=c
                items.append(dict(claim_id=c['id'],boundaries=normalized,calendar_boundaries=evidence))
            from .identity_scope import claim_material
            material=claim_material(store,scope,[dict(identity_dependencies=[d for deps in bindings.values() for d in deps])]) if bindings else {}
            versions.update(material.get('source_versions',{}))
            intent=dict(items=sorted(items,key=lambda x:x['claim_id']),source_refs=refs,source_versions=versions)
            rid='time-revision:'+sha256(_dump([scope,intent]).encode()).hexdigest()
            prior=workflow.read(store,scope,rid)
            if prior:
                if not proof_live(store,scope,prior) or any(any(targets[i['claim_id']].get('temporal_heads',{}).get(k)!=rid
                        for k in i['boundaries']) for i in items):raise RevisionConflict('Old time correction was superseded or erased')
                valid.append({**deepcopy(prior),'key':'temporal_revision:'+r['key'],'kind':'temporal_revision','replay':True});continue
            proposed={i['claim_id']:_project(targets[i['claim_id']],i['boundaries'],i['calendar_boundaries']) for i in items}
            _chain(store,scope,proposed)
            from .freshness import source_policy_digest
            valid.append(dict(id=rid,key='temporal_revision:'+r['key'],kind='temporal_revision',status='proposed',replay=False,
                **intent,claim_versions={cid:c['version'] for cid,c in targets.items()},before_bounds={cid:{k:c.get(k) for k in FIELDS} for cid,c in targets.items()},
                identity_material=material,source_policy_digest=source_policy_digest(store,scope,versions)))
        except (ValueError,TypeError,KeyError) as exc:
            errors.append(dict(reason_code='invalid_temporal_revision',error_type=type(exc).__name__,source_refs=refs))
    # Overlapping groups must both fail, not accept whichever was parsed first.
    counts={cid:sum(cid in r['claim_versions'] for r in valid) for r in valid for cid in r['claim_versions']}
    duplicate={cid for cid,n in counts.items() if n>1}
    if duplicate:
        for row in valid:
            if duplicate&row['claim_versions'].keys():errors.append(dict(reason_code='overlapping_temporal_groups',source_refs=row['source_refs']))
        valid=[r for r in valid if not duplicate&r['claim_versions'].keys()]
    return valid,errors


def apply(store,scope,row,batch_id):
    if not store._db.in_transaction:raise ValidationError('Time revision requires an atomic reviewed transaction')
    if row.get('replay'):
        prior=workflow.read(store,scope,row['id'])
        if not proof_live(store,scope,prior) or any(any(store._required_claim(scope,i['claim_id']).get('temporal_heads',{}).get(k)!=row['id']
            for k in i['boundaries']) for i in row['items']):raise RevisionConflict('Time replay proof unavailable')
        return prior
    from . import claim_corrections,qualifiers
    workflow.live_sources(store,scope,row['source_versions'])
    from .freshness import source_policy_digest,assert_identity_bindings
    if source_policy_digest(store,scope,row['source_versions'])!=row['source_policy_digest']:raise RevisionConflict('Time proof policy changed')
    assert_identity_bindings(store,scope,row['identity_material'])
    before={cid:store._required_claim(scope,cid) for cid in row['claim_versions']}
    if any(c['version']!=row['claim_versions'][cid] for cid,c in before.items()):raise RevisionConflict('Time target changed')
    cited={r['source_id'] for r in row['source_refs']}
    for cid in before:claim_corrections.require_all_holds(store,scope,cid,cited)
    proposed={i['claim_id']:_project(before[i['claim_id']],i['boundaries'],i['calendar_boundaries']) for i in row['items']}
    _chain(store,scope,proposed)
    for c in proposed.values():c['version']+=1
    for item in row['items']:
        cid=item['claim_id'];c=proposed[cid]
        c.setdefault('temporal_heads',{}).update({k:row['id'] for k in item['boundaries']})
        parent=c.get('historical_repair_of',{}).get('claim_id')
        if parent:
            c.setdefault('temporal_parent_approval',{})[parent]=(proposed.get(parent) or store.get_claim(scope,parent))['version']
        # New date evidence is not added to source_refs/expression_refs. The
        # actual original statement, observed_at and feeling remain unchanged.
        store._write_claim(c)
        qualifiers._carry_unchanged(store,scope,before[cid],c,'temporal_revision_from')
        store._db.execute('DELETE FROM embeddings WHERE scope_id=? AND claim_id=?',(scope,cid))
        level=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(scope,cid)).fetchone()
        if level:
            import json
            value=json.loads(level[0])
            if value.get('claim_version')==before[cid]['version']:
                value['claim_version']=c['version']
                store._db.execute('UPDATE memory_levels SET data=? WHERE scope_id=? AND claim_id=?',(_dump(value),scope,cid))
    store._invalidate(scope,set(before))
    result={k:deepcopy(v) for k,v in row.items() if k not in {'replay'}}
    result.update(status='reviewed',batch_id=batch_id,after_versions={cid:c['version'] for cid,c in proposed.items()},
        recorded_at=datetime.now(timezone.utc).isoformat(),operation_revision=store._bump(scope,'revise_time',row['id'],'reviewed'))
    workflow.write(store,scope,row['id'],'temporal_revision',result)
    for cid in before:
        claim_corrections.settled(store,scope,cid,cid,cited,batch_id)
        for held_id,sid in list(workflow.holds(store,scope)):
            if held_id==cid and sid in cited:
                store._db.execute('DELETE FROM recall_holds WHERE scope_id=? AND claim_id=? AND source_id=?',(scope,cid,sid))
    return result

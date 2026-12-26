"""Re-review surviving original roles after attribution proof erasure.

Receipts retain only opaque IDs and restrictions, never deleted proof text,
names or old role assignments. They do not authorize general fact restoration.
"""
from copy import deepcopy
from hashlib import sha256
from datetime import datetime,timezone
import json

from . import workflow
from .store import RevisionConflict,_dump,_instant


def records(store,scope):return workflow.records(store,scope,'person_role_recovery')


def _content(claim,roles):
    ignored={'id','scope_id','status','version','revises','superseded_by','source_refs','identity_dependencies',
        'identity_reassignment_ancestors','archived','no_proactive','expires_at','expiry_review','review_required_by'}
    result={k:deepcopy(v) for k,v in claim.items() if k not in ignored and not k.startswith(('person_split_','person_assignment_','person_role_recovery_'))}
    for field in roles:
        if field.startswith('mentioned_ids:'):result['payload']['mentioned_ids'][int(field.split(':')[1])]=None
        else:result['payload'].pop(field,None)
    result['identity_dependencies']=[d for d in claim.get('identity_dependencies',[]) if d['field'] not in roles]
    return result


def capture_erasure(store,scope,affected):
    """Called inside source erasure, before affected records become tombstones."""
    claims={c['id']:c for c in store.list_claims(scope)}
    _capture_rebind_ancestors(store,scope,claims,affected)
    for cid in affected:
        current=claims[cid]
        if (current.get('status') not in {'published','needs_review','retracted'} or current.get('retraction')
            or not current.get('person_assignment_id') or not current.get('person_split_root')):continue
        assignment=workflow.read(store,scope,current['person_assignment_id'])
        base=claims.get(current.get('person_split_base_id'))
        if (not assignment or assignment.get('status')!='reviewed' or assignment.get('replacement_id')!=cid
            or not base or base['id'] in affected or base.get('status')!='retracted' or base.get('retraction')
            or not base.get('superseded_by') or not base.get('payload')):continue
        roles=current['person_split_roles']
        if current.get('person_split_original_refs')!=base['source_refs'] or _content(base,roles)!=_content(current,roles):continue
        branch_ids=list(dict.fromkeys([base['id']]+current.get('identity_reassignment_ancestors',[])+[cid]))
        branch=[claims[x] for x in branch_ids if x in claims and claims[x].get('payload')]
        # Previously erased ancestors can retain a stricter policy than the
        # still-present original. Carry those opaque limits through later loss.
        branch += [r['limits'] for r in records(store,scope) if r.get('deleted_claim_id') in branch_ids and
            r.get('limits') and claims.get(r['deleted_claim_id'],{}).get('status')=='deleted']
        expiry=[c['expires_at'] for c in branch if c.get('expires_at')]
        limits=dict(archived=any(c.get('archived') for c in branch),no_proactive=any(c.get('no_proactive') for c in branch),
            expires_at=min(expiry,key=_instant) if expiry else None)
        rid='role-recovery:'+sha256(_dump([scope,base['id'],base['version'],cid,current['version']]).encode()).hexdigest()[:24]
        row=dict(id=rid,kind='person_role_recovery',scope_id=scope,status='pending_review',version=1,
            base_id=base['id'],base_version=base['version'],entity_id=current['person_split_root'],
            deleted_claim_id=cid,deleted_claim_version=current['version']+1,branch_ids=branch_ids,
            role_fields=sorted(roles),
            limits=limits,needs_fact_review=current['status']=='needs_review',
            evidence_after_revision=store.revision(scope))
        if current['status']=='retracted':row['status']='retired_identity'
        level=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(scope,cid)).fetchone()
        if level:
            level=json.loads(level[0]);row['importance']={k:level[k] for k in ('level','category')}
        workflow.write(store,scope,rid,'person_role_recovery',row)


def _rebind_content(claim):
    from .introductions import _roles
    return sha256(_dump(_content(claim,_roles(claim))).encode()).hexdigest()


def _rebind_roots(claim):
    return sha256(_dump(claim.get('person_split_original_refs',claim.get('source_refs',[]))).encode()).hexdigest()


def _capture_rebind_ancestors(store,scope,claims,affected):
    """Keep opaque restrictions for an independently proved surviving successor.

    This cannot reconstruct a deleted claim. Its only use is to avoid making
    an already-reviewed surviving event depend on a retired proof's text.
    """
    assignments={r['id']:r for r in workflow.records(store,scope,'person_assignment')}
    prior_limits=records(store,scope)
    for cid in affected:
        old=claims[cid];assignment=assignments.get(old.get('person_assignment_id'),{})
        if (old.get('status')!='retracted' or old.get('retraction')
            or assignment.get('operation')!='identity_rebind' or assignment.get('status')!='reviewed'
            or assignment.get('replacement_id')!=cid):continue
        survivors=[c for c in claims.values() if c['id'] not in affected and c.get('status') in {'published','needs_review'}
            and cid in c.get('identity_reassignment_ancestors',[])
            and assignments.get(c.get('person_assignment_id'),{}).get('operation')=='identity_rebind'
            and assignments.get(c.get('person_assignment_id'),{}).get('status')=='reviewed'
            and _rebind_content(c)==_rebind_content(old) and _rebind_roots(c)==_rebind_roots(old)]
        if not survivors:continue
        origins={ref['source_id']:store.get_source(scope,ref['source_id']) for ref in old['person_split_original_refs']}
        if any(not s or s.get('status')!='active' for s in origins.values()):continue
        branch_ids=set(old.get('identity_reassignment_ancestors',[]))|{cid}
        branch=[claims[i] for i in branch_ids if i in claims]
        branch += [r['limits'] for r in prior_limits if r.get('deleted_claim_id') in branch_ids and r.get('limits')]
        expiry=[c['expires_at'] for c in branch if c.get('expires_at')]
        rid='role-recovery:'+sha256(_dump([scope,'identity_rebind',cid,old['version']]).encode()).hexdigest()[:24]
        row=dict(id=rid,kind='person_role_recovery',scope_id=scope,status='retired_identity',version=1,
            operation='identity_rebind',deleted_claim_id=cid,deleted_claim_version=old['version']+1,
            content_sha256=_rebind_content(old),original_refs_sha256=_rebind_roots(old),
            source_versions={sid:s['version'] for sid,s in origins.items()},
            limits=dict(archived=any(c.get('archived') for c in branch),no_proactive=any(c.get('no_proactive') for c in branch),
                expires_at=min(expiry,key=_instant) if expiry else None))
        workflow.write(store,scope,rid,'person_role_recovery',row)


def live(store,scope,rid,*,base_id=None):
    row=workflow.read(store,scope,rid)
    if not row or row.get('kind')!='person_role_recovery' or row.get('status')!='pending_review':raise RevisionConflict('Role recovery is unavailable')
    if base_id is not None and row['base_id']!=base_id:raise RevisionConflict('Recovery belongs to another event')
    base=store.get_claim(scope,row['base_id']);erased=store.get_claim(scope,row['deleted_claim_id'])
    if (not base or base.get('status')!='retracted' or base.get('version')!=row['base_version'] or not base.get('payload')
        or base.get('retraction') or not erased or erased.get('status')!='deleted' or erased.get('version')!=row['deleted_claim_version']):
        raise RevisionConflict('Original event or erased branch changed')
    for ref in base['source_refs']:
        source=store.get_source(scope,ref['source_id'])
        if not source or source.get('status')!='active':raise RevisionConflict('Original source erased')
    return row


def for_base(store,scope,cid):
    possible=[]
    for row in records(store,scope):
        if row.get('base_id')!=cid:continue
        try:possible.append(live(store,scope,row['id'],base_id=cid))
        except RevisionConflict:pass
    return possible[0] if len(possible)==1 else None


def apply_limits(claim,row):
    result=deepcopy(claim)
    for flag in ('archived','no_proactive'):result[flag]=bool(result.get(flag) or row['limits'][flag])
    dates=[d for d in (result.get('expires_at'),row['limits'].get('expires_at')) if d]
    result['expires_at']=min(dates,key=_instant) if dates else None
    return result


def automatic_allowed(claim):
    return not (claim.get('archived') or claim.get('no_proactive') or
        claim.get('expires_at') and _instant(claim['expires_at'])<=datetime.now(timezone.utc))


def review_ancestors(store,scope,base,row):
    """Exclude retired identity-only projections in this repair view only.

    These are copies of the same surviving event, not additional evidence.
    Never exempt unrelated withdrawals, privacy/expiry or changed content.
    Factual holds are copied to the replacement by the commit path.
    """
    result={base['id']}
    for cid in row['branch_ids']:
        prior=store.get_claim(scope,cid)
        if (not prior or prior.get('status')!='retracted' or prior.get('retraction') or not prior.get('payload')
            or not automatic_allowed(prior) or prior.get('person_split_base_id')!=base['id']
            or prior.get('person_split_root')!=row['entity_id'] or prior.get('person_split_roles')!=row['role_fields']
            or prior.get('person_split_original_refs')!=base['source_refs']
            or _content(base,row['role_fields'])!=_content(prior,row['role_fields'])):continue
        result.add(cid)
    return result


def ancestor_allowed(store,scope,cid,current,*,include_quiet=False):
    """A newer independently proved role need not depend on an erased old role.

    The erased branch contributes only retained restrictions. This is not a
    restoration: its text and attribution stay deleted, and the current role
    must still pass its own complete split/source/mention validation.
    """
    erased=store.get_claim(scope,cid)
    for row in records(store,scope):
        if row.get('status')!='retired_identity' or row.get('deleted_claim_id')!=cid:continue
        if row.get('operation')=='identity_rebind':
            assignment=workflow.read(store,scope,current.get('person_assignment_id','')) or {}
            if (not erased or erased.get('status')!='deleted' or erased['version']!=row['deleted_claim_version']
                or assignment.get('operation')!='identity_rebind' or assignment.get('status') not in {'applying','reviewed'}
                or assignment.get('replacement_id')!=current['id'] or cid not in current.get('identity_reassignment_ancestors',[])
                or _rebind_content(current)!=row['content_sha256'] or _rebind_roots(current)!=row['original_refs_sha256']):continue
            try:workflow.live_sources(store,scope,row['source_versions'])
            except RevisionConflict:continue
            limits=deepcopy(row['limits'])
            if include_quiet:limits['no_proactive']=False
            if automatic_allowed(limits):return True
            continue
        base=store.get_claim(scope,row['base_id'])
        if (not erased or erased.get('status')!='deleted' or erased['version']!=row['deleted_claim_version']
            or not base or not base.get('payload') or base.get('retraction') or base.get('status')!='retracted'
            or current.get('person_split_root')!=row['entity_id']
            or current.get('person_split_base_id')!=row['base_id']
            or current.get('person_split_original_refs')!=base['source_refs']
            or _content(base,row['role_fields'])!=_content(current,row['role_fields'])):continue
        if any(not (s:=store.get_source(scope,r['source_id'])) or s.get('status')!='active' for r in base['source_refs']):continue
        limited=apply_limits(base,row)
        if include_quiet:limited['no_proactive']=False
        if automatic_allowed(limited):return True
    return False


def require_fresh_proof(store,scope,row,refs):
    # Admission order is host-owned; a user-supplied event date cannot turn an
    # old pending statement into a new correction after evidence was erased.
    for ref in refs:
        source=store.get_source(scope,ref['source_id'])
        if not source or source.get('status')!='active':continue
        admissions=[('add_source',source['id'])]
        if source.get('message_id'):admissions.append(('journal_and_queue',source['message_id']))
        if any(store._db.execute('SELECT 1 FROM operations WHERE scope_id=? AND operation=? '
            'AND object_id=? AND revision>?',(scope,operation,key,row['evidence_after_revision'])).fetchone()
            for operation,key in admissions):return
    raise RevisionConflict('Role recovery needs new evidence after erasure')


def consume(store,scope,row,replacement_id):
    row={**deepcopy(row),'status':'consumed','version':row['version']+1,'replacement_id':replacement_id}
    workflow.write(store,scope,row['id'],'person_role_recovery',row)

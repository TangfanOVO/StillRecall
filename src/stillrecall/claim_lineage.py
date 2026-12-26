"""Host revision receipts route repairs; navigation is never evidence of identity.

No statement text lives here. Deleting an intermediate proof can leave an opaque
route to a surviving later fact, but cannot recreate that proof or fact.
"""
from copy import deepcopy
from hashlib import sha256

from . import workflow,introductions
from .store import RevisionConflict,ValidationError,_dump


def records(store,scope):return workflow.records(store,scope,'claim_revision_edge')


def record(store,scope,parents,child,mode,operation_revision):
    if not store._db.in_transaction:raise ValidationError('Revision edge requires its host transaction')
    row=dict(kind='claim_revision_edge',scope_id=scope,status='recorded',version=1,mode=mode,
        parent_versions={p['id']:p['version'] for p in parents},child_id=child['id'],child_version=child['version'],
        operation_revision=operation_revision)
    row['id']='claim-edge:'+sha256(_dump([scope,child['id'],operation_revision]).encode()).hexdigest()[:24]
    # Only the atomic assignment writer can stage this exact new replacement.
    assignment=workflow.read(store,scope,child['person_assignment_id']) if child.get('person_assignment_id') else None
    if (assignment and assignment.get('operation')!='identity_rebind' and assignment.get('status')=='applying' and assignment.get('replacement_id')==child['id']
        and assignment.get('entity_id')==child.get('person_split_root')):
        row['identity_origin']=dict(assignment_id=assignment['id'],root_id=assignment['entity_id'])
    workflow.write(store,scope,row['id'],'claim_revision_edge',row)
    return row


def _trusted(store,scope,edge):
    if edge.get('status')!='recorded' or edge.get('scope_id')!=scope:return False
    op=store._db.execute('SELECT operation,object_id FROM operations WHERE scope_id=? AND revision=?',
        (scope,edge['operation_revision'])).fetchone()
    return bool(op and op['operation'] in {'revise_claim','change_current_expression'} and op['object_id'] in edge['parent_versions'])


def true_change_parent(store,scope,claim_id):
    return any(e.get('mode')=='change' and claim_id in e.get('parent_versions',{}) and _trusted(store,scope,e)
        for e in records(store,scope))


def _legacy_origin(store,scope,claim):
    if not claim or not claim.get('person_assignment_id'):return None
    row=workflow.read(store,scope,claim['person_assignment_id'])
    if (row and row.get('operation')!='identity_rebind' and row.get('status')=='reviewed' and row.get('replacement_id')==claim['id']
        and row.get('entity_id')==claim.get('person_split_root')):
        return dict(assignment_id=row['id'],root_id=row['entity_id'])
    return None


def _origins(store,scope,claim,claims,edges):
    queue=[claim['id']];visited=set();used={};origins={}
    while queue:
        cid=queue.pop()
        if cid in visited:continue
        visited.add(cid)
        if len(visited)>64:return None
        incoming=edges.get(cid,[])
        if len(incoming)>1:return None
        edge=incoming[0] if incoming else None
        origin=edge.get('identity_origin') if edge else _legacy_origin(store,scope,claims.get(cid))
        if origin:
            origins[origin['assignment_id']]=origin
            if edge:used[edge['id']]=edge
            continue
        if not edge:continue  # Unverified revises fields are deliberately ignored.
        used[edge['id']]=edge
        if cid in edge['parent_versions']:return None
        queue.extend(edge['parent_versions'])
    if len({o['root_id'] for o in origins.values()})!=1:return None
    # Reject a cycle even when one arm happens to reach an otherwise valid root.
    def cyclic(cid,path):
        if cid in path:return True
        edge=next((e for e in used.values() if e['child_id']==cid),None)
        return bool(edge and not edge.get('identity_origin') and any(cyclic(p,path|{cid}) for p in edge['parent_versions']))
    if cyclic(claim['id'],set()):return None
    return list(origins.values()),used


def directory(store,scope):
    """Each offered leaf still requires a new correction of its current roles."""
    claims={c['id']:c for c in store.list_claims(scope)};edges={}
    for row in records(store,scope):
        if _trusted(store,scope,row):edges.setdefault(row['child_id'],[]).append(row)
    result={};current=introductions.live(store,scope)
    # Scope.owner_id is the account owner, not necessarily a person entity ID.
    participants={j[k] for j in workflow.records(store,scope,'job') for k in ('user_id','companion_id') if k in j}
    for claim in claims.values():
        if (not claim.get('payload') or claim.get('person_split_root')
            or claim.get('status') not in {'published','needs_review'} or claim.get('retraction')):continue
        trace=_origins(store,scope,claim,claims,edges)
        if not trace:continue
        origins,used=trace;root=origins[0]['root_id'];roles=introductions._roles(claim)
        role_states={}
        for field in roles:
            deps=[d for d in claim.get('identity_dependencies',[]) if d['field']==field]
            valid=bool(deps) and all((m:=current.get(d['mention_id'])) and m['version']==d['version']
                and m['entity_id']==roles[field] and introductions._local(m,claim['source_refs'],store,scope) for d in deps)
            inherited=False
            if valid:
                bindings,_=introductions.material_bindings(store,scope,[current[d['mention_id']] for d in deps])
                for mid in bindings:
                    mention=current.get(mid,{})
                    a=workflow.read(store,scope,mention['person_assignment_id']) if mention.get('person_assignment_id') else {}
                    if a and a.get('entity_id')==root:inherited=True
            role_states[field]=('inherited_binding' if inherited else 'independent_binding') if valid else 'requires_current_evidence'
            if roles[field] in participants:role_states[field]='host_participant'
        versions={}
        for ref in claim['source_refs']:
            s=store.get_source(scope,ref['source_id'])
            if not s or s.get('status')!='active':break
            versions[s['id']]=s['version']
        else:
            body=dict(root_id=root,claim_id=claim['id'],claim_version=claim['version'],
                origins=sorted(origins,key=lambda r:r['assignment_id']),
                edges={k:deepcopy(v) for k,v in sorted(used.items())},source_versions=versions,role_states=role_states)
            body['id']='lineage-repair:'+sha256(_dump([scope,{k:v for k,v in body.items() if k!='role_states'}]).encode()).hexdigest()[:24]
            result[claim['id']]=body
    return result


def assert_live(store,scope,receipt):
    current=directory(store,scope).get(receipt['claim_id'])
    # This batch's own root hold may change live identity qualification. The
    # reviewed leaf, host edges and sources must still be exactly the same.
    if not current or {k:v for k,v in current.items() if k!='role_states'}!={k:v for k,v in receipt.items() if k!='role_states'}:
        raise RevisionConflict('Current leaf revision provenance or identity changed')


def require_new_correction(store,scope,receipt,refs):
    after=max(e['operation_revision'] for e in receipt['edges'].values())
    for ref in refs:
        source=store.get_source(scope,ref['source_id'])
        if not source or source.get('status')!='active':continue
        pairs=[('add_source',source['id'])]
        if source.get('message_id'):pairs.append(('journal_and_queue',source['message_id']))
        if any(store._db.execute('SELECT 1 FROM operations WHERE scope_id=? AND operation=? AND object_id=? AND revision>?',
            (scope,op,key,after)).fetchone() for op,key in pairs):return
    raise RevisionConflict('Current leaf correction needs newly admitted evidence')


def expression_refs(store,scope,claim):
    """A role correction is not another attitude expression or reaffirmation."""
    if claim.get('person_assignment_id'):
        a=workflow.read(store,scope,claim['person_assignment_id'])
        if (a and a.get('status')=='reviewed' and a.get('replacement_id')==claim['id']):
            return deepcopy(a.get('expression_source_refs',claim.get('person_split_original_refs',claim['source_refs'])))
    return claim['source_refs']

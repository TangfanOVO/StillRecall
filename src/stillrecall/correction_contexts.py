"""Complete dispute review, separate from the new fact's own quotations."""
from copy import deepcopy
from hashlib import sha256
from . import workflow,introductions,source_views,claim_corrections
from .store import ValidationError,RevisionConflict,_dump


def context(store,scope,cid,user):
    claim=store.get_claim(scope,cid)
    pairs=[list(p) for p in workflow.holds(store,scope) if p[0]==cid]
    if not claim or not pairs:return None,'no_current_hold'
    records=workflow.records(store,scope,'claim_hold');sources={};anchors=[]
    denied=[c for c in introductions._restricted(store,scope) if c['id']!=cid]
    other_held=store._held_claim_ids(scope)-{cid}
    denied += [c for c in store.list_claims(scope) if c['id'] in other_held]
    for _,sid in pairs:
        source=store.get_source(scope,sid)
        if not source or source.get('status')!='active':return None,'hold_source_missing'
        if source.get('role')!='user' or source.get('speaker_id')!=user or source.get('domain')!='reality':
            return None,'hold_source_participants_mismatch'
        row=next((r for r in records if r.get('status')=='held' and r.get('claim_id')==cid
            and r.get('source_id')==sid and r.get('claim_version')==claim['version']),None)
        if not row:return None,'versioned_hold_receipt_missing'
        try:workflow.live_sources(store,scope,row['source_versions'])
        except RevisionConflict:return None,'hold_source_changed'
        view=source_views.for_claim(dict(source_refs=[dict(source_id=sid,quote=row['quote'])]),{sid:source},restricted_claims=denied)
        if not view['complete']:return None,'hold_context_restricted'
        sources[sid]=view['sources'][0]
        anchors.append(dict(hold_id=row['id'],source_id=sid,quote=row['quote'],anchor_scope=row['anchor_scope']))
    bindings=introductions.catalog(store,scope,list(sources))
    try:material,proofs=introductions.material_bindings(store,scope,bindings)
    except (ValidationError,RevisionConflict):return None,'hold_identity_context_unavailable'
    versions={sid:s['version'] for sid,s in sources.items()};versions.update(proofs)
    from .freshness import source_policy_digest
    packet=dict(claim_id=cid,claim_version=claim['version'],user_id=user,holds=pairs,
        anchors=anchors,sources=[workflow.source_payload(s) for s in sources.values()],source_versions=versions,
        identity_catalog=bindings,identity_bindings=material,source_policy_digest=source_policy_digest(store,scope,versions),
        hold_history=claim_corrections.fingerprints(store,scope,[cid]),complete=True)
    if len(_dump(packet))>24000:return None,'hold_context_capacity'
    packet['id']='hold-context:'+sha256(_dump(packet).encode()).hexdigest()
    return packet,None


def catalog(store,scope,existing,*,user_id):
    held={cid for cid,_ in workflow.holds(store,scope)};items={};blocked={};versions={};size=0
    for cid in sorted(held&set(existing)):
        packet,reason=context(store,scope,cid,user_id)
        if packet and size+len(_dump(packet))>24000:packet,reason=None,'hold_catalog_capacity'
        if reason:blocked[cid]=reason;continue
        items[cid]=packet;size+=len(_dump(packet));versions.update(packet['source_versions'])
    return dict(items=items,blocked=blocked,source_versions=versions,complete=not blocked,user_id=user_id)


def assert_catalog(store,scope,expected):
    for cid,packet in expected['items'].items():
        current,reason=context(store,scope,cid,expected['user_id'])
        if reason or current!=packet:raise RevisionConflict('Complete dispute context changed')


def reviewed(store,scope,cid,review,catalog):
    key=(review or {}).get('reviewed_hold_context_id')
    if key is None:return None
    packet=catalog['items'].get(cid)
    if not packet or key!=packet['id'] or review.get('decision')!='approve':
        raise ValidationError('Review did not acknowledge this complete dispute context')
    current,reason=context(store,scope,cid,catalog['user_id'])
    if reason or current!=packet:raise RevisionConflict('Dispute context changed before revision')
    return packet


def record_resolution(store,scope,packet,new_id,batch_id,key):
    if packet is None:return
    rid='hold-resolution:'+sha256(_dump([batch_id,key,packet['id']]).encode()).hexdigest()
    new=store.get_claim(scope,new_id)
    workflow.write(store,scope,rid,'claim_hold_resolution',dict(id=rid,status='reviewed',batch_id=batch_id,
        old_id=packet['claim_id'],new_id=new_id,reviewed_context_id=packet['id'],holds=deepcopy(packet['holds']),
        source_versions=deepcopy(packet['source_versions']),
        claim_versions={packet['claim_id']:packet['claim_version'],new_id:new['version']},
        new_fact_sources_separate=True))


def consume_reviewed(store,scope,packet,cid):
    """Use a packet validated at this publication transaction's entry.

    The batch holds the write lock throughout validation and all groups. Its
    own approved sibling writes must not replace the pre-review policy view.
    Still reject a changed/consumed target or changed dispute set and sources.
    """
    claim=store.get_claim(scope,cid)
    if (not store._db.in_transaction or packet['claim_id']!=cid or not claim
        or claim['version']!=packet['claim_version']
        or [list(p) for p in workflow.holds(store,scope) if p[0]==cid]!=packet['holds']):
        raise RevisionConflict('Reviewed dispute target or hold set changed')
    workflow.live_sources(store,scope,packet['source_versions'])
    return {sid for _,sid in packet['holds']}

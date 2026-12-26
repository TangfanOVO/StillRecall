"""Bounded RAM-only private conversation. Never a database or durable cache.

An explicit return to normal storage clears this context before new ingress.
Idle expiry also clears it. Nothing here is exported, embedded or summarized.
"""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
import time

from .store import ValidationError, RevisionConflict, _dump, _calendar_timezone

TTL_SECONDS=900
MAX_TURN_IDS=4096
_claim_view=ContextVar('private_claim_view',default=None)


@contextmanager
def claim_view(store,scope,state):
    """The ordinary eligibility graph, with RAM-only holds in this call context."""
    token=_claim_view.set((id(store),scope,state))
    from .read_phase import suspended
    try:
        with suspended():yield
    finally:_claim_view.reset(token)


def attention_claim(store,scope,claim):
    current=_claim_view.get()
    if current and current[:2]==(id(store),scope):
        overlay=current[2].get('attention_claims',{}).get(claim['id'])
        if overlay:
            # Only private quiet flags overlay live content; revisions/deletion
            # of the canonical fact cannot be undone by a private snapshot.
            claim=deepcopy(claim)
            claim['attention_policy_ids']=sorted(set(claim.get('attention_policy_ids',[]))|set(overlay.get('attention_policy_ids',[])))
            claim['attention_identity_policy_ids']=sorted(set(claim.get('attention_identity_policy_ids',[]))|set(overlay.get('attention_identity_policy_ids',[])))
            claim['no_proactive']=bool(claim.get('no_proactive')) or bool(overlay.get('no_proactive'))
    return claim


def claim_holds(store,scope):
    current=_claim_view.get()
    return set(current[2].get('suppressed_claims',{})) if current and current[:2]==(id(store),scope) else set()


def direct_claim_holds(store,scope):
    current=_claim_view.get()
    return dict(current[2].get('direct_suppressed_claims',{})) if current and current[:2]==(id(store),scope) else {}


def private_state(store,scope):
    current=_claim_view.get()
    return current[2] if current and current[:2]==(id(store),scope) else None


def current_source(store,scope,sid):
    current=_claim_view.get()
    if current and current[:2]==(id(store),scope):
        return next((s for s in current[2].get('sources',[]) if s['id']==sid),None)
    return None


def source_override(store,scope,sid):
    current=_claim_view.get()
    if current and current[:2]==(id(store),scope):
        overlay=deepcopy(current[2].get('raw_overrides',{}).get(sid))
        if overlay and not overlay.get('ephemeral'):
            canonical=store._record('sources',scope,sid)
            if not canonical or canonical.get('status')!='active' or canonical['version']!=overlay['version']:
                return None
            overlay['retired_restrictions']=list({(g['id'],g.get('start'),g.get('end')):g for g in
                overlay.get('retired_restrictions',[])+canonical.get('retired_restrictions',[])}.values())
        return overlay
    return None


def suppress_claims(state,store,scope,claim_ids):
    state.setdefault('direct_suppressed_claims',{}).update({cid:(store.get_claim(scope,cid) or {}).get('version') for cid in claim_ids})
    ids=store._expand_held_claim_ids(scope,set(state.get('suppressed_claims',{}))|set(claim_ids))
    state['suppressed_claims']={cid:(store.get_claim(scope,cid) or {}).get('version') for cid in ids}
    return sorted(ids)


def bind(state,scope,user,companion,*,now=None):
    now=time.monotonic() if now is None else now
    binding=[scope,user,companion]
    if state and state.get('binding')!=binding:raise ValidationError('Private context belongs to another conversation')
    if not state:
        state.clear();state.update(binding=binding,active=False,sources=[],turns={},expired_ids=[])
    else:expire(state,now=now)
    state['expires_at']=now+TTL_SECONDS
    return state


def clear(state,*,resume=False):
    # Keep only opaque markers for this session so an old private turn cannot
    # be silently replayed into the normal journal. No source/reply text remains.
    state['expired_ids']=state.get('expired_ids',[])+list(state.get('turns',{}))
    # Host-initiated turns have no user source ID. Bind them to this RAM
    # lifetime too, so reopening the same room cannot revive a cleared send.
    state['generation']=state.get('generation',0)+1
    state.update(last_assistant_source=None,query_context_broken=True)
    state.pop('query_resume_head',None)
    state.pop('channel_scene',None)
    # Forgetting temporary context is not permission to start recording again.
    state.update(active=False if resume else state.get('active',False),sources=[],turns={},mentions=[],notes={},note_importance={},importance_operations={},raw_overrides={},raw_corrections={},attention_policies={},attention_claims={},
        suppressed_reflections={} if resume else state.get('suppressed_reflections',{}),
        suppressed_claims={} if resume else state.get('suppressed_claims',{}),
        direct_suppressed_claims={} if resume else state.get('direct_suppressed_claims',{}))


def expire(state,*,now=None):
    now=time.monotonic() if now is None else now
    if state and now>=state.get('expires_at',0):
        clear(state)
        return True
    return False


def fingerprint(envelope):
    return sha256(_dump({k:v for k,v in envelope.items() if k!='occurred_at'}).encode()).hexdigest()


def bind_context(state, source_context):
    """One RAM window belongs to one host scene; never silently mix windows."""
    pair=[source_context['channel'],source_context['scene']]
    previous=state.get('channel_scene')
    if previous is None and state.get('sources'):
        # Legacy in-process temporary sources only belonged to default/daily.
        previous=['default','daily']
    if previous is not None and previous!=pair:
        raise ValidationError('Private window belongs to another channel/scene; use a separate host session')
    state['channel_scene']=pair


def receive(state,envelope,*,calendar_timezone='UTC',activate_session=True):
    _calendar_timezone(calendar_timezone)
    tid=envelope['message_id'];digest=fingerprint(envelope)
    if tid in state.get('expired_ids',[]):raise ValidationError('Private turn was cleared; use a new turn ID')
    previous=state['turns'].get(tid)
    if previous:
        if previous['fingerprint']!=digest:raise ValidationError('Private turn ID belongs to different input')
        if previous['source'].get('calendar_timezone',(previous.get('result') or {}).get('calendar_timezone','UTC'))!=calendar_timezone:
            raise ValidationError('A temporary turn cannot change its calendar timezone')
        return previous
    # A failed policy check quarantines one turn, not every later message.
    # Keep opaque IDs, but do not carry its body into a different private turn.
    if not state['active'] and state['turns']:
        clear(state,resume=True)
    if len(state['turns'])+len(state['expired_ids'])>=MAX_TURN_IDS:
        raise ValidationError('Temporary session reached its turn limit; start a new temporary session')
    source=dict(id='temporary-user:'+tid,source_id='temporary-user:'+tid,
        speaker_id=envelope['speaker_id'],role='user',text=envelope['text'],occurred_at=envelope['occurred_at'],
        domain='reality',origin='message',version=1,status='active',ephemeral=True,calendar_timezone=calendar_timezone)
    if activate_session:state['active']=True
    state['sources'].append(source)
    row={'fingerprint':digest,'source':source,'status':'received','turn_only':not activate_session}
    state['turns'][tid]=row
    while len(state['turns'])>16:
        old=next(iter(state['turns']));state['expired_ids'].append(old);del state['turns'][old]
    _bound(state)
    return row


def _bound(state):
    while len(state['sources'])>8 or sum(len(s['text']) for s in state['sources'])>24000:
        state['sources'].pop(0)
    source_ids={s['id'] for s in state['sources']}
    state['mentions']=[r for r in state.get('mentions',[]) if r['source_id'] in source_ids]
    state['notes']={nid:r for nid,r in list(state.get('notes',{}).items())[-8:]
        if all(not sid.startswith('temporary-') or sid in source_ids for sid in r.get('cited_source_ids',[]))}


def sources(state,store,scope):
    if expire(state):return []
    from .freshness import assert_answer_eligible
    available=[]
    for source in state['sources']:
        if source['role']=='assistant':
            try:
                from .freshness import assert_material_dependencies
                from .host_memory import assert_sources
                assert_sources(store,scope,source.get('host_source_fingerprints',{}))
                for receipt in source.get('host_material_receipts',[]):
                    assert_material_dependencies(store,scope,{'material_dependencies':receipt},allow_quiet=False)
                assert_reflections(state,source['answer_dependencies'])
                assert_answer_eligible(store,scope,source['answer_dependencies'],allow_quiet=False)
            except RevisionConflict:continue
        # Host-only dependency metadata survives copying. source_payload strips
        # it before prompting; actual quotations inherit it in delivery.
        from .source_views import for_source
        view=for_source(source)['sources'] if source.get('retired_restrictions') else [source]
        if view:available.append(deepcopy(view[0]))
    return available


def cache(state,turn_id,result):
    row=state['turns'][turn_id]
    row.update(status='prepared',result=deepcopy(result))


def assert_current(state,result):
    """Call before socket write; reset/expiry cannot race a private delivery."""
    tid=result.get('temporary_turn_id')
    if not tid:return
    if expire(state):raise RevisionConflict('Temporary context expired before send')
    row=state.get('turns',{}).get(tid)
    if not row or row.get('result',{}).get('reply')!=result['reply']:
        raise RevisionConflict('Temporary send no longer belongs to this session')
    assert_reflections(state,row['result'])
    return row


def record_sent(state,result,*,now,store=None,scope=None):
    """Only the host's successful send makes an AI message available next turn."""
    row=assert_current(state,result)
    if row is None:return
    tid=result['temporary_turn_id']
    if row.get('status')=='sent':return
    row['status']='sent'
    if row['result'].get('system_generated') or result['status'] in {'model_error','policy_error','stale'}:return
    companion=state['binding'][2];sid='temporary-ai:'+tid
    state['last_assistant_source']=sid
    state['sources'].append(dict(id=sid,source_id=sid,speaker_id=companion,role='assistant',
        text=result['reply'],occurred_at=now,domain='reality',origin='message',version=1,status='active',
        ephemeral=True,calendar_timezone=row['source'].get('calendar_timezone','UTC'),answer_dependencies={k:deepcopy(result[k]) for k in
            ('material_dependencies','selected_claim_ids','identity_evidence','view') if k in result}))
    if store is not None:
        from .reflections import commit
        commit(store,scope or state['binding'][0],row['result'],turn_id=tid,user_id=state['binding'][1],
            companion_id=companion,now=now,temporary=state)
        from .note_importance import commit as commit_importance
        commit_importance(store,scope or state['binding'][0],row['result'],turn_id=tid,now=now,temporary=state)
    _bound(state)


def assert_reflections(state,result):
    material=result.get('material_dependencies',{})
    used=set(result.get('selected_claim_ids',[]))
    for key in ('support_claim_versions','seen_claim_versions','claim_versions'):
        used.update(material.get(key,{}));used.update(result.get(key,{}))
    used.update(r['claim_id'] for r in material.get('historical_views',{}).values())
    if used & set(state.get('suppressed_claims',{})):
        raise RevisionConflict('Claim is paused in this temporary session')
    from .note_importance import assert_temporary
    assert_temporary(state,material.get('temporary_note_importance_receipts',{}))
    if set(material.get('note_importance_receipts',{})) & set(state.get('note_importance',{})):
        raise RevisionConflict('Persistent priority view was superseded in this private session')
    if set(material.get('reflection_versions',{})) & set(state.get('suppressed_reflections',{})):
        raise RevisionConflict('Understanding is paused in this temporary session')
    for nid,version in material.get('temporary_reflection_versions',{}).items():
        row=state.get('notes',{}).get(nid)
        if (not row or row.get('status')!='active' or row.get('version')!=version
                or nid in state.get('suppressed_reflections',{})):
            raise RevisionConflict('Temporary understanding changed')


def source_allowed(store,scope,source,state):
    if state is None or not source or source.get('role')!='assistant':return True
    original=store.get_source(scope,source['id']) or source
    dependencies=source.get('answer_dependencies') or {'material_dependencies':original.get('material_dependencies',{})}
    try:assert_reflections(state,dependencies)
    except RevisionConflict:return False
    return True


def claim_allowed(store,scope,claim,state):
    if state is None:return True
    return all(source_allowed(store,scope,store.get_source(scope,r['source_id']),state) for r in claim.get('source_refs',[]))


def package_allowed(store,scope,package,state):
    if state is None:return True
    return all(source_allowed(store,scope,store.get_source(scope,sid),state) for sid in package['source_versions'])

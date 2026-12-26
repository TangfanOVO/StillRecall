"""Trusted host events, final request receipts and a durable generation budget.

These helpers reuse host_turn/host_delivery. They never create a user utterance
for an AI-initiated turn and never start a provider call themselves.
"""
from copy import deepcopy
from hashlib import sha256
from contextlib import nullcontext
import time

from . import workflow, ephemeral, read_phase
from .store import ValidationError, RevisionConflict, _dump, _time


def stage_event(adapter, *, event_id, occurred_at, event_kind='proactive',
                parent_turn_id=None, task_source_ids=(), capability='conversation',
                private=False, channel='default', scene='daily'):
    if (event_kind not in {'proactive','followup'} or not isinstance(event_id,str)
            or not event_id or len(event_id)>256 or type(private) is not bool
            or channel not in adapter.channels):
        raise ValidationError('Trusted stable host event required')
    if event_kind=='followup':
        parent=workflow.read(adapter.store,adapter.scope,'host-send:'+str(parent_turn_id))
        if (not parent or parent.get('status')!='sent'
                or parent.get('user_id')!=adapter.user_id or parent.get('companion_id')!=adapter.companion_id):
            raise RevisionConflict('Followup requires confirmed parent delivery')
        turn=workflow.read(adapter.store,adapter.scope,'host:'+parent_turn_id) or {}
        if turn.get('event_kind')=='followup':raise ValidationError('A followup cannot create another followup')
    elif parent_turn_id is not None:
        raise ValidationError('Only followup has a control parent')
    if (not isinstance(task_source_ids,(tuple,list)) or len(task_source_ids)>8
            or any(not isinstance(s,str) for s in task_source_ids)
            or capability not in adapter.capabilities):
        raise ValidationError('Bounded task references and an actual host capability required')
    policy=deepcopy(adapter.channels[channel])
    from .source_policy import context
    source_context=context(dict(channel=channel,scene=scene,index_allowed=policy['index_allowed'],recap_allowed=policy['recap_allowed']))
    tid='host-event-'+sha256(_dump([adapter.scope,adapter.session_id,adapter.user_id,
        adapter.companion_id,event_kind,event_id]).encode()).hexdigest()[:32]
    event=dict(event_id=event_id,event_kind=event_kind,occurred_at=_time(occurred_at,'occurred_at'),
        parent_turn_id=parent_turn_id,task_source_ids=list(dict.fromkeys(task_source_ids)),capability=capability)
    # This is control metadata, not a user message, evidence, or acceptance.
    envelope=dict(message_id=tid,role='host_event',speaker_id=adapter.companion_id,
        text='',occurred_at=event['occurred_at'],domain='reality')
    with adapter.store._lock:
        saved=workflow.read(adapter.store,adapter.scope,'host:'+tid)
        if saved and (saved.get('status')=='deleted' or saved.get('event')!=event or private
                or saved.get('source_context')!=source_context
                or saved.get('user_id')!=adapter.user_id or saved.get('companion_id')!=adapter.companion_id):
            raise RevisionConflict('Host event changed or was erased')
        old=adapter._turns.get(tid)
        if old:
            if old.get('event')!=event or old['private']!=private or old['source_context']!=source_context:
                raise ValidationError('Host event identity cannot change')
            return dict(turn_id=tid,status=old['storage'],durable_input=False,defaults=policy)
        adapter._reserve_turn()
        adapter._turns[tid]=dict(envelope=envelope,event=event,event_kind=event_kind,source_id=None,
            private=private,storage='pending',allow_recall=False,
            expires_at=time.monotonic()+ephemeral.TTL_SECONDS,prepared=None,materials=[],receipt=None,
            host_sources={},generation=0,exposures=[],source_context=source_context,channel_policy=policy,
            context_epoch=0,needs_refresh=False,retired_exposures=[])
    return dict(turn_id=tid,status='pending',durable_input=False,defaults=policy)


@read_phase.batch
def register_request(adapter,tid,phase,system,context,*,template_version,provider_context=()):
    """Called at the final provider boundary, after all dynamic assembly.

    The built-in host uses independent requests. An external host must provide
    its retained messages through the same source-backed path, not claim a
    complete receipt while secretly appending them after this function.
    """
    if phase not in {'plan','answer','continuation','followup'} or not template_version:
        raise ValidationError('Registered host phase and template required')
    if provider_context:raise ValidationError('Retained provider context must be rebuilt from permitted sources')
    row=adapter._turn(tid)
    if not isinstance(system,str) or not isinstance(context,dict):raise ValidationError('Final request must be explicit')
    base=row.get('request_bases',{}).get(phase)
    if base is None:raise ValidationError('Request must originate in the bounded host runner')
    expected=deepcopy(base['context']);expected.pop('_host_turn_id',None)
    received=deepcopy(context);received.pop('_host_turn_id',None)
    if 'recent_conversation' in received:
        if phase=='followup':raise ValidationError('Followup cannot inherit recent dialogue')
        expected['recent_conversation']=deepcopy(row.get('recent_conversation',[]))
        expected['recent_conversation_coverage']=deepcopy(row.get('recent_coverage',{}))
    if received!=expected:raise ValidationError('Unregistered dynamic model input')
    fixed=getattr(adapter,'fixed_host_instruction','')
    allowed_system=base['system']+('\n'+fixed if fixed else '')
    if system!=allowed_system:raise ValidationError('Unregistered fixed prompt template')
    from .host_memory import assert_sources
    from .freshness import assert_material_dependencies
    from .provenance import merge_versions
    with adapter.store._lock,adapter._view(row):
        assert_sources(adapter.store,adapter.scope,row['host_sources'])
        versions={}
        for material in row['materials']:
            assert_material_dependencies(adapter.store,adapter.scope,dict(material_dependencies=material))
            merge_versions(versions,material['source_versions'])
        for sid in row['host_sources']:
            s=ephemeral.current_source(adapter.store,adapter.scope,sid) or adapter.store.get_source(adapter.scope,sid)
            if s and not s.get('ephemeral'):merge_versions(versions,{sid:s['version']})
        receipt=dict(phase=phase,template_version=template_version,
            system_sha256=sha256(system.encode()).hexdigest(),
            context_sha256=sha256(_dump(context).encode()).hexdigest(),
            input_characters=len(system)+len(_dump(context)),
            input_bytes=len(system.encode())+len(_dump(context).encode()),
            source_versions=versions,context_token=row['context_epoch'],
            coverage='complete_final_request',provider_context='independent_request')
        active=row.get('stream_invocation')
        if active is not None:
            if active['phase']!=phase or 'binding' in active:
                raise RevisionConflict('One registration per streaming request')
            from .host_stream import binding
            receipt['call_id']=active['id']
            active['binding']=binding(row)
        row.setdefault('generation_requests',[]).append(receipt)
        return deepcopy(receipt)


def _reserve(adapter,tid,phase,system,context,stream_call_id,*,external=None):
    """Reserve before dispatch; crashes/failures do not reset the root budget."""
    row=adapter._turn(tid);event=row.get('event',{})
    root=event.get('parent_turn_id') if event.get('event_kind')=='followup' else tid
    root=root or tid
    persist=row['storage']=='persist'
    if row.get('stream_invocation') is not None:
        raise RevisionConflict('Finish the current streaming request first')
    if stream_call_id is not None:
        if (not isinstance(stream_call_id,str) or not stream_call_id.strip() or len(stream_call_id)>256
                or phase not in ('answer','continuation','followup') or row['storage']=='pending'
                or (phase=='followup')!=(tid!=root)):
            raise ValidationError('Invalid streaming request')
    key='host-generation-budget:'+root
    request_hash=sha256(_dump([phase,system,context]).encode()).hexdigest()
    with adapter.store._transaction(adapter.scope) if persist else nullcontext():
        ledger=workflow.read(adapter.store,adapter.scope,key) if persist else row.get('generation_budget')
        if ledger and ledger.get('status')=='deleted':raise RevisionConflict('Generation input or output was erased')
        ledger=ledger or dict(id=key,kind='host_generation_budget',status='active',root_turn_id=root,
            attempts=[],source_versions={},claim_versions={})
        earlier=[a for a in ledger['attempts'] if a['turn_id']==tid]
        if any(('external' in a)!=(external is not None) for a in earlier):
            raise RevisionConflict('Do not mix external and built-in requests in one turn')
        if stream_call_id is not None:
            delivery=workflow.read(adapter.store,adapter.scope,'host-send:'+tid) if persist else row['receipt']
            if delivery:
                stream=delivery.get('stream',{})
                if (stream.get('status')!='open' or
                        stream['chunks'] and stream['chunks'][-1]['status']!='sent'):
                    raise RevisionConflict('Reconcile delivery before any further generation')
            prior_calls=[a['stream_call_id'] for a in earlier if 'stream_call_id' in a]
            if (any(a.get('stream_call_id')==stream_call_id for a in earlier)
                    or any(a['status']!='completed' for a in earlier)
                    or phase=='continuation' and (not prior_calls or not delivery or
                        prior_calls[-1]!=next((r.get('call_id') for r in
                            reversed(row.get('generation_requests',()))),None))
                    or phase=='answer' and any(a['phase']!='plan' for a in earlier)):
                raise RevisionConflict('Streaming generation already reserved or out of order')
            previous=None
        else:
            if any('stream_call_id' in a for a in earlier):
                raise RevisionConflict('Cannot replay a stream as a whole generation')
            previous=next((a for a in earlier if a['phase']==phase),None)
        if previous:
            if previous['request_sha256']!=request_hash or previous.get('status')!='completed':
                raise RevisionConflict('Generation attempt cannot be repeated; retained budget requires reconciliation')
            row.setdefault('request_bases',{})[phase]=dict(system=system,context=deepcopy(context))
            return None,deepcopy(previous['result'])
        parent_count=sum(a['turn_id']==root for a in ledger['attempts'])
        child_count=len(ledger['attempts'])-parent_count
        if (len(ledger['attempts'])>=4 or tid==root and parent_count>=3
                or tid!=root and (child_count>=1 or phase!='followup')):
            raise ValidationError('Durable host generation budget exhausted')
        attempt=dict(turn_id=tid,phase=phase,status='dispatching',request_sha256=request_hash)
        if stream_call_id is not None:
            attempt['stream_call_id']=stream_call_id
            if persist:
                from .host_memory import assert_sources
                from .provenance import merge_versions
                assert_sources(adapter.store,adapter.scope,row['host_sources'])
                merge_versions(ledger['source_versions'],{sid:adapter.store.get_source(adapter.scope,sid)['version']
                    for sid in row['host_sources']})
        if external is not None:attempt['external']=external
        ledger['attempts'].append(attempt)
        for material in row['materials']:
            from .provenance import merge_versions
            merge_versions(ledger['source_versions'],material['source_versions'])
        if row.get('source_id'):ledger['source_versions'][row['source_id']]=1
        if persist:workflow.write(adapter.store,adapter.scope,key,'host_generation_budget',ledger)
        else:row['generation_budget']=deepcopy(ledger)
    row.setdefault('request_bases',{})[phase]=dict(system=system,context=deepcopy(context))
    if stream_call_id is not None:
        row['stream_invocation']=dict(id=stream_call_id,phase=phase)
    return (row,key,attempt),None


def _settle(adapter,lease):
    row,key,attempt=lease
    tid=attempt['turn_id']
    stream_call_id=attempt.get('stream_call_id')
    persist=row['storage']=='persist'
    phase=attempt['phase']
    if stream_call_id is not None:row.pop('stream_invocation',None)
    with adapter.store._transaction(adapter.scope) if persist else nullcontext():
        saved=workflow.read(adapter.store,adapter.scope,key) if persist else row['generation_budget']
        if saved and saved.get('status')!='deleted':
            target=next(a for a in saved['attempts'] if a['turn_id']==tid and a['phase']==phase
                        and a.get('stream_call_id')==stream_call_id)
            target.update(attempt)
            if persist:workflow.write(adapter.store,adapter.scope,key,'host_generation_budget',saved)
            else:row['generation_budget']=saved


def infer(adapter,tid,phase,system,context,generate,*,stream_call_id=None):
    """Reserve before dispatch; crashes/failures do not reset the root budget."""
    lease,previous=_reserve(adapter,tid,phase,system,context,stream_call_id)
    if lease is None:return previous
    row,_,attempt=lease
    try:
        row['provider_dispatches']=row.get('provider_dispatches',0)+1
        with read_phase.suspended(local_phases=True):result=generate(phase,system,deepcopy(context))
        if stream_call_id is not None and 'binding' not in row['stream_invocation']:
            raise RevisionConflict('Missing registered stream input')
        from .host_runner import _object
        result=_object(result)
    except Exception as exc:
        attempt.update(status='failed',error_type=type(exc).__name__)
        raise
    else:
        attempt.update(status='completed')
        if stream_call_id is None:attempt['result']=deepcopy(result)
        return result
    finally:
        _settle(adapter,lease)


def discard_followup(adapter,tid):
    key='host-followup:'+tid
    # Recovery already owns the transaction that discards the draft. Keep its
    # followup invalidation atomic; do not open a second SQLite transaction.
    with (nullcontext() if adapter.store._db.in_transaction else adapter.store._transaction(adapter.scope)):
        old=workflow.read(adapter.store,adapter.scope,key)
        if old and old.get('status')=='waiting_for_parent':
            old.update(status='discarded',reason_code='draft_discarded')
            workflow.write(adapter.store,adapter.scope,key,'host_followup',old)


def _followup_matches(pending,parent):
    return bool(pending and parent and pending.get('draft_binding')
        and parent.get('followup_binding')==pending['draft_binding']
        and parent.get('context_token')==pending.get('context_token')
        and parent.get('body_sha256')==pending.get('parent_body_sha256'))


def bind_followup(adapter,tid,receipt):
    """Inside the same transaction as the first immutable send intent."""
    pending=workflow.read(adapter.store,adapter.scope,'host-followup:'+tid)
    if not pending or pending.get('status')=='discarded':return
    if pending.get('status')!='waiting_for_parent':raise RevisionConflict('Followup is not a live draft')
    receipt['followup_binding']=pending.get('draft_binding')
    if not _followup_matches(pending,receipt):raise RevisionConflict('Followup belongs to a discarded draft')


def prepare_followup(adapter,tid,request,*,body=None):
    """Keep control IDs only; parent prose/candidates never become child input."""
    if not request:
        discard_followup(adapter,tid)
        return None
    row=adapter._turn(tid)
    if row.get('event_kind')=='followup' or row['storage']!='persist':
        raise ValidationError('This turn cannot persist a followup')
    from .provenance import special
    if not special({'host_material_receipts':row['materials']}):
        raise ValidationError('Extra generation is only for a special-access commitment')
    if not isinstance(request,dict) or set(request)!={'task_source_ids','capability'}:
        raise ValidationError('Followup carries source handles and capability only')
    ids=request['task_source_ids']
    if (not isinstance(ids,list) or not 1<=len(ids)<=8 or len(set(ids))!=len(ids)
            or any(not isinstance(s,str) for s in ids) or request['capability'] not in adapter.capabilities):
        raise ValidationError('Followup needs bounded independent task evidence')
    # A model may choose handles it was offered, but cannot invent new grants.
    offered=set(row['host_sources'])|{sid for m in row['materials'] for sid in m['source_versions']}
    versions={}
    from .recaps import generation_source
    for sid in ids:
        source=adapter.store.get_source(adapter.scope,sid)
        if (sid not in offered or not source or source.get('role')!='user'
                or source.get('speaker_id')!=adapter.user_id or source.get('domain')!='reality'
                or source.get('scene')!=row['source_context']['scene']
                or source.get('channel')!=row['source_context']['channel']
                or not source.get('index_allowed',True)):
            raise ValidationError('Followup task is not independent allowed user evidence')
        view=generation_source(adapter.store,adapter.scope,sid)
        if not view or view.get('is_excerpt'):
            raise ValidationError('Followup task needs an unambiguous whole permitted source')
        versions[sid]=source['version']
    record=dict(id='host-followup:'+tid,kind='host_followup',status='waiting_for_parent',
        parent_turn_id=tid,task_source_ids=ids,capability=request['capability'],
        source_versions=versions,claim_versions={},context_token=row['context_epoch'],
        parent_body_sha256=sha256((body or '').encode()).hexdigest())
    record['draft_binding']=sha256(_dump(record).encode()).hexdigest()
    with adapter.store._transaction(adapter.scope):
        old=workflow.read(adapter.store,adapter.scope,record['id'])
        if old and old.get('status')!='discarded' and any(old.get(k)!=record[k] for k in ('source_versions','task_source_ids','capability','draft_binding')):
            raise RevisionConflict('Followup identity cannot change')
        if not old or old.get('status')=='discarded':
            if old:record['discarded_bindings']=[*old.get('discarded_bindings',[]),old.get('draft_binding')]
            workflow.write(adapter.store,adapter.scope,record['id'],'host_followup',record)
    return record


def clean_context(adapter,tid):
    row=adapter._turn(tid);event=row.get('event',{})
    if event.get('event_kind')!='followup':raise ValidationError('Clean followup event required')
    from .recaps import generation_source
    from .host_memory import source_fingerprint
    parent=workflow.read(adapter.store,adapter.scope,'host-followup:'+event['parent_turn_id'])
    sent=workflow.read(adapter.store,adapter.scope,'host-send:'+event['parent_turn_id'])
    if (not parent or parent.get('status') not in {'waiting_for_parent','not_sent','delivery_unknown','dispatching'}
            or not sent or sent.get('status')!='sent' or not _followup_matches(parent,sent)):
        raise RevisionConflict('Followup task unavailable or belongs to an old draft')
    sources=[]
    for sid,version in parent['source_versions'].items():
        s=adapter.store.get_source(adapter.scope,sid)
        view=generation_source(adapter.store,adapter.scope,sid)
        if not s or s['version']!=version or not view or view.get('is_excerpt'):
            raise RevisionConflict('Independent followup task changed')
        sources.append(workflow.source_payload(view))
        row['host_sources'][sid]=source_fingerprint(adapter.store,adapter.scope,sid)
    if len(_dump(sources))>16000:raise ValidationError('Clean followup context exceeds its budget')
    return dict(task_sources=sources,participants=dict(user_id=adapter.user_id,companion_id=adapter.companion_id),
        capability=dict(id=event['capability'],description=adapter.capabilities[event['capability']]),
        memory=dict(context_token=row['context_epoch'],eligible_used_claim_ids=[],core_background={},reads=[]))


def resume_followup(adapter,tid,*,generate,transport,now):
    pending=workflow.read(adapter.store,adapter.scope,'host-followup:'+tid)
    if not pending or pending.get('status') not in {'waiting_for_parent','not_sent','delivery_unknown','dispatching'}:return None
    parent=workflow.read(adapter.store,adapter.scope,'host-send:'+tid)
    if not parent or parent.get('status')!='sent':return None
    if not _followup_matches(pending,parent):raise RevisionConflict('Followup is not bound to the sent parent')
    row=adapter._turn(tid)
    child=stage_event(adapter,event_id='followup:'+tid,event_kind='followup',parent_turn_id=tid,
        task_source_ids=pending['task_source_ids'],capability=pending['capability'],occurred_at=parent['resolved_at'],
        channel=row['source_context']['channel'],scene=row['source_context']['scene'])
    adapter.decide(child['turn_id'],storage='persist',allow_recall=False)
    from .host_runner import run_turn
    outcome=run_turn(adapter,child['turn_id'],generate=generate,transport=transport,now=now)
    with adapter.store._transaction(adapter.scope):
        pending=workflow.read(adapter.store,adapter.scope,'host-followup:'+tid)
        if pending and pending.get('status') in {'waiting_for_parent','not_sent','delivery_unknown','dispatching'} and _followup_matches(pending,parent):
            pending.update(status=outcome['status'],child_turn_id=child['turn_id'],
                delivery_id=(outcome.get('receipt') or {}).get('id'),
                intake_status='queued' if outcome['status']=='sent' else 'not_yet_sent')
            workflow.write(adapter.store,adapter.scope,pending['id'],'host_followup',pending)
    return outcome

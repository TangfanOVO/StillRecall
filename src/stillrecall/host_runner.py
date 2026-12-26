"""Bounded trusted-host orchestration; the host supplies model and transport.

No provider selection, semantic classifier, retry loop, or answer templates.
Storage/recall are decided by the host before calling run_turn.
"""
from copy import deepcopy
import json

from . import host_protocol, workflow, ephemeral
from .store import ValidationError, RevisionConflict

_ACTIONS=('raw_corrections','claim_corrections','note_corrections','attention_changes')


def _object(value):
    if isinstance(value,str):
        if len(value)>32000:raise ValidationError('Host output exceeds budget')
        from .grounding import _unique
        try:value=json.loads(value,object_pairs_hook=_unique)
        except ValueError as exc:raise ValidationError('Host output must be JSON') from exc
    if not isinstance(value,dict):raise ValidationError('Host output must be an object')
    return value


def _sources(value):
    rows=[]
    if isinstance(value,dict):
        if {'id','text','role'}<=value.keys():rows.append(value)
        for item in value.values():rows.extend(_sources(item))
    elif isinstance(value,list):
        for item in value:rows.extend(_sources(item))
    return rows


def _target(adapter,tid,target,context):
    """Locate a quote in an actually exposed source range, not the whole DB."""
    sid=target['source_id'];quote=target['quote']
    row=adapter._turn(tid)
    with adapter._view(row):
        source=ephemeral.current_source(adapter.store,adapter.scope,sid) or adapter.store.get_source(adapter.scope,sid)
    if not source or not isinstance(quote,str) or not quote:raise ValidationError('Missing source target')
    a,b=target.get('start'),target.get('end')
    if a is None and b is None:
        if source['text'].count(quote)!=1:raise ValidationError('Target quote needs unique position')
        a=source['text'].index(quote);b=a+len(quote)
    if type(a) is not int or type(b) is not int or source['text'][a:b]!=quote:raise ValidationError('Target range differs from quote')
    visible=[s for s in _sources(context) if s['id']==sid and s.get('version')==source['version'] and quote in s['text']]
    if not any(s.get('text')==source['text'] or any(p['start']<=a<b<=p['end'] for p in s.get('spans',[])) for s in visible):
        raise ValidationError('Target range was not expanded')
    return dict(source_id=sid,source_version=source['version'],start=a,end=b,quote=quote,
                **({'context_quote':target['context_quote']} if 'context_quote' in target else {}))


def read_selection(adapter,tid,plan,packet,operation,*,refreshed=False):
    """Used identically initially and after context retirement; no old grants."""
    refs=plan.get('identity_refs',{})
    keys=('claim_ids','source_ids','quiet_reads','quiet_raw_reads','note_reads','topic_ids','query_sets','source_neighborhoods')
    if any(not isinstance(plan.get(k,[]),list) for k in keys):raise ValidationError('Read selection must use lists')
    if sum(len(plan.get(k,[])) for k in (*keys[:5],'source_neighborhoods'))>6 or len(plan.get('topic_ids',[]))>3:raise ValidationError('Host read budget exceeded')
    readable=packet.get('readable',{});chosen={}
    allowed=dict(claim_ids=set(readable.get('claim_ids',[])),source_ids=set(readable.get('source_ids',[])),
        topic_ids={x['id'] for x in packet.get('preference_directory',{}).get('items',[])},
        query_sets={x['id'] for x in packet.get('query_sets',[])},source_neighborhoods=set(readable.get('source_ids',[])))
    for key,offered in allowed.items():
        chosen[key]=[x for x in plan.get(key,[]) if isinstance(x,str) and x in offered]
        for x in plan.get(key,[]):
            if x not in chosen[key]:
                if refreshed:operation(key,lambda:dict(status='no_longer_offered'),status='skipped')
                else:operation(key,lambda:(_ for _ in ()).throw(ValidationError('Material no longer offered')))
    quiet_ids={h['id'] for h in packet.get('quiet_hooks',[])}
    chosen['quiet_reads']=[x for x in plan.get('quiet_reads',[]) if isinstance(x,dict) and x.get('claim_id') in quiet_ids]
    if len(chosen['quiet_reads'])!=len(plan.get('quiet_reads',[])):
        if refreshed:operation('quiet_reads',lambda:dict(status='no_longer_offered'),status='skipped')
        else:operation('quiet_reads',lambda:(_ for _ in ()).throw(ValidationError('Quiet material not offered')))
    if 'repeat_lookup_quote' in plan:
        quote=plan['repeat_lookup_quote']
        if not isinstance(quote,str) or not quote.strip():raise ValidationError('Repeat lookup requires a current query quote')
        chosen['repeat_lookup_quote']=quote
    if any(chosen.values()):operation('read',lambda:adapter.read(tid,**chosen,identity_refs=refs))
    raw_handles=[(p['id'],h['source_id'],h['start'],h['end']) for p in packet.get('attention_policies',[]) for h in p.get('raw_handles',[])]
    offered_raw=[r for r in plan.get('quiet_raw_reads',[]) if isinstance(r,dict) and
        tuple(r.get(k) for k in ('policy_id','source_id','start','end')) in raw_handles]
    for request in plan.get('quiet_raw_reads',[]):
        if refreshed and isinstance(request,dict) and tuple(request.get(k) for k in ('policy_id','source_id','start','end')) not in raw_handles:
            operation('quiet_raw_read',lambda:dict(status='no_longer_offered'),status='skipped');continue
        operation('quiet_raw_read',lambda request=request:adapter.read_quiet_raw(tid,[request],identity_refs=refs,refreshed=refreshed))
    note_ids=[h['id'] for h in packet.get('quiet_note_hooks',[])]
    for request in plan.get('note_reads',[]):
        if refreshed and isinstance(request,dict) and request.get('note_id') not in note_ids:
            operation('note_read',lambda:dict(status='no_longer_offered'),status='skipped');continue
        operation('note_read',lambda request=request:adapter.read_notes(tid,[request],refreshed=refreshed))
    # A state change must not launder an initially unoffered typed request.
    # Current qualification and identity permission are still rechecked later.
    return dict(deepcopy(plan),**chosen,quiet_raw_reads=deepcopy(offered_raw),
        note_reads=[deepcopy(r) for r in plan.get('note_reads',[]) if isinstance(r,dict) and r.get('note_id') in note_ids])


from .stored_inputs import run as stored_operation

@stored_operation
def run_turn(adapter,tid,*,generate,transport,now,baseline_source_ids=None):
    row=adapter._turn(tid)
    started=row.get('provider_dispatches',0)
    marker=(workflow.read(adapter.store,adapter.scope,'host-recovery:'+tid)
            if row['storage']=='persist' else row.get('recovery'))
    receipt=(workflow.read(adapter.store,adapter.scope,'host-send:'+tid)
             if row['storage']=='persist' else row.get('receipt'))
    if marker and not receipt:
        raise RevisionConflict('Recovery already attempted; retained budget requires reconciliation')
    try:return _run_turn(adapter,tid,generate=generate,transport=transport,now=now,baseline_source_ids=baseline_source_ids)
    except RevisionConflict:
        if row.get('receipt') or workflow.read(adapter.store,adapter.scope,'host-send:'+tid) or row.get('event_kind')=='followup':raise
        from . import host_requests,raw_corrections
        ledger=(workflow.read(adapter.store,adapter.scope,'host-generation-budget:'+tid)
                if row['storage']=='persist' else row.get('generation_budget')) or {}
        attempts=ledger.get('attempts',[])
        if (ledger.get('status')=='deleted' or not any(a.get('status')=='completed' for a in attempts)
                or len(attempts)>=3 or any(a['phase']=='continuation' for a in attempts)):
            raise
        source=(adapter.store.get_source(adapter.scope,row['source_id']) if row.get('source_id') else None)
        if row.get('source_id') and (not source or source.get('status')!='active' or raw_corrections.guards(source)):
            raise
        before=row.get('provider_dispatches',0)-started
        result=_recover_turn(adapter,tid,generate=generate,transport=transport,now=now,ledger=ledger,baseline_source_ids=baseline_source_ids)
        result['generation_calls']+=before
        return result


def _recover_turn(adapter,tid,*,generate,transport,now,ledger,baseline_source_ids=None):
    from . import host_requests
    from .provenance import special
    row=adapter._turn(tid)
    marker=dict(id='host-recovery:'+tid,kind='host_recovery',status='attempted',
        discarded_context=row['context_epoch'],source_versions={},claim_versions={})
    if row['storage']=='persist':
        with adapter.store._transaction(adapter.scope):
            if workflow.read(adapter.store,adapter.scope,marker['id']):raise RevisionConflict('Only one recovery is allowed')
            host_requests.discard_followup(adapter,tid)
            workflow.write(adapter.store,adapter.scope,marker['id'],'host_recovery',marker)
    else:row['recovery']=marker
    packet=adapter.restart_context(tid,discarded_token=row['context_epoch'])
    plan=next((a.get('result',{}) for a in ledger['attempts'] if a['phase']=='plan' and a['status']=='completed'),{})
    operations=[]
    def operation(name,fn,*,status='ok'):
        try:
            result=fn();operations.append(dict(operation=name,status=status));return result
        except (ValidationError,RevisionConflict,KeyError,TypeError,ValueError):
            operations.append(dict(operation=name,status='rejected'));return None
    refs=adapter.refreshed_identity_refs(tid,plan.get('identity_refs',{}))
    replay=dict(plan,identity_refs=refs)
    read_selection(adapter,tid,replay,packet,operation,refreshed=True)
    pending=workflow.read(adapter.store,adapter.scope,'host-continuation:'+tid) or row.get('continuation_pending') or {}
    actions=[{k:r.get(k) for k in ('operation','status','result_status','unchanged')} for r in pending.get('changes',[])]
    with adapter._view(row):
        source=(ephemeral.current_source(adapter.store,adapter.scope,row['source_id']) or adapter.store.get_source(adapter.scope,row['source_id'])) if row.get('source_id') else None
        current=workflow.source_payload(source) if source else None
    ctx=dict(current_source=current,memory=adapter.answer_materials(tid),tool_receipts=operations,action_receipts=actions,
        host_event=deepcopy(row.get('event')),storage_guidance=dict(
            special_access_not_extractable=special({'host_material_receipts':row['materials']}),capabilities=deepcopy(adapter.capabilities)),
        _host_turn_id=tid)
    ctx['recent_conversation']=adapter.recent_conversation(tid,baseline_source_ids=baseline_source_ids)
    row['recent_conversation']=deepcopy(ctx['recent_conversation'])
    ctx['recent_conversation_coverage']=deepcopy(row.get('recent_coverage',{}))
    before=row.get('provider_dispatches',0)
    answer=host_requests.infer(adapter,tid,'continuation',host_protocol.CONTINUE,ctx,generate)
    if any(answer.get(k) for k in _ACTIONS):raise ValidationError('Recovery cannot repeat or add actions')
    host_requests.prepare_followup(adapter,tid,answer.get('followup'),body=answer.get('body'))
    from .surfacing import reconcile_mentions
    used,_=reconcile_mentions(adapter.store,adapter.scope,answer.get('body'),answer.get('used_claim_ids',[]),ctx['memory'])
    receipt=adapter.begin_send(tid,answer['body'],now=now(),used_claim_ids=used,context_token=ctx['memory']['context_token'])
    calls=row.get('provider_dispatches',0)-before
    try:
        delivered=transport(deepcopy(receipt))
        if type(delivered) is not bool:raise ValidationError('Transport must report actual delivery as bool')
    except Exception as exc:
        return dict(status='delivery_unknown',error_type=type(exc).__name__,delivery_id=receipt['id'],generation_calls=calls,operations=operations)
    receipt=adapter.confirm_send(tid,attempt=receipt['attempt'],delivered=delivered,now=now())
    return _after_send(adapter,tid,dict(status=receipt['status'],receipt=receipt,generation_calls=calls,operations=operations),generate=generate,transport=transport,now=now)


def _run_turn(adapter,tid,*,generate,transport,now,baseline_source_ids=None):
    """generate(phase, system, context)->dict; transport(receipt)->bool.

    A transport exception means unknown delivery. Never resend automatically.
    Callbacks must start independent model contexts; no retained old messages.
    """
    row=adapter._turn(tid)
    if row['storage']=='pending':raise ValidationError('Host must decide storage and recall first')
    old=(workflow.read(adapter.store,adapter.scope,'host-send:'+tid)
         if row['storage']=='persist' else row.get('receipt'))
    if old:
        # Reconciliation belongs to the trusted transport, never regeneration.
        if 'stream' in old:
            raise RevisionConflict('Use stream_status for streamed deliveries')
        if old['status']=='not_sent':
            receipt=adapter.begin_send(tid,old['body'],now=now(),used_claim_ids=old.get('used_claim_ids',[]),context_token=old.get('context_token'))
            try:
                delivered=transport(deepcopy(receipt))
                if type(delivered) is not bool:raise ValidationError('Transport must report actual delivery as bool')
            except Exception as exc:
                return dict(status='delivery_unknown',error_type=type(exc).__name__,delivery_id=receipt['id'],generation_calls=0,operations=[])
            receipt=adapter.confirm_send(tid,attempt=receipt['attempt'],delivered=delivered,now=now())
            return _after_send(adapter,tid,dict(status=receipt['status'],receipt=receipt,generation_calls=0,operations=[]),generate=generate,transport=transport,now=now)
        return _after_send(adapter,tid,dict(status=old['status'],receipt=deepcopy(old),generation_calls=0,operations=[]),generate=generate,transport=transport,now=now)
    operations=[];calls=0
    def operation(name,fn,*,status='ok'):
        try:
            value=fn();operations.append(dict(operation=name,status=status,result_status=value.get('status') if isinstance(value,dict) else None,
                unchanged=bool(value.get('unchanged')) if isinstance(value,dict) else False));return value
        except (ValidationError,RevisionConflict,KeyError,TypeError,ValueError) as exc:
            operations.append(dict(operation=name,status='rejected',error_type=type(exc).__name__,reason=str(exc)));return None
    def infer(phase,prompt,context):
        nonlocal calls
        from . import host_requests
        from .provenance import special
        context=deepcopy(context)
        context['_host_turn_id']=tid
        if phase!='followup':
            context['host_event']=deepcopy(row.get('event'))
            # The formal runner, not only a preview wrapper, supplies recent
            # originals on the first request and rechecks them before answering.
            context['recent_conversation']=adapter.recent_conversation(tid,baseline_source_ids=baseline_source_ids)
            row['recent_conversation']=deepcopy(context['recent_conversation'])
            context['recent_conversation_coverage']=deepcopy(row.get('recent_coverage',{}))
            context['storage_guidance']=dict(
                special_access_not_extractable=special({'host_material_receipts':row['materials']}),
                capabilities=deepcopy(adapter.capabilities))
        before=row.get('provider_dispatches',0)
        try:return host_requests.infer(adapter,tid,phase,prompt,context,generate)
        finally:calls+=row.get('provider_dispatches',0)-before
    def current_source():
        if not row.get('source_id'):return None
        with adapter._view(row):
            source=ephemeral.current_source(adapter.store,adapter.scope,row['source_id']) or adapter.store.get_source(adapter.scope,row['source_id'])
            return workflow.source_payload(source)
    pending=(workflow.read(adapter.store,adapter.scope,'host-continuation:'+tid) if row['storage']=='persist' else row.get('continuation_pending'))
    if pending and pending.get('status')=='deleted':raise RevisionConflict('Continuation evidence was erased')
    if row.get('event_kind')=='followup':
        from .host_requests import clean_context
        ctx=clean_context(adapter,tid)
        answer=infer('followup',host_protocol.FOLLOWUP,ctx)
        if any(answer.get(k) for k in _ACTIONS) or answer.get('followup'):
            raise ValidationError('Clean followup cannot perform actions or create children')
    elif pending:
        operations.extend(deepcopy(pending['operations']))
        packet=adapter.restart_context(tid,discarded_token=row['context_epoch'])
        refs=adapter.refreshed_identity_refs(tid,pending['identity_refs'])
        if refs:
            refreshed=operation('refresh_binding',lambda:adapter.suggest(tid,identity_refs=refs,**row.get('lookup_options',{})))
            if refreshed is not None:packet=refreshed
        read_selection(adapter,tid,pending['replay_plan'],packet,operation,refreshed=True)
        ctx=dict(current_source=current_source(),memory=adapter.answer_materials(tid),tool_receipts=deepcopy(operations),action_receipts=deepcopy(pending['changes']))
        answer=infer('continuation',host_protocol.CONTINUE,ctx)
        if any(answer.get(k) for k in _ACTIONS):raise ValidationError('Continuation cannot request more mutations')
    else:
        packet=adapter.suggest(tid,**row.get('lookup_options',{}))
        plan=infer('plan',host_protocol.PLAN,dict(current_source=current_source(),memory=packet))
        if any(plan.get(k) for k in _ACTIONS):raise ValidationError('Plan selects materials; mutations belong to answer phase')
        refs=plan.get('identity_refs',{})
        if plan.get('mentions'):
            quiet_ids={h['id'] for h in packet.get('quiet_hooks',[])}
            quiet=[r for r in plan.get('quiet_reads',[]) if isinstance(r,dict) and r.get('claim_id') in quiet_ids]
            updates=operation('bind_people',lambda:adapter.bind_people(tid,plan['mentions'],quiet_reads=quiet))
            # Discard only the rejected proposal's local handle. Do not turn a
            # mixed batch into a failed refresh or drop an independent person.
            if updates and isinstance(refs,dict):
                rejected={'@'+m['key'] for m,u in zip(plan['mentions'],updates)
                          if u.get('status')!='bound' and isinstance(m,dict) and isinstance(m.get('key'),str)}
                if rejected:
                    refs={k:v for k,v in refs.items() if not isinstance(v,str) or v not in rejected}
                    plan=dict(plan,identity_refs=refs)
            refreshed=operation('refresh_binding',lambda:adapter.suggest(tid,identity_refs=refs,**row.get('lookup_options',{})))
            if refreshed is not None:packet=refreshed
        replay_plan=read_selection(adapter,tid,plan,packet,operation)
        if plan.get('answer_questions'):operation('clarification',lambda:adapter.answer_clarifications(tid,plan['answer_questions']))
        def context(actions=()):
            return dict(current_source=current_source(),memory=adapter.answer_materials(tid),
                        tool_receipts=deepcopy(operations),action_receipts=deepcopy(list(actions)))
        ctx=context();answer=infer('answer',host_protocol.ANSWER,ctx)
        if not isinstance(answer.get('body'),str) or not answer['body'].strip():raise ValidationError('Host body required')
        if row.get('event_kind') and any(answer.get(k) for k in _ACTIONS):
            raise ValidationError('Host events are not user correction or acceptance evidence')
        changes=[]
        if any(not isinstance(answer.get(k,[]),list) for k in _ACTIONS) or sum(len(answer.get(k,[])) for k in _ACTIONS)>8:
            raise ValidationError('Bounded action lists required')
        for key in _ACTIONS:
            for request in answer.get(key,[]):
                def apply(key=key,request=request):
                    if row['needs_refresh'] and row['allow_recall']:
                        current_packet=adapter.refresh_action_context(tid,identity_refs=refs)
                        read_selection(adapter,tid,replay_plan,current_packet,operation,refreshed=True)
                    if key=='raw_corrections':
                        units=[]
                        for unit in request.get('preserved_units',[]):
                            located=_target(adapter,tid,dict(unit,source_id=request['source_id']),ctx)
                            units.append({k:located[k] for k in ('quote','start','end')})
                        return adapter.correct_raw(tid,**_target(adapter,tid,request,ctx),correction_quote=request['correction_quote'],
                            preserved_units=units,identity_refs=refs)
                    if key=='claim_corrections':
                        if request['claim_id'] not in ctx['memory']['eligible_used_claim_ids']:raise ValidationError('Correction claim was not expanded')
                        packages=dict(ctx['memory']['core_background'])
                        for read in ctx['memory']['reads']:packages.update(read.get('evidence',{}))
                        before=packages[request['claim_id']]['claim'];current=adapter.store.get_claim(adapter.scope,request['claim_id'])
                        if not current or current['version']!=before['version']:raise RevisionConflict('Expanded claim changed before action')
                        return adapter.correct_claim(tid,claim_id=request['claim_id'],correction_quote=request['correction_quote'],identity_refs=refs)
                    if key=='note_corrections':
                        notes=[*ctx['memory'].get('ai_notes',[]),*[n for r in ctx['memory']['reads'] for n in r.get('ai_notes',[])]]
                        before=next((n for n in notes if n['id']==request['note_id']),None)
                        if before is None:raise ValidationError('Correction note was not expanded')
                        current=(adapter._private.get('notes',{}).get(request['note_id']) if row['storage']=='ephemeral' else None) or workflow.read(adapter.store,adapter.scope,request['note_id'])
                        if not current or current['version']!=before['version']:raise RevisionConflict('Expanded note changed before action')
                        if row['storage']=='ephemeral' and request['note_id'] in adapter._private.get('suppressed_reflections',{}):raise RevisionConflict('Note paused in this private session')
                        return adapter.correct_note(tid,note_id=request['note_id'],correction_quote=request['correction_quote'],identity_refs=refs)
                    return adapter.set_attention(tid,action=request['action'],request_quote=request['request_quote'],
                        targets=[_target(adapter,tid,t,ctx) for t in request.get('targets',[])],policy_id=request.get('policy_id'),
                        target_scope=request.get('target_scope','content'),identity_refs=refs)
                operation(key,apply);changes.append(deepcopy(operations[-1]))
        if any(not r.get('unchanged') for r in changes):
            # Even a rejected action may have been claimed as done in the draft.
            # Reuse the existing single continuation, never guess from body words.
            pending=dict(id='host-continuation:'+tid,kind='host_continuation',status='pending',
                         identity_refs=refs,replay_plan=replay_plan,changes=changes,operations=operations,
                         source_versions={row['source_id']:1,**{sid:v for m in row['materials'] for sid,v in m['source_versions'].items()}},claim_versions={})
            if row['storage']=='persist':
                with adapter.store._transaction(adapter.scope):workflow.write(adapter.store,adapter.scope,pending['id'],'host_continuation',pending)
            else:row['continuation_pending']=deepcopy(pending)
            packet=adapter.restart_context(tid,discarded_token=ctx['memory']['context_token'])
            fresh_refs=adapter.refreshed_identity_refs(tid,refs)
            refreshed=operation('refresh_binding',lambda:adapter.suggest(tid,identity_refs=fresh_refs)) if fresh_refs else None
            if refreshed is not None:packet=refreshed
            # Each read validates its own roles, including quiet-only people.
            # Only collect/suggest retire references no longer needed there.
            read_selection(adapter,tid,replay_plan,packet,operation,refreshed=True)
            ctx=context(changes);answer=infer('continuation',host_protocol.CONTINUE,ctx)
            if any(answer.get(k) for k in _ACTIONS):raise ValidationError('Continuation cannot request more mutations')
    from .host_requests import prepare_followup
    prepare_followup(adapter,tid,answer.get('followup'),body=answer['body'])
    from .surfacing import reconcile_mentions
    used,issues=reconcile_mentions(adapter.store,adapter.scope,answer.get('body'),answer.get('used_claim_ids',[]),ctx['memory'])
    if issues:operations.append(dict(operation='mention_receipt',status='normalized',reason_codes=issues))
    receipt=adapter.begin_send(tid,answer['body'],now=now(),used_claim_ids=used,context_token=ctx['memory']['context_token'])
    if receipt['status']=='sent':return _after_send(adapter,tid,dict(status='sent',receipt=receipt,generation_calls=calls,operations=operations),generate=generate,transport=transport,now=now)
    try:
        delivered=transport(deepcopy(receipt))
        if type(delivered) is not bool:raise ValidationError('Transport must report actual delivery as bool')
    except Exception as exc:
        return dict(status='delivery_unknown',error_type=type(exc).__name__,delivery_id=receipt['id'],generation_calls=calls,operations=operations)
    receipt=adapter.confirm_send(tid,attempt=receipt['attempt'],delivered=delivered,now=now())
    return _after_send(adapter,tid,dict(status=receipt['status'],receipt=receipt,generation_calls=calls,operations=operations),generate=generate,transport=transport,now=now)


def _after_send(adapter,tid,result,*,generate,transport,now):
    if result['status']!='sent' or adapter._turn(tid).get('event_kind')=='followup':return result
    from .host_requests import resume_followup
    try:child=resume_followup(adapter,tid,generate=generate,transport=transport,now=now)
    except Exception as exc:
        result.update(followup_status='needs_attention',followup_error=type(exc).__name__)
        return result
    if child:
        result['followup']=child
        result['generation_calls']+=child.get('generation_calls',0)
    return result

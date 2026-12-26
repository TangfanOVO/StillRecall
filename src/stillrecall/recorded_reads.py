"""Explicit expression-time and library-knowledge views, never current facts."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256

from . import workflow, knowledge_history, source_views, introductions, identity_scope, qualifiers, causal_links, claim_lineage
from .store import ValidationError, RevisionConflict, _instant, _dump
from .retrieval import _stance_period_request, _tokens, _claim_entities


def package(store,scope,claim,view,*,snapshot=None):
    """Current permissions bound a past record; present approvals cannot fill it."""
    from . import person_links, statements
    current=store.get_claim(scope,claim['id'])
    correction=None
    if snapshot and current and current.get('status')=='retracted' and not current.get('retraction'):
        correction=next((e for e in claim_lineage.records(store,scope) if e.get('mode')=='correction'
            and current['id'] in e.get('parent_versions',{}) and e.get('child_id')==current.get('superseded_by')
            and claim_lineage._trusted(store,scope,e)),None)
    if (not current or not current.get('payload') or current['status'] not in {'published','superseded'} and not correction
        or current.get('archived') or current['id'] in store._held_claim_ids(scope)
        or claim.get('domain')!='reality' or claim.get('basis')=='inferred'
        or introductions._roles(current)!=introductions._roles(claim)):
        raise ValidationError('Historical record is not currently readable')
    if snapshot is None and current['status']=='superseded' and not claim_lineage.true_change_parent(store,scope,current['id']):
        raise ValidationError('A corrected extraction is not the original expression')
    if (not introductions.claim_live(store,scope,claim,include_quiet=True)
        or not person_links.claim_supported(store,scope,claim)
        or not store._dependencies_live(claim,{},domains={'reality'},observation_only=True)):
        raise ValidationError('Record identity or hard proof unavailable')
    if snapshot and (snapshot.get('status')!='recorded' or snapshot.get('projection',{}).get('held')
        or not snapshot.get('projection',{}).get('identity_available')):
        raise ValidationError('Record was not resolved at the requested system time')
    refs=claim_lineage.expression_refs(store,scope,claim) if snapshot is None else claim['source_refs']
    versions={r['source_id']:store.get_source(scope,r['source_id'])['version'] for r in refs
        if store.get_source(scope,r['source_id']) and store.get_source(scope,r['source_id']).get('status')=='active'}
    if len(versions)!=len({r['source_id'] for r in refs}):raise ValidationError('Original expression source unavailable')
    if snapshot:versions.update(snapshot['source_versions'])
    sources=workflow.live_sources(store,scope,versions)
    used={sid:sources[sid] for sid in {r['source_id'] for r in refs}}
    restricted=[c for c in introductions._restricted(store,scope,include_quiet=True) if c['id']!=current['id']]
    permitted=source_views.for_claim({**claim,'source_refs':refs},used,restricted_claims=restricted)
    if not permitted['complete']:raise ValidationError('Historical source context is restricted')
    live={c['id']:c for c in store.eligible_claims(scope,proactive=False)}
    allowed=qualifiers.allowed_fields(store,scope,current,live) if claim['kind']=='stance' else set()
    if snapshot:allowed&=set(snapshot['projection'].get('allowed_fields',[]))
    safe={k:deepcopy(claim[k]) for k in ('id','version','status','kind','basis','domain','payload','valid_from','valid_until','observed_at') if k in claim}
    safe['source_refs']=[{k:v for k,v in r.items() if k!='quote'} for r in refs]
    safe['assertion']='原表达或库内历史记录，不能作为当前事实。'
    if claim['kind']=='stance':
        # No later causal link or newly reviewed optional field backfills then.
        safe=causal_links.project_expression(safe,causal_risk=True,allowed_fields=allowed)
        safe['payload'].pop('reason_ids',None)
    elif claim.get('payload',{}).get('reason_ids'):
        raise ValidationError('Historical dependent explanation requires its own view')
    material=identity_scope.claim_material(store,scope,[claim],include_quiet=True)
    if claim['kind']=='stance':versions.update(qualifiers.proof_source_versions(store,scope,current,allowed,live))
    versions.update(material.get('source_versions',{}))
    views=[{**{k:s[k] for k in ('id','source_id','speaker_id','role','occurred_at','domain','version','origin')},
        'text':'','quotation_withheld':True} for s in used.values()]
    body=dict(claim=safe,sources=views,source_versions=versions,support_claim_versions={},
        reasons=[],reason_links=[],canonical_reason_ids=[],expression_only=False,quotation_withheld=True,
        identity_binding_versions=material.get('identity_binding_versions',{}),identity_alias_bindings=material.get('identity_alias_bindings',[]),
        time_view={**deepcopy(view),'current_claim_version':current['version'],'current_status':current['status']})
    body['statement_contract']=statements.contract(body)
    return body


def _matching(claim,row,prepared,people):
    relation=row.get('relation','fact')
    if relation in {'stance','stance_reason','intensity'} and claim['kind']!='stance':return False
    holder=row.get('asked_holder')
    if holder and claim['payload'].get('holder_id')!=prepared['participants']['user_id' if holder=='user' else 'companion_id']:return False
    # Candidate relevance is still semantic work for the reply model. These
    # lanes offer bounded candidates, never certify same-person/same-event.
    words=_tokens(row['request_quote'])&_tokens(' '.join(str(v) for k,v in claim['payload'].items() if not k.endswith('_id')))
    return bool(words or people&_claim_entities(claim))


def admit(store,scope,prepared,row,index,packet,*,limit):
    from . import delivery
    from .store import _calendar_timezone
    zone=_calendar_timezone(prepared.get('calendar_timezone','UTC'))
    spec=_stance_period_request(row['time_ref'],prepared['query'],datetime.now(timezone.utc),calendar_zone=zone)
    info=dict(request_index=index,request_quote=row['request_quote'],time_ref=row['time_ref'],
        mode=row['view'],calendar_timezone=str(zone),opened_ids=[],complete=False,
        whole_library_searched=False,not_found_is_not_absent=True)
    if spec['mode']!='historical':return {},{},dict(info,reason=spec.get('reason','explicit_past_period_required'))
    start=_instant(spec['start']) if spec.get('start') else None;end=_instant(spec['end'])
    info.update(start=spec.get('start'),end=spec['end'])
    people=set(packet.get('entity_candidates',[]));candidates=[]
    base=dict(mode=row['view'],time_ref=row['time_ref'],request_quote=row['request_quote'],
        query_start=spec.get('start'),query_end=spec['end'],calendar_timezone=str(zone),
        point_is_not_whole_period=True,system_knowledge_time=row['view']=='known_at')
    if row['view']=='expressed_at':
        for c in store.list_claims(scope):
            if c.get('status') not in {'published','superseded'} or not c.get('payload') or not _matching(c,row,prepared,people):continue
            refs=claim_lineage.expression_refs(store,scope,c)
            ss=[store.get_source(scope,r['source_id']) for r in refs]
            if not ss or any(not s or s.get('status')!='active' for s in ss):continue
            dates=sorted({s['occurred_at'] for s in ss},key=_instant)
            if not all((start is None or _instant(d)>=start) and _instant(d)<end for d in dates):continue
            view=dict(base,as_of=dates[-1],expression_dates=dates,onset_unknown=not bool(c.get('valid_from')),not_valid_time=True)
            candidates.append((c,view,None))
    else:
        if workflow.read(store,scope,'knowledge-clock-issue'):
            return {},{},dict(info,reason='system_clock_uncertain')
        epoch=workflow.read(store,scope,'knowledge-epoch')
        if not epoch or end<=_instant(epoch['recorded_at']):return {},{},dict(info,reason='system_time_before_ledger')
        if start is None or start<_instant(epoch['recorded_at']):info['before_ledger_unknown']=True
        histories={};info['erased_history']=False
        for r in knowledge_history.rows(store,scope):
            if r.get('status')=='recorded':histories.setdefault(r['claim_id'],[]).append(r)
            elif r.get('status')=='deleted':info['erased_history']=True
        for history in histories.values():
            for pos,r in enumerate(history):
                c=r['claim'];at=_instant(r['recorded_at'])
                until=_instant(history[pos+1]['recorded_at']) if pos+1<len(history) else end
                if at>=end or start is not None and until<=start or c.get('status')!='published' or not _matching(c,row,prepared,people):continue
                sample=max(at,start) if start else at
                if sample>=min(until,end):continue
                view=dict(base,as_of=sample.isoformat(),recorded_at=r['recorded_at'],knowledge_revision=r['revision'],
                    ledger_id=r['id'],audit_only=True,model_read_not_proven=True)
                candidates.append((c,view,r))
    opened={};receipts={};withheld=[]
    for claim,view,snapshot in candidates:
        if len(opened)>=limit:withheld.append('read_budget');break
        try:
            body=package(store,scope,claim,view,snapshot=snapshot)
            bindings=introductions.authorize(store,scope,prepared,delivery._package_people(body),row.get('identity_refs'))
        except ValidationError:
            withheld.append('identity_or_evidence_unavailable');continue
        handle='history:'+sha256(_dump([prepared['turn_id'],index,claim['id'],view]).encode()).hexdigest()[:24]
        opened[handle]=body;info['opened_ids'].append(handle)
        receipts[handle]=dict(claim_id=claim['id'],time_view=deepcopy(body['time_view']),package_digest=sha256(_dump(body).encode()).hexdigest())
        for binding in bindings.values():prepared['used_person_link_versions'].update(binding.get('person_link_versions',{}))
    info['withheld_reasons']=sorted(set(withheld));info['complete']=not withheld and not info.get('before_ledger_unknown') and not info.get('erased_history')
    if not opened:info['reason']=withheld[0] if withheld else 'no_eligible_evidence_in_requested_view'
    return opened,receipts,info


def assert_receipt(store,scope,row):
    view=row['time_view'];snapshot=None
    if view['mode']=='known_at':
        if workflow.read(store,scope,'knowledge-clock-issue'):raise RevisionConflict('System clock history requires review')
        snapshot=workflow.read(store,scope,view['ledger_id'])
        if not snapshot or snapshot.get('status')!='recorded':raise RevisionConflict('Knowledge snapshot erased')
        claim=snapshot['claim']
    else:claim=store.get_claim(scope,row['claim_id'])
    if not claim:raise RevisionConflict('Historical expression unavailable')
    current=package(store,scope,claim,view,snapshot=snapshot)
    if sha256(_dump(current).encode()).hexdigest()!=row['package_digest']:raise RevisionConflict('Historical record or permission changed')


def render(package,names):
    from .chat import _render_claim
    view=package['time_view']
    line=_render_claim(package['claim'],names,include_qualification=False)
    if view['mode']=='expressed_at':
        return '原表达记录于 '+ '、'.join(view['expression_dates'])+'：'+line+'\n这只说明当时表达过，不推定何时开始或一直持续。'
    status='后来已被替代或纠正' if view['current_status'] in {'superseded','retracted'} else '内容按当前权限展示'
    return f"在 {view['as_of']} 的库内旧记录曾记为：{line}\n（{status}；这是系统记录历史，不据此断言当时事实成立，也不证明模型那轮实际读过。）"

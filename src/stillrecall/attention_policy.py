"""Owner-scoped quiet policies. Raw spans and derived cards share one receipt.

Quiet affects surfacing, not truth, identity, emotion or retention priority.
Proof deletion never grants permission; resumption requires a new owner action.
"""
from copy import deepcopy
from hashlib import sha256
from contextlib import contextmanager
import re
from . import workflow, source_views
from .store import ValidationError, RevisionConflict, _dump


@contextmanager
def _mutation(store,scope,temporary):
    with store._lock:
        if temporary is not None or store._db.in_transaction:yield
        else:
            with store._transaction(scope):yield


def _hash(value):return sha256(_dump(value).encode()).hexdigest()
def guards(source):
    return [g for g in source.get('retired_restrictions',[]) if g.get('kind')=='attention_policy' and g.get('no_proactive')]


def restriction_view(claim,quiet_eligible,held,*,causal_risk):
    """Classify only; source_views still requires every source-local mapping."""
    from .introductions import _attention_only
    if claim['id'] in quiet_eligible and _attention_only(claim,held) and not causal_risk and not claim.get('dependencies'):
        return {**claim,'_attention_targets_only':True}
    return claim


def extraction_source(source,*,identity=False):
    """Storage may understand quiet input; all other source barriers remain."""
    result=deepcopy(source);rows=guards(source)
    result['retired_restrictions']=[g for g in source.get('retired_restrictions',[]) if g.get('kind') not in {'attention_policy','attention_control'} or identity and g.get('identity_hidden')]
    if rows:result['attention_spans']=[{k:g[k] for k in ('id','start','end')}|{'target_scope':'reason' if g.get('preserve_stance_core') else 'identity' if g.get('identity_hidden') else 'content'} for g in rows]
    return result


def _overlap(source,ref,guard):
    if 'start' in ref and 'end' in ref:ranges=[(ref['start'],ref['end'])]
    else:ranges=[(m.start(),m.end()) for m in re.finditer(re.escape(ref['quote']),source['text'])]
    return any(a<guard['end'] and guard['start']<b for a,b in ranges)



# 卡的证据区间碰到来源上仍生效的沉下去区间，就不进普通后台请求；旧任务的来源上有这种区间，
# 就不被自动挑回。只管外发，本地存储、明确找回、纠正专用视图、extraction_source 不走这里。
def outbound_blocked(store,scope,claim,seen=None):
    seen={} if seen is None else seen   # 同一批里按来源只读一次
    for ref in claim.get('source_refs',[]):
        sid=ref.get('source_id')
        if sid not in seen:seen[sid]=store.get_source(scope,sid)
        source=seen[sid]
        if source and any(_overlap(source,ref,g) for g in guards(source)):return True
    return False


def sources_withheld(store,scope,source_ids):
    return any(guards(store.get_source(scope,sid) or {}) for sid in source_ids)


def inherit(store,scope,claim):
    ids=set(claim.get('attention_policy_ids',[]));identity_ids=set(claim.get('attention_identity_policy_ids',[]))
    control=set(claim.get('control_policy_ids',[]))
    for ref in claim.get('source_refs',[]):
        source=store.get_source(scope,ref['source_id'])
        if source:
            control.update(g['policy_id'] for g in source.get('retired_restrictions',[]) if g.get('kind')=='attention_control' and _overlap(source,ref,g))
            applicable=[g for g in guards(source) if _overlap(source,ref,g)]
            # The host/reviewer explicitly classified the restricted range as
            # a reason, not the feeling. Raw quotations remain blocked; this
            # core gets no guard exemption and no new factual permission.
            applicable=[g for g in applicable if not (g.get('preserve_stance_core')
                and g.get('stance_holder_id')==claim.get('payload',{}).get('holder_id')
                and store._has_direct_stance_evidence(claim))]
            ids.update(g['id'] for g in applicable)
            identity_ids.update(g['id'] for g in guards(source) if g.get('identity_hidden') and _overlap(source,ref,g))
    if ids:
        claim.setdefault('attention_base_no_proactive',bool(claim.get('no_proactive')))
        claim.update(attention_policy_ids=sorted(ids),attention_identity_policy_ids=sorted(identity_ids),no_proactive=True)
    if control:
        claim['control_policy_ids']=sorted(control)
        claim['control_only']=not store._has_direct_stance_evidence(claim)
    return claim


def proof_view(store,scope,source,policy_id,start,end):
    """Internal policy proof only; never an ordinary source-read exception."""
    if not source or source.get('status')!='active' or type(start) is not int or type(end) is not int or not 0<=start<end<=len(source['text']):return None
    from .ephemeral import private_state
    temporary=private_state(store,scope) or {}
    policy=temporary.get('attention_policies',{}).get(policy_id) or workflow.read(store,scope,policy_id)
    if not policy or source['id'] not in policy.get('proof_source_ids',[]) or policy.get('source_versions',{}).get(source['id'])!=source['version']:return None
    clone=deepcopy(source)
    # Control-purpose marks constrain disclosure, not verification of another
    # policy using the same owner expression. Never remove actual quiet/erasure
    # or correction guards; bound this internal check to the exact proof unit.
    clone['retired_restrictions']=[g for g in source.get('retired_restrictions',[]) if g.get('kind')!='attention_control']
    clone.setdefault('_read_context_units',[]).append(dict(start=start,end=end,source_version=source['version']))
    from .introductions import _restricted
    bound=dict(source_id=source['id'],quote=source['text'][start:end],start=start,end=end)
    view=source_views.for_claim({'source_refs':[bound]},{source['id']:clone},restricted_claims=_restricted(store,scope))
    return view if view['complete'] else None


def _surviving(store,scope,temporary=None):
    rows={}
    # A pure byte hint only: preserve the original LIKE (including its `_`
    # wildcard) and every guard check. No attention decision lives in the index.
    from .store import _indexed_rows
    query='''SELECT id FROM sources WHERE scope_id=? AND (instr(lower(data),'attention')>0)=1
        AND data LIKE '%"attention_policy"%' '''
    ids=[r[0] for r in _indexed_rows(store._db,query,(scope,),'sources','sources_attention_hint')]
    if temporary is not None:ids+= [s['id'] for s in temporary.get('sources',[])]+list(temporary.get('raw_overrides',{}))
    for sid in set(ids):
        source=_source(store,scope,sid,temporary)
        if not source or source.get('status')!='active':continue
        for g in guards(source):
            row=rows.setdefault(g['id'],dict(id=g['id'],kind='attention_policy',status='applied',targets=[],proof_source_ids=[],
                temporary=bool(g.get('temporary')),target_scope='identity' if g.get('identity_hidden') else 'reason' if g.get('preserve_stance_core') else 'content'))
            row['targets'].append(dict(source_id=sid,source_version=source['version'],start=g['start'],end=g['end'],quote=source['text'][g['start']:g['end']]))
            if g.get('proof_source_id') not in row['proof_source_ids']:row['proof_source_ids'].append(g.get('proof_source_id'))
    # A surviving corrected/reaffirmed card can keep the policy after the
    # original target source was erased. Recover IDs only, never old text.
    claim_ids=[r[0] for r in store._db.execute("SELECT id FROM claims WHERE scope_id=? AND data LIKE '%attention_policy_ids%'",(scope,))]
    if temporary is not None:claim_ids+=list(temporary.get('attention_claims',{}))
    for cid in set(claim_ids):
        c=store.get_claim(scope,cid)
        if not c or c.get('status')=='deleted':continue
        for pid in c.get('attention_policy_ids',[]):
            private=bool(temporary is not None and pid in temporary.get('attention_policies',{}))
            rows.setdefault(pid,dict(id=pid,kind='attention_policy',status='applied',targets=[],proof_source_ids=[],
                temporary=private,target_scope='identity' if pid in c.get('attention_identity_policy_ids',[]) else 'content'))
    return rows


def inherit_lineage(old,new):
    if old.get('historical_default_quiet') is True:new['historical_default_quiet']=True
    if not old.get('attention_policy_ids'):return
    for field in ('attention_policy_ids','attention_identity_policy_ids'):
        new[field]=sorted(set(old.get(field,[]))|set(new.get(field,[])))
    new['attention_base_no_proactive']=bool(old.get('attention_base_no_proactive')) or bool(new.get('attention_base_no_proactive',False))


def catalog(store,scope,temporary=None):
    from .provenance import quiet_dependents
    # Recover only surviving ranges. Deleted proof/target text is not retained.
    return [dict(id=r['id'],target_source_ids=sorted({s['source_id'] for s in r['targets']}),
                 status='applied',action='explicit_read_or_resume_requires_owner_quote',temporary=r['temporary'],target_scope=r['target_scope'],
                 target_claim_ids=[c['id'] for c in store.list_claims(scope) if r['id'] in c.get('attention_policy_ids',[])],
                 raw_handles=[{k:t[k] for k in ('source_id','start','end')} for t in r['targets']]+
                    [{k:t[k] for k in ('source_id','start','end')} for t in quiet_dependents(store,scope,r)])
        for r in _surviving(store,scope,temporary).values()]


def _source(store,scope,sid,temporary):
    if temporary is not None:
        from .ephemeral import claim_view,source_override,current_source
        with claim_view(store,scope,temporary):
            return source_override(store,scope,sid) or current_source(store,scope,sid) or store.get_source(scope,sid)
    from .ephemeral import current_source
    return current_source(store,scope,sid) or store.get_source(scope,sid)


def _save_source(store,scope,source,temporary):
    if temporary is None:
        store._db.execute('UPDATE sources SET data=? WHERE scope_id=? AND id=?',(_dump(source),scope,source['id']))
    else:
        temporary.setdefault('raw_overrides',{})[source['id']]=deepcopy(source)
        temporary['sources']=[deepcopy(source) if s['id']==source['id'] else s for s in temporary.get('sources',[])]
        for m in temporary.get('mentions',[]):
            if m.get('source_id')==source['id']:m['_source']=deepcopy(source)


def apply(store,scope,*,action,source_id,request_quote,user_id,targets=(),policy_id=None,temporary=None,origin='host',target_scope='content'):
    """Trusted semantic decision, mechanically bound to owner proof and targets.

    Background uses independent review in its existing batch. The main host
    may act on a current owner instruction without another model invocation.
    """
    with _mutation(store,scope,temporary):
        if target_scope not in {'content','reason','identity'}:raise ValidationError('Unknown attention scope')
        proof=_source(store,scope,source_id,temporary)
        if (not proof or proof.get('status')!='active' or proof.get('role')!='user'
            or proof.get('speaker_id')!=user_id or proof.get('domain')!='reality'
            or not isinstance(request_quote,str) or not request_quote or request_quote not in proof['text']):
            raise ValidationError('Attention policy requires exact real owner proof')
        # Replaying an already applied instruction is not a second policy.
        key='attention-policy:'+_hash([scope,action,source_id,proof['version'],request_quote,targets,policy_id,target_scope])[:32]
        old=(workflow.read(store,scope,key) if temporary is None else temporary.get('attention_policies',{}).get(key))
        if old:
            if old.get('status') not in {'applied','resumed'}:raise RevisionConflict('Policy receipt is unavailable')
            return dict(deepcopy(old),unchanged=True)
        if proof['text'].count(request_quote)!=1:raise ValidationError('Policy proof must have a unique exact range')
        if not source_views.for_claim({'source_refs':[{'source_id':source_id,'quote':request_quote}]},
                {source_id:extraction_source(proof)})['complete']:
            raise RevisionConflict('Owner policy proof is restricted')
        if action not in {'quiet','resume'}:raise ValidationError('Unknown attention action')
        predecessor=None
        if action=='resume':
            if targets or not isinstance(policy_id,str):raise ValidationError('Resume needs one policy ID')
            predecessor=_surviving(store,scope,temporary).get(policy_id)
            if predecessor and predecessor['temporary']!=(temporary is not None):raise ValidationError('Cannot persist or resume across storage modes')
            if not predecessor or predecessor.get('status')!='applied':raise RevisionConflict('Active policy not found in this storage mode')
            if source_id in predecessor.get('proof_source_ids',[]):raise ValidationError('Resumption needs a new owner expression')
            targets=predecessor['targets']
        elif policy_id is not None:raise ValidationError('Quiet cannot name an existing policy')
        if not isinstance(targets,(list,tuple)) or (not predecessor and not 1<=len(targets)<=8):raise ValidationError('Bounded exact targets required')
        located=[];sources={};versions={source_id:proof['version']}
        for target in targets:
            if not isinstance(target,dict) or set(target)-{'source_id','source_version','start','end','quote','context_quote'}:raise ValidationError('Invalid attention target')
            sid=target.get('source_id');s=sources.get(sid) or _source(store,scope,sid,temporary)
            a,b=target.get('start'),target.get('end')
            if (not s or s.get('status')!='active' or s.get('domain')!='reality' or s['version']!=target.get('source_version')
                or type(a) is not int or type(b) is not int or not 0<=a<b<=len(s['text'])
                or s['text'][a:b]!=target.get('quote')):raise RevisionConflict('Attention target changed or is not exact')
            if 'context_quote' in target:
                context=target['context_quote']
                if not isinstance(context,str) or not context or len(context)>2000:raise ValidationError('Invalid independent attention context')
                matches=[m.start() for m in re.finditer(re.escape(context),s['text'])]
                if len(matches)!=1 or not matches[0]<=a<b<=matches[0]+len(context):raise ValidationError('Attention context must uniquely contain its target')
            sources[sid]=s;versions[sid]=s['version'];located.append(deepcopy(target))
        for target in located:
            if 'context_quote' not in target:continue
            source=sources[target['source_id']];a=source['text'].index(target['context_quote']);b=a+len(target['context_quote'])
            others=[t for t in located if t is not target and t['source_id']==source['id']]
            if any(a<t['end'] and t['start']<b and (t['start'],t['end'])!=(target['start'],target['end']) for t in others):
                raise ValidationError('Independent attention context crosses another target')
        active_id=policy_id if predecessor else key
        for target in located:
            s=sources[target['source_id']]
            if predecessor:
                for g in s.get('retired_restrictions',[]):
                    if g.get('kind')=='attention_policy' and g['id']==active_id:g['no_proactive']=False
            else:
                s.setdefault('retired_restrictions',[]).append(dict(id=key,kind='attention_policy',no_proactive=True,
                    start=target['start'],end=target['end'],source_version=s['version'],proof_source_id=source_id,
                    temporary=temporary is not None,identity_hidden=target_scope=='identity',preserve_stance_core=target_scope=='reason',stance_holder_id=user_id,
                    **({'context_unit':dict(start=s['text'].index(target['context_quote']),end=s['text'].index(target['context_quote'])+len(target['context_quote']),source_version=s['version'],proof_source_version=proof['version'],proof_start=proof['text'].index(request_quote),proof_end=proof['text'].index(request_quote)+len(request_quote))} if 'context_quote' in target else {})))
        # A boundary instruction is storage/control evidence, not a second copy
        # of its quiet event for ordinary background retrieval.
        proof=sources.get(source_id,proof)
        a=proof['text'].index(request_quote)
        proof.setdefault('retired_restrictions',[]).append(dict(id='control:'+key,kind='attention_control',
            policy_id=key,start=a,end=a+len(request_quote),source_version=proof['version'],fact_hidden=True))
        sources[source_id]=proof
        for s in sources.values():_save_source(store,scope,s,temporary)
        affected=[]
        for c in store.list_claims(scope):
            if c['status']=='deleted':continue
            before=deepcopy(c)
            if predecessor:
                ids=set(c.get('attention_policy_ids',[]));ids.discard(active_id)
                if active_id in c.get('attention_policy_ids',[]):
                    c.update(attention_policy_ids=sorted(ids),no_proactive=bool(ids) or c.get('attention_base_no_proactive',False),
                        attention_identity_policy_ids=sorted(set(c.get('attention_identity_policy_ids',[]))-{active_id}))
            inherit(store,scope,c)
            if c!=before:
                affected.append(c['id'])
                if temporary is None:store._write_claim(c)
                else:temporary.setdefault('attention_claims',{})[c['id']]=deepcopy(c)
        receipt=dict(id=key,kind='attention_policy',status='resumed' if predecessor else 'applied',action=action,
            targets=located,proof_source_ids=[source_id],source_versions=versions,claim_versions={},affected_claim_ids=affected,
            resumed_policy_id=policy_id,temporary=temporary is not None,origin=origin,target_scope=target_scope)
        if predecessor:
            predecessor=deepcopy(predecessor);predecessor.update(status='resumed',resumed_by=key)
            if temporary is None:workflow.write(store,scope,policy_id,'attention_policy',predecessor)
            else:temporary['attention_policies'][policy_id]=predecessor
        if temporary is None:
            workflow.write(store,scope,key,'attention_policy',receipt);store._bump(scope,'attention_policy',key,receipt['status'])
        else:temporary.setdefault('attention_policies',{})[key]=receipt
        return deepcopy(receipt)


def proposals(store,scope,data,sources,existing,*,user_id):
    raw=data.get('attention_changes',[]);links=data.get('attention_links',[]);rows=[];errors=[]
    if not isinstance(links,list) or len(links)>8:return [],[dict(reason_code='invalid_attention_links',source_refs=[])]
    if isinstance(raw,list):raw=raw+[dict(r,action='extend') if isinstance(r,dict) else r for r in links]
    if not isinstance(raw,list) or len(raw)>16:return [],[dict(reason_code='invalid_attention_envelope',source_refs=[])]
    allowed=set(sources)|{r['source_id'] for c in existing.values() for r in c.get('source_refs',[])}
    for item in raw:
        refs=[]
        try:
            if not isinstance(item,dict) or set(item)-{'key','action','source_id','request_quote','targets','policy_id','target_scope'}:raise ValidationError('Invalid attention proposal')
            key=item['key'];proof=sources[item['source_id']]
            if not isinstance(key,str) or not 1<=len(key)<=80 or any(r['key']=='attention:'+key for r in rows):raise ValidationError('Invalid attention key')
            if proof['role']!='user' or proof['speaker_id']!=user_id or proof['domain']!='reality':raise ValidationError('Owner required')
            refs=[dict(source_id=proof['id'],quote=item['request_quote'])]
            from .intake import _refs
            _refs(refs,sources)
            targets=item.get('targets',[])
            if item['action'] in {'quiet','extend'}:
                if item['action']=='extend' and item.get('policy_id') not in _surviving(store,scope):raise ValidationError('Unknown attention link policy')
                if not isinstance(targets,list) or not 1<=len(targets)<=8:raise ValidationError('Exact targets required')
                targets=deepcopy(targets)
                for t in targets:
                    if t.get('source_id') not in allowed:raise ValidationError('Target not offered')
                    s=store.get_source(scope,t['source_id'])
                    if set(t)-{'source_id','quote','start','end','source_version','context_quote'}:raise ValidationError('Invalid target fields')
                    # No guessing offsets. A unique exact quote needs no counting.
                    if 'start' not in t and 'end' not in t:
                        positions=[m.start() for m in re.finditer(re.escape(t['quote']),s['text'])]
                        if len(positions)!=1:raise ValidationError('Repeated quote needs offsets')
                        t.update(start=positions[0],end=positions[0]+len(t['quote']))
                    t['source_version']=s['version']
                    if 'context_quote' in t:
                        context=t['context_quote']
                        if not isinstance(context,str) or not context or len(context)>2000 or s['text'].count(context)!=1:
                            raise ValidationError('Attention context must be a unique exact quote')
                        a=s['text'].index(context)
                        if not a<=t['start']<t['end']<=a+len(context):raise ValidationError('Attention context omits its target')
                    if not source_views.for_claim({'source_refs':[t]},{s['id']:extraction_source(s)})['complete']:raise ValidationError('Unavailable target')
            elif item['action']=='resume':
                if targets or item.get('policy_id') not in {r['id'] for r in catalog(store,scope)}:raise ValidationError('Unknown active policy')
            else:raise ValidationError('Unknown action')
            rows.append(dict(key='attention:'+key,kind='attention_policy',source_refs=refs,
                action=item['action'],source_id=proof['id'],request_quote=item['request_quote'],targets=targets,
                policy_id=item.get('policy_id'),target_scope=item.get('target_scope','content')))
        except (ValueError,KeyError,TypeError):errors.append(dict(reason_code='invalid_attention_proposal',source_refs=refs))
    return rows,errors


def extend(store,scope,*,policy_id,targets,source_id,request_quote,user_id,**unused):
    """Already batch-reviewed event/person association; only narrows attention.

    New text is not a new owner command. The original owner policy remains
    authority. Never turn a similarity hit into a fact or an identity merge.
    """
    with _mutation(store,scope,None):
        policy=_surviving(store,scope).get(policy_id)
        if not policy:raise RevisionConflict('Attention policy is no longer active')
        proof=store.get_source(scope,source_id)
        if not proof or proof.get('role')!='user' or proof.get('speaker_id')!=user_id or request_quote not in proof['text']:
            raise ValidationError('Association requires reviewed source evidence')
        originals=[g for t in policy['targets'] for g in guards(store.get_source(scope,t['source_id'])) if g['id']==policy_id]
        if not originals:raise RevisionConflict('Policy has no surviving target authority')
        template=originals[0];changed=[]
        for t in targets:
            source=store.get_source(scope,t['source_id']);a,b=t['start'],t['end']
            if not source or source.get('status')!='active' or source.get('domain')!='reality' or source['version']!=t['source_version'] or type(a) is not int or type(b) is not int or not 0<=a<b<=len(source['text']) or source['text'][a:b]!=t['quote']:
                raise RevisionConflict('Association target changed')
            if not source_views.for_claim({'source_refs':[t]},{source['id']:extraction_source(source)})['complete']:
                raise RevisionConflict('Association target unavailable')
            if any(g['id']==policy_id and (g['start'],g['end'])==(a,b) for g in guards(source)):continue
            guard={k:v for k,v in template.items() if k!='context_unit'}
            guard.update(start=a,end=b,source_version=source['version'],association_source_id=source_id)
            source.setdefault('retired_restrictions',[]).append(guard)
            _save_source(store,scope,source,None);changed.append(source['id'])
        for c in store.list_claims(scope):
            if c.get('status')=='deleted':continue
            before=deepcopy(c);inherit(store,scope,c)
            if before!=c:store._write_claim(c)
        if changed:store._bump(scope,'extend_attention',policy_id,'applied')
        return dict(id=policy_id,status='applied',policy_id=policy_id,source_ids=changed,unchanged=not changed)


def read_raw(store,scope,*,policy_id,source_id,start,end,request_source_id,request_quote,user_id,temporary=None):
    """One explicitly requested raw range; never a policy resumption.

    Semantic relevance belongs to the main host. Program checks the current
    owner request, exact offered target, and all independent restrictions.
    """
    row=_surviving(store,scope,temporary).get(policy_id)
    target=next((t for t in (row or {}).get('targets',[]) if (t['source_id'],t['start'],t['end'])==(source_id,start,end)),None)
    derived=False
    if target is None and row:
        from .provenance import quiet_dependents
        target=next((t for t in quiet_dependents(store,scope,row) if (t['source_id'],t['start'],t['end'])==(source_id,start,end)),None)
        derived=target is not None
    proof=_source(store,scope,request_source_id,temporary)
    if not target or not proof or proof.get('role')!='user' or proof.get('speaker_id')!=user_id or proof.get('domain')!='reality':
        raise ValidationError('Quiet raw target or owner request unavailable')
    if not isinstance(request_quote,str) or not request_quote or request_quote not in proof['text']:
        raise ValidationError('Quote the current complete request')
    if not source_views.for_claim({'source_refs':[dict(source_id=proof['id'],quote=request_quote)]},{proof['id']:proof})['complete']:
        raise RevisionConflict('Request is restricted')
    source=_source(store,scope,source_id,temporary)
    if derived:
        from .provenance import assert_direct
        assert_direct(store,scope,source['provenance'],quiet_policy=policy_id)
        source=deepcopy(source);source['_disclosure_state']='clear'
        target=dict(target,quote=source['text'])
    from . import causal_links
    ordinary={c['id'] for c in store.eligible_claims(scope,proactive=True)}
    restricted=[c for c in store.list_claims(scope) if c['id'] not in ordinary or causal_links.quote_risk(store,scope,c)]
    # Existing quiet cards retain their stronger card-based read contract.
    # This route is for surviving raw utterances, not a bypass of card holds.
    view=source_views.for_claim(dict(source_refs=[target],attention_policy_ids=[policy_id]),
        {source_id:source},restricted_claims=restricted)
    if not view['complete']:raise RevisionConflict('Raw context has an independent restriction; use a permitted card or narrower source')
    return view['sources'][0]


def assert_reads(store,scope,receipts):
    from .ephemeral import private_state
    for row in receipts:
        view=read_raw(store,scope,**row['request'],user_id=row['user_id'],request_source_id=row['request_source_id'],temporary=private_state(store,scope))
        if _hash(workflow.source_payload(view))!=row['view_digest']:
            raise RevisionConflict('Explicit quiet source view changed')


def read_contexts(store,scope,claim,sources,quiet_grant):
    """Activate reviewed units only on a clone for this exact granted card."""
    if not quiet_grant or claim['id'] not in {r['claim_id'] for r in quiet_grant.get('requests',[])}:return sources
    from .recall_view import pool
    if claim['id'] not in pool(store,scope,quiet_grant):return sources
    result=deepcopy(sources);policies=set(claim.get('attention_policy_ids',[]))
    for source in result.values():
        guards=[g for g in source.get('retired_restrictions',[]) if g.get('kind')=='attention_policy' and g['id'] in policies and g.get('no_proactive')]
        matched={(g['start'],g['end']) for g in guards if any(r['source_id']==source['id'] and _overlap(source,r,g) for r in claim.get('source_refs',[]))}
        for g in guards:
            unit=g.get('context_unit')
            from .ephemeral import private_state
            proof=_source(store,scope,g.get('proof_source_id'),private_state(store,scope)) if unit else None
            if (not unit or matched!={(g['start'],g['end'])} or unit['source_version']!=source['version']
                or not proof or proof.get('status')!='active' or proof['version']!=unit['proof_source_version']):continue
            # A changed/hidden proof cannot keep granting a semantic boundary.
            a,b=unit.get('proof_start'),unit.get('proof_end')
            if not proof_view(store,scope,proof,g['id'],a,b):continue
            source.setdefault('_read_context_units',[]).append({k:unit[k] for k in ('start','end','source_version')})
    return result

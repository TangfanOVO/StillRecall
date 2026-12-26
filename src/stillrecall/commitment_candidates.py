"""Bounded candidates for the ordinary plan/review loop. No pages or queue.

Ranking uses local text and time only. Coverage means the allocated candidates
were supplied, never that every obligation in the ledger was compared.
"""
from copy import deepcopy
import re
from . import commitments as C, workflow
from .store import _dump, _instant, ValidationError, RevisionConflict

PLAN_ITEMS = 32
PLAN_CHARS = 6000
REVIEW_CHARS = 12000


def _tokens(text):
    text = ''.join(re.findall(r'[\w]+', text.lower()))
    return {text[i:i+2] for i in range(len(text)-1)}


def formation_time(store,scope,old):
    """Ranking metadata only. Unknown/invalid roots never borrow result dates."""
    refs=C.formation_refs(store,old)
    # Uncertified legacy open records can still have original formation text.
    if not refs and old['payload']['state']=='open' and not old.get('revises') and not workflow.read(store,scope,C._key(old['id'])):
        refs=old['source_refs']
    times=[]
    for ref in refs:
        source=store.get_source(scope,ref['source_id'])
        if not source or source['status']!='active' or not source.get('occurred_at'):return None
        times.append(_instant(source['occurred_at']))
    return max(times) if times else None


def rank(old, text, source_ids, instant=None,*,formed_at=None):
    roots = {r['source_id'] for r in old['source_refs']}
    content = old['payload']['content']
    overlap = len(_tokens(content) & _tokens(text))
    distance = abs((formed_at-instant).total_seconds()) if formed_at and instant else float('inf')
    return (old['id'] not in text, not bool(roots & source_ids), content not in text,
            -overlap, distance, old['id'])


def terminal_observation_time(store, scope, old):
    """Known end of a delivered speech act; never infer an external end date."""
    if old.get('observed_at'):
        return _instant(old['observed_at'])
    p=old['payload'];proofs=p.get('completion_evidence',[])
    if (p['state']!='fulfilled' or p.get('fulfillment_mode')!='message_delivery'
            or not proofs or any(r.get('kind')!='host_delivery' for r in proofs)):
        return None
    if not C.certificate(store,old):return None
    try:
        return max(_instant(C.host_proof(store,scope,p,r)['resolved_at']) for r in proofs)
    except (ValidationError,KeyError,TypeError):
        return None


def face(old):
    p=old['payload']
    return dict(id=old['id'], version=old['version'], content=p['content'], state=p['state'],
        promiser_id=p['promiser_id'], recipient_id=p['recipient_id'],
        fulfillment_mode=p.get('fulfillment_mode','unknown'),
        observed_at=old.get('observed_at'), source_ids=list(dict.fromkeys(r['source_id'] for r in old['source_refs'])))


@C.fresh_transaction_read
def safe_face(store,scope,old):
    """A card is not a workaround for forbidden evidence."""
    from . import source_views
    eligible,restricted=C.evidence_for(store,scope,old)
    if old['id'] not in eligible:return None
    raw={r['source_id']:store.get_source(scope,r['source_id']) for r in old['source_refs']}
    if not source_views.for_claim(old,raw,restricted_claims=[r for r in restricted if r['id']!=old['id']])['complete']:return None
    return dict(face(old),evidence_available=False)


def directory(store, scope, sources, participants):
    """Before planning: fair source lanes, then similarity; no provider calls."""
    rows=[c for c in store.list_claims(scope) if c.get('kind')=='commitment' and c['status']=='published'
          and c['domain']=='reality' and not c.get('historical_only')
          and {c['payload']['promiser_id'],c['payload']['recipient_id']}<=set(participants)]
    text='\n'.join(s['text'] for s in sources.values());ids=set(sources)
    moment=max((_instant(s['occurred_at']) for s in sources.values()), default=None)
    # Closed occurrences remain findable by exact reference/root. Otherwise
    # an earlier completed occurrence is not a rival to a new formation.
    rows=[c for c in rows if c['payload']['state'] in {'open','unknown'} or c['id'] in text
          or ids & {r['source_id'] for r in c['source_refs']}
          or moment is None or (ended:=terminal_observation_time(store,scope,c)) is None or ended>=moment]

    # 也就不会被 hydrate、review_material 带出原文。本地承诺状态不动。它那一对记进 budget_pairs：
    # 缺了必须对照的旧承诺，候选按原规矩留待核，不当新承诺、不重复发布。
    from . import attention_policy
    seen={};quiet={c['id'] for c in rows if attention_policy.outbound_blocked(store,scope,c,seen)}
    quiet_pairs={tuple(c['payload'][k] for k in ('promiser_id','recipient_id')) for c in rows if c['id'] in quiet}
    rows=[c for c in rows if c['id'] not in quiet]
    times={c['id']:formation_time(store,scope,c) for c in rows}
    ordered=sorted(rows,key=lambda c:rank(c,text,ids,moment,formed_at=times[c['id']]))
    mandatory=[c for c in ordered if c['id'] in text or ids & {r['source_id'] for r in c['source_refs']}]
    lanes=[sorted(rows,key=lambda c:rank(c,s['text'],{s['id']},_instant(s['occurred_at']),formed_at=times[c['id']]))
           for s in sources.values()]
    sequence=mandatory+[lane[0] for lane in lanes if lane]+ordered
    selected={};items=[];unavailable=[];budget_pairs=set(quiet_pairs)
    for c in sequence:
        if c['id'] in selected or c['id'] in unavailable:continue
        item=face(c)
        if len(items)>=PLAN_ITEMS:
            budget_pairs.update(tuple(o['payload'][k] for k in ('promiser_id','recipient_id')) for o in sequence if o['id'] not in selected)
            break
        if len(_dump(dict(items=items+[item],coverage='bounded_candidates')))>PLAN_CHARS:
            # Do not inspect every remaining source once the prompt is full.
            # Oversized explicit targets are remembered as unserved below.
            budget_pairs.add(tuple(c['payload'][k] for k in ('promiser_id','recipient_id')))
            continue
        # Face and quotations share the evidence permission boundary. Quiet is
        # not a restriction here; genuinely restricted assertions stay opaque.

        try:
            for sid in dict.fromkeys(r['source_id'] for r in c['source_refs']):C.original_view(store,scope,c['id'],sid)
        except (ValidationError,RevisionConflict):
            fallback=safe_face(store,scope,c)
            if fallback is None:
                unavailable.append(c['id']);continue
            item=fallback
            if len(_dump(dict(items=items+[item],coverage='bounded_candidates')))>PLAN_CHARS:continue
        selected[c['id']]=c;items.append(item)
    return dict(items=items,coverage='bounded_candidates'),selected,budget_pairs


def hydrate(store, scope, data, selected, sources):
    """Only plan-named old targets gain full evidence, after the plan returns.

    Host appends that target's old references to a change. The model need not
    invent quotation text absent from its compact directory.
    """
    decisions={d.get('key'):d for d in data.get('decisions',[]) if isinstance(d,dict)}
    views={};targets={};blocked={};size=0
    for c in data.get('candidates',[]):
        d=decisions.get(c.get('key'),{});cid=d.get('old_id')
        if c.get('kind')!='commitment' or cid not in selected:continue
        old=selected[cid]
        try:
            # This consumer uses only target originals, never the new-turn receipt list.
            ctx=C.context(store,scope,{cid:old},sources,include_deliveries=False)
            originals=ctx['_original_views']
            allowed=ctx.get('targets',{}).get(cid,{}).get('source_refs',[])
            if not allowed or any(r['source_id'] not in sources and r['source_id'] not in originals for r in allowed):
                raise C.ReviewPending('commitment_original_unavailable')

            # 用跟目录同一个证据区间判断核一遍；碰到仍生效的沉下去区间，这条变更留待核（单独的原因码，
            # batching 据此把它记成待核而不是可重试的格式错），不删掉一部分依据去批，原卡、原问题、原待核证据都不动。
            from . import attention_policy
            if attention_policy.outbound_blocked(store,scope,{'source_refs':allowed}):
                raise C.ReviewPending('commitment_original_withheld')
            packet=dict(card=face(old),originals=[workflow.source_payload(s) for s in originals.values()],allowed_refs=allowed)
            amount=len(_dump(packet))
            if size+amount>REVIEW_CHARS:raise C.ReviewPending('commitment_evidence_budget')
            size+=amount;views.update(originals);targets[cid]=packet
            if d.get('relation') in {'change','correction','duplicate'}:
                refs=[{k:r[k] for k in ('source_id','quote')} for r in allowed]
                c['source_refs']=list({(r['source_id'],r['quote']):r for r in refs+c.get('source_refs',[])}.values())
        except (ValidationError,RevisionConflict) as exc:
            blocked[c['key']]=str(exc)
    return views,targets,blocked


def review_material(store,scope,candidates,decisions,selected,sources,targets,*,budget_pairs=()):
    """Allocate mandatory matches, then one best match per item, then fill.

    The budget is shared across the whole batch. Overflow is a pending task,
    never a certificate of distinctness. This replaces universal comparison.
    """
    terminal=[c for c in candidates if c['kind']=='commitment' and (c['payload']['state']!='open' or decisions[c['key']].get('old_id'))]
    # Include repeated old quotations inside the actual candidate/decision
    # envelopes in the supplement budget, not just the directory wrapper.
    candidate_chars=len(_dump([dict(candidate=c,decision=decisions[c['key']]) for c in terminal]))
    material={};contexts={};blocked={};lists={};bykey={c['key']:c for c in terminal}
    ledger=[o for o in store.list_claims(scope) if o.get('kind')=='commitment' and o['status']=='published' and o['domain']=='reality']
    for c in terminal:
        d=decisions[c['key']];p=c['payload'];refs={r['source_id'] for r in c['source_refs']}
        text=p['content']+'\n'+'\n'.join(sources[r['source_id']]['text'] for r in c['source_refs'])
        peers=[o for o in selected.values() if all(o['payload'][k]==p[k] for k in ('promiser_id','recipient_id'))]
        moment=max((_instant(sources[r['source_id']]['occurred_at']) for r in c['source_refs']),default=None)
        times={o['id']:formation_time(store,scope,o) for o in peers}
        peers.sort(key=lambda o:rank(o,text,refs,moment,formed_at=times[o['id']]))
        mandatory=[o for o in peers if o['id']==d.get('old_id') or refs & {r['source_id'] for r in C.formation_refs(store,o)}]
        lists[c['key']]=(mandatory,peers)
        contexts[c['key']]=dict(peer_versions={},allocated=True,coverage='bounded_candidates')
        required_ids={o['id'] for o in ledger if all(o['payload'][k]==p[k] for k in ('promiser_id','recipient_id'))
            and (o['id']==d.get('old_id') or o['id'] in text or refs & {r['source_id'] for r in o['source_refs']})}
        if required_ids-selected.keys():blocked[c['key']]='commitment_required_target_not_supplied'
        if not peers and tuple(p[k] for k in ('promiser_id','recipient_id')) in budget_pairs:
            blocked[c['key']]='commitment_comparison_not_supplied'
    def offer(key,old):
        if old['id'] not in material:
            try:
                packet=targets.get(old['id'])
                if packet is not None:packet={k:v for k,v in packet.items() if k!='allowed_refs'}
                if packet is None:
                    packet=dict(card=face(old),originals=[workflow.source_payload(C.original_view(store,scope,old['id'],sid))
                        for sid in dict.fromkeys(r['source_id'] for r in old['source_refs'])])
                if candidate_chars+len(_dump(dict(items={**material,old['id']:packet},candidates=contexts)))>REVIEW_CHARS:return False
                material[old['id']]=packet
            except (ValidationError,RevisionConflict):
                fallback=safe_face(store,scope,old)
                if fallback is None:return False
                packet=dict(card=fallback,originals=[],evidence_unavailable=True)
                if candidate_chars+len(_dump(dict(items={**material,old['id']:packet},candidates=contexts)))>REVIEW_CHARS:return False
                material[old['id']]=packet
                if decisions[key].get('old_id')==old['id']:return False
        contexts[key]['peer_versions'][old['id']]=old['version'];return True
    for key,(required,_) in lists.items():
        for old in required:
            if not offer(key,old):blocked[key]='commitment_evidence_budget_or_permission'
    for key,(_,peers) in lists.items():
        if peers and not offer(key,peers[0]):blocked[key]='commitment_comparison_not_supplied'
    essential={key:set(ctx['peer_versions']) for key,ctx in contexts.items()}
    for key,ctx in contexts.items():ctx['required_ids']=sorted(essential[key])
    for key,(_,peers) in lists.items():
        for old in peers[1:]:
            if not offer(key,old):break
    # A compact-directory truncation is not universal failure. But a pair with
    # no offered candidate despite known peers cannot be called reviewed.
    for key in blocked:contexts[key]['allocated']=False
    # Count the final envelope as well, including candidate metadata added by
    # sharing an already admitted item. Drop optional tails, never invent a
    # checked flag for candidates whose first allocation did not fit.
    while material and candidate_chars+len(_dump(dict(items=material,candidates=contexts)))>REVIEW_CHARS:
        cid=next(reversed(material));material.pop(cid)
        for key,ctx in contexts.items():
            if cid in ctx['peer_versions']:
                ctx['peer_versions'].pop(cid)
                if cid in essential[key]:
                    ctx['allocated']=False;blocked[key]='commitment_evidence_budget'
    if candidate_chars+len(_dump(dict(items=material,candidates=contexts)))>REVIEW_CHARS:
        for key in contexts:
            blocked[key]='commitment_evidence_budget';contexts[key]['allocated']=False
    return dict(items=material,candidates=contexts),blocked


def attach(store,scope,candidates,decisions,contexts,reviews,blocked):
    for c in candidates:
        if c['kind']!='commitment':continue
        ctx=contexts.get(c['key'])
        if ctx and c['key'] in reviews:
            reviews[c['key']]['_commitment_comparison']=dict(ctx,shape=C._shape(c),scope=scope,
                formation=deepcopy(decisions[c['key']].get('formation_source_refs',C.initial_formation(c['payload'],c['source_refs']))))


def cap_review(payload,blocked):
    """Account from the final request, including repeated candidate quotes.

    Existing correction-context fields are counted when they belong to these
    commitments. Remove optional matches first; unserved operations remain
    ordinary pending jobs instead of receiving a partial approval.
    """
    comparisons=payload['commitment_comparisons'];contexts=comparisons['candidates']
    risky=payload['risky']
    initial_ids=set(comparisons['items'])|{r['decision'].get('old_id') for r in risky if r['candidate']['key'] in contexts}
    def supplement():
        ids=set(comparisons['items'])|{r['decision'].get('old_id') for r in risky if r['candidate']['key'] in contexts}
        return dict(commitment_context=payload['commitment_context'],comparisons=comparisons,
            risky=[r for r in risky if r['candidate']['key'] in contexts],
            existing=[r for r in payload['existing'] if r.get('id') in ids],
            correction_contexts={cid:r for cid,r in payload.get('claim_correction_contexts',{}).get('items',{}).items() if cid in ids})
    while contexts and len(_dump(supplement()))>REVIEW_CHARS:
        # At this point the per-candidate floor was allocated. Optional tails
        # may be removed only if every affected candidate retains a match.
        removable=[cid for cid in comparisons['items'] if all(
            cid not in ctx['peer_versions'] or len(ctx['peer_versions'])>1
            for ctx in contexts.values()) and not any(cid in ctx.get('required_ids',[]) for ctx in contexts.values())
            and not any(r['decision'].get('old_id')==cid for r in risky)]
        if removable:
            cid=removable[-1];comparisons['items'].pop(cid)
            for ctx in contexts.values():ctx['peer_versions'].pop(cid,None)
            continue
        key=next(reversed(contexts));blocked[key]='commitment_evidence_budget'
        contexts.pop(key);risky[:]=[r for r in risky if r['candidate']['key']!=key]
        used={cid for ctx in contexts.values() for cid in ctx['peer_versions']}
        comparisons['items']={cid:p for cid,p in comparisons['items'].items() if cid in used}
        retired=initial_ids-used-{r['decision'].get('old_id') for r in risky}
        payload['existing'][:]=[r for r in payload['existing'] if r.get('id') not in retired]
        catalog=payload.get('claim_correction_contexts',{}).get('items',{})
        for cid in retired:catalog.pop(cid,None)
    return len(_dump(supplement()))


def hold_associated(store,scope,candidates,decisions,existing,batch_id):
    """No sole-peer fallback. Ranking alone never establishes a hold."""
    for c in candidates:
        if c['kind']!='commitment' or c['payload']['state']=='open':continue
        d=decisions[c['key']];p=c['payload'];roots={r['source_id'] for r in c['source_refs']}
        for old in existing.values():
            if old['kind']!='commitment' or old['payload']['state'] not in {'open','unknown'}:continue
            if not all(p[k]==old['payload'][k] for k in ('promiser_id','recipient_id')):continue
            if old['id']==d.get('old_id') or p['content']==old['payload']['content'] or roots & {r['source_id'] for r in C.formation_refs(store,old)}:
                C.hold_state(store,scope,old,c,batch_id)
                key=C._pending_key(old,c);hold=workflow.read(store,scope,key)
                hold['candidate_association']=True
                hold['proposal']=deepcopy(c)
                workflow.write(store,scope,key,'commitment_pending',hold)


def resolved_shapes(prior,settled):
    """One result settles at most one prior proposal, even on shared sources."""
    pending={C._shape(p):p for p in prior};resolved=set()
    for c in settled:
        shape=C._shape(c)
        if shape in pending:
            resolved.add(shape);continue
        matches={key:p for key,p in pending.items() if p.get('kind')==c.get('kind')
            and p.get('domain')==c.get('domain') and all(any(r['source_id']==s['source_id'] and r['quote'] in s['quote']
                for s in c['source_refs']) for r in p['source_refs'])}
        exact={key:p for key,p in matches.items() if p['payload']==c['payload']}
        choices=exact or matches
        if len(choices)==1:resolved.update(choices)
    return resolved


def settle_associated(store,scope,candidates,decisions,reviews,completed_keys):
    candidates=[c for c in candidates if c['kind']=='commitment' and
        (reviews.get(c['key'],{}).get('decision')=='reject' or
         c['key'] in completed_keys and decisions[c['key']]['relation']=='new')]
    if not candidates:return
    holds=workflow.records(store,scope,'commitment_pending')
    prior=[h['proposal'] for h in holds if h.get('status')=='pending' and h.get('proposal')]
    prior += [p for j in workflow.records(store,scope,'job') for p in j.get('pending_proposals',[])]
    for c in candidates:
        review=reviews.get(c['key'],{})
        if c['kind']!='commitment' or not (review.get('decision')=='reject' or
            c['key'] in completed_keys and decisions[c['key']]['relation']=='new'):continue
        compared=(review.get('_commitment_comparison') or {}).get('peer_versions',{})
        ids={r['source_id'] for r in c['source_refs']}
        resolved=resolved_shapes(prior,[c])
        for hold in holds:
            if (hold.get('status')=='pending' and hold.get('candidate_association')
                and hold.get('proposal') and C._shape(hold['proposal']) in resolved
                and hold['claim_id'] in compared and compared[hold['claim_id']]==hold['claim_version']
                and set(hold['source_versions'])<=ids):
                hold['status']='rejected' if review['decision']=='reject' else 'resolved_independent'
                workflow.write(store,scope,hold['id'],'commitment_pending',hold)


def migrate(store,scope):
    """One-time compatibility with v107 records; page progress is discarded."""
    for row in workflow.records(store,scope,'commitment_reconciliation'):
        if row.get('status')!='pending':continue
        c=row['candidate'];jobs=[]
        last=workflow.read(store,scope,row.get('last_review') or '') or {}
        explicit={cid for result in last.get('review_proposal',{}).get('commitment_reconciliations',[])
            if row.get('reason')=='target_ambiguous' and result.get('id')==row['id'] and result.get('decision')=='possible'
            for cid in result.get('target_ids',[]) if cid in row.get('held_ids',[])}
        for jid in row.get('job_ids',[]):
            job=workflow.read(store,scope,jid)
            if job and job['status'] not in {'deleted','completed'}:
                job['commitment_retry']=True
                proposals=job.setdefault('pending_proposals',[])
                if not any(C._shape(p)==C._shape(c) for p in proposals):proposals.append(deepcopy(c))
                if job['status']!='needs_clarification':job['status']='needs_review'
                for error in job.get('system_pending',[]):
                    if row['id'] in error.get('reconciliation_ids',[]):error['group_source_ids']=sorted(row.get('source_versions',{}))
                workflow.write(store,scope,jid,'job',job);jobs.append(jid)
        for hold in workflow.records(store,scope,'commitment_pending'):
            if hold.get('status')!='pending' or hold.get('reconciliation_id')!=row['id']:continue
            old=store.get_claim(scope,hold['claim_id'])
            associated=old and old.get('payload') and (old['id'] in explicit or old['payload']['content']==c['payload']['content'] or
                {r['source_id'] for r in C.formation_refs(store,old)} & {r['source_id'] for r in c['source_refs']})
            if not associated:
                hold['status']='released_by_v108';workflow.write(store,scope,hold['id'],'commitment_pending',hold)
            else:
                hold['candidate_association']=True
                hold['proposal']=deepcopy(c)
                workflow.write(store,scope,hold['id'],'commitment_pending',hold)
        row.update(status='migrated_to_jobs',migrated_job_ids=jobs)
        for field in ('checked','turns','reviewed_plan'):row.pop(field,None)
        workflow.write(store,scope,row['id'],row['kind'],row)


PROMPT = '''
承诺与普通记忆共用本次plan/review，不需要核遍同双方所有旧项。
commitment_context目录是在本次来源上本地排序的有限候选，省略不是“已核无关”。
plan: change/correction只需指定目录old_id并引本轮新话，宿主会补该旧项原引用再送审。
new终态必须有自身独立成立的正面原话证据；仅有“完成/不用了”没有成立证据时应寻找old_id，找不到defer。
new cancelled/unknown在decision增加formation_source_refs（逐字引用本批原话中自身成立部分），不要把取消句/结果句当成立。
review: 核过独立成立才勾independent_formation，核过所供候选确非同一项才勾distinct_obligation。
没看到最可能候选、原话不可读、证据不足，都不能靠勾选直接发布。不要从目录没找到推断是新事。
“上次那个”而找不到对应项应defer；没有用户语义歧义的系统容量不足不用问用户。
'''

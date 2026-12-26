"""Reviewed repair of a causal gap, without rewriting the holder's expression."""
from copy import deepcopy
from contextvars import ContextVar
from hashlib import sha256
import re

from . import workflow,source_views,intake
from .store import ValidationError,RevisionConflict,_dump,_instant

_view_stack=ContextVar('causal_view_stack',default=frozenset())


def _proof_usable(store,scope,refs,sources):
    from .recaps import generation_source
    for ref in refs:
        source=sources[ref['source_id']]
        if source['role']!='assistant':continue
        safe=generation_source(store,scope,source)
        if safe is None or ref['quote'] not in safe['text']:return False
    return True


def gap_id(claim,gap):
    return 'gap:'+sha256(_dump([claim['id'],gap]).encode()).hexdigest()[:24]


def records(store,scope):return workflow.records(store,scope,'reason_link')


def slots(claim):
    return list(claim.get('reason_gaps',[]))+[{'origin':'canonical','reason_id':rid}
        for rid in dict.fromkeys(claim.get('payload',{}).get('reason_ids',[]))]


def guards(store,scope):return workflow.records(store,scope,'reason_guard') if hasattr(store,'_db') else []


def blocked(store,scope,claim):
    ids=set(claim.get('payload',{}).get('reason_ids',[]))
    rows=[r for r in guards(store,scope) if r.get('status')=='blocked' and r['reason_id'] in ids] if ids else []
    if not rows:return set()
    family=store._corroboration_family(scope,claim)
    # Includes opaque erased ancestors: deletion is not renewed permission.
    lineage={c['id'] for c in family}|{c.get('corroborates') for c in family}|{claim['id']}
    return {r['reason_id'] for r in rows if r['stance_id'] in lineage}


def original_ids(store,scope,claim):
    return [rid for rid in claim.get('payload',{}).get('reason_ids',[]) if rid not in blocked(store,scope,claim)]


def usable_original_ids(store,scope,claim,eligible):
    from .retrieval import build_conflict_groups
    ids=original_ids(store,scope,claim)
    conflicts={cid for g in build_conflict_groups(eligible.values(),set(ids)) for cid in g['peer_claim_ids']} if ids else set()
    return [rid for rid in ids if rid in eligible and rid not in conflicts]


def quote_risk(store,scope,claim,eligible=None,_seen=frozenset()):
    if claim.get('kind')=='stance':
        from . import qualifiers
        if 'quotation' not in qualifiers.allowed_fields(store,scope,claim,eligible):return True
    if claim.get('reason_gaps') or blocked(store,scope,claim):return True
    ids=claim.get('payload',{}).get('reason_ids',[])
    if not ids:return False
    if claim['id'] in _seen:return True
    if eligible is None:eligible={c['id']:c for c in store.eligible_claims(scope)}
    if any(rid not in eligible for rid in ids):return True
    from .retrieval import build_conflict_groups
    return bool(build_conflict_groups(eligible.values(),set(ids))) or any(
        quote_risk(store,scope,eligible[rid],eligible,_seen|{claim['id']}) for rid in ids)


_NATIVE_QUOTE_RISK = quote_risk


def source_restrictions(store,scope,eligible,*,restrict_unselected=True):
    """Distinguish missing quotation permission from a withdrawn source fact."""
    from .admission import View,restrictions
    if isinstance(eligible,View):

        # 全部兄弟卡的限制；source_views 在用某句原话前先补齐。

        if eligible.owned_by(store,scope):
            return restrictions(store,scope,eligible,restrict_unselected=restrict_unselected)
        eligible=eligible.full()
    from .retrieval import build_conflict_groups
    result=[]
    from .eligibility_cache import readonly
    quiet_eligible={c['id'] for c in readonly(store,scope,proactive=False)}
    from .selection_inputs import listed_claims
    from copy import deepcopy
    claims,borrowed=listed_claims(store,scope,_ownership=True)
    result=_restrictions_from_inputs(store,scope,eligible,claims,quiet_eligible,
                                    restrict_unselected=restrict_unselected)
    return deepcopy(result) if borrowed else result


def _restrictions_from_inputs(store,scope,eligible,claims,quiet_eligible,*,restrict_unselected=True):
    """Same formula over a caller-owned complete set for its quoted sources.

    A source-local caller must include every sibling, not only admitted cards.
    This private result is not a full-library disclosure catalogue.
    """
    from .retrieval import build_conflict_groups
    result=[]
    for claim in claims:
        risk=quote_risk(store,scope,claim,eligible)
        if not ((restrict_unselected and claim['id'] not in eligible) or claim.get('temporal_heads') or risk):continue
        ids=original_ids(store,scope,claim)
        soft=(claim['id'] in eligible and claim.get('kind')=='stance' and not claim.get('temporal_heads')
              and not claim.get('reason_gaps') and not blocked(store,scope,claim)
              and all(rid in eligible and not quote_risk(store,scope,eligible[rid],eligible) for rid in ids)
              and not build_conflict_groups(eligible.values(),set(ids)))
        # A default migration attention hint may hide a broad sibling quote,
        # but cannot invalidate an independently approved fact selected now.
        # Only structured target content may survive; the overlapping quote
        # remains blocked. Explicit quiet and every eligibility barrier stay hard.
        default_overlap=(claim['id'] not in eligible and claim['id'] in quiet_eligible
            and claim.get('historical_default_quiet') is True and claim.get('no_proactive') is True
            and not claim.get('attention_policy_ids') and not claim.get('temporal_heads') and not risk)
        from .attention_policy import restriction_view
        result.append({**claim,'_quotation_only':True} if soft or default_overlap else
            restriction_view(claim,quiet_eligible,store._held_claim_ids(scope),causal_risk=risk))
    return result


def project_expression(claim, *, causal_risk=False, allowed_fields=()):
    """A read projection, never an edit to the holder's original expression.

    An aspect or intensity string may itself assert the failed cause. Without
    field-specific independent proof we retain only the scoped record/roles and
    polarity, not a broader claim about disliking the entire person.
    """
    safe=deepcopy(claim)
    safe['quotation_withheld']=True
    if claim.get('kind')!='stance':
        safe['assertion']='已核事实；原始措辞本次不可展示。'
        safe['source_refs']=[{k:v for k,v in r.items() if k!='quote'} for r in safe['source_refs']]
        return safe
    safe['assertion']='持有人、对象与方向已记录；原话及限定须按各字段资格使用。'
    safe['known_stance']={k:claim['payload'][k] for k in ('holder_id','target_id','polarity')}
    safe['stance_scope']='recorded_expression_only_not_unqualified_person_judgment'
    safe['source_refs']=[{k:v for k,v in r.items() if k!='quote'} for r in safe['source_refs']]
    if 'intensity' not in allowed_fields:safe['payload'].pop('intensity',None)
    if causal_risk and 'aspect' in claim['payload'] and 'aspect' not in allowed_fields:
        safe['aspect_withheld']=True
        safe['payload'].pop('aspect',None)
    safe['field_status']={f:('absent' if f not in claim['payload'] else 'available' if f in allowed_fields else 'withheld')
                          for f in ('aspect','intensity')}
    safe['field_status']['quotation']='withheld'
    return safe


def targets(store,scope,claim):
    """Opaque handles for correcting original edges, never proof of the cause."""
    return [dict(id=gap_id(claim,g),version=claim['version'],stance_id=claim['id'],reason_id=g['reason_id'],
                 kind='canonical') for g in slots(claim) if g.get('origin')=='canonical'
            and g['reason_id'] not in blocked(store,scope,claim)]


def _guard(store,scope,claim,gap):
    if gap.get('origin')!='canonical':return
    # Only explicitly linked equal-content reaffirmations share this pause.
    for peer in store._corroboration_family(scope,claim):
        if gap['reason_id'] not in peer.get('payload',{}).get('reason_ids',[]):continue
        gid='reason-guard:'+gap_id(peer,gap).split(':',1)[1]
        if workflow.read(store,scope,gid):continue
        workflow.write(store,scope,gid,'reason_guard',dict(id=gid,kind='reason_guard',scope_id=scope,
            status='blocked',stance_id=peer['id'],reason_id=gap['reason_id'],gap_id=gap_id(peer,gap)))
        store._bump(scope,'guard_canonical_reason',gid,'blocked')


def _heads(store,scope):
    return {r['gap_id']:r for r in records(store,scope) if r.get('status') in {'active','withdrawn','held'}}


def catalog(store,scope,existing):
    """Bounded background review input; never a foreground permission grant."""
    rows=[];versions={};heads=_heads(store,scope);size=0;complete=True
    for c in existing.values():
        if c.get('status')!='published' or not store._has_direct_stance_evidence(c):continue
        for gap in slots(c):
            gid=gap_id(c,gap);head=heads.get(gid)
            item=dict(gap_id=gid,stance_id=c['id'],stance_version=c['version'],gap=deepcopy(gap),
                previous_link_id=head['id'] if head else None,previous_version=head['version'] if head else None,
                previous_reason_id=head.get('reason_id') if head else None,source_refs=deepcopy(c['source_refs']),
                original_reason_refs=[])
            if gap.get('origin')=='canonical':
                original=store.get_claim(scope,gap['reason_id'])
                item.update(origin='canonical',original_reason_id=gap['reason_id'],
                            original_edge_blocked=gap['reason_id'] in blocked(store,scope,c))
            else:
                batch=workflow.read(store,scope,gap['batch_id'])
                original=next((p for p in (batch or {}).get('plan',{}).get('candidates',[]) if isinstance(p,dict) and p.get('key')==gap['candidate_key']),None)
            refs=original.get('source_refs',[]) if original else []
            for ref in refs:
                if not isinstance(ref,dict):continue
                sid=ref.get('source_id')
                if not isinstance(sid,str):continue
                source=store.get_source(scope,sid)
                if source and source.get('status')=='active' and isinstance(ref.get('quote'),str) and ref['quote'] in source['text']:
                    item['original_reason_refs'].append(deepcopy(ref))
            amount=len(_dump(item))
            if len(rows)>=8 or size+amount>8000:complete=False;continue
            rows.append(item);size+=amount
            for ref in item['source_refs']+item['original_reason_refs']:
                source=store.get_source(scope,ref['source_id']);versions[source['id']]=source['version']
    return dict(items=rows,complete=complete,source_versions=versions)


def proposals(data,catalogue,sources,existing,candidates):
    rows=data.get('reason_links',[]);offered={r['gap_id']:r for r in catalogue['items']}
    valid=[];errors=[];keys={c['key'] for c in candidates}
    if not isinstance(rows,list) or len(rows)>8:
        return [],[{'reason_code':'invalid_reason_links','source_refs':[{'source_id':s['id'],'quote':s['text']} for s in sources.values()],'retryable':True}]
    for row in rows:
        try:
            if (not isinstance(row,dict) or set(row) not in ({'key','gap_id','reason','source_refs','replace_id'},
                    {'key','gap_id','reason','source_refs','replace_id','operation'})
                    or not isinstance(row['key'],str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,15}',row['key'])
                    or not isinstance(row['gap_id'],str) or row['gap_id'] not in offered):
                raise ValidationError('Invalid causal repair proposal')
            target=offered[row['gap_id']];c=existing[target['stance_id']]
            operation=row.get('operation','correction' if target['gap'].get('origin')!='canonical' else None)
            if operation not in {'correction','change','reconfirmation','withdrawal'}:
                raise ValidationError('Original relation requires an explicit operation')
            if operation=='withdrawal' and row['reason'] is not None:
                raise ValidationError('Withdrawal cannot assert a replacement')
            if operation=='reconfirmation' and (row['reason'] is None or
                    (target['gap'].get('origin')=='canonical' and row['reason']!=target['gap']['reason_id'])):
                raise ValidationError('Reconfirmation must confirm that original reason')
            if row['replace_id']!=target['previous_link_id']:raise RevisionConflict('Causal head changed')
            reason=row['reason']
            if reason is None:
                if row['replace_id'] is None and target['gap'].get('origin')!='canonical':
                    raise ValidationError('Withdrawal needs an existing link')
            elif not isinstance(reason,str) or (reason[1:] not in keys if reason.startswith('@') else reason not in existing):
                raise ValidationError('Unoffered causal target')
            refs=intake._refs(row['source_refs'],sources)
            original={r['source_id'] for r in target['source_refs']+target['original_reason_refs']}
            if any(r['source_id'] in original or sources[r['source_id']]['speaker_id']!=c['payload']['holder_id']
                   or sources[r['source_id']]['role'] not in {'user','assistant'}
                   or sources[r['source_id']]['domain']!='reality' for r in refs):
                raise ValidationError('Repair needs new evidence from the attitude holder')
            valid.append({**deepcopy(row),'key':'reason_link:'+row['key'],'source_refs':refs,
                          'operation':operation,
                          'stance_id':c['id'],'stance_version':c['version'],'gap':deepcopy(target['gap']),
                          'previous_version':target['previous_version']})
        except (ValueError,TypeError,KeyError):
            errors.append({'reason_code':'invalid_reason_link','source_refs':[{'source_id':s['id'],'quote':s['text']} for s in sources.values()],
                           'retryable':True})
    # Duplicate operation keys cannot share a review decision.
    duplicate={r['key'] for r in valid if sum(x['key']==r['key'] for x in valid)>1
               or sum(isinstance(x,dict) and x.get('gap_id')==r['gap_id'] for x in rows)>1}
    for r in valid:
        if r['key'] in duplicate:errors.append({'reason_code':'duplicate_reason_link_key','source_refs':r['source_refs'],'retryable':True})
    return [r for r in valid if r['key'] not in duplicate],errors


def hold(store,scope,row,sources):
    """Pause only the old explanation before reviewing a targeted replacement."""
    head=_heads(store,scope).get(row['gap_id'])
    if row.get('operation')=='reconfirmation' and (not head or head['status']!='active' or head.get('reason_id')==row['reason']):return
    if not head and row['replace_id'] is None and row.get('gap',{}).get('origin')=='canonical':
        c=store.get_claim(scope,row['stance_id'])
        if not c or c['version']!=row['stance_version'] or row['gap'] not in slots(c):
            raise RevisionConflict('Original causal target changed')
        _guard(store,scope,c,row['gap'])
        return
    if not head or head['id']!=row['replace_id'] or head['version']!=row['previous_version']:
        raise RevisionConflict('Causal repair head changed before hold')
    c=store.get_claim(scope,head['stance_id'])
    _guard(store,scope,c,head['gap'])
    if head['status']=='active' and not (head['reason_id']==row['reason'] and head['source_refs']==row['source_refs']):
        head.update(status='held',version=head['version']+1,pending_source_refs=deepcopy(row['source_refs']))
        head['source_versions'].update({r['source_id']:sources[r['source_id']]['version'] for r in row['source_refs']})
        workflow.write(store,scope,head['id'],'reason_link',head)
        store._bump(scope,'hold_causal_link',head['id'],'pending_review')
    row['previous_version']=head['version']


def apply(store,scope,row,reason_id,sources,batch_id):
    """Caller owns transaction and has obtained a separate approve for this row."""
    c=store.get_claim(scope,row['stance_id'])
    if (not c or c.get('status')!='published' or c['version']!=row['stance_version']
            or row['gap'] not in slots(c) or not store._has_direct_stance_evidence(c)):
        raise RevisionConflict('Original attitude changed')
    head=_heads(store,scope).get(row['gap_id'])
    if (head['id'] if head else None)!=row['replace_id'] or (head['version'] if head else None)!=row['previous_version']:
        raise RevisionConflict('Causal repair head changed')
    parent=store.get_claim(scope,reason_id) if reason_id else None
    eligible={x['id']:x for x in store.eligible_claims(scope,proactive=False)}
    if c['id'] not in eligible:raise RevisionConflict('Original attitude is not currently usable')
    if reason_id and (reason_id not in eligible or not parent or parent.get('status')!='published' or parent['domain']!='reality'
                      or parent['basis']=='inferred' or parent['id']==c['id']):
        raise ValidationError('Causal evidence is unavailable')
    # Do not build a back edge through either original or repaired causes.
    todo=[reason_id] if reason_id else [];seen=set()
    heads=list(_heads(store,scope).values())
    while todo:
        cid=todo.pop()
        if cid==c['id']:raise ValidationError('Causal repair would create a cycle')
        if cid in seen:continue
        seen.add(cid);node=store.get_claim(scope,cid)
        todo.extend(original_ids(store,scope,node) if node else [])
        todo.extend(d['claim_id'] for d in (node or {}).get('dependencies',[]))
        todo.extend(r['reason_id'] for r in heads if r['stance_id']==cid and r['status']=='active' and r.get('reason_id'))
    versions={r['source_id']:sources[r['source_id']]['version'] for r in row['source_refs']}
    for claim in [c]+([parent] if parent else []):
        versions.update({r['source_id']:store.get_source(scope,r['source_id'])['version'] for r in claim['source_refs']})
    workflow.live_sources(store,scope,versions)
    if not _proof_usable(store,scope,row['source_refs'],sources):
        raise ValidationError('Causal proof generation evidence changed')
    restricted=[x for x in store.list_claims(scope) if x['id'] not in eligible or quote_risk(store,scope,x,eligible)]
    if not source_views.for_claim({'source_refs':row['source_refs']},sources,restricted_claims=restricted)['complete']:
        raise ValidationError('Causal proof context is restricted')
    for ref in row['source_refs']:
        proof=sources[ref['source_id']]
        # A generated repetition of this attitude is not independent proof.
        material=proof.get('material_dependencies',{})
        if c['id'] in proof.get('claim_versions',{}) or c['id'] in material.get('support_claim_versions',{}):
            raise ValidationError('Circular generated causal proof')
    if (head and head['status'] in {'active','withdrawn'} and head.get('reason_id')==reason_id
            and head['source_refs']==row['source_refs'] and head['source_versions']==versions
            and head.get('operation','correction')==row.get('operation','correction')
            and head['stance_version']==c['version'] and head.get('reason_version')==(parent['version'] if parent else None)):
        return head
    identity=[scope,row['gap_id'],reason_id,row['source_refs'],row['replace_id'],row.get('operation','correction')]
    rid='reason-link:'+sha256(_dump(identity).encode()).hexdigest()[:24]
    record=dict(id=rid,kind='reason_link',scope_id=scope,status='active' if reason_id else 'withdrawn',version=1,
        gap_id=row['gap_id'],gap=deepcopy(row['gap']),stance_id=c['id'],stance_version=c['version'],
        reason_id=reason_id,reason_version=parent['version'] if parent else None,
        source_refs=deepcopy(row['source_refs']),source_versions=versions,
        claim_versions={x['id']:x['version'] for x in [c]+([parent] if parent else [])},
        review={'batch_id':batch_id,'key':row['key'],'decision':'approve'},supersedes=row['replace_id'])
    record['operation']=row.get('operation','correction')
    record['observed_at']=max((sources[r['source_id']]['occurred_at'] for r in row['source_refs']),key=_instant)
    record['effective_from_unknown']=record['operation']=='change'
    if head:
        head.update(status='superseded',version=head['version']+1,superseded_by=rid)
        workflow.write(store,scope,head['id'],'reason_link',head)
    if row.get('operation')!='reconfirmation':_guard(store,scope,c,row['gap'])
    workflow.write(store,scope,rid,'reason_link',record)
    store._bump(scope,'review_causal_link',rid,record['status'])
    return record


def view(store,scope,claim,eligible,*,proactive=False,as_of=None):
    key=(id(store),scope,claim['id'])
    stack=_view_stack.get()
    if key in stack:return []
    from .admission import View
    if isinstance(eligible,View) and slots(claim) and as_of is None and claim['id'] in eligible:

        # 就算好的整池；视图要在设递归标记之前、同一个普通上下文里整池化，不在递归里现判。
        eligible.full()
    token=_view_stack.set(stack|{key})
    try:return _view(store,scope,claim,eligible,proactive=proactive,as_of=as_of)
    finally:_view_stack.reset(token)


def _view(store,scope,claim,eligible,*,proactive=False,as_of=None):
    """Only currently usable proof grants an edge; the old quote stays withheld."""
    active=[];gaps=slots(claim)
    # Current reviewed links do not yet have a historical transaction-time log.
    # Never silently insert later knowledge into a historical answer.
    if not gaps or as_of is not None or claim['id'] not in eligible:return active
    restricted=[c for c in store.list_claims(scope) if c['id'] not in eligible or quote_risk(store,scope,c,eligible)]
    from .retrieval import build_conflict_groups
    conflicts={cid for g in build_conflict_groups(store.eligible_claims(scope,proactive=False),set(eligible))
               for cid in g['peer_claim_ids']}
    for r in _heads(store,scope).values():
        if (r['status']!='active' or r['stance_id']!=claim['id'] or r['stance_version']!=claim['version']
                or r['gap'] not in gaps or r['reason_id'] not in eligible
                or r['reason_id'] in conflicts or eligible[r['reason_id']]['version']!=r['reason_version']):continue
        try:sources=workflow.live_sources(store,scope,r['source_versions'])
        except RevisionConflict:continue
        if not _proof_usable(store,scope,r['source_refs'],sources):continue
        projection=source_views.for_claim({'source_refs':r['source_refs']},sources,restricted_claims=restricted)
        if projection['complete']:active.append({**deepcopy(r),'proof_sources':projection['sources']})
    return active


def fingerprint(links):
    return sha256(_dump(sorted(([r['id'],r['version'],r['reason_id'],r['reason_version'],r['proof_sources']]
                               for r in links),key=lambda r:r[0])).encode()).hexdigest()


def view_fingerprint(store,scope,claim,eligible,links=None,*,qualifier_fields=None):
    links=view(store,scope,claim,eligible) if links is None else links
    from . import qualifiers
    fields=qualifiers.permissions(store,scope,claim,eligible)
    prefix=''
    if qualifier_fields is not None:
        fields={f:r for f,r in fields.items() if f in qualifier_fields}
        prefix='q1:'+','.join(sorted(qualifier_fields))+':'
    return prefix+sha256(_dump([sorted(usable_original_ids(store,scope,claim,eligible)),
                        sorted(blocked(store,scope,claim)),fingerprint(links),fields]).encode()).hexdigest()


def assert_views(store,scope,expected,eligible):
    for cid,digest in expected.items():
        c=eligible.get(cid)
        fields=None
        if isinstance(digest,str) and digest.startswith('q1:'):
            fields=set(digest.split(':',2)[1].split(','))-{''}
        if not c or view_fingerprint(store,scope,c,eligible,qualifier_fields=fields)!=digest:
            raise RevisionConflict('Adopted causal explanation view changed')


def reason_ids(claim,period=None):
    """Current repairs are not a historical or record-order causal assertion."""
    if period and period.get('mode')!='current':
        return claim.get('canonical_reason_ids',claim['payload'].get('reason_ids',[]))
    return claim['payload'].get('reason_ids',[])


def assert_receipts(store,scope,receipts,eligible):
    for rid,expected in receipts.items():
        r=workflow.read(store,scope,rid)
        c=eligible.get(r.get('stance_id')) if r else None
        if not c or not any(v['id']==rid and v['version']==expected for v in view(store,scope,c,eligible)):
            raise RevisionConflict('Adopted causal relation changed')


def assert_resolution_receipts(store,scope,receipts):
    eligible={c['id']:c for c in store.eligible_claims(scope,proactive=False)}
    for rid,version in receipts.items():
        r=workflow.read(store,scope,rid)
        if not r or r.get('version')!=version or r.get('status') not in {'active','withdrawn'}:
            raise RevisionConflict('Causal clarification support changed')
        if r['status']=='active':assert_receipts(store,scope,{rid:version},eligible)
        else:
            sources=workflow.live_sources(store,scope,r['source_versions'])
            if not _proof_usable(store,scope,r['source_refs'],sources):
                raise RevisionConflict('Causal withdrawal proof changed')
            if r['stance_id'] not in eligible or eligible[r['stance_id']]['version']!=r['stance_version']:
                raise RevisionConflict('Causal clarification attitude changed')

"""Field-specific permission to expose stance qualifiers, not new causal facts.

The ordinary extraction call proposes scopes; its existing independent review
must approve them explicitly. Missing assessments never mean no dependency.
"""
from copy import deepcopy
from contextvars import ContextVar
from hashlib import sha256
import re

from . import workflow
from .store import ValidationError,RevisionConflict,_dump

FIELDS=frozenset({'aspect','intensity','quotation'})
_checking=ContextVar('qualifier_checks',default=frozenset())


def records(store,scope):return [r for r in workflow.records(store,scope,'qualifier_review') if r.get('status')!='deleted'] if hasattr(store,'_db') else []


def guards(store,scope):return [r for r in workflow.records(store,scope,'qualifier_guard') if r.get('status')=='dependency_required'] if hasattr(store,'_db') else []


def _require_dependency(store,scope,claim_id,field,evidence_ids):
    """Minimal anti-revival marker; no erased source text or assertion."""
    key='qualifier-guard:'+sha256(_dump([scope,claim_id,field]).encode()).hexdigest()[:24]
    prior=workflow.read(store,scope,key)
    support_sources=set();complete=True
    for cid in evidence_ids:
        parent=store.get_claim(scope,cid) or {}
        if not parent.get('source_refs'):complete=False
        support_sources.update(r['source_id'] for r in parent.get('source_refs',[]))
    pending=list(support_sources)
    while pending:
        source=store.get_source(scope,pending.pop()) or {}
        added=set(source.get('source_versions',{}))-support_sources
        support_sources.update(added);pending.extend(added)
    if prior and prior.get('status')=='dependency_required' and prior['evidence_ids']==evidence_ids and not prior.get('release_reviewed'):
        if complete and not prior.get('support_sources_complete'):
            prior.update(support_source_ids=sorted(support_sources),support_sources_complete=True)
            workflow.write(store,scope,key,'qualifier_guard',prior)
        return prior
    claim=store.get_claim(scope,claim_id)
    row=dict(id=key,kind='qualifier_guard',status='dependency_required',claim_id=claim_id,field=field,
        evidence_ids=list(evidence_ids),version=(prior or {}).get('version',0)+1,
        support_source_ids=sorted(support_sources),support_sources_complete=complete,
        minimum_correction_revision=store.revision(scope) if prior else 0,
        claim_versions={claim_id:claim['version']})
    workflow.write(store,scope,key,'qualifier_guard',row)
    return row


def capture_erasure(store,scope,affected):
    # Migrate older linked approvals before their text-bearing review is erased.
    for row in records(store,scope):
        if row.get('status')=='linked' and row['claim_id'] not in affected and affected.intersection(row.get('evidence_ids',[])):
            _require_dependency(store,scope,row['claim_id'],row['field'],row['evidence_ids'])


def quotation_scope(claim,sources):
    from . import source_views
    view=source_views.for_claim(claim,sources)
    return dict(complete=view['complete'],source_refs=[dict(source_id=s['id'],quote=span['text'],start=span['start'],end=span['end'])
        for s in view['sources'] for span in s['spans']])


def _assessment_refs(value,sources):
    from .intake import _refs
    from . import source_views
    if not isinstance(value,list):raise ValidationError('Invalid qualifier references')
    clean=[]
    for r in value:
        if not isinstance(r,dict) or set(r)-{'source_id','quote','start','end','context_quote'} or not {'source_id','quote'}<=set(r):
            raise ValidationError('Invalid qualifier reference')
        clean.append({k:r[k] for k in ('source_id','quote')})
    _refs(clean,sources)
    for r in value:
        if 'start' in r or 'end' in r:
            source=sources[r['source_id']]
            if (type(r.get('start')) is not int or type(r.get('end')) is not int or not any(
                a<=r['start']<r['end']<=b and text[r['start']-a:r['end']-a]==r['quote']
                for a,b,text in source_views._parts(source))):
                raise ValidationError('Qualifier reference position changed')
    return deepcopy(value)


def _context_units(claim,refs,sources):
    """Compile proposed boundaries against the exact visible source positions.

    Only reviewed_proposals may certify these for a field; parsing a model's
    extraction proposal alone does not grant a smaller reading boundary.
    """
    from . import source_views
    units=[]
    for ref in refs:
        if 'context_quote' not in ref:continue
        sid=ref['source_id'];source=sources[sid];parts=source_views._parts(source)
        a,b,_=source_views._locate({'quote':ref['context_quote']},source,parts)[0]
        x,y,_=source_views._locate(ref,source,parts)[0]
        original=[(lo,hi) for old in claim['source_refs'] if old['source_id']==sid
                  for lo,hi,_ in source_views._locate(old,source,parts)]
        if not a<=x<y<=b or not any(lo<=a<b<=hi for lo,hi in original):
            raise ValidationError('Qualifier context outside original expression')
        unit=dict(source_id=sid,source_version=source['version'],start=a,end=b)
        if unit not in units:units.append(unit)
    return units


def parse(value,claim,sources):
    from .intake import _refs
    if not isinstance(value,list) or len(value)>3:raise ValidationError('Invalid qualifier assessments')
    result={}
    for row in value:
        if (not isinstance(row,dict) or set(row)!={'field','basis','source_refs','evidence_ids'}
            or row['field'] not in FIELDS or row['field'] in result
            or row['basis'] not in {'independent','linked','pending'}
            or row['field']!='quotation' and claim['payload'].get(row['field']) is None):
            raise ValidationError('Invalid qualifier field')
        refs=_assessment_refs(row['source_refs'],sources);ids=row['evidence_ids']
        if (not isinstance(ids,list) or len(ids)>8 or any(not isinstance(x,str) or not x for x in ids)
            or len(ids)!=len(set(ids)) or bool(ids)!=(row['basis']=='linked')):
            raise ValidationError('Explicit qualifier evidence required')
        basis=row['basis']
        if row['field']=='quotation':
            view=quotation_scope(claim,sources)
            full={(r['source_id'],r['quote']) for r in view['source_refs']}
            # Permission is for exactly what generation would see, not a short
            # quote that the source projector later expands to an extra event.
            if not view['complete'] or {(r['source_id'],r['quote']) for r in refs}!=full:basis='pending'
        elif any(not any(r['source_id']==old['source_id'] and r['quote'] in old['quote']
            for old in claim['source_refs']) for r in refs):raise ValidationError('Qualifier proof outside original expression')
        if any('context_quote' in r for r in refs):
            if row['field']=='quotation' or basis!='independent':
                raise ValidationError('Context units only certify independent fields')
            _context_units(claim,refs,sources)
        result[row['field']]={**deepcopy(row),'basis':basis,'source_refs':refs}
    return result


def content(claim,field):
    return sha256(_dump([claim['kind'],claim['basis'],claim['domain'],
        claim['payload'].get('holder_id'),claim['payload'].get('target_id'),claim['payload'].get('polarity'),
        claim['source_refs'],claim['payload'].get(field) if field!='quotation' else claim['assertion']]).encode()).hexdigest()


def reviewed_proposals(claim,sources,proposals,review,*,required_fields=None):
    """An explicit review may resolve a proposal, never silently lift a guard."""
    changes=review.get('qualifier_assessments',[])
    if claim.get('kind')!='stance':raise ValidationError('Only stance fields have qualifier assessments')
    parsed=parse(changes,claim,sources)
    # Assessments describe the review, including unresolved fields. Only the
    # separate approval list authorizes use; an assessment never grants it.
    result={**deepcopy(proposals),**parsed}
    needed=({'quotation'}|{f for f in ('aspect','intensity') if claim['payload'].get(f) is not None}) if required_fields is None else set(required_fields)
    for field in needed:
        if field not in result:
            result[field]=dict(field=field,basis='pending',source_refs=deepcopy(claim['source_refs']),evidence_ids=[])
        row=result[field]
        # An extractor's proposed unit is never promoted by a generic approve.
        row.pop('_reviewed_context_units',None)
        if field in parsed and field in review.get('qualifier_fields',[]) and row['basis']=='independent':
            row['_reviewed_context_units']=_context_units(claim,row['source_refs'],sources)
        row['_review_outcome']=('review_incomplete' if field not in review.get('qualifier_fields',[]) or
            (row['basis']=='pending' and field not in parsed) else 'explicit_pending' if row['basis']=='pending' else 'reviewed')
    return result


def correction_catalog(store,scope,existing):
    """Old scope plus exact guard targets; this catalog itself releases nothing."""
    from . import source_views
    eligible={c['id']:c for c in store.eligible_claims(scope,proactive=False)}
    restricted=[c for c in store.list_claims(scope) if c['id'] not in eligible]
    rows=[];versions={};size=0;complete=True
    for guard in guards(store,scope):
        c=existing.get(guard['claim_id'])
        if not c or c['id'] not in eligible or c.get('basis')!='direct' or c.get('domain')!='reality':continue
        sources={r['source_id']:store.get_source(scope,r['source_id']) for r in c['source_refs']}
        if any(not s or s.get('role')!='user' or s.get('speaker_id')!=c['payload']['holder_id'] for s in sources.values()):continue
        view=source_views.for_claim(c,sources,restricted_claims=restricted)
        if not view['complete']:continue
        row=dict(claim_id=c['id'],field=guard['field'],guard=deepcopy(guard),
            claim_version=c['version'],content_digest=content(c,guard['field']),original_sources=view['sources'])
        previous=next((r for r in records(store,scope) if r['claim_id']==c['id'] and r['field']==guard['field']),None)
        correction=(previous or {}).get('dependency_correction')
        if _correction_live(store,scope,c,guard['field'],correction,guard,eligible):
            proof=workflow.live_sources(store,scope,correction['source_versions'])
            row['prior_correction_sources']=source_views.for_claim(correction,proof,restricted_claims=restricted)['sources']
            row['prior_correction_review']={k:previous[k] for k in ('id','version','status')}
        amount=len(_dump(row))
        if len(rows)>=8 or size+amount>16000:complete=False;continue
        rows.append(row);size+=amount;versions.update({sid:s['version'] for sid,s in sources.items()})
        versions.update({s['id']:s['version'] for s in row.get('prior_correction_sources',[])})
    return dict(items=rows,complete=complete,source_versions=versions)


def _correction_bound(claim,field,correction,guard):
    return bool(correction and guard and correction.get('guard_id')==guard['id']
        and correction.get('guard_version')==guard['version'] and correction.get('claim_version')==claim['version']
        and correction.get('content_digest')==content(claim,field))


def reanalysis_context(store,scope,claim,sources,field,eligible):
    """Read withdrawn factual context for review, never as current evidence.

    Only a non-quotation field can be separated from a plain factual withdrawal.
    Holds, privacy, other domains and unavailable sources remain hard boundaries.
    This does not repair or authorize an unavailable identity binding.
    """
    from . import source_views
    from .original_audit import plain_withdrawal
    held=store._held_claim_ids(scope);restricted=[];withdrawn=[]
    for c in store.list_claims(scope):
        if c['id'] in eligible:continue
        if field!='quotation' and plain_withdrawal(c,held):
            refs=[r for r in c.get('source_refs',[]) if r['source_id'] in sources]
            if refs:withdrawn.append(dict(claim_id=c['id'],version=c['version'],status='retracted',source_refs=deepcopy(refs)))
        else:restricted.append(c)
    return source_views.for_claim(claim,sources,restricted_claims=restricted),withdrawn


def _correction_live(store,scope,claim,field,correction,guard,eligible=None):
    if not _correction_bound(claim,field,correction,guard):return False
    try:
        from . import source_views
        from .person_links import correction_anchor
        sources=workflow.live_sources(store,scope,correction['source_versions'])
        if any(s.get('role')!='user' or s.get('domain')!='reality' or s.get('speaker_id')!=claim['payload']['holder_id'] for s in sources.values()):return False
        if any(not correction_anchor(sources[r['source_id']]['text'],r['quote']) for r in correction['source_refs']):return False
        eligible=eligible if eligible is not None else {c['id']:c for c in store.eligible_claims(scope,proactive=False)}
        restricted=[c for c in store.list_claims(scope) if c['id'] not in eligible]
        if correction.get('kind')=='original_reanalysis' and field!='quotation':
            view,_=reanalysis_context(store,scope,correction,sources,field,eligible)
            return view['complete']
        return source_views.for_claim(correction,sources,restricted_claims=restricted)['complete']
    except (KeyError,TypeError,ValueError):return False


def retained_corrections(store,scope,claim,eligible=None):
    """Readable prior review proofs only; never permission to create a release."""
    if claim.get('kind')!='stance':return {}
    candidates=[r for r in records(store,scope) if r['claim_id']==claim['id'] and r.get('dependency_correction')]
    if not candidates:return {}
    from . import source_views
    eligible=eligible if eligible is not None else {c['id']:c for c in store.eligible_claims(scope,proactive=False)}
    restricted=[c for c in store.list_claims(scope) if c['id'] not in eligible]
    current={g['field']:g for g in guards(store,scope) if g['claim_id']==claim['id']}
    result={}
    for row in candidates:
        field=row['field'];correction=row.get('dependency_correction')
        if not _correction_live(store,scope,claim,field,correction,current.get(field),eligible):continue
        sources=workflow.live_sources(store,scope,correction['source_versions'])
        view=source_views.for_claim(correction,sources,restricted_claims=restricted)
        if view['complete']:result[field]=view['sources']
    return result


def _corrections(store,scope,raw,claim,proposals,sources,catalogue):
    from .intake import _refs
    from .person_recovery import require_fresh_proof
    if not isinstance(raw,list) or len(raw)>3:raise ValidationError('Invalid dependency corrections')
    result={};offered={(r['claim_id'],r['field']):r for r in (catalogue or {}).get('items',[])}
    for row in raw:
        if (not isinstance(row,dict) or set(row)!={'field','guard_id','source_refs'} or row['field'] in result
            or row['field'] not in proposals or proposals[row['field']]['basis']!='independent'):
            raise ValidationError('Dependency correction cannot rewrite or expand a field')
        field=row['field'];target=offered.get((claim['id'],field))
        if not target or row['guard_id']!=target['guard']['id']:raise ValidationError('Dependency guard was not offered')
        guard=workflow.read(store,scope,row['guard_id'])
        if guard!=target['guard'] or claim['version']!=target['claim_version']:raise RevisionConflict('Dependency guard changed')
        refs=_refs(row['source_refs'],sources)
        old_sources={r['source_id'] for r in claim['source_refs']}
        old_sources.update(guard.get('support_source_ids',[]))
        for cid in guard['evidence_ids']:
            parent=store.get_claim(scope,cid) or {}
            if not parent.get('source_refs') and not guard.get('support_sources_complete'):
                raise RevisionConflict('Legacy dependency source scope must be recovered before release')
            old_sources.update(r['source_id'] for r in parent.get('source_refs',[]))
        pending=list(old_sources)
        while pending:
            original=store.get_source(scope,pending.pop()) or {}
            added=set(original.get('source_versions',{}))-old_sources
            old_sources.update(added);pending.extend(added)
        if any(r['source_id'] in old_sources for r in refs):raise ValidationError('Existing dependency cannot prove its own removal')
        correction=dict(guard_id=guard['id'],guard_version=guard['version'],claim_version=claim['version'],
            content_digest=content(claim,field),source_refs=refs,source_versions={r['source_id']:sources[r['source_id']]['version'] for r in refs})
        if not _correction_live(store,scope,claim,field,correction,guard):raise ValidationError('Correction needs the original holders usable reality expression')
        if guard.get('minimum_correction_revision'):
            require_fresh_proof(store,scope,{'evidence_after_revision':guard['minimum_correction_revision']},refs)
        result[field]=correction
    return result


def apply(store,scope,claim,proposals,approved,batch_id,*,resolve=lambda x:x,corrections=None,correction_fields=()):
    """Transaction-owned, after independent review; cannot edit the expression."""
    if claim.get('kind')!='stance':
        if proposals or approved:raise ValidationError('Only stances have qualifier assessments')
        return []
    result=[]
    for field,row in proposals.items():
        prior=next((r for r in records(store,scope) if r['claim_id']==claim['id'] and r['field']==field),None)
        guard=next((g for g in guards(store,scope) if g['claim_id']==claim['id'] and g['field']==field),None)
        if prior and prior.get('status')=='linked' and not guard:guard=_require_dependency(store,scope,claim['id'],field,prior['evidence_ids'])
        correction=(prior or {}).get('dependency_correction')
        # A policy pause suspends use, not the historical review. Erasure still
        # tombstones this source-bound record; a new guard invalidates its proof.
        if not _correction_bound(claim,field,correction,guard):correction=None
        if field in correction_fields:
            proposed=(corrections or {}).get(field)
            if field not in approved or row['basis']!='independent' or not _correction_live(store,scope,claim,field,proposed,guard):
                raise RevisionConflict('Unapproved or stale dependency correction')
            correction=proposed
        state=('reviewed_independent' if row['basis']=='independent' else 'linked') if field in approved and row['basis']!='pending' else 'pending'
        if state=='reviewed_independent' and guard and not _correction_live(store,scope,claim,field,correction,guard):state='pending'
        ids=[resolve(x) for x in row['evidence_ids']]
        parents={cid:store.get_claim(scope,cid) for cid in ids}
        if any(cid==claim['id'] or not c or c.get('status')!='published' for cid,c in parents.items()):state='pending'
        if state=='linked' and guard and set(ids)!=set(guard['evidence_ids']):
            # A normal review cannot replace a withdrawn dependency with an
            # unrelated live one. Keep the original guard until corrected.
            state='pending'
        if state=='linked':
            _require_dependency(store,scope,claim['id'],field,ids);correction=None
        elif correction and state=='reviewed_independent' and not guard.get('release_reviewed'):
            guard['release_reviewed']=True;workflow.write(store,scope,guard['id'],'qualifier_guard',guard)
        sources=workflow.live_sources(store,scope,{r['source_id']:store.get_source(scope,r['source_id'])['version'] for r in row['source_refs']})
        key='qualifier:'+sha256(_dump([scope,claim['id'],field]).encode()).hexdigest()[:24]
        previous=workflow.read(store,scope,key)
        record=dict(id=key,kind='qualifier_review',scope_id=scope,claim_id=claim['id'],field=field,
            status=state,version=(previous or {}).get('version',0)+1,claim_version=claim['version'],
            content_digest=content(claim,field),source_refs=deepcopy(row['source_refs']),
            source_versions={sid:s['version'] for sid,s in sources.items()},
            claim_versions={claim['id']:claim['version'],**{cid:c['version'] for cid,c in parents.items() if c}},
            evidence_ids=ids,batch_id=batch_id)
        if row.get('_review_outcome'):record['review_outcome']=row['_review_outcome']
        if state=='reviewed_independent' and field!='quotation' and row.get('_reviewed_context_units'):
            record['context_units']=deepcopy(row['_reviewed_context_units'])
        if correction:
            record['dependency_correction']=deepcopy(correction)
            record['source_versions'].update(correction['source_versions'])
        stable={k:v for k,v in record.items() if k not in {'version','batch_id'}}
        if previous and stable=={k:v for k,v in previous.items() if k not in {'version','batch_id'}}:record=previous
        else:
            workflow.write(store,scope,key,'qualifier_review',record)
            store._bump(scope,'review_stance_qualifier',key,state)
        result.append(record)
    return result


def permissions(store,scope,claim,eligible=None):
    if claim.get('kind')!='stance':return {}
    needed={'quotation'}|{f for f in ('aspect','intensity') if claim.get('payload',{}).get(f) is not None}
    result={f:dict(status='unassessed',allowed=False) for f in needed}
    if not hasattr(store,'_db') or (scope,claim['id']) in _checking.get():return result
    token=_checking.set(_checking.get()|{(scope,claim['id'])})
    try:
        if eligible is None:eligible={c['id']:c for c in store.eligible_claims(scope)}
        for r in records(store,scope):
            field=r.get('field')
            if r.get('claim_id')!=claim['id'] or field not in needed:continue
            allowed=r.get('status') in {'reviewed_independent','linked'}
            if r.get('status')=='linked' and any(g['claim_id']==claim['id'] and g['field']==field
                and set(g['evidence_ids'])!=set(r.get('evidence_ids',[])) for g in guards(store,scope)):allowed=False
            if r.get('status')=='reviewed_independent' and any(g['claim_id']==claim['id'] and g['field']==field
                and not _correction_live(store,scope,claim,field,r.get('dependency_correction'),g,eligible) for g in guards(store,scope)):allowed=False
            allowed=allowed and r.get('claim_version')==claim.get('version') and r.get('content_digest')==content(claim,field)
            if allowed:
                try:
                    sources=workflow.live_sources(store,scope,r['source_versions'])
                    from . import source_views
                    restricted=[c for c in store.list_claims(scope) if c['id'] not in eligible and
                        (field=='quotation' or c.get('no_proactive') or c.get('archived'))]
                    if r.get('status')=='reviewed_independent' and field!='quotation' and r.get('context_units'):
                        from .attention_policy import restriction_view
                        quiet_eligible={c['id'] for c in store.eligible_claims(scope,proactive=False)}
                        held=store._held_claim_ids(scope)
                        # Do not recurse through causal/qualifier permission.
                        # Complex causal or stance restrictions stay broad.
                        restricted=[restriction_view(c,quiet_eligible,held,causal_risk=bool(
                            c.get('kind')=='stance' or c.get('payload',{}).get('reason_ids'))) for c in restricted]
                        sources=deepcopy(sources)
                        for unit in r['context_units']:
                            source=sources.get(unit['source_id'])
                            if not source or source['version']!=unit['source_version']:
                                raise RevisionConflict('Qualifier context source changed')
                            source.setdefault('_read_context_units',[]).append(deepcopy(unit))
                    # Independent field review isolates its meaning from an
                    # adjacent withdrawn fact; it never bypasses privacy policy.
                    if not source_views.for_claim(r,sources,restricted_claims=restricted)['complete']:allowed=False
                except RevisionConflict:allowed=False
            for cid in r.get('evidence_ids',[]):
                c=eligible.get(cid)
                if not c or c['version']!=r['claim_versions'].get(cid):allowed=False;break
                from . import causal_links
                if causal_links.quote_risk(store,scope,c,eligible):allowed=False;break
            result[field]=dict(status=r.get('status','unassessed'),allowed=bool(allowed),id=r['id'],version=r.get('version'))
            if r.get('review_outcome'):result[field]['review_outcome']=r['review_outcome']
            if r.get('dependency_correction'):
                guard=next((g for g in guards(store,scope) if g['claim_id']==claim['id'] and g['field']==field),None)
                result[field]['correction_live']=_correction_live(store,scope,claim,field,r['dependency_correction'],guard,eligible)
        # Independent aspect permission never unlocks adjacent source text.
        if any(not result[f]['allowed'] for f in needed-{'quotation'}):result['quotation']['allowed']=False
        return result
    finally:_checking.reset(token)


def allowed_fields(store,scope,claim,eligible=None):
    return {f for f,r in permissions(store,scope,claim,eligible).items() if r['allowed']}


# The empty-record branch is algebraic only for these native readers. A
# customized permission function may consume other cards even with no row.
_UNASSESSED_READERS = (records, permissions, allowed_fields)


def evidence_ids(store,scope,claim,fields,eligible):
    usable=allowed_fields(store,scope,claim,eligible)&set(fields)
    return sorted({cid for r in records(store,scope) if r['claim_id']==claim['id']
        and r['field'] in usable for cid in r['evidence_ids']})


def proof_source_versions(store,scope,claim,fields,eligible):
    usable=allowed_fields(store,scope,claim,eligible)&set(fields)
    return {sid:version for r in records(store,scope) if r['claim_id']==claim['id'] and r['field'] in usable
        for sid,version in r['source_versions'].items()}


def close_history(store,scope,before,after):
    """Carry only the same record's unchanged fields across a true time closure.

    Never called for corrections, role reassignment or a new observation ID.
    Current policies and source/support versions still apply at every read.
    """
    allowed={'version','status','superseded_by','valid_until','current_superseded_at','historical_uncertain_after',
             'valid_until_calendar','historical_boundary_sources'}
    if (before.get('kind')!='stance' or before['status']!='published' or after['status']!='superseded'
        or after['version']!=before['version']+1
        or {k:v for k,v in before.items() if k not in allowed}!={k:v for k,v in after.items() if k not in allowed}):return
    _carry_unchanged(store,scope,before,after,'historical_closure_from')


def restrict_history(store,scope,before,after):
    """Keep unchanged field approval only outside newly excluded intervals."""
    allowed={'version','historical_exclusions'}
    if (before.get('kind')!='stance' or before['status'] not in {'published','superseded'}
        or after['version']!=before['version']+1
        or {k:v for k,v in before.items() if k not in allowed}!={k:v for k,v in after.items() if k not in allowed}
        or after.get('historical_exclusions',[])[:len(before.get('historical_exclusions',[]))]!=before.get('historical_exclusions',[])):return
    _carry_unchanged(store,scope,before,after,'historical_restriction_from')


def _carry_unchanged(store,scope,before,after,reason):
    for row in records(store,scope):
        if row['claim_id']!=before['id'] or row['claim_version']!=before['version'] or row['content_digest']!=content(before,row['field']):continue
        row.update(version=row['version']+1,claim_version=after['version'])
        row[reason]=before['version']
        row['claim_versions'][before['id']]=after['version']
        if row.get('dependency_correction'):row['dependency_correction']['claim_version']=after['version']
        workflow.write(store,scope,row['id'],'qualifier_review',row)


def propose_existing(store,scope,data,existing,sources,*,include_quiet=False,correction_catalogue=None):
    """Bounded re-review of supplied legacy records, without rewriting facts."""
    rows=data.get('qualifier_reviews',[]);valid=[];errors=[]
    if not isinstance(rows,list) or len(rows)>8:return [],[dict(reason_code='invalid_qualifier_reviews',source_refs=[])]
    eligible={c['id']:c for c in store.eligible_claims(scope,proactive=not include_quiet)}
    seen=set();keys=set()
    for raw in rows:
        refs=[]
        try:
            if (not isinstance(raw,dict) or not {'key','claim_id','qualifiers'}<=set(raw) or set(raw)-{'key','claim_id','qualifiers','dependency_corrections'}
                or not isinstance(raw['key'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',raw['key'])):raise ValidationError('Invalid qualifier review')
            if raw['key'] in keys:raise ValidationError('Duplicate qualifier review key')
            keys.add(raw['key'])
            c=existing.get(raw['claim_id'])
            if not c or c['id'] not in eligible or c['kind']!='stance' or c['id'] in seen:raise ValidationError('Unprovided qualifier target')
            refs=deepcopy(c['source_refs']);seen.add(c['id'])
            proofs={r['source_id']:store.get_source(scope,r['source_id']) for r in refs}
            from . import source_views,introductions
            view=source_views.for_claim(c,proofs,restricted_claims=introductions._restricted(store,scope,include_quiet=include_quiet))
            if not view['complete']:raise RevisionConflict('Qualifier context unavailable')
            proposal=parse(raw['qualifiers'],c,proofs)
            if any(x.startswith('@') or x not in existing for p in proposal.values() for x in p['evidence_ids']):raise ValidationError('Qualifier evidence not supplied')
            corrections=_corrections(store,scope,raw.get('dependency_corrections',[]),c,proposal,sources,correction_catalogue)
            versions={sid:s['version'] for sid,s in proofs.items()}
            versions.update({sid:v for correction in corrections.values() for sid,v in correction['source_versions'].items()})
            valid.append(dict(key='qualifier_review:'+raw['key'],kind='qualifier_review',claim_id=c['id'],claim_version=c['version'],
                qualifiers=proposal,source_refs=refs,source_versions=versions,dependency_corrections=corrections,original_sources=view['sources']))
        except (ValueError,TypeError,KeyError) as exc:errors.append(dict(reason_code='invalid_qualifier_review',error_type=type(exc).__name__,source_refs=refs,
            claim_id=raw.get('claim_id') if isinstance(raw,dict) and isinstance(raw.get('claim_id'),str) and raw['claim_id'] in existing else None))
    return valid,errors

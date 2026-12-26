"""One correction's old-record review view, never a current recall permission.

Retention can hide a record from chat without preventing its repair. This
exception belongs to one original correction and one target; other sources,
identities, dependencies and co-located restricted assertions remain gated.
"""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
from . import workflow, introductions, source_views, causal_links, qualifiers, identity_scope
from .store import ValidationError, RevisionConflict, _dump, _instant


def restricted(store,scope,claim):
    now=datetime.now(timezone.utc)
    return claim['status']=='published' and claim.get('domain')=='reality' and bool(
        claim.get('no_proactive') or claim.get('archived')
        or claim.get('valid_from') and _instant(claim['valid_from'])>now
        or any(claim.get(k) and _instant(claim[k])<=now for k in
            ('expires_at','valid_until','current_superseded_at','historical_uncertain_after')))


def matches(claim,quote):
    from .retrieval import _tokens
    # Navigation only. A shared person's ID is deliberately not a topic match.
    content=' '.join(str(v) for k,v in claim.get('payload',{}).items() if not k.endswith(('_id','_ids')))
    return bool(_tokens(quote)&_tokens(content))


def direct_hold_ids(store,scope):
    from .ephemeral import direct_claim_holds
    return {cid for cid,_ in workflow.holds(store,scope)}|set(direct_claim_holds(store,scope))


def hold_view(store,scope,cid):
    from . import claim_corrections,ephemeral
    pairs=[list(p) for p in workflow.holds(store,scope) if p[0]==cid]
    temporary=ephemeral.direct_claim_holds(store,scope)
    return dict(pairs=pairs,history=claim_corrections.fingerprints(store,scope,[cid]),
        receipts=[{k:r.get(k) for k in ('id','status','claim_version','source_versions','resolution')}
            for r in workflow.records(store,scope,'claim_hold') if r.get('claim_id')==cid],
        source_heads={sid:{k:(store.get_source(scope,sid) or {}).get(k) for k in ('version','status')}
            for _,sid in pairs},
        temporary_version=temporary.get(cid),temporary_direct=cid in temporary)


def package(store,scope,claim,*,held=False,_scene_held=False):
    current=store.get_claim(scope,claim['id'])
    if (not current or current['version']!=claim['version'] or current['status']!='published'
        or current.get('domain')!='reality' and not (_scene_held and held and current.get('domain') in {'dream','fiction'}) or current.get('basis')=='inferred'
        or current.get('historical_only')):
        raise ValidationError('Old correction target is unavailable')
    from . import person_links
    if not introductions.claim_live(store,scope,current) or not person_links.claim_supported(store,scope,current):
        raise ValidationError('Correction cannot widen identity permission')
    live={c['id']:c for c in store.eligible_claims(scope,proactive=True,domains=(current['domain'],))}
    if any(d['claim_id'] not in live or live[d['claim_id']]['version']!=d['version'] for d in current.get('dependencies',[])):
        raise ValidationError('Correction target has unavailable hard proof')
    held_ids=store._held_claim_ids(scope)
    if current['id'] in held_ids and not held:raise ValidationError('Correction target is already held')
    if held and current['id'] not in direct_hold_ids(store,scope):raise ValidationError('Only a directly disputed target can be reopened')
    refs=current['source_refs'];sources={r['source_id']:store.get_source(scope,r['source_id']) for r in refs}
    if any(not s or s['status']!='active' or s['role']!='user' or s['domain'] not in ({'reality',current['domain']} if _scene_held else {'reality'}) for s in sources.values()):
        raise ValidationError('Correction requires available original user sources')
    denied=[c for c in store.list_claims(scope) if c['id']!=current['id'] and
        (c['id'] not in live or causal_links.quote_risk(store,scope,c,live))]
    view=source_views.for_claim(current,sources,restricted_claims=denied)
    safe={k:deepcopy(current[k]) for k in ('id','version','status','kind','basis','domain','payload','source_refs',
        'valid_from','valid_until','observed_at','expires_at','archived','no_proactive') if k in current};withheld=False
    if current['kind']=='stance' and (not view['complete'] or causal_links.quote_risk(store,scope,current,live)):
        safe=causal_links.project_expression(safe,causal_risk=True,allowed_fields=qualifiers.allowed_fields(store,scope,current,live))
        safe['payload'].pop('reason_ids',None)
        safe['source_refs']=[{k:v for k,v in r.items() if k!='quote'} for r in refs]
        safe['assertion']='待纠正的旧表达；原话含当前不可展开的内容。'
        views=[{**{k:s[k] for k in ('id','source_id','speaker_id','role','occurred_at','domain','version','origin')},
            'text':'','quotation_withheld':True} for s in sources.values()];withheld=True
    else:
        if not view['complete']:raise ValidationError('Correction overlaps another restricted assertion')
        views=view['sources'];safe['assertion']='\n'.join(r['quote'] for r in refs)
    material=identity_scope.claim_material(store,scope,[current])
    versions={sid:s['version'] for sid,s in sources.items()};versions.update(material.get('source_versions',{}))
    if current['kind']=='stance':
        fields={f for f in ('aspect','intensity') if safe['payload'].get(f) is not None}
        versions.update(qualifiers.proof_source_versions(store,scope,current,fields,live))
    from .freshness import source_policy_digest
    body=dict(claim=safe,sources=views,source_versions=versions,support_claim_versions={},
        reasons=[],reason_links=[],canonical_reason_ids=[],reason_targets=[],missing_reason_ids=[],
        expression_only=withheld,quotation_withheld=withheld,review_only=True,
        identity_binding_versions=material.get('identity_binding_versions',{}),
        identity_alias_bindings=material.get('identity_alias_bindings',[]),
        review_policy_digest=source_policy_digest(store,scope,versions))
    if held:body.update(held_review=True,hold_view=hold_view(store,scope,current['id']))
    if len(_dump(body))>12000:raise ValidationError('Old correction view exceeds bounded read')
    return body


def grant(store,scope,prepared,claim,body,quote):
    from .claim_corrections import anchor
    if not anchor(prepared,quote):raise ValidationError('Old correction needs current owner request')
    source=prepared['source_views'][prepared['current_source_id']]
    return dict(scope_id=scope,turn_id=prepared['turn_id'],source_id=source['id'],source_version=source['version'],
        user_id=prepared['participants']['user_id'],quote=quote,claim_id=claim['id'],claim_version=claim['version'],
        view_digest=sha256(_dump(body).encode()).hexdigest(),
        held_view=bool(body.get('held_review')),
        temporary_source=deepcopy(source) if prepared.get('ephemeral') else None)


def assert_grant(store,scope,row):
    from .claim_corrections import anchor
    from . import recaps,ephemeral
    if row.get('scope_id')!=scope:raise RevisionConflict('Correction read belongs to another scope')
    source=row.get('temporary_source') or store.get_source(scope,row['source_id'])
    if not source or source['version']!=row['source_version']:raise RevisionConflict('Correction request changed')
    if row.get('temporary_source') and ephemeral.current_source(store,scope,source['id'])!=source:
        raise RevisionConflict('Temporary correction request is no longer in this session')
    if not row.get('temporary_source'):
        view=recaps.generation_source(store,scope,source)
        if not view or view['text']!=source['text']:raise RevisionConflict('Correction request context changed')
    p=dict(current_source_id=source['id'],source_views={source['id']:source},query=source['text'],participants={'user_id':row['user_id']})
    if not anchor(p,row['quote']):raise RevisionConflict('Correction request is no longer available')
    claim=store.get_claim(scope,row['claim_id'])
    if not claim or claim['version']!=row['claim_version']:raise RevisionConflict('Old correction target changed')
    try:body=package(store,scope,claim,held=row.get('held_view',False))
    except ValidationError as exc:raise RevisionConflict('Old correction read is no longer available') from exc
    if sha256(_dump(body).encode()).hexdigest()!=row['view_digest']:raise RevisionConflict('Old correction review view changed')
    return claim


def assert_grants(store,scope,rows):
    for row in rows.values():assert_grant(store,scope,row)


def held_projection(store,scope,claim,sources):
    """Reopen exactly a versioned held object for the original batch review."""
    if claim.get('kind')=='commitment':
        from .commitments import held_projection as commitment_projection
        return commitment_projection(store,scope,claim,sources)
    receipts=[r for r in workflow.records(store,scope,'claim_hold') if r.get('status')=='held'
        and r['claim_id']==claim['id'] and r['claim_version']==claim['version'] and r['source_id'] in sources]
    if not receipts:
        # Old databases may have a raw hold but no versioned receipt. Keep
        # the narrow false-trigger review reachable without inventing history;
        # correction_contexts will explicitly report the missing receipt.
        raw_sources=[sources[sid] for cid,sid in workflow.holds(store,scope)
            if cid==claim['id'] and sid in sources]
        if raw_sources and not restricted(store,scope,claim) and all(
            s['role']=='user' and s['domain']=='reality' and s.get('status')=='active' for s in raw_sources):
            body=package(store,scope,claim,held=True)
            return dict(body['claim'],correction_review_only=True,review_sources=body['sources'],historical_hold_versions_known=False)
        for lookup in workflow.records(store,scope,'correction_lookup'):
            row=lookup.get('correction_read_grants',{}).get(claim['id'])
            if lookup.get('status') in {'offered','unresolved','scanning'} and row and row['source_id'] in sources:
                assert_grant(store,scope,row)
                body=package(store,scope,claim,held=row.get('held_view',False))
                return dict(body['claim'],correction_review_only=True,review_sources=body['sources'])
        raise ValidationError('Old repair requires a versioned source-bound correction')
    for row in receipts:workflow.live_sources(store,scope,row['source_versions'])
    body=package(store,scope,claim,held=True,_scene_held=claim.get('domain') in {'dream','fiction'})
    return dict(body['claim'],correction_review_only=True,review_sources=body['sources'])


def batch_views(store,scope,existing,sources):
    return {cid:held_projection(store,scope,c,sources) for cid,c in existing.items() if c.get('_correction_review_only')}


def assert_batch_views(store,scope,existing,sources,expected):
    try:actual=batch_views(store,scope,existing,sources)
    except (ValidationError,KeyError) as exc:raise RevisionConflict('Old correction batch view unavailable') from exc
    if actual!=expected:raise RevisionConflict('Old correction batch view changed')

"""Explicit dream/fiction recall in a separate, attributed view; no world graph."""
from copy import deepcopy
from hashlib import sha256

from . import introductions, recall_view, statements
from .retrieval import retrieve, build_conflict_groups
from .store import ValidationError, RevisionConflict, _dump


def quiet_catalog(store,scope,query,*,vector=None,model_id=None):
    hooks=[];claims={}
    for domain in ('dream','fiction'):
        normal={c['id'] for c in store.eligible_claims(scope,domains=(domain,),proactive=True)}
        found=recall_view.candidates(store,scope,query,normal=normal,domains=(domain,),include_archived=True,
                                     vector=vector,model_id=model_id)
        for h in found['hooks']:
            if len(hooks)>=6:break
            hooks.append(dict(h,domain=domain));claims[h['id']]=found['claims'][h['id']]
    return dict(scene_quiet_hooks=hooks,scene_quiet_candidates=claims)


def requests(prepared, rows):
    if not isinstance(rows,list) or len(rows)>2:raise ValidationError('Invalid scene request budget')
    for row in rows:
        if (not isinstance(row,dict) or not {'domain','request_quote'}<=row.keys()
                or row.keys()-{'domain','request_quote','identity_refs','quiet_ids'}
                or row['domain'] not in {'dream','fiction'}
                or not recall_view.bound_request(prepared['query'],row['request_quote'])
                or len(row['request_quote'])>2000):
            raise ValidationError('Scene read needs a current explicit request')
        ids=row.get('quiet_ids',[])
        offered=prepared.get('scene_quiet_candidates',{})
        if (not isinstance(ids,list) or len(ids)>6 or any(not isinstance(cid,str) or cid not in offered
                or offered[cid]['domain']!=row['domain'] for cid in ids) or len(set(ids))!=len(ids)):
            raise ValidationError('Scene quiet read must select offered topic hooks')
    return rows


def _digest(package):return sha256(_dump(package).encode()).hexdigest()


def admit(store, scope, prepared, rows, *, limit):
    from . import delivery
    from .freshness import assert_material_dependencies, source_policy_digest, source_causal_fingerprints
    requests(prepared,rows)
    opened={};receipts={};coverage=[]
    with store._lock:
        assert_material_dependencies(store,scope,{'material_dependencies':delivery._material_dependencies(
            prepared,delivery.materials(store,scope,prepared,'hybrid'))})
        for index,row in enumerate(rows):
            domain=row['domain']
            quiet_ids=row.get('quiet_ids',[])
            normal={c['id'] for c in store.eligible_claims(scope,domains=(domain,),proactive=True)}
            for cid in quiet_ids:
                current=store.get_claim(scope,cid)
                if not current or current['version']!=prepared['scene_quiet_candidates'][cid]['version']:
                    raise RevisionConflict('Scene quiet target changed')
            packet=retrieve(store,scope,row['request_quote'],domains=(domain,),proactive=False,include_archived=True,
                claim_ids=normal|set(quiet_ids),
                defer_identity=True,limit=12,query_vector=prepared.get('query_vector'),model_id=prepared.get('embedding_model_id'))
            info=dict(domain=domain,request_quote=row['request_quote'],opened_ids=[],withheld_reasons=[],
                      complete=False,whole_library_searched=False,not_found_is_not_absent=True)
            coverage.append(info)
            if packet['status']=='backend_error':info['reason']='backend_unavailable';continue
            pool=store.eligible_claims(scope,domains=(domain,),proactive=False,include_archived=True)
            conflicts={cid for g in build_conflict_groups(pool,{r['claim']['id'] for r in packet['items']}) for cid in g['peer_claim_ids']}
            for item in packet['items']:
                claim=item['claim']
                if claim['id'] in conflicts:info['withheld_reasons'].append('conflict');continue
                if len(opened)>=limit:info['withheld_reasons'].append('read_budget');continue
                try:
                    package=delivery.evidence(store,scope,claim,None,scene_domain=domain,scene_quiet_ids=quiet_ids)
                    bindings=introductions.authorize(store,scope,prepared,delivery._package_people(package),row.get('identity_refs'))
                except RevisionConflict:raise
                except ValidationError:info['withheld_reasons'].append('identity_or_evidence_unavailable');continue
                handle='scene:'+sha256(_dump([prepared['turn_id'],index,domain,claim['id']]).encode()).hexdigest()[:24]
                opened[handle]=package;info['opened_ids'].append(handle)
                receipts[handle]=dict(claim_id=claim['id'],domain=domain,quiet_ids=list(quiet_ids),package_digest=_digest(package))
                for binding in bindings.values():prepared['used_person_link_versions'].update(binding.get('person_link_versions',{}))
            info['reason']='opened' if info['opened_ids'] else 'not_expanded' if info['withheld_reasons'] else 'no_match'
        prepared.update(scene_evidence=opened,scene_receipts=receipts,scene_coverage=coverage)
        for package in opened.values():prepared['source_versions'].update(package['source_versions'])
        prepared['source_policy_digest']=source_policy_digest(store,scope,prepared['source_versions'])
        prepared['source_causal_fingerprints']=source_causal_fingerprints(store,scope,prepared['source_versions'])
    return opened


def assert_receipts(store, scope, receipts):
    from . import delivery
    if not isinstance(receipts,dict) or len(receipts)>6:raise RevisionConflict('Invalid scene receipt budget')
    for row in receipts.values():
        try:
            if row['domain'] not in {'dream','fiction'}:raise ValidationError('Not a scene')
            claim=store.get_claim(scope,row['claim_id'])
            if not claim or claim['domain']!=row['domain']:raise ValidationError('Scene changed')
            package=delivery.evidence(store,scope,claim,None,scene_domain=row['domain'],scene_quiet_ids=row.get('quiet_ids',()))
            conflicts=build_conflict_groups(store.eligible_claims(scope,domains=(row['domain'],),proactive=False,include_archived=True),{claim['id']})
            if conflicts or _digest(package)!=row['package_digest']:raise ValidationError('Scene evidence changed')
            from .freshness import assert_identity_bindings
            assert_identity_bindings(store,scope,package)
        except (ValidationError,KeyError,TypeError,ValueError) as exc:
            raise RevisionConflict('Scene view no longer authorized') from exc


def render(store, scope, package, names):
    from . import delivery
    label={'dream':'梦境','fiction':'虚构/扮演'}[package['claim']['domain']]
    line=(delivery._stance_expression(store,scope,package['claim'],names=names)+statements.render_reason_links(package,names)
          if package.get('expression_only') else statements.render(package,names))
    dates=sorted({s['occurred_at'] for s in package['sources']})
    return f"{label}记录（来源时间：{'、'.join(dates)}；只属该场景，不作为当前现实）：\n"+line


def correction_targets(store,scope,prepared):
    """Opaque navigation from actually sent scene statements, not recall text."""
    from . import workflow
    entries=[r for r in workflow.records(store,scope,'assistant_entry') if r.get('status')=='sent'
        and all(r.get(k)==v for k,v in prepared['participants'].items())]
    entries.sort(key=lambda r:(r['delivered_at'],r['id']),reverse=True)
    out=[];seen=set()
    for entry in entries[:4]:
        reply=workflow.read(store,scope,'reply:'+entry['turn_id'])
        if not reply or reply['status']!='completed':continue
        try:workflow.live_sources(store,scope,entry['source_versions'])
        except RevisionConflict:continue
        for statement in reply['result'].get('statement_receipts',[]):
            if not statement.get('scene_view_id'):continue
            cid=statement['claim_id'];claim=store.get_claim(scope,cid)
            if (cid in seen or not claim or claim.get('status')!='published'
                    or claim['version']!=statement['version'] or claim['domain'] not in {'dream','fiction'}):continue
            out.append(dict(claim_id=cid,version=claim['version'],domain=claim['domain'],kind=claim['kind'],
                sent_receipt_id=entry['id'],scene_view_id=statement['scene_view_id'],correction_only=True))
            seen.add(cid)
            if len(out)==6:return out
    return out


def correct(store,scope,prepared,rows):
    from . import claim_corrections,ephemeral,workflow
    from .retrieval import _claim_entities
    if not isinstance(rows,list) or not 1<=len(rows)<=6:raise ValidationError('Invalid scene correction list')
    with store._lock if prepared.get('ephemeral') else store._transaction(scope):
        offered={r['claim_id']:r for r in prepared.get('scene_correction_targets',[])}
        current={r['claim_id']:r for r in correction_targets(store,scope,prepared)}
        seen=set()
        for row in rows:
            if (not isinstance(row,dict) or not {'claim_id','quote'}<=row.keys()
                    or row.keys()-{'claim_id','quote','identity_refs'} or row['claim_id'] in seen
                    or row['claim_id'] not in offered or current.get(row['claim_id'])!=offered[row['claim_id']]
                    or not claim_corrections.anchor(prepared,row['quote'])):
                raise ValidationError('Scene correction requires its actual sent target and current owner correction')
            claim=store.get_claim(scope,row['claim_id'])
            introductions.authorize(store,scope,prepared,_claim_entities(claim),row.get('identity_refs'))
            seen.add(claim['id'])
        if prepared.get('ephemeral'):
            ephemeral.suppress_claims(prepared['temporary_session'],store,scope,seen);holds=[]
        else:
            holds=workflow._hold(store,scope,sorted(seen),prepared['current_source_id'],
                quotes={r['claim_id']:r['quote'] for r in rows})
        result=claim_corrections.acknowledgement(store,scope,prepared)
        result['material_dependencies']['claim_hold_ids']=holds
        result['scene_correction_ids']=sorted(seen)
        return result

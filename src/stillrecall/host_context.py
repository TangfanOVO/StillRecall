"""Project existing core/notes/recaps onto the trusted host evidence route."""
from copy import deepcopy
from . import delivery,discovery,introductions,recaps,reflections,note_memory
from .store import ValidationError,_dump


def _answer_evidence(packages):
    """Project only the answer copy. An open obligation says nothing about work done."""
    for package in packages.values():
        claim=package.get('claim',{})
        if claim.get('kind')!='commitment' or claim['payload'].get('state')!='open':
            continue
        del claim['payload']['state']
        contract=package.get('statement_contract')
        if contract is not None:
            contract['fields']=[field for field in contract['fields'] if field!='state']


def answer_materials(row):
    """The answering phase sees adopted evidence, not the search directory."""
    discoveries=[x['value'] for x in row['exposures'] if x['kind']=='discovery']
    latest=discoveries[-1] if discoveries else {}
    core=deepcopy(latest.get('core_background',{}))
    _answer_evidence(core)
    adopted=set(core)
    reads=[]
    for exposure in row['exposures']:
        if exposure['kind'] in {'expanded','quiet_raw','notes'}:
            reads.append(deepcopy(exposure['value']))
            evidence=reads[-1].get('evidence',{})
            _answer_evidence(evidence)
            adopted.update(evidence)
    ids=sorted(adopted & row.get('read_ids',set()))
    identity=[{k:deepcopy(m[k]) for k in ('id','entity_id','name','display_name','mode') if k in m}
              for m in latest.get('identity_catalog',[])]
    aliases=[dict(entity_id=m['entity_id'],display_name=m['display_name'],
                  confirmed_aliases=[{k:deepcopy(a[k]) for k in ('alias','entity_id','confirmed','source_id','source_version') if k in a}
                                     for a in m.get('confirmed_aliases',[])])
             for m in latest.get('identity_alias_navigation',[])]
    # Reading a topic or a quiet record may update attention after discovery.
    # Only current, actually expanded records can enter the answer guidance.
    attention=(row.get('prepared') or {}).get('surfacing',{})
    guidance={cid:{k:deepcopy(v) for k,v in attention.get('rows',{}).get(cid,{}).items()
                   if k in {'explicit_request','may_mention','reason_codes','last_sent_at','topic_requested'}}
              for cid in ids if cid in attention.get('rows',{})}
    coverage=deepcopy(latest.get('search_coverage',{}))
    return dict(context_token=row['context_epoch'],participants=deepcopy((row.get('prepared') or {}).get('participants',{})),
        core_background=core,reads=reads,
        identity_catalog=identity,identity_alias_navigation=aliases,eligible_used_claim_ids=ids,
        surfacing_guidance=dict(claims=guidance,policy=deepcopy(attention.get('policy',{})),
            meaning='soft_attention_not_truth_or_read_permission'),
        search_coverage=dict(coverage,scope='this_turn_candidates_not_entire_memory'),
        attention_policies=[{k:deepcopy(v) for k,v in policy.items() if k!='target_claim_ids'}
                            for policy in latest.get('attention_policies',[])],
        **{k:deepcopy(latest[k]) for k in ('ai_notes','conversation_recaps','clarifications','context_coverage') if k in latest})


def exposure_sources(p,claim_ids,*,navigation_rows=()):
    """Actual quoted ranges stay read-only even if the candidate pool changes."""
    result={}
    for cid in claim_ids:
        package=p['evidence_packages'][cid]
        for source in package.get('sources',[]):
            if source.get('quotation_withheld'):continue
            item=result.setdefault(source['id'],dict(version=source['version'],spans=[],people=[]))
            item['spans'].extend({k:s[k] for k in ('start','end')} for s in source.get('spans',[]))
            item['people']=sorted(set(item['people'])|set(p.get('source_people',{}).get(source['id'],[]))|delivery._package_people(package))
    for row in navigation_rows:
        if 'quote_start' not in row:continue
        sid=row['source_id'];item=result.setdefault(sid,dict(version=row['source_version'],spans=[],people=[]))
        item['spans'].append(dict(start=row['quote_start'],end=row['quote_start']+len(row['quote'])))
        item['people']=sorted(set(item['people'])|set(p.get('source_people',{}).get(sid,[]))|{row['entity_id']})
    return result


def query_sets(p,navigation_ids):
    """Read-only comparison handles; never an identity assertion or alias."""
    from hashlib import sha256
    roots={}
    for row in p.get('identity_catalog',[]):
        roots.setdefault(row['entity_id'],[]).append(row['id'])
    for entity in p.get('entities',[]):
        if entity.get('origin')=='curated' and entity['id'] in p.get('name_view_bindings',{}):roots.setdefault(entity['id'],[])
    result=[]
    for candidate in p.get('identity_candidates',[]):
        if candidate['source_id']!=p.get('current_source_id'):continue
        entities=sorted(set(candidate['entity_ids']) & roots.keys())
        if len(entities)<2:continue
        scope={k:deepcopy(candidate[k]) for k in ('source_id','start','end','quote')}
        scope.update(entity_ids=entities,purpose='compare_candidates',
                     antecedent_ids={eid:sorted(roots[eid]) for eid in entities},
                     name_view_bindings={eid:deepcopy(p['name_view_bindings'][eid]) for eid in entities if eid in p.get('name_view_bindings',{})})
        claim_ids=[cid for cid in navigation_ids if delivery._package_people(p['evidence_packages'][cid])-set(p['participants'].values())<=set(entities)]
        scope['id']='query-set:'+sha256(_dump(scope).encode()).hexdigest()[:24]
        scope['claim_ids']=claim_ids
        result.append(scope)
    return result


def navigation(p):
    """Safe source excerpts for identity selection, not current-role adoption."""
    from .source_views import _parts, _sentences
    people={e for c in p.get('identity_candidates',[]) for e in c['entity_ids']}
    rows=[];source_ids=set();claim_ids=[]
    for m in p.get('identity_catalog',[]):
        if m['entity_id'] not in people:continue
        source=p.get('source_views',{}).get(m['source_id'])
        if not source:continue
        for offset,_,text in _parts(source):
            for a,b in _sentences(text):
                if offset+a<=m['start']<m['end']<=offset+b and b-a<=500:
                    item={**m,'quote':text[a:b],'quote_start':offset+a,'source_version':source['version'],
                          'purpose':'identity_navigation_not_adopted_fact'}
                    if item not in rows:rows.append(item);source_ids.add(source['id'])
                    if len(rows)>=8:break
            if len(rows)>=8:break
        if len(rows)>=8:break
    # Selection needs the distinguishing event before a current-person binding
    # exists. Use only already offered, reviewed, policy-projected packages.
    # These are exposure receipts; they do not authorize using a fact in reply.
    participants=set(p.get('participants',{}).values())
    for cid,package in p.get('evidence_packages',{}).items():
        involved=delivery._package_people(package)
        # Full source context may mention a different person not in the claim's
        # headline roles. Such a package needs normal reading authorization.
        source_people={eid for source in package.get('sources',[])
                       for eid in p.get('source_people',{}).get(source['id'],[])}
        candidates=involved & people
        if not candidates or (involved|source_people)-(people|participants):continue
        item=dict(entity_ids=sorted(candidates),claim_id=cid,evidence=deepcopy(package),
                  purpose='identity_comparison_not_current_role')
        if len(claim_ids)>=8 or len(_dump([rows,item]))>18000:continue
        rows.append(item);claim_ids.append(cid)
    return rows,source_ids,claim_ids


def note_people(store,scope,p,note):
    roots=note.get('source_versions',{})
    views=[{'id':sid,'view':view} for sid in roots if (view:=recaps.generation_source(store,scope,sid))]
    discovery.attach(store,scope,p,views)
    return {note['about_id']}|{eid for sid in roots for eid in p['source_people'].get(sid,[])}


def collect(store,scope,p,*,identity_refs=None):
    refs=identity_refs or {};core={};source_ids=set();recap_rows=[];questions=[];omitted=0
    if refs:introductions.authorize(store,scope,p,list(refs),refs)
    def allowed(people):
        required=introductions.required_people(p,people)
        try:introductions.authorize(store,scope,p,people,{k:v for k,v in refs.items() if k in required});return True
        except ValidationError:return False
    for cid in p['background_ids']:
        package=p['evidence_packages'][cid]
        if not allowed(delivery._package_people(package)) or len(_dump([core,package]))>18000:omitted+=1;continue
        core[cid]=deepcopy(package)
    people=[eid for eid in refs if allowed([eid])]
    reflections.admit(store,scope,p,people=people,temporary=p.get('temporary_session'))
    p['reflection_rows']=[r for r in p['reflection_rows'] if allowed(note_people(store,scope,p,r))]
    for recap in p.get('conversation_recaps',[]):
        points=[];items=[]
        for point in recap['points']:
            if allowed(p['source_people'].get(point['id'],[])):
                points.append(point);source_ids.add(point['id'])
            else:omitted+=1
        for item in recap.get('items',[]):
            row=next((r for r in p.get('recap_product_rows',[]) if r['id']==item['id']),None)
            roots=(row or {}).get('source_versions',{})
            views=[{'id':sid,'view':view} for sid in roots if (view:=recaps.generation_source(store,scope,sid))]
            discovery.attach(store,scope,p,views)
            required={eid for sid in roots for eid in p['source_people'].get(sid,[])}
            if row and allowed(required):items.append(item)
            else:omitted+=1
        if points or items:recap_rows.append(dict(recap,points=points,items=items))
    for question in p.get('clarification_catalog',[]):
        originals=question['originals'];views=[]
        for original in originals:
            view=recaps.generation_source(store,scope,original['id'])
            if view and original['text']==view['text']:views.append({'id':view['id'],'view':view})
        if len(views)!=len(originals):
            # A partition dispute can offer an opaque question; do not recover
            # its deliberately withheld original here.
            if question.get('disputed_context_withheld'):
                questions.append({k:v for k,v in question.items() if k!='originals'})
            else:omitted+=1
            continue
        discovery.attach(store,scope,p,views)
        if not allowed({e for v in views for e in p['source_people'][v['id']]}):omitted+=1;continue
        questions.append(question);source_ids.update(v['id'] for v in views)
    p['quiet_note_candidates'],p['quiet_note_hooks']=note_memory.candidates(store,scope,p)
    result=dict(core_background=core,ai_notes=[reflections.view(r) for r in p['reflection_rows']],
        quiet_note_hooks=p['quiet_note_hooks'],note_lookup_coverage=p['note_lookup_coverage'],
        ai_note_coverage=p['reflection_coverage'],conversation_recaps=recap_rows,clarifications=questions,
        context_coverage=dict(omitted=omitted,clarifications=p.get('clarification_coverage',{})),
        interpretation='notes_and_recaps_are_attributed_views_not_independent_facts')
    delivery._remember_exposure(p,{'evidence':core})
    return result,list(core),list(source_ids)

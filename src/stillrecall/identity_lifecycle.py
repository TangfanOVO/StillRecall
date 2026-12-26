"""Reviewed name/alias revisions; stable people and original roles never move.

Heads contain opaque slots and IDs only. Erasing a revision's proof cannot
silently reinstate a superseded name or withdrawn alias. This is not person
merge/split: those require independently attributed mapping edges.
"""
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import re
from types import MappingProxyType

from . import workflow,source_views,read_phase
from .store import ValidationError,RevisionConflict,_dump,_instant

_checking=ContextVar('identity_revision_checks',default=frozenset())


def records(store,scope):return workflow.records(store,scope,'identity_revision')


def heads(store,scope):
    return {r['slot']:r for r in workflow.records(store,scope,'identity_head') if r.get('status')=='current'}


def _slot(operation,entity_id,name=None):
    from .identity import _normal
    return sha256(_dump(['name' if operation=='rename' else 'alias',entity_id,
        None if operation=='rename' else _normal(name)]).encode()).hexdigest()


def _proof_live(store,scope,row):
    if row.get('status') not in {'active','withdrawn'}:return False
    if row['id'] in _checking.get():return False
    token=_checking.set(_checking.get()|{row['id']})
    try:
        from . import introductions
        try:sources=workflow.live_sources(store,scope,row['source_versions'])
        except RevisionConflict:return False
        if not source_views.for_claim({'source_refs':row['source_refs']},sources,
            restricted_claims=introductions._restricted(store,scope))['complete']:return False
        return introductions.claim_live(store,scope,{'payload':{'subject_id':row['entity_id']},
            'identity_dependencies':row.get('identity_dependencies',[])})
    finally:_checking.reset(token)


def selected(store,scope,slot,*,at=None):
    """Known-at-present valid-time view; corrections never restore old truth."""
    head=heads(store,scope).get(slot)
    if not head:return None
    now=_instant(at) if at else datetime.now(timezone.utc)
    rid=head['revision_id'];seen=set()
    while rid and rid not in seen:
        seen.add(rid);row=workflow.read(store,scope,rid)
        if not row or not _proof_live(store,scope,row):return None
        if at is not None and not row['valid_from'] and now<_instant(row['observed_at']):return None
        if row['valid_from'] and _instant(row['valid_from'])>now:
            if row['revision_mode']=='change':rid=row.get('previous_id');continue
            return None
        if row['operation'] in {'withdraw','retire_alias'}:return None
        if row.get('valid_to') and now>=_instant(row['valid_to']):return None
        return row if row['status']=='active' else None
    return None


def alias_allowed(store,scope,alias,entity_id,*,at=None):
    slot=_slot('alias',entity_id,alias)
    if base_alias_allowed(store,scope,slot,at=at):return True
    row=selected(store,scope,slot,at=at)
    return bool(row and row['operation']=='alias')


def base_alias_allowed(store,scope,slot,*,at=None):
    head=heads(store,scope).get(slot)
    if not head:return True
    row=workflow.read(store,scope,head['revision_id'])
    point=_instant(at) if at else datetime.now(timezone.utc)
    return bool(row and _proof_live(store,scope,row) and row.get('revision_mode')=='change'
        and row.get('valid_from') and point<_instant(row['valid_from']) and not row.get('previous_id'))


def alias_rows(store,scope,*,at=None):
    result=[]
    for head in heads(store,scope).values():
        row=selected(store,scope,head['slot'],at=at)
        if not row or row['operation'] not in {'alias','rename'}:continue
        if row['operation']=='rename' and not alias_allowed(store,scope,row['name'],row['entity_id'],at=at):continue
        from .identity_scope import claim_material
        bindings=claim_material(store,scope,[row]).get('identity_binding_versions',{})
        # One entry per proof source preserves its real provenance.
        for ref in row['source_refs']:
            result.append(dict(scope_id=scope,alias=row['name'],entity_id=row['entity_id'],source_id=ref['source_id'],
                confirmed=True,identity_revision_id=row['id'],identity_revision_version=row['version'],identity_binding_versions=bindings,
                valid_from=row['valid_from'],valid_to=row.get('valid_to'),observed_at=row['observed_at'],onset_known=row['onset_known'],
                temporal_basis='reviewed_valid_time' if row['onset_known'] else 'current_observation'))
    return result


def project_names(store,scope,entities,*,at=None):
    result=[];directory=heads(store,scope)
    def hidden(entity):return {**entity,'name':'称呼待核（'+entity['id'][-6:]+'）','name_withheld':True}
    for entity in entities:
        slot=_slot('rename',entity['id'])
        if slot not in directory:
            result.append(entity if alias_allowed(store,scope,entity['name'],entity['id'],at=at) else hidden(entity));continue
        row=selected(store,scope,slot,at=at)
        if row and row['operation']=='rename':
            result.append({**entity,'name':row['name'],'name_revision_id':row['id'],'name_revision_version':row['version']}
                if alias_allowed(store,scope,row['name'],entity['id'],at=at) else hidden(entity))
        else:
            head=workflow.read(store,scope,directory[slot]['revision_id'])
            point=_instant(at) if at else datetime.now(timezone.utc)
            # A known future change does not erase the still-current old name.
            if head and _proof_live(store,scope,head) and head.get('valid_from') and head.get('revision_mode')=='change' and point<_instant(head['valid_from']):
                result.append(entity)
            else:result.append(hidden(entity))
    return result


@read_phase.shared_memo
def _name_binding_candidates(store,scope):
    """All matching raw IDs, without making an identity/permission decision."""
    from . import introductions
    result={}
    for row in introductions.records(store,scope):
        if not isinstance(row,dict):return None  # Preserve the original error path.
        try:
            if row.get('mode') not in {'new','existing'}:continue
            key=(row.get('entity_id'),row.get('name'))
            result.setdefault(key,[]).append(row['id'])
        except (KeyError,TypeError):return None
    return MappingProxyType({k:tuple(v) for k,v in result.items()})


def _view_binding(store,scope,entity,*,include_quiet=False):
    from . import introductions
    e=entity;row={'name':e['name'],'revision_id':e.get('name_revision_id'),
        'revision_version':e.get('name_revision_version'),'withheld':e.get('name_withheld',False)}
    if row['withheld']:return row
    if row['revision_id']:
        revision=workflow.read(store,scope,row['revision_id']) or {}
        roots=[{'id':d['mention_id']} for d in revision.get('identity_dependencies',[])]
    elif e.get('origin')=='source_backed':
        candidates=_name_binding_candidates(store,scope)
        only_ids=candidates.get((e['id'],e['name']),()) if candidates is not None else None
        matches=[r for r in introductions.live(store,scope,include_quiet=include_quiet,only_ids=only_ids).values()
            if r['entity_id']==e['id'] and r['mode'] in {'new','existing'} and r['name']==e['name']]
        roots=sorted(matches,key=lambda r:(r['mode']!='new',r['source_id'],r['start'],r['id']))[:1]
    else:roots=[]
    if roots:row['identity_binding_versions']=introductions.material_bindings(store,scope,roots,include_quiet=include_quiet)[0]
    return row


def view_bindings(store,scope,entities,*,at=None,include_quiet=False):
    """Bind both the displayed identity and the permission view used to show it."""
    projected=project_names(store,scope,[e for e in entities if e.get('origin')!='temporary'],at=at)
    return {e['id']:{**_view_binding(store,scope,e,include_quiet=include_quiet),
                     'include_quiet':include_quiet} for e in projected}


_targeted_inputs = ContextVar('targeted_identity_inputs', default=True)


def pointed_inputs(store,scope):
    """Existing persistent proof roots, not a reusable permission result.

    Evidence-read and disclosure-projection modes still reach every original
    live checker unchanged. RAM and the other recursive proof modes keep the
    complete reader. No control memo uses this less restrictive input gate.
    """
    from .store import MemoryStore
    from .assistant_intake import _ordinary_context
    return (_targeted_inputs.get() and read_phase.active() and type(store) is MemoryStore
            and _ordinary_context(store,scope,_stored_inputs=True))


def bound_entities(store,scope,ids,*,include_quiet=False):
    """Input narrowing for existing explicit bindings, never name discovery."""
    from .store import _DEFAULT_ENTITY_READER
    ids=frozenset(ids)
    if (pointed_inputs(store,scope) and all(type(eid) is str for eid in ids)
            and type(store).list_entities is _DEFAULT_ENTITY_READER
            and 'list_entities' not in store.__dict__):
        return store.list_entities(scope,include_quiet=include_quiet,_only_ids=ids)
    return [e for e in store.list_entities(scope,include_quiet=include_quiet) if e['id'] in ids]


def assert_views(store,scope,bindings,*,include_quiet=False):
    if not bindings:return
    for mode in {bool(b.get('include_quiet',False)) for b in bindings.values()}:
        if mode and not include_quiet:raise RevisionConflict('Displayed quiet name requires its original grant')
        entities=bound_entities(store,scope,bindings,include_quiet=mode)
        current={e['id']:_view_binding(store,scope,e,include_quiet=mode) for e in entities if e['id'] in bindings}
        for eid,expected in bindings.items():
            if bool(expected.get('include_quiet',False))!=mode:continue
            expected={k:v for k,v in expected.items() if k!='include_quiet'}
            if current.get(eid)!=expected:raise RevisionConflict('Displayed person name changed')


def revision_proof_live(store,scope,proof):
    row=workflow.read(store,scope,proof['identity_revision_id'])
    if not row or row.get('version')!=proof['identity_revision_version'] or not _proof_live(store,scope,row):return False
    if row['operation'] not in {'alias','rename'} or row['entity_id']!=proof['entity_id'] or row['name']!=proof['alias']:return False
    if row['operation']=='rename' and not prior_proof_allowed(store,scope,_slot('alias',row['entity_id'],row['name']),at=proof.get('as_of')):return False
    # A nickname ending does not retroactively misattribute earlier facts.
    # A correction/withdrawal of its identity mapping does invalidate them.
    if not prior_proof_allowed(store,scope,row['slot'],row['id'],at=proof.get('as_of')):return False
    point=_instant(proof['as_of']) if proof.get('as_of') else datetime.now(timezone.utc)
    return _instant(row['valid_from'] or row['observed_at'])<=point and (not row.get('valid_to') or point<_instant(row['valid_to']))


def prior_proof_allowed(store,scope,slot,revision_id=None,*,at=None):
    head=heads(store,scope).get(slot);rid=head['revision_id'] if head else None;seen=set()
    point=_instant(at) if at else datetime.now(timezone.utc)
    while rid and rid!=revision_id and rid not in seen:
        seen.add(rid);row=workflow.read(store,scope,rid)
        if not row or row.get('status')=='deleted':return False
        if rid not in _checking.get():
            if row.get('revision_mode')=='correction':return False
            if row.get('family')=='alias' and point>=_instant(row['valid_from'] or row['observed_at']):
                if row['operation'] in {'retire_alias','withdraw'} or (row.get('valid_to') and point>=_instant(row['valid_to'])):return False
        rid=row.get('previous_id')
    return rid==revision_id


def catalog(store,scope,entities):
    ids={e['id'] for e in entities};out=[];versions={}
    for head in heads(store,scope).values():
        if head['entity_id'] not in ids:continue
        row=workflow.read(store,scope,head['revision_id'])
        if len(out)>=16:break
        if not row or row.get('status')=='deleted':
            out.append(dict(id=head['revision_id'],version=0,operation=None,entity_id=head['entity_id'],name=None,
                valid_from=None,valid_to=None,observed_at=None,onset_known=False,slot=head['slot'],status='deleted',family=head['family']))
            continue
        if not _proof_live(store,scope,row):continue
        out.append({k:deepcopy(row[k]) for k in ('id','version','operation','entity_id','name','valid_from','valid_to','observed_at','onset_known','slot','status','family')})
        versions.update(row['source_versions'])
    return {'items':out,'source_versions':versions,'coverage_complete':sum(h['entity_id'] in ids for h in heads(store,scope).values())==len(out)}


def _replayed_proposal(store,scope,r,refs):
    """Reuse only an exact current reviewed operation, not its retired identity.

    A correction can invalidate the name used to request that very correction.
    Its own receipt still verifies that historical input while ordinary new
    claims must continue to reject the now-invalid reference.
    """
    from . import introductions
    if not isinstance(r['entity_id'],str):return None
    mention=workflow.read(store,scope,r['entity_id'])
    if not mention or mention.get('kind')!='identity_mention' or not introductions._local(mention,refs,store,scope):return None
    for head in heads(store,scope).values():
        if head['entity_id']!=mention.get('entity_id'):continue
        old=workflow.read(store,scope,head['revision_id'])
        if not old or old.get('status')=='deleted':continue
        if (any(old[k]!=r[k] for k in ('operation','revision_mode','valid_from','valid_to'))
            or old.get('previous_id')!=r['target_id'] or old['source_refs']!=refs
            or r['name']!=(None if old['operation']=='withdraw' else old['name'])
            or not any(d['mention_id']==mention['id'] for d in old['identity_dependencies'])
            or not _proof_live(store,scope,old)):continue
        return {**deepcopy(old),'key':'identity_revision:'+r['key'],'target_id':r['target_id'],'replay':True}
    return None


def proposals(store,scope,data,sources,entities,catalogue,*,user_id,participants=()):
    from . import introductions
    raw=data.get('identity_revisions',[]);valid=[];errors=[]
    if not isinstance(raw,list) or len(raw)>8:
        return [],[{'reason_code':'invalid_identity_revisions','source_refs':[{'source_id':s['id'],'quote':s['text']} for s in sources.values()]}]
    keys=[r.get('key') for r in raw if isinstance(r,dict)]
    for r in raw:
        fallback=[{'source_id':s['id'],'quote':s['text']} for s in sources.values()]
        try:
            fields={'key','operation','entity_id','name','source_refs','target_id','revision_mode','valid_from','valid_to'}
            if (not isinstance(r,dict) or set(r)!=fields or not isinstance(r['key'],str)
                or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',r['key']) or keys.count(r['key'])!=1
                or r['operation'] not in ('rename','alias','retire_alias','withdraw') or r['revision_mode'] not in ('change','correction')
                or not isinstance(r['source_refs'],list) or not 1<=len(r['source_refs'])<=4):raise ValidationError('Invalid identity revision')
            refs=[]
            for ref in r['source_refs']:
                if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Invalid identity proof')
                source=sources.get(ref['source_id']) if isinstance(ref['source_id'],str) else None
                if (not source or source['role']!='user' or source['speaker_id']!=user_id or source['domain']!='reality'
                    or not isinstance(ref['quote'],str) or not ref['quote'] or source['text'].count(ref['quote'])!=1):
                    raise ValidationError('Identity proof not bound to owner source')
                refs.append(deepcopy(ref))
            fallback=refs
            # Normalize only after the raw model schema and quote are checked.
            # Replay compares the same host-normalized dates, never double shifts.
            r=deepcopy(r);boundaries={}
            for field in ('valid_from','valid_to'):
                if r[field] is not None:
                    boundaries[field]=workflow.time_boundary(r[field],refs,sources)
                    r[field]=boundaries[field]['instant']
            r['calendar_boundaries']=boundaries
            replay=_replayed_proposal(store,scope,r,refs)
            if replay:
                valid.append(replay);continue
            bindings={}
            c=introductions.bind_candidate(store,scope,{'key':r['key'],'payload':{'subject_id':r['entity_id']},'source_refs':refs},
                bindings=bindings,participants=participants)
            eid=c['payload']['subject_id']
            if eid not in {e['id'] for e in entities} or eid in participants:raise ValidationError('Identity revision target not an offered third person')
            target=next((x for x in catalogue['items'] if x['id']==r['target_id']),None)
            if r['operation']=='withdraw':
                if not target or r['name'] is not None or r['valid_from'] is not None or r['valid_to'] is not None:
                    raise ValidationError('Withdrawal needs an offered current revision')
                if target['entity_id']!=eid:raise ValidationError('Withdrawal changes person')
                slot=target['slot'];name=target['name'];family=target['family']
            else:
                name=r['name']
                if (not isinstance(name,str) or not 1<=len(name.strip())<=80 or name!=name.strip()
                    or not any(name in ref['quote'] for ref in refs)):raise ValidationError('New name lacks a literal source')
                family='name' if r['operation']=='rename' else 'alias';slot=_slot(r['operation'],eid,name)
            head=heads(store,scope).get(slot)
            if not source_views.for_claim({'source_refs':refs},sources,restricted_claims=introductions._restricted(store,scope))['complete']:
                raise ValidationError('Identity proof context unavailable')
            observed=max(sources[x['source_id']]['occurred_at'] for x in refs)
            onset=r['valid_from'];_instant(onset or observed)
            if r['valid_to'] is not None:
                end=_instant(r['valid_to'])
                if onset and end<=_instant(onset):
                    raise ValidationError('Invalid identity end time')
            deps=bindings.get(r['key'],[])
            if not deps:raise ValidationError('Identity revision needs source-local identity')
            proposal={**deepcopy(r),'key':'identity_revision:'+r['key'],'entity_id':eid,'name':name,'slot':slot,'family':family,
                'kind':'identity_revision','source_refs':refs,'valid_from':onset,'onset_known':r['valid_from'] is not None,
                'observed_at':observed,'identity_dependencies':deps,'previous_version':target['version'] if target else None}
            if (head['revision_id'] if head else None)!=r['target_id'] and (not head or head['revision_id']!=_revision_id(scope,proposal)):
                raise ValidationError('Identity revision must target current head')
            existing=workflow.read(store,scope,_revision_id(scope,proposal))
            proposal['replay']=bool(head and head['revision_id']==_revision_id(scope,proposal) and existing and _proof_live(store,scope,existing))
            valid.append(proposal)
        except (ValueError,KeyError,TypeError) as exc:
            errors.append({'reason_code':'invalid_identity_revision','error_type':type(exc).__name__,'source_refs':fallback})
    duplicates={r['slot'] for r in valid if sum(x['slot']==r['slot'] for x in valid)>1}
    for r in valid:
        if r['slot'] in duplicates:errors.append({'reason_code':'conflicting_identity_revisions','source_refs':r['source_refs']})
    return [r for r in valid if r['slot'] not in duplicates],errors


def _revision_id(scope,p):
    return 'identity-revision:'+sha256(_dump([scope,p['slot'],p['operation'],p['entity_id'],p['name'],p['source_refs'],
        p['valid_from'],p['valid_to'],p['revision_mode']]).encode()).hexdigest()[:24]


def apply(store,scope,proposal,sources,batch_id):
    """Caller owns a transaction and an independent approved review receipt."""
    from . import introductions
    p=proposal;head=heads(store,scope).get(p['slot'])
    rid=_revision_id(scope,p)
    old=workflow.read(store,scope,rid)
    if old and old.get('status')!='deleted':
        if not head or head['revision_id']!=rid or not _proof_live(store,scope,old):raise RevisionConflict('Old identity revision is no longer current')
        return old
    if old:raise RevisionConflict('Erased identity revision cannot be recreated')
    if (head['revision_id'] if head else None)!=p['target_id']:raise RevisionConflict('Identity head changed')
    if p['target_id'] and (workflow.read(store,scope,p['target_id']) or {}).get('version',0)!=p['previous_version']:
        raise RevisionConflict('Identity target changed')
    fake={'payload':{'subject_id':p['entity_id']},'identity_dependencies':p['identity_dependencies']}
    if not introductions.claim_live(store,scope,fake):raise RevisionConflict('Identity proof binding changed')
    versions={r['source_id']:sources[r['source_id']]['version'] for r in p['source_refs']}
    live=introductions.live(store,scope)
    for dep in p['identity_dependencies']:versions.update(live[dep['mention_id']]['source_versions'])
    workflow.live_sources(store,scope,versions)
    row={k:deepcopy(p[k]) for k in ('operation','entity_id','name','slot','family','valid_from','valid_to','revision_mode',
        'source_refs','observed_at','onset_known','identity_dependencies')}
    row['calendar_boundaries']=deepcopy(p.get('calendar_boundaries',{}))
    row.update(id=rid,kind='identity_revision',scope_id=scope,status='withdrawn' if p['operation'] in {'withdraw','retire_alias'} else 'active',
        version=1,previous_id=p['target_id'],source_versions=versions,batch_id=batch_id,review_origin='model_reviewed_auto')
    workflow.write(store,scope,rid,'identity_revision',row)
    workflow.write(store,scope,'identity-head:'+p['slot'],'identity_head',dict(id='identity-head:'+p['slot'],kind='identity_head',
        status='current',scope_id=scope,slot=p['slot'],family=p['family'],entity_id=p['entity_id'],revision_id=rid))
    store._bump(scope,'revise_identity',rid,row['status'])
    return row

"""Source-backed partition of an ambiguous identity, never a global ID replace.

An opaque root guard survives proof erasure. Each role reassignment is a
separately reviewed correction with original spans and literal source roots.
"""
from copy import deepcopy
from hashlib import sha256
from datetime import datetime,timezone
from contextvars import ContextVar
import re
import json
import unicodedata

from . import workflow,source_views,introductions
from .store import ValidationError,RevisionConflict,_dump,_instant


class AmbiguousRoot(ValidationError):
    """A disputed archive still needs a source-backed distinguishing anchor."""


def records(store,scope):return workflow.records(store,scope,'person_split')
def assignments(store,scope):return workflow.records(store,scope,'person_assignment')
def hold_records(store,scope):return workflow.records(store,scope,'person_split_hold')
def heads(store,scope):return {r['entity_id']:r for r in workflow.records(store,scope,'person_split_head')}
_proof_roots=ContextVar('split_provenance_roots',default=frozenset())
_proof_assignments=ContextVar('split_assignment_proofs',default=frozenset())
def blocked(store,scope):return set(heads(store,scope))-{eid for owner,eid in _proof_roots.get() if owner==scope} if hasattr(store,'_db') else set()


def held_claims(store,scope):
    return {r['claim_id'] for h in heads(store,scope).values() for r in h.get('role_holds',[])}


def hold_assignments(store,scope,rows):
    for row in rows:
        if not row.get('role_lineage') or row.get('replay'):continue
        h=heads(store,scope)[row['entity_id']]
        item=dict(claim_id=row['claim_id'],claim_version=row['claim_version'],proposal_id=row['id'])
        if item not in h.setdefault('role_holds',[]):h['role_holds'].append(item)
        workflow.write(store,scope,h['id'],'person_split_head',h)


def root_proof_live(store,scope,row,*,allow_hold_ids=()):
    """Check retired root provenance without making it available to recall.

    The temporary exemption is scoped to this synchronous read; derived
    assignments are excluded during the proof walk to prevent self-validation.
    """
    eid=row['entity_id']
    h=heads(store,scope).get(eid,{})
    if h.get('revision_id')!=row['id'] or set(h.get('hold_ids',[]))!=set(allow_hold_ids):return False
    try:workflow.live_sources(store,scope,row['source_versions'])
    except RevisionConflict:return False
    token=_proof_roots.set(_proof_roots.get()|{(scope,eid)})
    try:
        selected={r[0] for r in row['target_bindings']}
        if row.get('root_mention_id'):selected.add(row['root_mention_id'])
        current=introductions.live(store,scope,only_ids=selected)
        if row.get('root_anchor')!='archived_directory':
            root=current.get(row['root_mention_id'])
            if not root or root['version']!=row['root_mention_version'] or root['entity_id']!=eid:return False
        # Root-level quotation is also invalid when a member's identity proof
        # changes. Source versions alone do not catch an alias revocation.
        return all(current.get(mid,{}).get('version')==version
            and current[mid]['entity_id']==target for mid,version,target in row['target_bindings'])
    finally:_proof_roots.reset(token)


def _proof(sources,refs,user):
    if not isinstance(refs,list) or not 1<=len(refs)<=4:raise ValidationError('Bounded split proof required')
    for ref in refs:
        if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Invalid split proof')
        s=sources.get(ref['source_id']) if isinstance(ref['source_id'],str) else None
        if (not s or s['role']!='user' or s['speaker_id']!=user or s['domain']!='reality'
            or not isinstance(ref['quote'],str) or not ref['quote'] or s['text'].count(ref['quote'])!=1):
            raise ValidationError('Split proof must be current owner text')
    return deepcopy(refs)


def _mention(store,scope,handle,refs,*,allow_retired=False):
    row=introductions.live(store,scope).get(handle)
    if row is None and allow_retired:row=workflow.read(store,scope,handle)
    if (not row or row.get('kind')!='identity_mention' or row.get('status')!='bound'
        or not introductions._local(row,refs,store,scope)):raise ValidationError('Split endpoint requires own proof mention')
    workflow.live_sources(store,scope,row['source_versions'])
    return row


def pending_holds(store,scope,eid):
    result=[]
    for hid in heads(store,scope).get(eid,{}).get('hold_ids',[]):
        r=workflow.read(store,scope,hid)
        result.append(deepcopy(r) if r and r.get('status')=='pending_review' else
            dict(id=hid,kind='person_split_hold',status='proof_deleted',version=0))
    return result


def correction_targets(store,scope,query,entities,participants):
    """Bounded disputed-record directory; matching a name grants no identity."""
    roots=heads(store,scope);forms={}
    for e in entities:forms.setdefault(introductions._normal(e['name']),set()).add(e['id'])
    for a in store.list_aliases(scope):forms.setdefault(introductions._normal(a['alias']),set()).add(a['entity_id'])
    # A deleted/retired name can still select an opaque archive for correction.
    # Its fingerprint is negative-only; the user's current spelling is not saved.
    normal=unicodedata.normalize('NFKC',query).casefold()
    for eid,h in roots.items():
        for r in h.get('surface_fingerprints',[]):
            length=r['length']
            for i in range(max(0,len(normal)-length+1)):
                form=normal[i:i+length]
                if _surface_digest(scope,eid,form)==r['hash']:forms.setdefault(form,set()).add(eid)
    result=[]
    for a,b,form in introductions._name_spans(query,forms):
        for eid in sorted(forms[form]-set(participants)):
            if eid not in roots and eid not in {e['id'] for e in entities}:continue
            if any(r['entity_id']==eid for r in result):continue
            result.append(dict(entity_id=eid,start=a,end=b,match=query[a:b],head=deepcopy(roots.get(eid))))
    return dict(items=result[:16],coverage_complete=len(result)<=16)


def authorize_correction(store,scope,prepared,target,correction):
    from .person_links import correction_anchor
    if not correction_anchor(prepared['query'],correction['quote']):raise ValidationError('Current split correction required')
    start=prepared['query'].index(correction['quote']);end=start+len(correction['quote'])
    if not start<=target['start']<target['end']<=end:raise ValidationError('Archive selection outside correction')
    if target['head'] is not None:return
    eid=target['entity_id']
    bound=introductions.authorize(store,scope,prepared,{eid},correction.get('identity_refs'))
    if eid not in bound or bound[eid]['entity_id']!=eid or not start<=bound[eid]['start']<bound[eid]['end']<=end:
        raise ValidationError('Split correction needs its own original identity')
    row=introductions.live(store,scope,temporary=prepared.get('temporary_mentions',()))[bound[eid]['id']]
    _distinct_root(store,scope,row)


def _distinct_root(store,scope,row):
    forms=introductions._name_forms(store,scope,store.list_entities(scope),list(introductions.live(store,scope).values()))
    if len(forms.get(introductions._normal(row['name']),set()))>1 and not row.get('antecedent'):
        raise AmbiguousRoot('Namesake correction requires an independent source-backed identity anchor')


def _fingerprints(store,scope,eid,head=None):
    forms={introductions._normal(e['name']) for e in store.list_entities(scope) if e['id']==eid}
    forms.update(introductions._normal(e['name']) for e in store.list_entities(scope,raw=True) if e['id']==eid and e['origin']=='curated')
    forms.update(introductions._normal(a['alias']) for a in store.list_aliases(scope) if a['entity_id']==eid)
    forms.update(introductions._normal(m['name']) for m in introductions.records(store,scope)
        if m.get('entity_id')==eid and m.get('mode') in {'new','existing'})
    fingerprints={r['hash']:r for r in (head or {}).get('surface_fingerprints',[])}
    fingerprints.update({_surface_digest(scope,eid,f):{'length':len(f),'hash':_surface_digest(scope,eid,f)} for f in sorted(forms) if f})
    return list(fingerprints.values())


def hold_correction(store,scope,target,refs,sources,*,user_id):
    """Only after current-source authorization, within the caller transaction."""
    refs=_proof(sources,refs,user_id)
    from .person_links import correction_anchor
    if not all(correction_anchor(sources[r['source_id']]['text'],r['quote']) for r in refs):raise ValidationError('Invalid hold anchor')
    eid=target['entity_id'];h=heads(store,scope).get(eid)
    if h!=target['head']:raise RevisionConflict('Split correction target changed')
    hid='split-hold:'+sha256(_dump([scope,eid,refs]).encode()).hexdigest()[:24]
    previous=workflow.read(store,scope,hid)
    if previous:
        if previous.get('status')!='pending_review' or hid not in (h or {}).get('hold_ids',[]):raise RevisionConflict('Old hold cannot revive')
        workflow.live_sources(store,scope,previous['source_versions']);return previous
    versions={r['source_id']:sources[r['source_id']]['version'] for r in refs};workflow.live_sources(store,scope,versions)
    record=dict(id=hid,kind='person_split_hold',scope_id=scope,entity_id=eid,status='pending_review',version=1,
        source_refs=refs,source_versions=versions)
    fingerprints=_fingerprints(store,scope,eid,h)
    h=deepcopy(h) if h else dict(id='person-split-head:'+eid,kind='person_split_head',scope_id=scope,
        entity_id=eid,revision_id=hid,targets=[],proof_source_ids=[])
    h.update(hold_ids=h.get('hold_ids',[])+[hid],surface_fingerprints=fingerprints)
    workflow.write(store,scope,hid,'person_split_hold',record);workflow.write(store,scope,h['id'],'person_split_head',h)
    store._bump(scope,'hold_person_partition',hid,'pending_review');return record


def assert_hold_receipts(store,scope,expected):
    active={r['id']:r for eid in heads(store,scope) for r in pending_holds(store,scope,eid)}
    for hid,version in expected.items():
        if hid not in active or active[hid]['version']!=version or active[hid]['status']!='pending_review':raise RevisionConflict('Split hold changed')
        workflow.live_sources(store,scope,active[hid]['source_versions'])


def _identity_repair_fields(store,scope,claim,*,current=None,partitions=None):
    """Surviving events with lost role proofs; never deleted facts or partitions."""
    from .person_recovery import automatic_allowed
    if (claim.get('status') not in {'published','needs_review'} or claim.get('domain')!='reality'
        or not claim.get('payload') or claim.get('person_split_root')
        or introductions._entity_ids(claim)&(heads(store,scope) if partitions is None else partitions).keys() or not automatic_allowed(claim)):
        return set()
    current=introductions.live(store,scope) if current is None else current
    roles=introductions._roles(claim)
    return {d['field'] for d in claim.get('identity_dependencies',[]) if d['field'] in roles and
        (d['mention_id'] not in current or introductions._dependency(current[d['mention_id']],d['field'])!=d)}


def catalog(store,scope,existing,entities,*,query=''):
    """Explicit repair directory, not normal recall evidence.

    ponytail: bounded local scan; full-library paged semantic comparison remains
    a separate backend requirement. Coverage is reported, never inferred.
    """
    from . import person_recovery,claim_lineage
    roots=heads(store,scope);selected_roots=roots
    lineage=claim_lineage.directory(store,scope) if roots else {}
    recovery_ids={r['base_id'] for r in person_recovery.records(store,scope) if r.get('status')=='pending_review'}
    nearby={eid for c in existing.values() for eid in introductions._entity_ids(c)}
    if query:
        forms={}
        for e in store.list_entities(scope,raw=True)+entities:forms.setdefault(introductions._normal(e['name']),set()).add(e['id'])
        for a in store.list_aliases(scope):forms.setdefault(introductions._normal(a['alias']),set()).add(a['entity_id'])
        mentioned={eid for _,_,form in introductions._name_spans(query,forms) for eid in forms[form]}
        selected_roots={eid:h for eid,h in roots.items() if ({eid}|set(h['targets'])|set(h.get('repair_entity_ids',[])))&mentioned}
        nearby=mentioned|set(selected_roots)
    claims=[];versions={};complete=len(selected_roots)<=8;size=0
    selected_roots=dict(list(selected_roots.items())[:8])
    # Ordinary intake omits held facts. The separate role-review directory
    # must still reach them; applying an assignment carries factual holds on.
    directly_held={cid for cid,_ in workflow.holds(store,scope)}
    pool=list(existing.values())+[c for c in store.list_claims(scope)
        if c['id'] not in existing and c.get('payload') and
        (introductions._entity_ids(c)&roots.keys() or c.get('person_assignment_id') or c['id'] in lineage or c['id'] in recovery_ids
         or (c.get('status')=='needs_review' or c['id'] in directly_held) and introductions._entity_ids(c)&nearby)]
    for c in pool:
        recovery=person_recovery.for_base(store,scope,c['id']) if c.get('status')=='retracted' else None
        if (c.get('status') not in {'published','needs_review'} and not recovery) or not c.get('payload'):continue
        if recovery:c=person_recovery.apply_limits(c,recovery)
        leaf=lineage.get(c['id'])
        if (not introductions._entity_ids(c)&nearby and c.get('person_split_root') not in selected_roots
            and (leaf or {}).get('root_id') not in selected_roots and (recovery or {}).get('entity_id') not in selected_roots):continue
        if c.get('domain')!='reality' or c.get('archived') or c.get('no_proactive'):continue
        if c.get('expires_at') and _instant(c['expires_at'])<=datetime.now(timezone.utc):continue
        if len(claims)>=16:complete=False;continue
        bound={r['source_id']:store.get_source(scope,r['source_id']) for r in c['source_refs']}
        repair_ids=person_recovery.review_ancestors(store,scope,c,recovery) if recovery else {c['id']}
        view=source_views.for_claim(c,bound,restricted_claims=[r for r in introductions._restricted(store,scope)
            if r['id'] not in repair_ids])
        if not view['complete']:continue
        cost=sum(len(s['text']) for s in view['sources'])+len(_dump(c))
        if size+cost>16000:complete=False;continue
        size+=cost
        claims.append({'claim':deepcopy(c),'sources':[workflow.source_payload(s) for s in view['sources']],
            **({'lineage_repair':deepcopy(leaf)} if leaf and leaf['root_id'] in selected_roots else {}),
            **({'role_recovery':deepcopy(recovery)} if recovery else {})})
        versions.update({sid:s['version'] for sid,s in bound.items()})
    # Same per-event review/commit path, without inventing a partition root.
    current_mentions=introductions.live(store,scope)
    for c in store.list_claims(scope):
        fields=_identity_repair_fields(store,scope,c,current=current_mentions,partitions=roots)
        if not fields:continue
        entry=next((r for r in claims if r['claim']['id']==c['id']),None)
        if entry:
            entry['identity_rebind_fields']=sorted(fields);continue
        if len(claims)>=16:complete=False;continue
        bound={ref['source_id']:store.get_source(scope,ref['source_id']) for ref in c.get('person_split_original_refs',c['source_refs'])}
        if any(not s or s.get('status')!='active' for s in bound.values()):continue
        original={**c,'source_refs':c.get('person_split_original_refs',c['source_refs'])}
        view=source_views.for_claim(original,bound,restricted_claims=[r for r in introductions._restricted(store,scope) if r['id']!=c['id']])
        if not view['complete']:continue
        cost=sum(len(s['text']) for s in view['sources'])+len(_dump(c))
        if size+cost>16000:complete=False;continue
        size+=cost
        claims.append(dict(claim=deepcopy(c),sources=[workflow.source_payload(s) for s in view['sources']],
            identity_rebind_fields=sorted(fields)))
        versions.update({sid:s['version'] for sid,s in bound.items()})
    root_rows=[]
    for eid,h in selected_roots.items():
        pending=pending_holds(store,scope,eid);shown=[]
        for r in pending:
            item={k:deepcopy(r[k]) for k in ('id','version','status')}
            if r.get('source_versions'):
                try:proof_sources=workflow.live_sources(store,scope,r['source_versions'])
                except RevisionConflict:proof_sources={}
                view=source_views.for_claim(r,proof_sources,restricted_claims=introductions._restricted(store,scope))
                if view['complete']:
                    item.update(source_refs=r['source_refs'],sources=[workflow.source_payload(s) for s in view['sources']])
                    versions.update(r['source_versions'])
            shown.append(item)
        root_rows.append({**deepcopy(h),'pending_holds':shown})
    return dict(entities=[deepcopy(e) for e in entities],roots=root_rows,
        claims=claims,source_versions=versions,coverage_complete=complete)


def split_id(scope,eid,refs,operation='partition'):
    # Keep existing IDs stable. A withdrawal using the same text is a distinct
    # proposed interpretation, never an exact replay of a partition approval.
    parts=[scope,eid,refs]
    if operation!='partition':parts.append(operation)
    return 'person-split:'+sha256(_dump(parts).encode()).hexdigest()[:24]


def _surface_digest(scope,eid,value):return sha256(_dump([scope,eid,value]).encode()).hexdigest()


def proposals(store,scope,data,sources,catalogue,*,user_id,participants,fresh_source_ids=()):
    valid=[];errors=[];offered={e['id'] for e in catalogue['entities']};roots=heads(store,scope)
    offered_roots={r['entity_id']:{k:v for k,v in r.items() if k!='pending_holds'} for r in catalogue['roots']}
    fallback=[{'source_id':s['id'],'quote':s['text']} for s in sources.values()]
    rows=data.get('person_splits',[])
    if not isinstance(rows,list) or len(rows)>4:return [],[dict(reason_code='invalid_person_splits',source_refs=fallback)]
    for raw in rows:
        refs=fallback
        try:
            required={'key','entity_id','targets','source_refs'}
            if (not isinstance(raw,dict) or not required<=set(raw) or set(raw)-required-{'operation'}
                or not isinstance(raw['key'],str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',raw['key'])
                or not isinstance(raw['targets'],list)):raise ValidationError('Invalid split')
            operation=raw.get('operation','partition')
            if operation not in {'partition','withdraw_partition'}:raise ValidationError('Unknown partition operation')
            if not (len(raw['targets'])==1 if operation=='withdraw_partition' else 2<=len(raw['targets'])<=4):
                raise ValidationError('Partition or withdrawal targets required')
            refs=_proof(sources,raw['source_refs'],user_id)
            old=None;anchor='mention'
            if raw['entity_id'] in offered_roots:
                # A retired directory ID selects the disputed record, never a
                # known person. Fresh owner proof and independent review must
                # establish the partition again; deleted proof is not reused.
                eid=raw['entity_id'];anchor='archived_directory'
                if offered_roots[eid]!=roots.get(eid):raise RevisionConflict('Repair directory changed')
                from .person_links import correction_anchor
                if not all(correction_anchor(sources[r['source_id']]['text'],r['quote']) for r in refs):
                    raise ValidationError('Split recovery needs a current correction')
            else:
                old=_mention(store,scope,raw['entity_id'],refs,allow_retired=True);eid=old['entity_id']
            if operation=='withdraw_partition' and anchor!='archived_directory':
                raise ValidationError('Withdrawal needs an existing disputed archive')
            if operation=='withdraw_partition' and not roots[eid].get('targets'):
                raise ValidationError('There is no prior partition hypothesis to withdraw')
            rid=split_id(scope,eid,refs,operation)
            previous=workflow.read(store,scope,rid);h=roots.get(eid)
            replay=bool(previous and previous.get('status')=='reviewed' and h and h['revision_id']==rid)
            if anchor=='archived_directory' and h['revision_id']!=rid:
                if previous or not any(r['source_id'] in fresh_source_ids for r in refs):
                    raise ValidationError('Recovery requires fresh evidence, not an older split revision')
            if replay and not root_proof_live(store,scope,previous):raise RevisionConflict('Split replay stale')
            if h and anchor!='archived_directory' and not (h['revision_id']==rid and previous and previous.get('status') in {'pending_review','reviewed'}):
                raise ValidationError('Already split root requires targeted assignments')
            if not h and eid not in offered:raise ValidationError('Root not offered')
            if not h and old['id'] not in introductions.live(store,scope):raise ValidationError('Unbound original identity')
            if not h:_distinct_root(store,scope,old)
            target_rows=[_mention(store,scope,handle,refs) for handle in raw['targets']]
            targets=[r['entity_id'] for r in target_rows]
            if eid in targets or len(set(targets))!=len(targets) or (set(targets)|{eid})&set(participants):
                raise ValidationError('Split needs distinct nonparticipant identities')
            if set(targets)&blocked(store,scope):raise ValidationError('Target identity is ambiguous')
            if operation=='withdraw_partition':
                # A target proved by the very assignment being withdrawn cannot
                # certify its own replacement. Check the whole mention closure.
                token=_proof_roots.set(_proof_roots.get()|{(scope,eid)})
                try:independent=introductions.live(store,scope,only_ids={r['id'] for r in target_rows})
                finally:_proof_roots.reset(token)
                if any(independent.get(r['id'])!=r for r in target_rows):
                    raise ValidationError('Withdrawal target needs independent current identity proof')
            versions={ref['source_id']:sources[ref['source_id']]['version'] for ref in refs}
            for r in target_rows+([old] if old else []):versions.update(r['source_versions'])
            row=dict(id=rid,key='person_split:'+raw['key'],kind='person_split',operation=operation,entity_id=eid,targets=targets,
                source_refs=refs,source_versions=versions,target_mentions=[r['id'] for r in target_rows],replay=replay,
                target_bindings=[[r['id'],r['version'],r['entity_id']] for r in target_rows],
                root_anchor=anchor,predecessor_head=deepcopy(h),resolve_hold_versions={r['id']:r['version'] for r in pending_holds(store,scope,eid)})
            if old:row.update(root_mention_id=old['id'],root_mention_version=old['version'])
            # Exact retry keeps the original approved proof contract, including
            # its member identities. Reusing a key cannot replace the proof.
            if previous and h and h['revision_id']==rid and previous.get('status') in {'pending_review','reviewed'}:
                if (targets!=previous['targets'] or refs!=previous['source_refs']
                    or operation!=previous.get('operation','partition')):raise RevisionConflict('Split replay differs')
                row={**previous,'key':row['key'],'replay':replay,'predecessor_head':deepcopy(h)}
            valid.append(row)
        except (ValueError,TypeError,KeyError) as exc:errors.append(dict(reason_code='invalid_person_split',error_type=type(exc).__name__,source_refs=refs))
    duplicate={r['entity_id'] for r in valid if sum(x['entity_id']==r['entity_id'] for x in valid)>1}
    errors.extend(dict(reason_code='conflicting_person_split',source_refs=r['source_refs']) for r in valid if r['entity_id'] in duplicate)
    return [r for r in valid if r['entity_id'] not in duplicate],errors


def hold(store,scope,row):
    workflow.live_sources(store,scope,row['source_versions'])
    previous=workflow.read(store,scope,row['id']);h=heads(store,scope).get(row['entity_id'])
    if h:
        if h['revision_id']==row['id'] and previous and previous.get('status') in {'pending_review','reviewed'}:return
        if row.get('root_anchor')!='archived_directory' or h!=row.get('predecessor_head'):
            raise RevisionConflict('Split guard changed')
    record={**deepcopy(row),'scope_id':scope,'status':'pending_review','version':1}
    fingerprints=_fingerprints(store,scope,row['entity_id'],h)
    workflow.write(store,scope,row['id'],'person_split',record)
    workflow.write(store,scope,'person-split-head:'+row['entity_id'],'person_split_head',dict(
        id='person-split-head:'+row['entity_id'],kind='person_split_head',scope_id=scope,entity_id=row['entity_id'],
        revision_id=row['id'],operation=row.get('operation','partition'),targets=row['targets'],proof_source_ids=[r['source_id'] for r in row['source_refs']],
        repair_entity_ids=sorted(set(row['targets'])|set((h or {}).get('targets',[]))|set((h or {}).get('repair_entity_ids',[]))),
        role_holds=deepcopy((h or {}).get('role_holds',[])),
        retired_role_claim_ids=deepcopy((h or {}).get('retired_role_claim_ids',[])),
        surface_fingerprints=fingerprints,hold_ids=(h or {}).get('hold_ids',[])))
    store._bump(scope,'hold_ambiguous_person',row['entity_id'],'pending_review')


def apply_split(store,scope,row,batch_id):
    current=workflow.read(store,scope,row['id'])
    if not current or heads(store,scope).get(row['entity_id'],{}).get('revision_id')!=row['id']:raise RevisionConflict('Split guard changed')
    workflow.live_sources(store,scope,row['source_versions'])
    expected=row.get('resolve_hold_versions',{})
    if current.get('status')!='reviewed' and expected!={r['id']:r['version'] for r in pending_holds(store,scope,row['entity_id'])}:
        raise RevisionConflict('Split hold set changed')
    if not root_proof_live(store,scope,row,allow_hold_ids=expected if current.get('status')!='reviewed' else ()):
        raise RevisionConflict('Split root identity proof changed')
    if current.get('status')=='reviewed':return current
    if current.get('status')!='pending_review':raise RevisionConflict('Split proof removed')
    current.update(status='reviewed',version=current['version']+1,batch_id=batch_id,review_origin='model_reviewed_auto')
    workflow.write(store,scope,row['id'],'person_split',current)
    for held in pending_holds(store,scope,row['entity_id']):
        held.update(status='resolved',version=held['version']+1,resolution_id=row['id'])
        workflow.write(store,scope,held['id'],'person_split_hold',held)
    h=heads(store,scope)[row['entity_id']];h['hold_ids']=[]
    workflow.write(store,scope,h['id'],'person_split_head',h)
    store._bump(scope,'review_person_split',row['id'],'reviewed');return current


def assignment_proposals(store,scope,data,sources,catalogue,splits,*,user_id):
    from . import person_recovery,claim_lineage
    rows=data.get('person_assignments',[]);valid=[];errors=[]
    offered={r['claim']['id']:r['claim'] for r in catalogue['claims']}
    rebinds={r['claim']['id']:r['identity_rebind_fields'] for r in catalogue['claims'] if r.get('identity_rebind_fields')}
    recoveries={r['claim']['id']:r['role_recovery'] for r in catalogue['claims'] if r.get('role_recovery')}
    lineages={r['claim']['id']:r['lineage_repair'] for r in catalogue['claims'] if r.get('lineage_repair')}
    offered_roots={r['revision_id'] for r in catalogue['roots']}
    all_splits={r['id']:r for r in records(store,scope) if r.get('status')=='reviewed' and r['id'] in offered_roots}|{r['id']:r for r in splits}
    fallback=[{'source_id':s['id'],'quote':s['text']} for s in sources.values()]
    if not isinstance(rows,list) or len(rows)>16:return [],[dict(reason_code='invalid_person_assignments',source_refs=fallback)]
    for raw in rows:
        refs=fallback
        try:
            rebind=isinstance(raw,dict) and raw.get('operation')=='identity_rebind'
            required={'key','claim_id','roles','source_refs','operation' if rebind else 'split_id'}
            optional=set() if rebind else {'recovery_id','lineage_id'}
            if (not isinstance(raw,dict) or not required<=set(raw) or set(raw)-required-optional
                or not isinstance(raw['key'],str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',raw['key'])
                or not isinstance(raw['roles'],list) or not 1<=len(raw['roles'])<=8):raise ValidationError('Invalid assignment')
            refs=_proof(sources,raw['source_refs'],user_id)
            split=all_splits.get(raw.get('split_id'))
            if not rebind and not split:raise ValidationError('Unknown split')
            fingerprint=[scope,'identity_rebind' if rebind else raw['split_id'],raw['claim_id'],raw['roles'],refs]
            if 'recovery_id' in raw:fingerprint.append(raw['recovery_id'])
            if 'lineage_id' in raw:fingerprint.append(raw['lineage_id'])
            aid='person-assignment:'+sha256(_dump(fingerprint).encode()).hexdigest()[:24]
            previous=workflow.read(store,scope,aid)
            if previous and previous.get('status')=='reviewed':
                current=store.get_claim(scope,previous['replacement_id'])
                if not current or current['status'] not in {'published','needs_review'} or not introductions.claim_live(store,scope,current):
                    raise RevisionConflict('Assignment replay stale')
                valid.append({**previous,'key':'person_assignment:'+raw['key'],'replay':True});continue
            old=offered.get(raw['claim_id'])
            if not old:raise ValidationError('Claim outside repair directory')
            if rebind:
                fields=set(rebinds.get(old['id'],()))
                if not fields or fields!=_identity_repair_fields(store,scope,old):raise RevisionConflict('Lost role proof changed')
                if not any(r['source_id'] not in {x['source_id'] for x in old['source_refs']} for r in refs):
                    raise ValidationError('Role rebind needs new source-local evidence')
            lineage=lineages.get(old['id'])
            if lineage:
                if raw.get('lineage_id')!=lineage['id'] or 'recovery_id' in raw:raise ValidationError('Explicit current-leaf receipt required')
                claim_lineage.assert_live(store,scope,lineage)
                if lineage['root_id']!=split['entity_id']:raise ValidationError('Current leaf belongs to another root')
                claim_lineage.require_new_correction(store,scope,lineage,refs)
                from .person_links import correction_anchor
                if not any(r['source_id'] not in lineage['source_versions'] and correction_anchor(sources[r['source_id']]['text'],r['quote']) for r in refs):
                    raise ValidationError('Current leaf repair needs a new explicit correction')
            elif 'lineage_id' in raw:raise ValidationError('Current leaf repair not offered')
            recovery=recoveries.get(old['id'])
            if recovery:
                if raw.get('recovery_id')!=recovery['id']:raise ValidationError('Explicit recovery receipt required')
                live=person_recovery.live(store,scope,recovery['id'],base_id=old['id'])
                if live!=recovery or recovery['entity_id']!=split['entity_id']:raise RevisionConflict('Recovery changed')
                person_recovery.require_fresh_proof(store,scope,recovery,refs)
            elif 'recovery_id' in raw:raise ValidationError('Recovery not offered')
            if not rebind:
                fields={f for f,e in introductions._roles(old).items() if e==split['entity_id']}
                if old.get('person_split_root')==split['entity_id']:fields.update(old['person_split_roles'])
            if recovery:fields.update(recovery['role_fields'])
            if lineage:
                fields={r.get('field') for r in raw['roles'] if isinstance(r,dict)}
                if not fields<=lineage['role_states'].keys() or any(lineage['role_states'][f]=='host_participant' for f in fields):
                    raise ValidationError('Select an actual current nonparticipant role')
            if not fields or fields!={r.get('field') for r in raw['roles'] if isinstance(r,dict)} or len(fields)!=len(raw['roles']):
                raise ValidationError('Assign all and only ambiguous roles in one claim')
            checked=[];versions={} if rebind else dict(split['source_versions'])
            versions.update({r['source_id']:sources[r['source_id']]['version'] for r in refs})
            for role in raw['roles']:
                if set(role)!={'field','source_id','start','end','target'}:raise ValidationError('Original span required')
                target=_mention(store,scope,role['target'],refs)
                if not rebind and target['entity_id'] not in split['targets']:raise ValidationError('Target not a split member')
                sid=role['source_id'];source=store.get_source(scope,sid);a,b=role['start'],role['end']
                roots=old.get('person_split_original_refs',old['source_refs'])
                if (not source or source.get('status')!='active' or type(a)is not int or type(b)is not int or not 0<=a<b<=len(source['text'])
                    or not any(r['source_id']==sid and any(m.start()<=a<b<=m.end() for m in re.finditer(re.escape(r['quote']),source['text'])) for r in roots)):
                    raise ValidationError('Role span outside original evidence')
                deps=[d for d in old.get('identity_dependencies',[]) if d['field']==role['field']]
                if lineage:
                    deps=[d for d in deps if (workflow.read(store,scope,d['mention_id']) or {}).get('source_id') in lineage['source_versions']]
                if deps:
                    binding=workflow.read(store,scope,deps[0]['mention_id'])
                    if not binding or any(binding.get(k)!=v for k,v in [('source_id',sid),('start',a),('end',b)]):
                        raise ValidationError('Role span differs from original bound mention')
                else:
                    entity_id=introductions._roles(old)[role['field']] if lineage or recovery else split['entity_id']
                    raw_entity=next(e for e in store.list_entities(scope,raw=True) if e['id']==entity_id)
                    forms={introductions._normal(raw_entity['name'])}
                    forms.update(introductions._normal(x['alias']) for x in store.list_aliases(scope) if x['entity_id']==entity_id)
                    if (a,b,introductions._normal(source['text'][a:b])) not in introductions._name_spans(source['text'],forms):
                        raise ValidationError('Legacy role span must be an original literal candidate')
                checked.append({**role,'target_id':target['entity_id'],'target_mention':deepcopy(target),'text':source['text'][a:b]})
                versions.update(target['source_versions']);versions[sid]=source['version']
            if any(a['source_id']==b['source_id'] and a['start']==b['start'] and a['end']==b['end'] and a['target_id']!=b['target_id']
                for a in checked for b in checked):raise ValidationError('One original span cannot become two people')
            for ref in old.get('person_split_original_refs',old['source_refs']):
                origin=store.get_source(scope,ref['source_id'])
                if not origin or origin.get('status')!='active':raise RevisionConflict('Original source unavailable')
                versions[origin['id']]=origin['version']
            valid.append(dict(id=aid,key='person_assignment:'+raw['key'],kind='person_assignment',split_id=None if rebind else split['id'],
                **({'operation':'identity_rebind'} if rebind else {}),
                entity_id=introductions._roles(old)[sorted(fields)[0]] if rebind else split['entity_id'],claim_id=old['id'],claim_version=old['version'],roles=checked,
                source_refs=refs,source_versions=versions,replay=False,
                claim_ancestors=recovery['branch_ids'] if recovery else old.get('identity_reassignment_ancestors',[]),
                **({'role_lineage':deepcopy(lineage)} if lineage else {}),
                **({'role_recovery':deepcopy(recovery)} if recovery else {})))
        except (ValueError,TypeError,KeyError,StopIteration) as exc:errors.append(dict(reason_code='invalid_person_assignment',error_type=type(exc).__name__,source_refs=refs))
    duplicates={r['claim_id'] for r in valid if sum(x['claim_id']==r['claim_id'] for x in valid)>1}
    errors.extend(dict(reason_code='conflicting_person_assignment',source_refs=r['source_refs']) for r in valid if r['claim_id'] in duplicates)
    return [r for r in valid if r['claim_id'] not in duplicates],errors


def apply_assignment(store,scope,row,batch_id):
    from . import person_recovery,claim_lineage
    if row.get('replay'):return workflow.read(store,scope,row['id'])
    rebind=row.get('operation')=='identity_rebind'
    if not rebind:
        split=workflow.read(store,scope,row['split_id'])
        if not split or split.get('status')!='reviewed' or not root_proof_live(store,scope,split):
            raise RevisionConflict('Split not independently approved')
    old=store.get_claim(scope,row['claim_id'])
    if not old or old['version']!=row['claim_version']:raise RevisionConflict('Original claim changed')
    if rebind and _identity_repair_fields(store,scope,old)!={r['field'] for r in row['roles']}:
        raise RevisionConflict('Lost role proof changed before review completed')
    if row.get('role_lineage'):
        claim_lineage.assert_live(store,scope,row['role_lineage'])
        claim_lineage.require_new_correction(store,scope,row['role_lineage'],row['source_refs'])
    recovery=row.get('role_recovery')
    if recovery:
        if person_recovery.live(store,scope,recovery['id'],base_id=old['id'])!=recovery:raise RevisionConflict('Recovery changed')
        person_recovery.require_fresh_proof(store,scope,recovery,row['source_refs'])
        old=person_recovery.apply_limits(old,recovery)
        if not person_recovery.automatic_allowed(old):raise RevisionConflict('Original event remains restricted')
    workflow.live_sources(store,scope,row['source_versions'])
    current=introductions.live(store,scope)
    if any(current.get(r['target_mention']['id'])!=r['target_mention'] for r in row['roles']):raise RevisionConflict('Target identity changed')
    rid=('role-correction:' if rebind else 'split-correction:')+row['id'].split(':',1)[1]
    ancestors=list(dict.fromkeys(old.get('identity_reassignment_ancestors',[])+[old['id']]))
    if recovery:ancestors.extend(sorted(person_recovery.review_ancestors(store,scope,old,recovery)))
    for role in row['roles']:
        ancestors.extend('split-mention:'+m['id'] for m in introductions.records(store,scope)
            if m.get('entity_id')==row['entity_id'] and all(m.get(k)==role[k] for k in ('source_id','start','end')))
    ancestors=list(dict.fromkeys(ancestors))
    record={**deepcopy(row),'scope_id':scope,'status':'applying','version':1,'replacement_id':rid,'batch_id':batch_id,
        'expression_source_refs':claim_lineage.expression_refs(store,scope,old),
        'identity_reassignment_ancestors':ancestors}
    workflow.write(store,scope,row['id'],'person_assignment',record)
    replaced={r['field'] for r in row['roles']};deps=[d for d in old.get('identity_dependencies',[]) if d['field'] not in replaced]
    payload=deepcopy(old['payload'])
    for role in row['roles']:
        field=role['field'];eid=role['target_id'];target=role['target_mention'];sid=role['source_id'];source=store.get_source(scope,sid)
        if field.startswith('mentioned_ids:'):payload['mentioned_ids'][int(field.split(':')[1])]=eid
        else:payload[field]=eid
        mid='mention:'+sha256(_dump([row['id'],field]).encode()).hexdigest()[:24]
        refs=old.get('person_split_original_refs',old['source_refs']);ref=next(r for r in refs if r['source_id']==sid and role['text'] in r['quote'])
        quote_start=next(m.start() for m in re.finditer(re.escape(ref['quote']),source['text']) if m.start()<=role['start']<role['end']<=m.end())
        binding=dict(id=mid,kind='identity_mention',scope_id=scope,status='bound',version=1,mode='reference',entity_id=eid,
            name=role['text'],source_id=sid,source_version=source['version'],start=role['start'],end=role['end'],quote=ref['quote'],quote_start=quote_start,
            antecedent={'id':target['id'],'version':target['version']},alias_bindings=[],source_versions=row['source_versions'],
            person_assignment_id=row['id'],identity_reassignment_ancestors=ancestors)
        workflow.write(store,scope,mid,'identity_mention',binding);deps.append(introductions._dependency(binding,field))
    # Preserve non-identity qualifiers, including unresolved causes and temporal
    # precision. A role correction never silently approves the old explanation.
    new=deepcopy(old)
    for field in ('id','status','version','revises','superseded_by','review_required_by'):new.pop(field,None)
    roots=deepcopy(old.get('person_split_original_refs',old['source_refs']))
    new.update(id=rid,payload=payload,source_refs=roots+deepcopy(row['source_refs']),identity_dependencies=deps,
        person_assignment_id=row['id'],person_split_roles=sorted(replaced),person_split_original_refs=roots,
        person_split_base_id=old.get('person_split_base_id',old['id']),
        identity_reassignment_ancestors=ancestors)
    if not rebind:new['person_split_root']=row['entity_id']
    if recovery:new['person_role_recovery_id']=recovery['id']
    revised=store._revise_reviewed(scope,old['id'],new,'correction',person_recovery_id=recovery['id'] if recovery else None)
    if old['status']=='needs_review' or recovery and recovery['needs_fact_review']:
        revised['status']='needs_review'
        if old.get('review_required_by'):revised['review_required_by']=deepcopy(old['review_required_by'])
        elif recovery:revised['review_required_by']={'role_recovery_id':recovery['id'],'reason':'independent_fact_review'}
        store._write_claim(revised)
    # Identity approval does not settle a separate dispute about the event.
    family={c['id'] for c in store._corroboration_family(scope,old)}|{old['id']}
    if recovery:family.update(recovery['branch_ids'])
    for cid,sid in workflow.holds(store,scope):
        if cid in family or old['id'] in store._dependent_ids(scope,{cid}):
            store._db.execute('INSERT OR IGNORE INTO recall_holds VALUES (?,?,?)',(scope,rid,sid))
    if revised['kind']=='stance':
        from . import causal_links
        for gap in causal_links.slots(revised):causal_links._guard(store,scope,revised,gap)
    record['status']='reviewed';workflow.write(store,scope,row['id'],'person_assignment',record)
    if row.get('role_lineage'):
        h=heads(store,scope)[row['entity_id']];h['role_holds']=[r for r in h.get('role_holds',[]) if r['claim_id']!=old['id']]
        h['retired_role_claim_ids']=sorted(set(h.get('retired_role_claim_ids',[]))|{old['id']})
        workflow.write(store,scope,h['id'],'person_split_head',h)
    oldlevel=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(scope,old['id'])).fetchone()
    if oldlevel or recovery and recovery.get('importance'):
        import json
        level=json.loads(oldlevel[0]) if oldlevel else {}
        if recovery and recovery.get('importance'):level.update(recovery['importance'])
        level.update(claim_id=rid,claim_version=revised['version'],run_id=batch_id,inherited_importance_from=old['id'],
            source_versions=row['source_versions'],decision_origin='joint_model_targeted_review')
        store._db.execute('INSERT INTO memory_levels VALUES (?,?,?)',(scope,rid,_dump(level)))
    if recovery:person_recovery.consume(store,scope,recovery,rid)
    store._bump(scope,'assign_person_roles',row['id'],'reviewed');return record


def assignment_live(store,scope,aid,*,include_quiet=False):
    # live() itself checks derived assignments. Exclude only this proof while
    # checking its independent target mentions, so cycles cannot self-certify.
    if (scope,aid) in _proof_assignments.get():return False
    token=_proof_assignments.set(_proof_assignments.get()|{(scope,aid)})
    try:return _assignment_live(store,scope,aid,include_quiet=include_quiet)
    finally:_proof_assignments.reset(token)


def _assignment_live(store,scope,aid,*,include_quiet=False):
    from . import person_recovery,claim_lineage
    r=workflow.read(store,scope,aid)
    if not r or r.get('status') not in {'reviewed','applying'}:return False
    if (scope,r['entity_id']) in _proof_roots.get():return False
    replacement=store.get_claim(scope,r['replacement_id'])
    if replacement is None and r.get('operation')=='identity_rebind' and r['status']=='applying':
        # Validation precedes insertion of the new claim. The atomic writer
        # has staged a role-only change; use its still-present parent solely
        # to check opaque, non-role ancestor limits, never as output evidence.
        parent=store.get_claim(scope,r['claim_id'])
        if not parent or parent.get('version')!=r['claim_version']:return False
        replacement={**parent,'id':r['replacement_id'],'person_assignment_id':aid,
            'identity_reassignment_ancestors':r.get('identity_reassignment_ancestors',[])}
    if r['status']=='reviewed':
        if not replacement:return False
        historical=replacement['status']=='superseded' and claim_lineage.true_change_parent(store,scope,replacement['id'])
        if replacement['status'] not in {'published','needs_review'} and not historical:return False
    for cid in r.get('identity_reassignment_ancestors',[]):
        prior=store.get_claim(scope,cid)
        if prior and prior.get('status')=='deleted':
            if not replacement or not person_recovery.ancestor_allowed(store,scope,cid,replacement,include_quiet=include_quiet):return False
            continue
        if prior and (prior.get('archived') or (prior.get('no_proactive') and not include_quiet)
            or prior.get('expires_at') and _instant(prior['expires_at'])<=datetime.now(timezone.utc)):return False
    if r.get('operation')!='identity_rebind':
        split=workflow.read(store,scope,r['split_id'])
        if not split or split.get('status')!='reviewed':return False
        if not root_proof_live(store,scope,split):return False
    try:workflow.live_sources(store,scope,r['source_versions'])
    except RevisionConflict:return False
    current=introductions.live(store,scope,include_quiet=include_quiet,only_ids={role['target_mention']['id'] for role in r['roles']})
    if any(current.get(role['target_mention']['id'])!=role['target_mention'] for role in r['roles']):return False
    return True


def assert_resolution_receipts(store,scope,expected):
    for rid,version in expected.items():
        row=workflow.read(store,scope,rid)
        if not row or row.get('version')!=version or row.get('status')!='reviewed':raise RevisionConflict('Partition resolution changed')
        if row.get('kind')=='person_split':valid=root_proof_live(store,scope,row)
        elif row.get('kind')=='person_assignment':valid=assignment_live(store,scope,rid)
        else:valid=False
        if not valid:raise RevisionConflict('Partition resolution proof invalid')


def progress(store,scope,eid):
    """Root judgment and event coverage are distinct; IDs here grant no recall."""
    from .person_recovery import automatic_allowed
    from . import claim_lineage
    h=heads(store,scope)[eid];root=workflow.read(store,scope,h['revision_id']) or {}
    operation=root.get('operation',h.get('operation','partition'))
    live=root.get('status')=='reviewed' and root_proof_live(store,scope,root)
    claims={c['id']:c for c in store.list_claims(scope)}
    unresolved=[];resolved=[];reviewed=[];limited=[];retired=[];later=[];independent=[];unverified=[]
    lineage=claim_lineage.directory(store,scope)
    held={cid for cid,_ in workflow.holds(store,scope)}
    for c in claims.values():
        if not c.get('payload'):continue
        direct=c.get('person_split_root')==eid or eid in introductions._entity_ids(c) or c['id'] in h.get('retired_role_claim_ids',[])
        if not direct:
            leaf=lineage.get(c['id'])
            if leaf and leaf['root_id']==eid:
                if (all(v in {'independent_binding','host_participant'} for v in leaf['role_states'].values())
                    and c['id'] not in held_claims(store,scope)):
                    independent.append(c['id'])
                else:later.append(c['id'])
                if not automatic_allowed(c) or c['status']=='needs_review' or c['id'] in held:limited.append(c['id'])
                continue
            # A later factual change can have its own sources and identity.
            # Report that branch separately; never copy the original payload
            # over it, or infer membership merely from its current actor ID.
            seen=set();ancestor=c
            while (prior_id:=ancestor.get('revises',{}).get('claim_id')) and prior_id not in seen:
                seen.add(prior_id);ancestor=claims.get(prior_id,{})
                if ancestor.get('person_split_root')==eid or ancestor.get('payload') and eid in introductions._entity_ids(ancestor):
                    if c.get('status') in {'published','needs_review','candidate'}:
                        later.append(c['id']);unverified.append(c['id'])
                    break
            continue
        if c.get('status') not in {'published','needs_review','candidate'}:
            retired.append(c['id']);continue
        assignment=workflow.read(store,scope,c['person_assignment_id']) if c.get('person_assignment_id') else None
        if assignment and assignment.get('status')=='reviewed' and assignment.get('split_id')==h['revision_id']:
            reviewed.append(c['id'])
        if c.get('person_assignment_id') and assignment_live(store,scope,c['person_assignment_id'],include_quiet=True):
            resolved.append(c['id'])
        else:unresolved.append(c['id'])
        if (not automatic_allowed(c)
            or c['status']=='needs_review' or c['id'] in held):limited.append(c['id'])
    return dict(operation=operation,hypothesis_status=('withdrawn' if operation=='withdraw_partition' else 'partitioned') if live else 'pending_review',
        restored_entity=h['targets'][0] if operation=='withdraw_partition' and h['targets'] else None,
        unresolved_claim_ids=sorted(unresolved),resolved_claim_ids=sorted(resolved),restricted_claim_ids=sorted(limited),
        identity_reviewed_claim_ids=sorted(reviewed),
        retired_claim_ids=sorted(retired),lineage_pending_claim_ids=sorted(later),
        independent_current_claim_ids=sorted(independent),unverified_lineage_claim_ids=sorted(unverified),
        role_holds=deepcopy(h.get('role_holds',[])),
        known_claims_complete=not unresolved and not later,unextracted_source_coverage_complete=False)


def restricted_proofs(store,scope):
    roots=heads(store,scope)
    if not roots:return []
    held=held_claims(store,scope)
    retired={cid for h in roots.values() for cid in h.get('retired_role_claim_ids',[])}
    result=[c for c in store.list_claims(scope) if c.get('payload') and (introductions._entity_ids(c)&roots.keys() or c['id'] in held|retired)]
    for row in records(store,scope):
        h=roots.get(row.get('entity_id'),{})
        # An obsolete partition explanation is history, not current background.
        # This explicit guard also covers proof text with no old-name literal.
        if h and row['id']!=h.get('revision_id') and row.get('source_refs'):
            result.append(dict(id='retired-partition:'+row['id'],source_refs=deepcopy(row['source_refs'])))
    for m in introductions.records(store,scope):
        h=roots.get(m.get('entity_id'))
        if h and m.get('source_id') not in h.get('proof_source_ids',[]) and m.get('quote'):
            result.append({'id':'split-mention:'+m['id'],'attribution_only':True,
                'source_refs':[{'source_id':m['source_id'],'quote':m['quote']}]})
    # Old L1 may have neither a claim nor a registered mention. Negative-only
    # surface guards catch these sources and their AI copies; they never assign
    # a person. The durable guard keeps hashes/IDs, not deleted name text.
    live=introductions.live(store,scope)
    literal_forms={introductions._normal(e['name']) for e in store.list_entities(scope,raw=True)}
    literal_forms.update(introductions._normal(a['alias']) for a in store.list_aliases(scope))
    literal_forms.update(introductions._normal(m['name']) for m in introductions.records(store,scope)
        if m.get('name') and m.get('mode') in {'new','existing'})
    source_rows=[json.loads(row[0]) for row in store._db.execute('SELECT data FROM sources WHERE scope_id=?',(scope,))]
    for eid,h in roots.items():
        root=workflow.read(store,scope,h['revision_id'])
        allowed=set(h.get('proof_source_ids',[])) if root and root.get('status')=='reviewed' and root_proof_live(store,scope,root) else set()
        allowed.update(ref['source_id'] for r in assignments(store,scope) if r.get('entity_id')==eid
            and assignment_live(store,scope,r['id']) for ref in r['source_refs'])
        signatures={r['hash'] for r in h.get('surface_fingerprints',[])}
        lengths={r['length'] for r in h.get('surface_fingerprints',[])}
        for source in source_rows:
            if source.get('status')!='active' or source['id'] in allowed:continue
            text=source['text'];normal=unicodedata.normalize('NFKC',text).casefold();matched=set()
            for length in lengths:
                matched.update(normal[i:i+length] for i in range(max(0,len(normal)-length+1))
                    if _surface_digest(scope,eid,normal[i:i+length]) in signatures)
            if not matched:continue
            for a,b,form in introductions._name_spans(text,matched|literal_forms,include_quoted=True):
                if form not in matched:continue
                if any(m['source_id']==source['id'] and m['start']==a and m['end']==b and m['entity_id'] not in roots for m in live.values()):continue
                result.append({'id':f'split-literal:{eid}:{source["id"]}:{a}:{b}','attribution_only':True,
                    'source_refs':[dict(source_id=source['id'],quote=text[a:b],start=a,end=b)]})
    return result

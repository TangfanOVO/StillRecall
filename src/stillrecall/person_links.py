"""Reviewed person equivalence edges; original IDs and roles never merge.

Negative/uncertain heads block cross-ID use even after their proof is erased.
Contradictory components are withheld as a whole, not arbitrarily partitioned.
Independent facts and original identity bindings remain on their original IDs.
"""

from copy import deepcopy
from hashlib import sha256
import re

from . import workflow,source_views,introductions,read_phase
from .store import ValidationError,RevisionConflict,_dump
from .recall_intent import _unquoted


def records(store,scope):return workflow.records(store,scope,'person_link')


def heads(store,scope):return {r['slot']:r for r in workflow.records(store,scope,'person_link_head')}


def hold_records(store,scope):return workflow.records(store,scope,'person_link_hold')


def pending_holds(store,scope):
    result=[]
    for h in heads(store,scope).values():
        for hid in h.get('hold_ids',[]):
            row=workflow.read(store,scope,hid)
            result.append({'id':hid,'pair':h['pair'],'target_id':h['revision_id'],
                'version':row.get('version',0) if row else 0,
                'status':'proof_deleted' if not row or row.get('status')=='deleted' else 'pending_review'})
    return result


def correction_anchor(text,quote):
    """Structural anchor only; reported-speech semantics stay in joint inference."""
    if not isinstance(quote,str) or not quote or text.count(quote)!=1:return False
    start=text.index(quote)
    # Preserve source offsets: punctuation outside a quote isn't a user's
    # correction. Names may be quoted when the actual assertion is outside.
    return any(c.isalnum() for c in _unquoted(text)[start:start+len(quote)])


def authorize_correction(store,scope,prepared,target,correction):
    pair=set(target['pair'])
    bound=introductions.authorize(store,scope,prepared,pair,correction.get('identity_refs'))
    start=prepared['query'].index(correction['quote']);end=start+len(correction['quote'])
    # A questioned equivalence cannot prove its own endpoints. Both original
    # identities need distinct current spans inside the actual correction.
    if (set(bound)!=pair or len({r['id'] for r in bound.values()})!=2
        or any(r['entity_id']!=eid or not start<=r['start']<r['end']<=end for eid,r in bound.items())):
        raise ValidationError('Correction needs two independent current identities')
    return bound


def hold(store,scope,target,source_refs,sources,*,user_id):
    """Caller has authorized the currently offered target and owns transaction."""
    if not isinstance(source_refs,list) or not 1<=len(source_refs)<=4:raise ValidationError('Hold needs bounded evidence')
    row=workflow.read(store,scope,target['id'])
    if not row or row.get('version')!=target['version'] or row.get('kind')!='person_link':raise RevisionConflict('Person target changed')
    h=heads(store,scope).get(row['slot'])
    if not h or h['revision_id']!=row['id']:raise RevisionConflict('Person head changed')
    for ref in source_refs:
        s=sources.get(ref['source_id'])
        if (not s or s['role']!='user' or s['speaker_id']!=user_id or s['domain']!='reality'
            or not correction_anchor(s['text'],ref.get('quote'))):
            raise ValidationError('Hold needs a current owner quote')
    if not source_views.for_claim({'source_refs':source_refs},sources,
        restricted_claims=introductions._restricted(store,scope))['complete']:raise ValidationError('Hold context unavailable')
    hid='person-hold:'+sha256(_dump([scope,row['id'],source_refs]).encode()).hexdigest()[:24]
    previous=workflow.read(store,scope,hid)
    if previous:
        if previous.get('status')!='pending_review' or hid not in h.get('hold_ids',[]):raise RevisionConflict('Old hold cannot be revived')
        workflow.live_sources(store,scope,previous['source_versions']);return previous
    versions={ref['source_id']:sources[ref['source_id']]['version'] for ref in source_refs}
    workflow.live_sources(store,scope,versions)
    record=dict(id=hid,kind='person_link_hold',scope_id=scope,status='pending_review',version=1,
        target_id=row['id'],slot=row['slot'],source_refs=deepcopy(source_refs),source_versions=versions)
    workflow.write(store,scope,hid,'person_link_hold',record)
    h['hold_ids']=h.get('hold_ids',[])+[hid];workflow.write(store,scope,h['id'],'person_link_head',h)
    store._bump(scope,'hold_person_link',hid,'pending_review')
    return record


def assert_hold_receipts(store,scope,expected):
    active={r['id']:r for r in pending_holds(store,scope)}
    for hid,version in expected.items():
        if hid not in active or active[hid]['version']!=version or active[hid]['status']!='pending_review':
            raise RevisionConflict('Person hold changed')
        workflow.live_sources(store,scope,workflow.read(store,scope,hid)['source_versions'])


def _slot(left,right):return sha256(_dump(sorted((left,right))).encode()).hexdigest()


def _live(store,scope,row):
    if not row or row.get('status')!='reviewed':return False
    try:sources=workflow.live_sources(store,scope,row['source_versions'])
    except RevisionConflict:return False
    if not source_views.for_claim({'source_refs':row['source_refs']},sources,
        restricted_claims=[c for c in store._claims_for_sources(scope,set(sources))
            if introductions.restricted_at(c,introductions.datetime.now(introductions.timezone.utc))])['complete']:return False
    return introductions.claim_live(store,scope,{'payload':{'actor_id':row['left_id'],'patient_id':row['right_id']},
        'identity_dependencies':row['identity_dependencies']})


def graph(store,scope):
    edges={};barriers=[];adj={}
    for h in heads(store,scope).values():
        r=workflow.read(store,scope,h['revision_id'])
        if h['blocked'] or h.get('hold_ids') or not _live(store,scope,r):barriers.append(h['pair']);continue
        edges[r['id']]=r
        a,b=h['pair'];adj.setdefault(a,set()).add(b);adj.setdefault(b,set()).add(a)
    groups={};bad=set()
    for start in adj:
        if start in groups:continue
        seen=set();todo=[start]
        while todo:
            node=todo.pop()
            if node in seen:continue
            seen.add(node);todo.extend(adj.get(node,()))
        for node in seen:groups[node]=seen
        if any(a in seen and b in seen for a,b in barriers):bad.update(seen)
    return {rid:r for rid,r in edges.items() if r['left_id'] not in bad},bad


def path(edges,left,right):
    if left==right:return []
    todo=[(left,[])];seen=set()
    while todo:
        node,route=todo.pop(0)
        if node in seen:continue
        seen.add(node)
        for rid,r in sorted(edges.items()):
            pair=(r['left_id'],r['right_id'])
            if node not in pair:continue
            other=pair[1] if node==pair[0] else pair[0]
            if other==right:return route+[rid]
            if other not in seen:todo.append((other,route+[rid]))
    return None


def expand(edges,people):
    result=set(people);changed=True
    while changed:
        changed=False
        for r in edges.values():
            pair={r['left_id'],r['right_id']}
            if pair & result and not pair<=result:result.update(pair);changed=True
    return result


def representatives(edges):
    people={e for r in edges.values() for e in (r['left_id'],r['right_id'])}
    return {e:min(expand(edges,{e})) for e in people}


def view(store,scope,people):
    edges,bad=graph(store,scope);related=expand(edges,people)
    selected={rid:deepcopy(r) for rid,r in edges.items() if {r['left_id'],r['right_id']} & related}
    topology={slot:{'left_id':h['pair'][0],'right_id':h['pair'][1]} for slot,h in heads(store,scope).items()}
    # Formerly connected IDs stay conditional after a split. They cannot become
    # "unrelated background" that bypasses the current-person adoption gate.
    historical=expand(topology,people)
    barriers={eid for h in heads(store,scope).values() if h['blocked'] or h.get('hold_ids') or not _live(store,scope,workflow.read(store,scope,h['revision_id'])) for eid in h['pair']}
    return selected,sorted(historical & (expand(topology,barriers)|bad))


def receipts(edges):
    return {rid:{'version':r['version'],'left_id':r['left_id'],'right_id':r['right_id']} for rid,r in edges.items()}


def assert_receipts(store,scope,bindings):
    if not bindings:return
    current,_=graph(store,scope)
    # Rebuilding the graph checks new negative constraints and alternative
    # paths as well as the exact adopted edge's status/version.
    active=receipts(current)
    if any(active.get(rid)!=expected for rid,expected in bindings.items()):
        raise RevisionConflict('Person equivalence changed or became contradictory')


@read_phase.shared_memo
def _proof_sources(store,scope):
    return frozenset(ref['source_id'] for row in records(store,scope) for ref in row.get('source_refs',[]))


def restricted_proofs(store,scope,*,source_ids=None):
    """Retired/contradictory relationship text is not ordinary current context."""
    from . import person_splits
    # No relationship proof mentions these sources. Split surface guards can
    # affect unindexed L1, so their presence always retains the full live path.
    if source_ids is not None and not person_splits.heads(store,scope) and not (set(source_ids)&_proof_sources(store,scope)):
        return []
    edges,_=graph(store,scope);directory=heads(store,scope);out=[]
    for row in records(store,scope):
        if row.get('status')=='deleted':continue
        h=directory.get(row['slot'])
        current=bool(h and not h.get('hold_ids') and h['revision_id']==row['id'] and _live(store,scope,row))
        if current and (row['operation']!='same_person' or row['id'] in edges):continue
        out.append({'id':row['id'],'source_refs':deepcopy(row.get('source_refs',[]))})
    return out+person_splits.restricted_proofs(store,scope)


def claim_supported(store,scope,claim,*,restricted=None):
    restricted=restricted_proofs(store,scope,source_ids={r['source_id'] for r in claim['source_refs']}) if restricted is None else restricted
    if not restricted:return True
    sources={r['source_id']:store.get_source(scope,r['source_id']) for r in claim['source_refs']}
    return bool(source_views.for_claim(claim,sources,restricted_claims=restricted)['complete'])


def catalog(store,scope,entities,*,focus=None):
    offered={e['id'] for e in entities};items=[];versions={};complete=True
    for h in heads(store,scope).values():
        if not set(h['pair'])<=offered:continue
        if focus is not None and not set(h['pair'])&set(focus):continue
        if len(items)>=16:complete=False;continue
        r=workflow.read(store,scope,h['revision_id'])
        holds=[]
        for hid in h.get('hold_ids',[]):
            held=workflow.read(store,scope,hid)
            proof=[]
            if held and held.get('status')!='deleted':
                try:
                    bound=workflow.live_sources(store,scope,held['source_versions'])
                    projection=source_views.for_claim({'source_refs':held['source_refs']},bound,
                        restricted_claims=introductions._restricted(store,scope))
                    if projection['complete']:
                        proof=[workflow.source_payload(s) for s in projection['sources']];versions.update(held['source_versions'])
                except RevisionConflict:pass
            holds.append({'id':hid,'version':held.get('version',0) if held else 0,'proof_sources':proof,'proof_available':bool(proof)})
        items.append(dict(id=h['revision_id'],slot=h['slot'],pair=h['pair'],blocked=h['blocked'],holds=holds,
            version=r.get('version',0) if r else 0,operation=r.get('operation') if _live(store,scope,r) else None))
        if _live(store,scope,r):versions.update(r['source_versions'])
    return {'items':items,'source_versions':versions,'coverage_complete':complete}


def proposals(store,scope,data,sources,entities,catalogue,*,user_id,participants=()):
    rows=data.get('person_links',[]);valid=[];errors=[]
    fallback=[{'source_id':s['id'],'quote':s['text']} for s in sources.values()]
    if not isinstance(rows,list) or len(rows)>8:return [],[{'reason_code':'invalid_person_links','source_refs':fallback}]
    keys=[r.get('key') for r in rows if isinstance(r,dict)]
    for raw in rows:
        refs=fallback
        try:
            fields={'key','operation','left_id','right_id','target_id','source_refs'}
            if (not isinstance(raw,dict) or not fields<=set(raw) or set(raw)-fields-{'resolve_hold_ids'} or not isinstance(raw['key'],str)
                or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',raw['key']) or keys.count(raw['key'])!=1
                or raw['operation'] not in ('same_person','different_people','withdraw')
                or not isinstance(raw['source_refs'],list) or not 1<=len(raw['source_refs'])<=4):raise ValidationError('Invalid person relation')
            refs=[]
            for ref in raw['source_refs']:
                if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Invalid relation source')
                s=sources.get(ref['source_id']) if isinstance(ref['source_id'],str) else None
                if (not s or s['role']!='user' or s['speaker_id']!=user_id or s['domain']!='reality'
                    or not isinstance(ref['quote'],str) or not ref['quote'] or s['text'].count(ref['quote'])!=1):raise ValidationError('Unbound relation proof')
                refs.append(deepcopy(ref))
            bindings={}
            c=introductions.bind_candidate(store,scope,{'key':raw['key'],'source_refs':refs,
                'payload':{'actor_id':raw['left_id'],'patient_id':raw['right_id']}},bindings=bindings,participants=participants)
            a,b=c['payload']['actor_id'],c['payload']['patient_id'];pair={a,b}
            if (len(pair)!=2 or pair & set(participants) or not pair<={e['id'] for e in entities}
                or len(bindings.get(raw['key'],[]))!=2):raise ValidationError('Two source-bound distinct directory entries required')
            slot=_slot(a,b);h=heads(store,scope).get(slot)
            resolves=raw.get('resolve_hold_ids',[])
            if (not isinstance(resolves,list) or any(not isinstance(i,str) for i in resolves)
                or len(resolves)!=len(set(resolves))):raise ValidationError('Invalid hold resolution list')
            p={**deepcopy(raw),'key':'person_link:'+raw['key'],'kind':'person_link','left_id':a,'right_id':b,
                'slot':slot,'source_refs':refs,'identity_dependencies':bindings[raw['key']],'resolve_hold_ids':sorted(resolves)}
            rid=_id(scope,p);old=workflow.read(store,scope,rid)
            replay=bool(h and not h.get('hold_ids') and h['revision_id']==rid and _live(store,scope,old))
            target=next((r for r in catalogue['items'] if r['id']==raw['target_id']),None)
            if not replay and ((h['revision_id'] if h else None)!=raw['target_id'] or (h and not target)):
                raise ValidationError('Relation must target offered current head')
            if raw['operation']=='withdraw' and not h:raise ValidationError('Nothing to withdraw')
            pending=set(h.get('hold_ids',[])) if h else set()
            if not replay:
                if set(resolves)!=pending:raise ValidationError('Resolve exactly the offered pending holds')
                if pending and (not target or pending!={x['id'] for x in target['holds']}):raise ValidationError('Pending holds not offered')
                previous=workflow.read(store,scope,h['revision_id']) if h else None
                if pending and not any(ref['source_id'] not in (previous or {}).get('source_versions',{}) for ref in refs):
                    raise ValidationError('Old relation evidence cannot clear a new hold')
            if not source_views.for_claim({'source_refs':refs},sources,restricted_claims=introductions._restricted(store,scope))['complete']:
                raise ValidationError('Relation proof context unavailable')
            p.update(replay=replay,target_version=target['version'] if target else None,
                hold_versions={x['id']:x['version'] for x in (target or {}).get('holds',[])})
            valid.append(p)
        except (ValueError,TypeError,KeyError) as exc:
            errors.append({'reason_code':'invalid_person_link','error_type':type(exc).__name__,'source_refs':refs or fallback})
    duplicates={r['slot'] for r in valid if sum(s['slot']==r['slot'] for s in valid)>1}
    errors.extend({'reason_code':'conflicting_person_links','source_refs':r['source_refs']} for r in valid if r['slot'] in duplicates)
    return [r for r in valid if r['slot'] not in duplicates],errors


def _id(scope,p):
    parts=[scope,p['slot'],p['operation'],p['source_refs']]
    if p.get('resolve_hold_ids'):parts.append(sorted(p['resolve_hold_ids']))
    return 'person-link:'+sha256(_dump(parts).encode()).hexdigest()[:24]


def apply(store,scope,p,sources,batch_id):
    rid=_id(scope,p);old=workflow.read(store,scope,rid);h=heads(store,scope).get(p['slot'])
    if old:
        if not h or h.get('hold_ids') or h['revision_id']!=rid or not _live(store,scope,old):raise RevisionConflict('Relation cannot be replayed')
        return old
    if (h['revision_id'] if h else None)!=p['target_id']:raise RevisionConflict('Person relation head changed')
    if h and (workflow.read(store,scope,h['revision_id']) or {}).get('version',0)!=p['target_version']:
        raise RevisionConflict('Person relation version changed')
    if set(p.get('resolve_hold_ids',[]))!=set((h or {}).get('hold_ids',[])):raise RevisionConflict('Pending person holds changed')
    for hid,version in p.get('hold_versions',{}).items():
        if (workflow.read(store,scope,hid) or {}).get('version',0)!=version:raise RevisionConflict('Hold proof changed')
    deps=p['identity_dependencies'];current=introductions.live(store,scope)
    fake={'payload':{'actor_id':p['left_id'],'patient_id':p['right_id']},'identity_dependencies':deps}
    if not introductions.claim_live(store,scope,fake,current=current):raise RevisionConflict('Relation identity proof changed')
    versions={r['source_id']:sources[r['source_id']]['version'] for r in p['source_refs']}
    for dep in deps:versions.update(current[dep['mention_id']]['source_versions'])
    workflow.live_sources(store,scope,versions)
    row={k:deepcopy(p[k]) for k in ('operation','left_id','right_id','slot','source_refs','identity_dependencies')}
    row.update(id=rid,scope_id=scope,kind='person_link',status='reviewed',version=1,previous_id=p['target_id'],
        source_versions=versions,batch_id=batch_id,review_origin='model_reviewed_auto',resolved_hold_ids=p.get('resolve_hold_ids',[]))
    workflow.write(store,scope,rid,'person_link',row)
    workflow.write(store,scope,'person-link-head:'+p['slot'],'person_link_head',dict(
        id='person-link-head:'+p['slot'],scope_id=scope,kind='person_link_head',slot=p['slot'],
        pair=sorted((p['left_id'],p['right_id'])),revision_id=rid,blocked=p['operation']!='same_person'))
    for hid in p.get('resolve_hold_ids',[]):
        held=workflow.read(store,scope,hid)
        if held and held.get('status')!='deleted':
            held.update(status='resolved',version=held['version']+1,resolved_by=rid)
            workflow.write(store,scope,hid,'person_link_hold',held)
    store._bump(scope,'revise_person_relation',rid,row['operation'])
    return row

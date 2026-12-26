"""Typed background views. Narrative is not a factual or independent source.

Free prose depends on the complete exposed safe window, not model self-cites.
Extractive points remain source-local in recaps.py.
"""
from copy import deepcopy
import json
from datetime import datetime,timezone
from hashlib import sha256
from . import workflow,reflections
from .store import ValidationError,RevisionConflict,_dump,_time

_MAPS=('support_claim_versions','seen_claim_versions','support_claim_source_fingerprints','claim_hold_fingerprints',
       'support_source_versions','support_source_fingerprints','identity_binding_versions','name_view_bindings',
       'person_link_versions','person_hold_versions','person_split_hold_versions','support_reason_view_fingerprints',
       'reason_link_versions','source_causal_fingerprints','seen_reason_view_fingerprints','seen_reason_link_versions',
       'reflection_versions','recap_item_versions','note_importance_receipts')


def capture(store,scope,views):
    from .freshness import source_policy_digest,source_causal_fingerprints,assert_material_dependencies
    versions=workflow.context_source_versions(store,scope,{sid:s['version'] for sid,s in views.items()})
    material=dict(schema_version=1,source_versions=versions,support_claim_versions={},support_source_versions={},
                  support_source_fingerprints={},source_policy_digest=source_policy_digest(store,scope,versions))
    from .provenance import special
    for sid in versions:
        if special(store.get_source(scope,sid) or {}):
            raise RevisionConflict('Special access cannot become a recap root')
    for sid,view in views.items():
        material['support_source_versions'][sid]=view['version']
        material['support_source_fingerprints'][sid]=sha256(_dump(view).encode()).hexdigest()
    material['source_causal_fingerprints']=source_causal_fingerprints(store,scope,versions)
    assert_material_dependencies(store,scope,dict(material_dependencies=material),allow_quiet=False)
    from .provenance import historical_material
    return historical_material(store,scope,material)


def available(store,scope,row):
    return row.get('kind')=='recap_item' and reflections.available(store,scope,row)


def assert_versions(store,scope,versions):
    for rid,version in versions.items():
        row=workflow.read(store,scope,rid)
        if not row or row.get('version')!=version or not available(store,scope,row):
            raise RevisionConflict('Narrative recap changed')


def view(row):
    return {k:deepcopy(row[k]) for k in ('id','version','item_kind','text','author_id','written_at','origin','interpretation','cited_source_ids','source_domains','participation')}


def _ids(ids,sources):
    if (not isinstance(ids,list) or not 1<=len(ids)<=8 or any(not isinstance(s,str) or s not in sources for s in ids)
            or len(set(ids))!=len(ids)):raise ValidationError('Recap item must cite offered source IDs')
    return list(ids)


def normalize(store,scope,data,*,views,material,user_id,companion_id):
    rows=[];issues=[];keys=set()
    raw=data.get('items',[])
    if not isinstance(raw,list) or len(raw)>6:issues.append('invalid_item_budget');raw=[]
    for item in raw:
        try:
            if (not isinstance(item,dict) or set(item)!={'key','kind','text','source_ids'}
                    or not isinstance(item['key'],str) or not item['key'].isascii() or not item['key'].isalnum()
                    or not 1<=len(item['key'])<=24 or item['key'] in keys
                    or item['kind'] not in {'summary','open_thread'} or not isinstance(item['text'],str)
                    or not 1<=len(item['text'].strip())<=1500):raise ValidationError('Invalid narrative item')
            ids=_ids(item['source_ids'],views);keys.add(item['key'])
            rows.append(dict(key=item['key'],item_kind=item['kind'],text=item['text'],cited_source_ids=ids))
        except (ValidationError,TypeError,KeyError):issues.append('invalid_narrative_item')
    prepared=dict(participants=dict(user_id=user_id,companion_id=companion_id),entities=[dict(id=user_id),dict(id=companion_id)],
        identity_candidates=[],identity_catalog=[],identity_updates=[],identity_keys={},person_links={})
    payload=dict(recent_sources=list(views.values()),conversation_recaps=[],evidence={})
    notes,note_issues=reflections.proposals(store,scope,prepared,payload,data.get('notes',[]),material)
    # A corrected foreground understanding must not be recreated later solely
    # from the same old roots by the nightly/recap writer.
    guarded=[r for r in workflow.records(store,scope,'reflection') if r.get('note_kind')=='user_understanding'
        and r.get('status') in {'needs_review','review_unresolved','superseded','retired'}]
    offered_user={sid for sid,s in views.items() if s['role']=='user'}
    accepted=[]
    for note in notes:
        blocked=note['note_kind']=='user_understanding' and any(
            set(note['cited_source_ids']) & set(old['source_versions']) and
            not ((offered_user & set(note['cited_source_ids']))-set(old['source_versions'])) for old in guarded)
        if blocked:note_issues.append('corrected_understanding_requires_new_user_evidence')
        else:accepted.append(note)
    notes=accepted
    eligible=store.eligible_claims(scope,proactive=True)
    levels={row['claim_id']:json.loads(row['data']) for row in store._db.execute('SELECT claim_id,data FROM memory_levels WHERE scope_id=?',(scope,))}
    outcomes={};raw_coverage=data.get('coverage',[])
    if not isinstance(raw_coverage,list) or len(raw_coverage)>8:raw_coverage=[];issues.append('invalid_coverage')
    for row in raw_coverage:
        if (not isinstance(row,dict) or set(row)!={'source_id','outcome'} or not isinstance(row['source_id'],str)
                or row['source_id'] not in views or row['source_id'] in outcomes
                or not isinstance(row['outcome'],str) or row['outcome'] not in {'summarized','no_content','needs_evidence'}):
            issues.append('invalid_coverage_row');continue
        outcomes[row['source_id']]=row['outcome']
    coverage={}
    for sid in views:
        routes=[]
        if sid in data['source_ids']:routes.append('excerpt')
        routes += ['item:'+r['key'] for r in rows if sid in r['cited_source_ids']]
        routes += ['note:'+r['key'] for r in notes if sid in r['cited_source_ids']]
        # Known commitments/corrections retain a concrete canonical route even
        # when a selector says that no additional prose is useful.
        for c in eligible:
            if (c['kind']=='commitment' or levels.get(c['id'],{}).get('category')=='boundary') and any(ref['source_id']==sid for ref in c['source_refs']):routes.append('claim:'+c['id'])
        routes += ['correction:'+cid for cid,source_id in workflow.holds(store,scope) if source_id==sid]
        result=outcomes.get(sid,'not_assessed')
        if result=='summarized' and not routes:result='needs_evidence';issues.append('coverage_without_output')
        coverage[sid]=dict(processed=bool(routes) or result in {'no_content','needs_evidence'},outcome=result,routes=routes,selected=sid in data['source_ids'])
    return dict(items=rows,notes=notes,coverage=coverage,issues=issues+note_issues,
                assessment_complete=set(outcomes)==set(views) and not issues and not note_issues)


def commit(store,scope,record,normalized,material,*,now):
    ids=[];stamp=_time(datetime.fromtimestamp(now,timezone.utc).isoformat(),'now')
    for proposal in normalized['items']:
        key='recap-item:'+record['id']+':'+proposal['key']
        previous=workflow.read(store,scope,key)
        if previous:
            if previous.get('status')=='deleted':raise RevisionConflict('Recap item was erased')
            ids.append(key);continue
        row=dict(deepcopy(proposal),id=key,kind='recap_item',version=1,status='active',
            author_id=record['companion_id'],user_id=record['user_id'],written_at=stamp,origin='recap',
            interpretation='ai_summary_not_independent_fact',source_versions=deepcopy(material['source_versions']),
            source_domains=sorted({store.get_source(scope,sid)['domain'] for sid in record['source_ids']}),
            participation='ai_written_after_conversation',
            material_dependencies=deepcopy(material),recap_id=record['id'])
        workflow.write(store,scope,key,'recap_item',row);ids.append(key)
    notes=reflections.commit(store,scope,dict(reflection_proposals=normalized['notes']),turn_id=record['id'],
        user_id=record['user_id'],companion_id=record['companion_id'],now=stamp,written_via='background_recap')
    if ids or notes:store._bump(scope,'background_recap_views',record['id'],'written')
    return ids,notes


def record_current(store,scope,record):
    return all(available(store,scope,workflow.read(store,scope,rid) or {}) for rid in record.get('item_ids',[])) and all(
        reflections.available(store,scope,workflow.read(store,scope,nid) or {}) for nid in record.get('note_ids',[]))

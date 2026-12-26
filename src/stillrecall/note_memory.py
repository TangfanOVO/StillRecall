"""AI-note importance, bounded housekeeping and turn-local explicit reads.

Importance protects a view, never upgrades its evidence status. Quiet reads
cannot grant ancestors or be inherited by later AI messages and summaries.
"""
from copy import deepcopy
from hashlib import sha256
from datetime import datetime,timezone
import json
import math
from . import workflow
from .store import ValidationError,RevisionConflict,_dump,_time,_instant


def retention(value,cited_ids):
    if value is None:return dict(level='L2',category='ordinary',reason='',source_ids=[])
    if (not isinstance(value,dict) or set(value)!={'level','category','reason','source_ids'}
            or value['level'] not in ('L2','L3') or value['category'] not in ('ordinary','boundary','relationship','commitment','creative')
            or not isinstance(value['reason'],str) or not 1<=len(value['reason'].strip())<=300
            or not isinstance(value['source_ids'],list) or not 1<=len(value['source_ids'])<=4
            or any(not isinstance(s,str) or s not in cited_ids for s in value['source_ids'])):
        raise ValidationError('Invalid AI note retention proposal')
    if value['level']=='L3' and value['category']=='ordinary':raise ValidationError('Core note needs a specific importance category')
    return deepcopy(value)


def mode(row):
    return 'quiet' if row.get('no_proactive') else row.get('presentation',{}).get('mode','active')


def level(row):return row.get('retention',{}).get('level','L2')


def set_mode(store,scope,note_id,*,mode,expected_revision,reason='user_setting'):
    """Optional host management action, never needed for ordinary note intake."""
    if mode not in ('active','quiet','archived') or not isinstance(reason,str) or not 1<=len(reason)<=300:
        raise ValidationError('Invalid note presentation setting')
    with store._transaction(scope):
        store.assert_revision(scope,expected_revision)
        row=workflow.read(store,scope,note_id)
        if not row or row.get('kind')!='reflection' or row.get('status')!='active':raise RevisionConflict('Note is not active')
        _set(store,scope,row,mode,reason,datetime.now(timezone.utc).isoformat(),locked=True)
        return row


def _set(store,scope,row,new_mode,reason,now,*,locked=False):
    if mode(row)==new_mode and row.get('presentation',{}).get('locked',False)==locked:return False
    previous=mode(row);row['version']+=1;row['no_proactive']=False
    row['presentation']=dict(mode=new_mode,reason=reason,changed_at=_time(now,'now'),locked=locked)
    workflow.write(store,scope,row['id'],'reflection',row)
    key='note-policy:'+row['id']+':'+str(row['version'])
    workflow.write(store,scope,key,'note_policy',dict(id=key,status='applied',note_id=row['id'],version=row['version'],
        before=previous,after=new_mode,reason=reason,changed_at=row['presentation']['changed_at'],source_versions=deepcopy(row['source_versions'])))
    store._bump(scope,'note_presentation',row['id'],new_mode)
    return True


def maintain(store,scope,*,user_id,companion_id,now=None,limit=32,quiet_days=90,archive_days=365):
    """One restartable SQL page. Quieting never modifies text or its importance."""
    from .reflections import available
    from .note_importance import project
    if type(limit) is not int or not 1<=limit<=128 or type(quiet_days) is not int or type(archive_days) is not int or not 1<=quiet_days<archive_days<=36500:
        raise ValidationError('Invalid note maintenance policy')
    now=_time(now or datetime.now(timezone.utc).isoformat(),'now');instant=_instant(now)
    binding=[scope,user_id,companion_id,quiet_days,archive_days]
    key='note-maintenance:'+sha256(_dump(binding).encode()).hexdigest()[:24]
    with store._transaction(scope):
        last_used={}
        for usage in workflow.records(store,scope,'note_usage'):
            if usage.get('status')!='sent':continue
            for nid in usage['note_ids']:last_used[nid]=max(last_used.get(nid,''),usage['delivered_at'])
        cursor=workflow.read(store,scope,key)
        if cursor and cursor['status']=='complete' and (instant-_instant(cursor['completed_at'])).total_seconds()<86400:
            return dict(status='idle',calls=[],cursor=key)
        if not cursor or cursor['status']=='complete':
            upper=store._db.execute("SELECT max(id) FROM workflow_records WHERE scope_id=? AND kind='reflection'",(scope,)).fetchone()[0] or ''
            cursor=dict(id=key,kind='note_maintenance',status='running',after='',upper=upper,started_at=now,checked=0,changed=0,blocked=0,binding=binding)
        rows=store._db.execute("SELECT id,data FROM workflow_records WHERE scope_id=? AND kind='reflection' AND id>? AND id<=? ORDER BY id LIMIT ?",
            (scope,cursor['after'],cursor['upper'],limit)).fetchall()
        for rid,data in rows:
            row=json.loads(data);cursor['after']=rid;cursor['checked']+=1
            if row.get('user_id')!=user_id or row.get('author_id')!=companion_id or row.get('status')!='active':continue
            if not available(store,scope,row,proactive=False):cursor['blocked']+=1;continue
            priority=project(store,scope,row)
            if priority.get('protection_pending'):cursor['blocked']+=1;continue
            if level(priority)=='L3' or row.get('presentation',{}).get('locked') or row.get('no_proactive'):continue
            last=max(row['written_at'],last_used.get(row['id'],''))
            age=(instant-_instant(last)).total_seconds()/86400
            target='archived' if age>=archive_days else 'quiet' if age>=quiet_days else 'active'
            # Time/clock changes never make an already quiet old note proactive.
            if {'active':0,'quiet':1,'archived':2}[target]>{'active':0,'quiet':1,'archived':2}[mode(row)]:
                cursor['changed']+=int(_set(store,scope,row,target,'source_age',now))
        more=store._db.execute("SELECT 1 FROM workflow_records WHERE scope_id=? AND kind='reflection' AND id>? AND id<=? LIMIT 1",(scope,cursor['after'],cursor['upper'])).fetchone()
        if not more:cursor.update(status='complete',completed_at=now)
        workflow.write(store,scope,key,'note_maintenance',cursor)
        return dict(cursor,calls=[])


def record_sent(store,scope,result,*,turn_id,source_id,now):
    ids=result.get('selected_note_ids',[])
    if not ids:return
    key='note-usage:'+turn_id
    if workflow.read(store,scope,key):return
    workflow.write(store,scope,key,'note_usage',dict(id=key,status='sent',note_ids=list(ids),delivered_at=_time(now,'now'),
        source_versions={**result['material_dependencies']['source_versions'],source_id:1}))


def page(store,scope,*,user_id,companion_id,about_id=None,cursor=None,limit=32,char_budget=12000):
    """Management-only typed view, not generation permission or surfacing."""
    from .reflections import available,view
    from .note_importance import project
    if type(limit) is not int or not 1<=limit<=128 or type(char_budget) is not int or not 1000<=char_budget<=36000:
        raise ValidationError('Invalid note page budget')
    binding=[scope,user_id,companion_id,about_id]
    with store._lock:
        rev=store.revision(scope);after=''
        if cursor:
            try:c=json.loads(cursor)
            except (ValueError,TypeError):raise ValidationError('Invalid note cursor') from None
            if not isinstance(c,dict) or set(c)!={'binding','revision','after'} or c['binding']!=binding or not isinstance(c['after'],str):raise ValidationError('Note cursor belongs to another view')
            store.assert_revision(scope,c['revision']);after=c['after']
        rows=store._db.execute("SELECT id,data FROM workflow_records WHERE scope_id=? AND kind='reflection' AND id>? ORDER BY id LIMIT ?",(scope,after,limit)).fetchall()
        items=[];blocked=[];size=0
        for rid,data in rows:
            row=json.loads(data);after=rid
            if row.get('user_id')!=user_id or row.get('author_id')!=companion_id or about_id and row.get('about_id')!=about_id:continue
            live=available(store,scope,row,proactive=False);priority=project(store,scope,row)
            item=dict(id=rid,version=row.get('version'),status=row.get('status'),presentation=mode(row),memory_level=level(priority),current_for_use=live,importance_status=priority['importance_status'])
            if live:item.update(view(priority))
            amount=len(_dump(item))
            if size+amount>char_budget:blocked.append(rid);continue
            items.append(item);size+=amount
        more=bool(store._db.execute("SELECT 1 FROM workflow_records WHERE scope_id=? AND kind='reflection' AND id>? LIMIT 1",(scope,after)).fetchone())
        return dict(items=items,blocked_ids=blocked,next_cursor=_dump(dict(binding=binding,revision=rev,after=after)) if more else None,
            scanned=len(rows),complete=not more and not blocked,interpretation='management_not_generation_permission')


def candidates(store,scope,prepared):
    from . import reflections,recall_view,ephemeral,semantic_index,introductions
    from .retrieval import _tokens
    coverage=dict(status='not_requested',eligible=0,indexed=0,missing=0,offered=0,complete=False,
        semantic_status='not_requested',scope='unexposed_persistent_ai_notes')
    prepared['note_lookup_coverage']=coverage
    if not prepared.get('host_discovery') and not recall_view.requested(prepared['query']):return {},[]
    exposed={r['id'] for r in prepared.get('reflection_rows',[])}
    terms=_tokens(recall_view._FILLER.sub(' ',prepared['query']));rows={};lexical=[];semantic=[];matches={}
    q=prepared.get('query_vector');mid=prepared.get('embedding_model_id')
    if q is not None:
        try:q=semantic_index.vector(q);q=[v/math.hypot(*q) for v in q]
        except ValidationError:q=None;coverage['semantic_status']='backend_error'
    if coverage['semantic_status']!='backend_error':
        coverage['semantic_status']='ready' if q is not None and mid else ('backend_error' if prepared.get('diagnostics',{}).get('embedding_error') else 'disabled')
    for row in workflow.records(store,scope,'reflection'):
        if row.get('user_id')!=prepared['participants']['user_id'] or row.get('author_id')!=prepared['participants']['companion_id'] or row['id'] in exposed:continue
        if not reflections.available(store,scope,row,proactive=False):continue
        if (state:=prepared.get('temporary_session')) is not None:
            try:ephemeral.assert_reflections(state,row)
            except RevisionConflict:continue
            if row['id'] in state.get('suppressed_reflections',{}):continue
        nid=row['id'];rows[nid]=row;matches[nid]=sorted(terms&_tokens(row['text']))[:8]
        if matches[nid]:lexical.append((len(matches[nid]),row['written_at'],nid))
        if q is None or not mid:continue
        cache=semantic_index.note_embedding(store,scope,row,mid)
        if cache is None:continue
        try:v=semantic_index.vector(cache['vector'],len(q))
        except (ValidationError,KeyError):continue
        coverage['indexed']+=1;norm=math.hypot(*v);score=sum(a*(b/norm) for a,b in zip(q,v))
        # Ranking threshold only, never a calibrated truth/identity confidence.
        if score>0:semantic.append((score,row['written_at'],nid))
    lexical.sort(reverse=True);semantic.sort(reverse=True)
    scores={};methods={}
    for method,ranking in [('lexical',lexical),('vector',semantic)]:
        for rank,(_,_,nid) in enumerate(ranking,1):
            scores[nid]=scores.get(nid,0)+1/(60+rank);methods.setdefault(nid,[]).append(method)
    ranked=sorted(scores,key=lambda nid:(scores[nid],rows[nid]['written_at'],nid),reverse=True)[:6]
    coverage.update(status='candidates' if ranked else 'no_match',eligible=len(rows),missing=len(rows)-coverage['indexed'],offered=len(ranked),
        complete=coverage['semantic_status']=='ready' and len(rows)==coverage['indexed'] and len(scores)<=6)
    return {nid:rows[nid] for nid in ranked},[dict(id=nid,kind='ai_note',matched_query_terms=matches[nid],matched_by=methods[nid],requires_explicit_read=True,
        soft_restricted=mode(rows[nid])!='active',
        identity_required=sorted(introductions.required_people(prepared,[rows[nid]['about_id']]))) for nid in ranked]


def grant(store,scope,prepared,requests):
    from . import recall_view,introductions,reflections,ephemeral
    if not isinstance(requests,list) or not 1<=len(requests)<=6:raise ValidationError('Invalid note read list')
    chosen=[];seen=set()
    for r in requests:
        if (not isinstance(r,dict) or not {'note_id','request_quote'}<=set(r) or set(r)-{'note_id','request_quote','identity_refs'}
                or not isinstance(r['note_id'],str) or r['note_id'] in seen or r['note_id'] not in prepared.get('quiet_note_candidates',{})
                or not (isinstance(r['request_quote'],str) and r['request_quote'].strip() and prepared['query'].count(r['request_quote'])==1
                    if prepared.get('host_discovery') else recall_view.bound_request(prepared['query'],r['request_quote']))):raise ValidationError('Unbound note read')
        row=workflow.read(store,scope,r['note_id']);offered=prepared['quiet_note_candidates'][r['note_id']]
        if not row or row['version']!=offered['version'] or not reflections.available(store,scope,row,proactive=False):raise RevisionConflict('Note read changed')
        people=[row['about_id']]
        if prepared.get('host_discovery'):
            from .host_context import note_people
            people=note_people(store,scope,prepared,row)
        introductions.authorize(store,scope,prepared,people,r.get('identity_refs'))
        if (state:=prepared.get('temporary_session')) is not None:
            ephemeral.assert_reflections(state,row)
            if row['id'] in state.get('suppressed_reflections',{}):raise RevisionConflict('Note locally paused')
        chosen.append(row);seen.add(row['id'])
    restricted={row['id'] for row in chosen if mode(row)!='active'}
    value=dict(scope_id=scope,turn_id=prepared.get('turn_id'),query_sha256=sha256(prepared['query'].encode()).hexdigest(),
        requests=[dict(note_id=r['note_id'],version=prepared['quiet_note_candidates'][r['note_id']]['version'],request_quote=r['request_quote']) for r in requests if r['note_id'] in restricted]) if restricted else None
    if value:
        if prepared.get('host_discovery'):value['host_discovery']=True
        assert_grant(store,scope,value)
    return value,chosen


def assert_grant(store,scope,value):
    from . import reflections,recall_view
    if (not isinstance(value,dict) or set(value)-{'host_discovery'}!={'scope_id','turn_id','query_sha256','requests'} or
        'host_discovery' in value and value['host_discovery'] is not True or value['scope_id']!=scope
            or not isinstance(value['turn_id'],str) or not value['turn_id'] or not isinstance(value['query_sha256'],str) or len(value['query_sha256'])!=64
            or not isinstance(value['requests'],list) or not 1<=len(value['requests'])<=6):raise RevisionConflict('Invalid note read grant')
    versions={}
    for request in value['requests']:
        if (not isinstance(request,dict) or set(request)!={'note_id','version','request_quote'} or not isinstance(request['note_id'],str)
                or request['note_id'] in versions or type(request['version']) is not int or not isinstance(request['request_quote'],str)
                or not (request['request_quote'].strip() if value.get('host_discovery') else
                    recall_view.bound_request(request['request_quote'],request['request_quote']))):raise RevisionConflict('Invalid note read receipt')
        row=workflow.read(store,scope,request['note_id'])
        if not row or row.get('kind')!='reflection' or row.get('version')!=request['version'] or not reflections.available(store,scope,row,proactive=False):raise RevisionConflict('Granted note changed')
        versions[row['id']]=row['version']
    return versions


def admit(store,scope,prepared,requests):
    from .freshness import source_policy_digest,source_causal_fingerprints
    grant_value,rows=grant(store,scope,prepared,requests)
    from .note_importance import project
    rows=[project(store,scope,row,temporary=prepared.get('temporary_session')) for row in rows]
    # Explicitly selected notes get space first. Older exposed rows remain in
    # seen_reflections, preserving their full dependencies if displaced.
    selected=[];size=0
    for row in rows+[r for r in prepared.get('reflection_rows',[]) if r['id'] not in {n['id'] for n in rows}]:
        if len(selected)>=6 or size+len(row['text'])>5000:continue
        selected.append(row);size+=len(row['text'])
    if not {r['id'] for r in rows}<={r['id'] for r in selected}:raise ValidationError('Explicit notes exceed exposure budget')
    if grant_value:prepared['note_grant']=grant_value
    prepared['granted_note_rows']=deepcopy(rows);prepared['reflection_rows']=deepcopy(selected)
    for row in rows:
        roots={**row['source_versions'],**{sid:s['version'] for sid,s in row.get('importance_sources',{}).items() if not s.get('ephemeral')}}
        for sid,version in roots.items():
            if sid in prepared['source_versions'] and prepared['source_versions'][sid]!=version:raise RevisionConflict('Note ancestor changed')
            prepared['source_versions'][sid]=version
    prepared['source_policy_digest']=source_policy_digest(store,scope,prepared['source_versions'])
    prepared['source_causal_fingerprints'].update(source_causal_fingerprints(store,scope,prepared['source_versions']))
    return [r['id'] for r in rows]

"""Source-backed protection projections, separate from an AI note's content.

The head survives erasure of its latest priority proof. Missing proof makes
priority pending, never silently revives an older value or erases the note.
"""
from copy import deepcopy
from hashlib import sha256
from . import workflow
from .store import ValidationError,RevisionConflict,_dump,_time


def _head_id(nid):return 'note-importance-head:'+nid


def _view_source(store,scope,sid,temporary=None):
    from .recaps import generation_source
    if temporary is not None and sid.startswith('temporary-'):
        return next((s for s in temporary.get('sources',[]) if s['id']==sid and s.get('status')=='active'),None)
    return generation_source(store,scope,sid)


def _valid(store,scope,action,temporary=None):
    if not action or action.get('status')!='applied':return False
    source=_view_source(store,scope,action['proof_id'],temporary)
    return bool(source and source['role']=='user' and source['speaker_id']==action['user_id']
        and source['version']==action['proof_version'] and sha256(_dump(source).encode()).hexdigest()==action['proof_digest'])


def project(store,scope,row,*,temporary=None):
    result=deepcopy(row);nid=row['id'];head=workflow.read(store,scope,_head_id(nid))
    local=temporary.get('note_importance',{}).get(nid) if temporary is not None else None
    if local:
        head,action=local['head'],local['action']
    else:action=workflow.read(store,scope,head['action_id']) if head and head.get('status')=='active' else None
    if head and head.get('status')=='deleted':head=None
    receipt=dict(version=head['version'],action_id=head['action_id'],status='current' if _valid(store,scope,action,temporary) else 'needs_review') if head else dict(version=0,action_id=None,status='base')
    result['importance_receipt']=receipt
    result['importance_temporary']=bool(local)
    result['importance_status']=receipt['status']
    result['importance_sources']={}
    if receipt['status']=='current':
        result['retention']=deepcopy(action['retention'])
        source=_view_source(store,scope,action['proof_id'],temporary)
        result['importance_sources'][source['id']]=source
    elif receipt['status']=='needs_review':
        result['retention']=dict(level=None,category=None,reason='',source_ids=[])
        result['protection_pending']=True
    return result


def assert_receipts(store,scope,receipts):
    for nid,expected in receipts.items():
        row=workflow.read(store,scope,nid)
        if not row or row.get('kind')!='reflection' or row.get('status')=='deleted' or project(store,scope,row)['importance_receipt']!=expected:
            raise RevisionConflict('AI note importance changed')


def assert_temporary(state,receipts):
    for nid,expected in receipts.items():
        local=state.get('note_importance',{}).get(nid)
        current=dict(version=local['head']['version'],action_id=local['head']['action_id'],
            status='current' if _valid(None,None,local['action'],state) else 'needs_review') if local else (
                dict(version=0,action_id=None,status='base') if nid in state.get('notes',{}) else None)
        if current!=expected:
            raise RevisionConflict('Private AI note importance changed')


def proposals(store,scope,prepared,raw):
    from . import introductions
    from .person_links import correction_anchor
    from .note_memory import retention
    if not isinstance(raw,list) or len(raw)>4:return [],['invalid_retention_update_budget']
    offered={r['id']:r for r in prepared.get('seen_reflections',[])+prepared.get('reflection_rows',[])}
    source=prepared['source_views'].get(prepared.get('current_source_id'))
    if not source or source['role']!='user' or source['speaker_id']!=prepared['participants']['user_id']:
        return [],['retention_update_requires_current_user'] if raw else []
    result=[];issues=[];seen=set()
    for item in raw:
        try:
            if (not isinstance(item,dict) or not {'note_id','level','category','quote'}<=set(item) or set(item)-{'note_id','level','category','quote','identity_refs'}
                    or not isinstance(item['note_id'],str) or item['note_id'] not in offered or item['note_id'] in seen
                    or not isinstance(item['quote'],str) or not 3<=len(item['quote'])<=300 or not correction_anchor(source['text'],item['quote'])):
                raise ValidationError('Importance update needs an exposed note and direct current expression')
            row=offered[item['note_id']]
            introductions.authorize(store,scope,prepared,[row['about_id']],item.get('identity_refs'))
            value=retention(dict(level=item['level'],category=item['category'],reason=item['quote'],source_ids=[source['id']]),[source['id']])
            result.append(dict(note_id=row['id'],note_version=row['version'],expected=deepcopy(row.get('importance_receipt',dict(version=0,action_id=None,status='base'))),
                expected_temporary=row.get('importance_temporary',False),user_id=prepared['participants']['user_id'],companion_id=prepared['participants']['companion_id'],
                note_grant=deepcopy(prepared.get('note_grant')),
                proof_id=source['id'],proof_version=source['version'],proof_digest=sha256(_dump(source).encode()).hexdigest(),retention=value))
            seen.add(row['id'])
        except (ValidationError,TypeError,KeyError):issues.append('unbound_retention_update')
    return result,issues


def commit(store,scope,result,*,turn_id,now,temporary=None):
    """Host-sent transaction. Never rebind free response text to the new head."""
    from . import reflections
    from .note_memory import assert_grant
    operations=[]
    for i,proposal in enumerate(result.get('note_importance_proposals',[])):
        key=('temporary-' if temporary is not None else '')+'note-importance:'+turn_id+':'+str(i)
        existing=temporary.get('importance_operations',{}).get(key) if temporary is not None else workflow.read(store,scope,key)
        if existing:operations.append(existing);continue
        nid=proposal['note_id'];row=(temporary.get('notes',{}).get(nid) if temporary is not None else None) or workflow.read(store,scope,nid)
        try:
            grant=proposal.get('note_grant')
            if grant and grant['turn_id']!=turn_id:raise RevisionConflict('Importance grant belongs to another turn')
            granted=assert_grant(store,scope,grant) if grant else {}
            if not row or row.get('status')!='active' or row['version']!=proposal['note_version'] or not reflections.available(store,scope,row,proactive=granted.get(nid)!=row['version']):
                raise RevisionConflict('Importance target changed')
            current=project(store,scope,row,temporary=temporary)
            if current['importance_receipt']!=proposal['expected'] or current['importance_temporary']!=proposal['expected_temporary']:
                raise RevisionConflict('Importance head changed')
            action=dict(deepcopy(proposal),id=key,kind='note_importance',status='applied',written_at=_time(now,'now'),
                source_versions={**row['source_versions'],proposal['proof_id']:proposal['proof_version']},
                interpretation='retention_policy_not_fact_or_feeling_strength')
            if not _valid(store,scope,action,temporary):raise RevisionConflict('Importance proof changed')
            # Independent opaque head references only the content roots. A new
            # proof's erasure can remove this action without deleting the note.
            head=dict(id=_head_id(nid),kind='note_importance_head',status='active',note_id=nid,
                action_id=key,version=proposal['expected']['version']+1,source_versions=deepcopy(row['source_versions']))
            action['transition']=dict(before=deepcopy(proposal['expected']),after=dict(version=head['version'],action_id=key,status='current'))
            if temporary is not None:
                temporary.setdefault('note_importance',{})[nid]=dict(head=head,action=action)
            else:
                workflow.write(store,scope,key,'note_importance',action)
                workflow.write(store,scope,head['id'],'note_importance_head',head)
                store._bump(scope,'note_importance',nid,'applied')
        except (RevisionConflict,ValidationError) as exc:
            action=dict(deepcopy(proposal),id=key,kind='note_importance',status='stale',error_type=type(exc).__name__,written_at=_time(now,'now'),
                source_versions={proposal['proof_id']:proposal['proof_version']})
            if temporary is None:workflow.write(store,scope,key,'note_importance',action)
        if temporary is not None:temporary.setdefault('importance_operations',{})[key]=action
        operations.append(action)
    return operations


def inherit(store,scope,old,new):
    """Carry the current protection head, including pending proof, not old value."""
    head=workflow.read(store,scope,_head_id(old['id']))
    if head and head.get('status')=='active':
        copied=dict(deepcopy(head),id=_head_id(new['id']),note_id=new['id'],version=1,source_versions=deepcopy(new['source_versions']),inherited_from=head['id'])
        workflow.write(store,scope,copied['id'],'note_importance_head',copied)


def state(store,scope):
    rows=workflow.records(store,scope,'note_importance')
    return dict(applied=sum(r.get('status')=='applied' for r in rows),stale=sum(r.get('status')=='stale' for r in rows),
        meaning='priority_operations_not_fact_updates')

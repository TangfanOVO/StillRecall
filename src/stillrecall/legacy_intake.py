"""Bounded legacy quarantine and routing of already host-recorded originals.

Legacy prose is never a source or an extraction prompt. Linking a real original
does not certify the old summary; normal intake independently reads that source.
"""
from copy import deepcopy
from hashlib import sha256
import json
import time
from . import workflow,recaps
from .store import ValidationError,RevisionConflict,_string,_time,_dump

KINDS={'memory','profile','diary','joke','dream','creative'}


class HistoricalBoundaryError(ValidationError):
    """A rejected historical operation needs diagnosis, not an automatic retry."""


def _key(origin,old_id):return 'legacy:'+sha256(_dump([origin,old_id]).encode()).hexdigest()


def stage(store,scope,origin,items,*,expected_revision):
    """Stage one bounded page of caller-supplied fake/authorized legacy items."""
    _string(origin,'legacy origin')
    if len(origin)>200 or not isinstance(items,list) or not 1<=len(items)<=32 or len(_dump(items))>24000:
        raise ValidationError('Legacy page exceeds count or character budget')
    normalized=[];seen=set()
    for item in items:
        if not isinstance(item,dict) or set(item)-{'id','text','kind','written_at','author_hint'} or not {'id','text','kind'}<=set(item):
            raise ValidationError('Legacy items require id, text and kind; metadata is unverified')
        _string(item['id'],'legacy id');_string(item['text'],'legacy text')
        if len(item['id'])>300 or len(item['text'])>12000 or not isinstance(item['kind'],str) or item['kind'] not in KINDS or item['id'] in seen:
            raise ValidationError('Invalid or repeated legacy item')
        seen.add(item['id']);value=deepcopy(item)
        if value.get('written_at') is not None:value['written_at']=_time(value['written_at'],'legacy written_at')
        if value.get('author_hint') is not None:
            _string(value['author_hint'],'legacy author hint')
            if len(value['author_hint'])>300:raise ValidationError('Legacy author hint too long')
        normalized.append(value)
    with store._transaction(scope,expected_revision):
        result=[]
        for value in normalized:
            key=_key(origin,value['id']);digest=sha256(_dump(value).encode()).hexdigest();old=workflow.read(store,scope,key)
            if old:
                if old.get('status')=='deleted':raise RevisionConflict('Deleted legacy item cannot be reimported')
                if old.get('content_digest')!=digest:raise RevisionConflict('Legacy ID already has different content')
                result.append(dict(id=key,status=old['status'],replayed=True));continue
            row=dict(id=key,kind='legacy_entry',status='legacy_unverified',version=1,origin=origin,legacy_id=value['id'],
                content_digest=digest,original=value,imported_at=time.time(),source_versions={},claim_versions={},job_ids=[])
            workflow.write(store,scope,key,'legacy_entry',row)
            store._bump(scope,'stage_legacy',key,'legacy_unverified')
            result.append(dict(id=key,status=row['status'],replayed=False))
        return dict(items=result,revision=store.revision(scope),usable_as_fact=False)


def queue_originals(store,scope,entry_id,refs,*,user_id,companion_id,expected_revision):
    """Only host-recorded, fully readable user originals enter ordinary intake.

    Caller-supplied legacy roles/authors/quotes never create source envelopes.
    Existing jobs are reused, avoiding duplicate testimony or new event dates.
    """
    if not isinstance(refs,list) or not 1<=len(refs)<=8 or len(_dump(refs))>12000:
        raise ValidationError('Select at most eight bounded original references')
    with store._transaction(scope,expected_revision):
        store._entity(scope,user_id);store._entity(scope,companion_id)
        entry=workflow.read(store,scope,entry_id)
        if not entry or entry.get('kind')!='legacy_entry' or entry.get('status')=='deleted':raise ValidationError('Legacy item unavailable')
        if entry.get('user_id') is not None and (entry['user_id']!=user_id or entry['companion_id']!=companion_id):
            raise ValidationError('Legacy original route belongs to other participants')
        originals={}
        for ref in refs:
            if not isinstance(ref,dict) or set(ref)!={'source_id','quote'}:raise ValidationError('Original reference requires source ID and quote')
            _string(ref['source_id'],'original source ID')
            _string(ref['quote'],'original quote');source=store.get_source(scope,ref['source_id'])
            view=recaps.generation_source(store,scope,ref['source_id'])
            if (not source or not view or source.get('role')!='user' or source.get('speaker_id')!=user_id
                or source.get('domain')!='reality' or source.get('origin')!='message'
                or view.get('is_excerpt') or view['text']!=source['text'] or ref['quote'] not in view['text']):
                raise ValidationError('Original is unverified, restricted, wrong speaker/domain, or quote mismatched')
            if source['id'] in originals:raise ValidationError('Repeated original source')
            originals[source['id']]=source
        if sum(len(s['text']) for s in originals.values())>24000:raise ValidationError('Original page exceeds context budget')
        versions={sid:s['version'] for sid,s in originals.items()}
        jobs=workflow.records(store,scope,'job');job_ids=[]
        for sid,source in originals.items():
            matches=[j for j in jobs if sid in j.get('source_versions',{}) and j.get('status')!='deleted']
            if any(j.get('user_id')!=user_id or j.get('companion_id')!=companion_id for j in matches):
                raise ValidationError('Original already belongs to other conversation participants')
            if matches:
                if any(j['source_versions'][sid]!=source['version'] for j in matches):raise RevisionConflict('Original job version changed')
                job_ids.extend(j['id'] for j in matches);continue
            key='job:legacy-original:'+sha256(sid.encode()).hexdigest()
            if workflow.read(store,scope,key):raise RevisionConflict('Original job is tombstoned or inconsistent')
            job=dict(id=key,kind='job',status='pending',source_versions={sid:source['version']},intake_role='user',
                imported_original=True,attempts=0,user_id=user_id,companion_id=companion_id,created_at=time.time(),
                available_at=0,calls=[],published_ids=[],clarifications=[],calendar_timezone=source.get('calendar_timezone','UTC'))
            workflow.write(store,scope,key,'job',job);job_ids.append(key)
        bound=entry.get('source_versions',{})
        workflow.live_sources(store,scope,bound)
        if all(bound.get(sid)==version for sid,version in versions.items()) and set(job_ids)<=set(entry['job_ids']):
            return dict(id=entry_id,status=entry['status'],job_ids=job_ids,usable_as_fact=False,revision=store.revision(scope),replayed=True)
        entry.update(status='originals_queued',source_versions={**bound,**versions},
            job_ids=sorted(set(entry.get('job_ids',[])+job_ids)),version=entry['version']+1,user_id=user_id,companion_id=companion_id)
        workflow.write(store,scope,entry_id,'legacy_entry',entry)
        store._bump(scope,'queue_legacy_originals',entry_id,'originals_queued')
        return dict(id=entry_id,status='originals_queued',job_ids=job_ids,usable_as_fact=False,revision=store.revision(scope))


def page(store,scope,*,after='',limit=20):
    if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=32:raise ValidationError('Invalid legacy page')
    with store._lock:
        store._scope(scope)
        rows=[json.loads(r[0]) for r in store._db.execute(
            "SELECT data FROM workflow_records WHERE scope_id=? AND kind='legacy_entry' AND id>? ORDER BY id LIMIT ?",(scope,after,limit+1))]
        more=len(rows)>limit;rows=rows[:limit];result=[]
        for row in rows:
            if row['status']=='deleted':result.append(dict(id=row['id'],status='deleted'));continue
            jobs=[workflow.read(store,scope,key) for key in row['job_ids']]
            item=dict(row,usable_as_fact=False,verification='legacy_unverified',
                job_statuses={j['id']:j['status'] for j in jobs if j})
            try:workflow.live_sources(store,scope,row['source_versions'])
            except RevisionConflict:item['linked_originals_status']='changed'
            else:item['linked_originals_status']='linked' if row['source_versions'] else 'missing'
            from .legacy_evidence import summary
            item['new_evidence']=summary(store,scope,row)
            result.append(item)
        return dict(items=result,next_after=rows[-1]['id'] if more and rows else None,more=more,revision=store.revision(scope))


def delete(store,scope,entry_id,*,expected_revision):
    with store._transaction(scope,expected_revision):
        entry=workflow.read(store,scope,entry_id)
        if not entry or entry.get('kind')!='legacy_entry':raise ValidationError('Legacy item unavailable')
        if entry['status']!='deleted':
            from .legacy_evidence import erase
            erase(store,scope,entry_id)
            workflow.write(store,scope,entry_id,'legacy_entry',dict(id=entry_id,kind='legacy_entry',status='deleted'))
            store._bump(scope,'delete_legacy',entry_id,'deleted')
        return dict(id=entry_id,status='deleted',revision=store.revision(scope))


def state(store,scope):
    counts={}
    for r in workflow.records(store,scope,'legacy_entry'):counts[r['status']]=counts.get(r['status'],0)+1
    from .legacy_evidence import queue
    return dict(counts=counts,usable_as_fact=False,originals_pipeline='ordinary_intake',automatic_promotion=False,
        new_evidence_pipeline='post_intake_independent_fragment_review',new_evidence_audit=queue('','').coverage(store,scope))


def assert_originals(store,scope,sources):
    for sid,source in sources.items():
        if source.get('migration_original'):
            from .archive_boundary import original_view
            view=original_view(store,scope,source)
        else:view=recaps.generation_source(store,scope,sid)
        if not view or view.get('is_excerpt') or view['text']!=source['text'] or view['version']!=source['version']:
            raise RevisionConflict('Imported original changed or became restricted')


def refresh_jobs(store,scope,jobs):
    """Caller owns transaction. Restricted history waits without model polling."""
    for job in jobs:
        if not job.get('imported_original') or job['status'] not in {'pending','blocked_context'}:continue
        try:assert_originals(store,scope,workflow.live_sources(store,scope,job['source_versions']))
        except RevisionConflict:status='blocked_context'
        else:status='pending'
        if status!=job['status']:
            job.update(status=status,blocked_reason='historical_original_restricted' if status=='blocked_context' else None)
            workflow.write(store,scope,job['id'],'job',job)


def validate_historical_plan(data,source_ids=None):
    # Past evidence can add historical records. It cannot pose as today's
    # reaffirmation, settle an active dispute or overwrite a current identity.
    if (any(value for key,value in data.items() if key not in {'schema_version','candidates','decisions','issues','mentions','routine_claims','source_recall'})
        or any(d.get('relation') not in {'new','duplicate','defer'} for d in data.get('decisions',[]) if isinstance(d,dict))
        or any(m.get('mode') not in {'new','reference','unresolved'} for m in data.get('mentions',[]) if isinstance(m,dict))):
        raise HistoricalBoundaryError('Historical-only intake cannot revise, reaffirm or resolve current records')
    if source_ids is not None:
        for candidate in data.get('candidates',[]):
            refs=candidate.get('source_refs',[]) if isinstance(candidate,dict) else []
            if not refs or any(not isinstance(r,dict) or r.get('source_id') not in source_ids for r in refs):
                raise HistoricalBoundaryError('Historical candidate must cite only its offered original inputs')
        if any(isinstance(m,dict) and m.get('source_id') not in source_ids for m in data.get('mentions',[])):
            raise HistoricalBoundaryError('Historical identity mentions must belong to historical inputs')

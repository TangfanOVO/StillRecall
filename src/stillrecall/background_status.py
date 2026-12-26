"""Persist stage outcomes without confusing an empty page with finished work.

This observer never retries a model or releases a lease. Existing queues own
recovery. All projections are scope-local metadata, with no conversation text.
"""
import time
from hashlib import sha256
from uuid import uuid4
from . import workflow

KINDS={'intake':'job','reply_quality':'reply_quality','correction_search':'correction_search','reflection_review':'reflection_correction',
    'note_maintenance':'note_maintenance','recap':'recap','qualifier_backfill':'qualifier_task',
    'identity_scope_audit':'identity_scope_audit','qualifier_dependency_audit':'qualifier_audit',
    'preference_topics':'preference_topic_audit','embedding':'embedding_task','legacy_evidence':'legacy_evidence_audit','retrieval_bridges':'retrieval_bridge_audit'}
SCANS={'correction_search':'correction-search-scan','qualifier_backfill':'qualifier-backfill-scan',
    'identity_scope_audit':'identity-scope-audit-scan','qualifier_dependency_audit':'qualifier-audit-scan',
    'preference_topics':'preference-topic-audit-scan','legacy_evidence':'legacy-evidence-audit-scan','retrieval_bridges':'retrieval-bridge-audit-scan'}
FAILURES={'error','failed','partial','stale','blocked','exhausted'}
DONE={'completed','complete','ready','reviewed','released','kept','indexed','obsolete','deleted','cancelled','retired','classified','located',
      'false_positive','checked_clean','not_sampled','context_changed','special_access_not_extractable'}


def retry(store,scope,*,stage,task_id,expected_attempts,reason):
    """Trusted administrator requeues one exhausted technical task; no calls.

    Keep its ID, completed groups, receipts and past calls. Recheck before
    requeueing and let the original executor recheck again before dispatch.
    """
    from .store import ValidationError,RevisionConflict
    if stage not in KINDS or not isinstance(reason,str) or not reason.strip():
        raise ValidationError('Named task and administrator reason required')
    with store._transaction(scope):
        row=workflow.read(store,scope,task_id)
        if not row or row.get('kind',KINDS[stage])!=KINDS[stage]:raise ValidationError('Task stage mismatch')
        incomplete=stage=='recap' and row.get('status')=='ready' and any(
            row.get('coverage',{}).get(sid,{}).get('processed') is not True for sid in row.get('fingerprints',{}))
        if row.get('status') not in {'error','failed','exhausted'} and not incomplete:
            raise ValidationError('Only a technical failure may be explicitly retried')
        if type(expected_attempts) is not int or row.get('attempts',0)!=expected_attempts:
            raise RevisionConflict('Task attempt ledger changed')
        if row.get('reason_code') in {'needs_evidence','review_not_approved','special_access_not_extractable'}:
            raise ValidationError('Semantic or permission holds are not technical retries')
        from .assistant_intake import sources
        sources(store,scope,row.get('source_versions',{}))
        source_credits={}
        if stage=='recap':
            from .recaps import _failure_counts
            counts=_failure_counts(workflow.records(store,scope,'recap'))
            for sid,d in row.get('fingerprints',{}).items():
                if row.get('coverage',{}).get(sid,{}).get('processed') is not True:
                    source_credits[sid]=dict(digest=d,attempts=max(0,counts.get((sid,d),0)-row.get('attempts',0)))
        row.setdefault('retry_history',[]).append(dict(source_credits=source_credits,attempts=row.get('attempts',0),
            status=row['status'],error_type=row.get('error_type'),at=time.time(),reason=reason,
            retained_call_count=len(row.get('calls',[]))))
        status='pending' if stage in {'intake','reflection_review'} else 'ready' if incomplete else 'error' if stage in {'embedding','reply_quality','recap','note_maintenance'} else 'queued'
        row.update(status=status,attempts=0,available_at=0,next_attempt_at=0,retryable=True)
        row.pop('lease_until',None)
        workflow.write(store,scope,task_id,KINDS[stage],row)
        store._bump(scope,'administrator_retry',task_id,'queued')
        return dict(task_id=task_id,status=status,model_calls=0,preserved_results=True)


def problem(result):
    result=result or {};status=result.get('status')
    return result.get('error_type') or ('StageResult:'+status if status in FAILURES else
        'StageItemsPending' if result.get('system_pending') else None)


def run(store,scope,name,action,*,clock=None):
    """One existing stage invocation, with durable start/finish and no retry."""
    if name not in KINDS:raise ValueError('Unknown background stage')
    clock=clock or time.time
    key='worker-stage:'+name;attempt=uuid4().hex;now=clock()
    with store._transaction(scope):
        previous=workflow.read(store,scope,key) or {}
        record=dict(id=key,kind='worker_stage',stage=name,attempt_id=attempt,status='running',started_at=now,
            attempts=previous.get('attempts',0)+1,consecutive_errors=previous.get('consecutive_errors',0),
            last_success_at=previous.get('last_success_at'),last_error_type=previous.get('last_error_type'))
        workflow.write(store,scope,key,'worker_stage',record)
    result=None;error=None
    try:
        result=action()
        return result
    except Exception as exc:
        error=type(exc).__name__
        raise
    finally:
        status='error' if error else (result or {}).get('status','unknown')
        with store._transaction(scope):
            live=workflow.read(store,scope,key)
            # A slower overlapping worker cannot overwrite a newer receipt.
            if live and live.get('attempt_id')==attempt:
                issue=error or problem(result);failed=bool(issue);finished=clock()
                current_queue=queue(store,scope,name,now=finished)
                record.update(status=status,finished_at=finished,last_error_type=issue,
                    queue_fingerprint=current_queue['fingerprint'],
                    unchanged_since=previous.get('unchanged_since',now) if previous.get('queue_fingerprint')==current_queue['fingerprint'] else finished,
                    consecutive_errors=record['consecutive_errors']+1 if failed else 0)
                if not failed and (status in DONE or status=='idle'):record['last_success_at']=record['finished_at']
                workflow.write(store,scope,key,'worker_stage',record)


def queue(store,scope,name,*,now):
    rows=workflow.records(store,scope,KINDS[name]);counts={}
    totals=dict(ready=0,retry_wait=0,running=0,expired_leases=0,needs_evidence=0,errors=0,excluded=0,blocked=0,unclassified=0)
    for row in rows:
        status=row.get('status','unknown');counts[status]=counts.get(status,0)+1
        if status in {'pending','queued'}:
            totals['retry_wait' if row.get('available_at',row.get('next_attempt_at',0))>now else 'ready']+=1
        elif status=='running':
            totals['running']+=1
            if type(row.get('lease_until')) in (int,float) and row['lease_until']<=now:totals['expired_leases']+=1
        elif status=='error' and name in {'embedding','reply_quality'} and row.get('attempts',3)<3:
            totals['retry_wait' if row.get('next_attempt_at',0)>now else 'ready']+=1
        elif status in {'error','failed','exhausted'}:totals['errors']+=1
        elif status in {'waiting','needs_clarification','needs_context','blocked_context','suspected','needs_review','unresolved'}:totals['needs_evidence']+=1
        elif status in {'blocked','oversized'}:totals['blocked']+=1
        elif status=='excluded':totals['excluded']+=1
        elif status not in DONE:totals['unclassified']+=1
    scan=workflow.read(store,scope,SCANS[name]) if name in SCANS else None
    scan_current=(bool(scan and scan.get('status')=='completed' and scan.get('complete_revision')==store.revision(scope)
        and (scan.get('next_transition') is None or scan['next_transition']>now)) if name in SCANS else None)
    # Recap, note aging and embeddings discover their own inputs at run time.
    # Their task ledgers alone cannot prove global absence of work.
    coverage='registered_tasks_only' if name in {'recap','note_maintenance','embedding'} else 'current_scan' if name in SCANS else 'registered_queue'
    fields=('id','status','attempts','digest','context_cursor','published_ids','note_version')
    fingerprint=sha256(workflow._dump([[{k:r.get(k) for k in fields} for r in rows],
        {k:scan.get(k) for k in ('status','cursor','visited','complete_revision')} if scan else None]).encode()).hexdigest()
    return dict(counts=counts,**totals,scan_current=scan_current,coverage=coverage,fingerprint=fingerprint,
        scan={k:scan.get(k) for k in ('status','cursor','visited','complete_revision')} if scan else None)


def state(store,scope,*,now=None):
    now=time.time() if now is None else now
    config=workflow.read(store,scope,'worker-configuration');configured=set((config or {}).get('stages',[]))
    result={}
    for name in KINDS:
        row=workflow.read(store,scope,'worker-stage:'+name);q=queue(store,scope,name,now=now)
        status=(row or {}).get('status')
        no_progress=bool(row and q['ready'] and q['fingerprint']==row.get('queue_fingerprint') and now-row.get('unchanged_since',now)>=900)
        inspection=bool(row and status=='running' and now-row['started_at']>=900) or no_progress
        if q['expired_leases'] or inspection:health='inspection_needed'
        elif q['errors'] or status in FAILURES or (row or {}).get('last_error_type'):health='error'
        elif q['blocked']:health='blocked'
        elif q['running'] or status=='running':health='running'
        elif q['ready']:health='queued'
        elif q['retry_wait']:health='retry_wait'
        elif q['needs_evidence']:health='needs_evidence'
        elif q['unclassified']:health='unknown'
        elif q['scan_current'] is False:health='scan_pending'
        elif status=='idle':health='no_work_this_pass'
        elif status in DONE:health='pass_completed'
        elif status in {'deferred','waiting'}:health='deferred'
        else:health='not_observed'
        result[name]=dict(configured=name in configured if config else None,health=health,queue=q,
            last_attempt=row,inspection_needed=inspection or bool(q['expired_leases']),unchanged_ready_queue=no_progress)
    return dict(stages=result,coverage='local_background_worker',automatic_model_calls=0,
        attention_stages=[name for name,r in result.items() if r['health'] in {'error','inspection_needed','blocked'}])

"""Durable synthetic turn journal and a small, restartable background queue.

No model runs on import/startup. The host explicitly starts the worker. Model
calls happen outside SQLite transactions; foreground and background share a
priority lane only for one call, never for the entire memory pipeline.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re
import threading
import time

from .store import ValidationError, RevisionConflict, _dump, _time, _calendar_timezone, _calendar_date


def read(store, scope, key):
    with store._lock:
        store._scope(scope)
        row = store._db.execute('SELECT data FROM workflow_records WHERE scope_id=? AND id=?', (scope, key)).fetchone()
        return json.loads(row[0]) if row else None



def read_fields(store, scope, key, fields):
    """Internal point projection with the same existence/JSON semantics as read.

    No kind/status predicate: an invalid modern receipt must still shadow its
    legacy counterpart. Non-object or duplicate-key records use the original
    decoder; SQLite otherwise picks the first key where json.loads picks last.
    """
    fields=tuple(fields)
    if len(fields)<2:raise ValueError('Projection requires multiple JSON paths')
    return _read_fields(store,scope,key,fields)


_STORED_FIELD_READ=read_fields


from .read_phase import json_memo as _field_memo

@_field_memo
def _read_fields(store,scope,key,fields,*,table='workflow_records'):
    # Fixed internal tables only; the source adapter adds its compatibility
    # fields before entering this pure JSON memo.
    if table not in {'workflow_records','sources'}:raise ValueError('Unknown projection table')
    paths=tuple('$.'+field for field in fields)
    columns=','.join(['json_extract(data,'+','.join('?' for _ in fields)+')']+
                     ['json_type(data,?)' for _ in fields])
    with store._lock:
        store._scope(scope)
        row=store._db.execute("""WITH record AS MATERIALIZED (
            SELECT data,CASE WHEN json_valid(data) THEN
                CASE WHEN json_type(data)='object' THEN
                    (SELECT count(*)=count(DISTINCT key) FROM json_each(data))
                ELSE 0 END ELSE 0 END AS project
            FROM """+table+""" WHERE scope_id=? AND id=?)
            SELECT project,CASE WHEN project THEN json_array("""+columns+
            ") ELSE data END FROM record",(scope,key,*paths,*paths)).fetchone()
        if row is None:return None
        if not row[0]:
            if table=='sources':
                from .store import _decode_record
                return _decode_record(table,row[1])
            return json.loads(row[1])
        value=json.loads(row[1])
        result={field:value[0][i] for i,field in enumerate(fields) if value[i+1] is not None}
        if table=='sources' and result.get('status')!='deleted':result.setdefault('origin','message')
        return result


def write(store, scope, key, kind, record):
    """Caller owns transaction/lock. Text-bearing records bind every input source."""
    store._db.execute('INSERT OR REPLACE INTO workflow_records VALUES (?,?,?,?)',
                      (scope, key, kind, _dump(record)))
    from .provenance import index_record
    index_record(store,scope,key,kind,record)


from .read_phase import json_memo as _phase_memo

@_phase_memo
def records(store, scope, kind):
    with store._lock:
        store._scope(scope)
        return [json.loads(r[0]) for r in store._db.execute(
            'SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY rowid', (scope, kind))]


_STORED_RECORDS = records
_STORED_READ = read


@_phase_memo
def working_jobs(store,scope):
    """Ordinary work plus completed clarifications whose evidence can change.

    Explicitly routed completed answers are added by the caller. No status,
    lease, scheduling order or permission decision is changed here.
    """
    with store._lock:
        store._scope(scope)
        return [json.loads(r[0]) for r in store._db.execute(
            "SELECT data FROM workflow_records WHERE scope_id=? AND kind='job' AND "
            "(coalesce(json_extract(data,'$.status'),'') NOT IN ('completed','deleted') "
            "OR json_array_length(data,'$.resolved_clarifications')>0) ORDER BY rowid",(scope,))]


@_phase_memo
def records_in_states(store,scope,kind,states):
    """Database-side exact status selection; callers still validate contents."""
    with store._lock:
        store._scope(scope)
        if not states:return []
        marks=','.join('?' for _ in states)
        return [json.loads(r[0]) for r in store._db.execute(
            f"SELECT data FROM workflow_records WHERE scope_id=? AND kind=? AND "
            f"json_extract(data,'$.status') IN ({marks}) ORDER BY rowid",(scope,kind,*states))]


def unqueued_assistant_entries(store,scope):
    """Existing sent-entry backfill, bounded before decoding historical rows."""
    with store._lock:
        store._scope(scope)
        return [json.loads(r[0]) for r in store._db.execute(
            "SELECT e.data FROM workflow_records e WHERE e.scope_id=? AND e.kind='assistant_entry' "
            "AND json_extract(e.data,'$.status')='sent' AND NOT EXISTS "
            "(SELECT 1 FROM workflow_records j WHERE j.scope_id=e.scope_id "
            "AND j.id='job:assistant:'||json_extract(e.data,'$.turn_id')) ORDER BY e.rowid LIMIT 16",(scope,))]


def clarification_question(job, question):
    parts=[job['id'],question['question'],sorted((r['source_id'],r['quote']) for r in question['source_refs'])]
    if question.get('person_partition_target'):parts.append(question['person_partition_target'])
    signature = _dump(parts)
    return {**deepcopy(question),'id':'clarification:'+sha256(signature.encode()).hexdigest()[:24]}


def clarification_catalog(store, scope, user_id, companion_id, query):
    """Bounded original contexts for routing answers, not facts or new consent."""
    from .recaps import generation_source
    from .retrieval import _tokens
    rows=[]; tokens=_tokens(query)
    for job in records(store,scope,'job'):
        if (job['status'] not in {'needs_clarification','needs_review','pending','running','error'}
                or job.get('user_id')!=user_id or job.get('companion_id')!=companion_id):continue
        for raw in job.get('clarifications',[]):
            q=clarification_question(job,raw); originals={};safe=True
            for ref in q['source_refs']:
                if q.get('person_partition_target'):
                    # The disputed attribution cannot re-enter ordinary context
                    # through a question. Keep a routable opaque task, respecting
                    # source privacy, while background review reads its proof.
                    from . import source_views,introductions
                    source=store.get_source(scope,ref['source_id'])
                    if not source or source.get('status')!='active':safe=False;break
                    permitted=source_views.for_claim({'source_refs':[ref]},{source['id']:source},
                        restricted_claims=introductions._restricted(store,scope))
                    if not permitted['complete']:safe=False;break
                    originals[source['id']]=source_payload(source)|{'text':''}
                    continue
                view=generation_source(store,scope,ref['source_id'])
                if view is None or ref['quote'] not in view['text']:
                    safe=False;break
                originals[view['id']]=source_payload(view)
            if safe:
                row={'id':q['id'],'question':q['question'],'originals':list(originals.values())}
                if q.get('person_partition_target'):
                    row.update(person_partition_target=deepcopy(q['person_partition_target']),disputed_context_withheld=True)
                overlap=len(tokens & _tokens(' '.join(s['text'] for s in row['originals'])))
                rows.append((-overlap,-job['created_at'],row))
    rows.sort(key=lambda r:(r[0],r[1],r[2]['id']))
    chosen=[];size=0
    for _,_,row in rows:
        amount=len(_dump(row))
        if len(chosen)<8 and size+amount<=6000:
            chosen.append(row);size+=amount
    return chosen,{'eligible':len(rows),'shown':len(chosen),'omitted':len(rows)-len(chosen)}


def route_clarification_answer(store,scope,job_id,question_ids):
    """Caller holds transaction. A separate record survives an intake race.

    This only schedules consideration; it cannot close a question. An answer
    already classified by the worker may be revisited once with its target.
    """
    if not question_ids:return
    job=read(store,scope,job_id)
    if not job or job['status']=='deleted':raise RevisionConflict('Answer job unavailable')
    available={clarification_question(j,q)['id'] for j in records(store,scope,'job')
               if j['status']!='deleted' and j.get('user_id')==job['user_id']
               and j.get('companion_id')==job['companion_id'] for q in j.get('clarifications',[])}
    targets=sorted(set(question_ids)&available)
    if not targets:return
    key='clarification-answer:'+job_id
    previous=read(store,scope,key)
    if previous and previous['status']=='deleted':raise RevisionConflict('Answer route erased')
    write(store,scope,key,'clarification_answer',dict(id=key,status='pending',job_id=job_id,
        question_ids=targets,source_versions=deepcopy(job['source_versions'])))


def validate_envelope(envelope,turn_id,user_id):
    if (not isinstance(turn_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', turn_id)
            or not isinstance(envelope, dict)
            or set(envelope) != {'message_id','speaker_id','role','text','occurred_at','domain'}
            or envelope['message_id'] != turn_id or envelope['speaker_id'] != user_id
            or envelope['role'] != 'user' or envelope['domain'] != 'reality'
            or not isinstance(envelope['text'], str) or not 1 <= len(envelope['text'].strip()) <= 2000):
        raise ValidationError('Use a bounded host-attributed fictional user turn')
    _time(envelope['occurred_at'], 'occurred_at')


def receive(store, scope, envelope, *, turn_id, expected_revision, user_id, companion_id,calendar_timezone='UTC',_within_transaction=False,source_context=None,session_id=None):
    validate_envelope(envelope,turn_id,user_id)
    from .source_policy import context
    source_context=context(source_context)
    if session_id is not None and (not isinstance(session_id,str) or not 1<=len(session_id)<=128):
        raise ValidationError('Trusted host session ID required')
    _calendar_timezone(calendar_timezone)
    key, sid = 'job:' + turn_id, 'intake-source:' + turn_id
    from contextlib import nullcontext
    if _within_transaction and not store._db.in_transaction:raise ValidationError('Host transaction required')
    with nullcontext() if _within_transaction else store._transaction(scope):
        old = read(store, scope, key)
        if old:
            if old.get('user_id')!=user_id or old.get('companion_id')!=companion_id:
                raise ValidationError('Turn belongs to different conversation participants')
            source = store._record('sources', scope, sid)
            if not source or source.get('envelope') != envelope or old['status'] == 'deleted':
                raise ValidationError('Turn ID belongs to different or deleted input')
            if source.get('calendar_timezone','UTC')!=calendar_timezone or old.get('calendar_timezone','UTC')!=calendar_timezone:
                raise ValidationError('A stored turn cannot change its calendar timezone')
            if {k:source.get(k) for k in source_context}!=source_context or ('channel' in source and not source_context):
                raise ValidationError('A stored turn cannot change its source context')
            if source.get('session_id')!=session_id:
                # Old sources predate session metadata. Only the original
                # durable host binding can authorize resuming that same turn;
                # do not rewrite the source or infer a session from a caller.
                host=read(store,scope,'host:'+turn_id) or {}
                legacy_bound=('session_id' not in source and session_id is not None
                    and host.get('kind')=='host_turn' and host.get('status')=='active'
                    and host.get('storage')=='persist' and host.get('session_id')==session_id
                    and host.get('user_id')==user_id and host.get('companion_id')==companion_id
                    and host.get('envelope')==envelope
                    and host.get('source_versions')=={sid:source['version']})
                if not legacy_bound:raise ValidationError('A stored turn cannot change its host session')
            return old
        store.assert_revision(scope, expected_revision)
        store._entity(scope, user_id)
        store._entity(scope, companion_id)
        if store._record('sources', scope, sid):
            raise ValidationError('Source ID already used by another workflow')
        source = dict(id=sid, source_id=sid, message_id=turn_id, scope_id=scope, speaker_id=user_id, role='user',
                      text=envelope['text'], occurred_at=_time(envelope['occurred_at'], 'occurred_at'),
                      domain='reality', origin='message', version=1, status='active', envelope=deepcopy(envelope),calendar_timezone=calendar_timezone)
        source.update(source_context)
        if session_id is not None:source['session_id']=session_id
        store._db.execute('INSERT INTO sources VALUES (?,?,?)', (scope, sid, _dump(source)))
        job = dict(id=key, kind='job', status='pending', source_versions={sid:1},
                   attempts=0, user_id=user_id, companion_id=companion_id, created_at=time.time(),
                   available_at=0, calls=[], published_ids=[], clarifications=[],calendar_timezone=calendar_timezone)
        write(store, scope, key, 'job', job)
        store._bump(scope, 'journal_and_queue', turn_id, 'pending')
        return job


def live_sources(store, scope, versions):
    result = {}
    for sid, version in versions.items():
        source = store.get_source(scope, sid)
        if not source or source.get('status') != 'active' or source['version'] != version:
            raise RevisionConflict('Source changed or was erased')
        result[sid] = source
    return result


def context_source_versions(store, scope, versions):
    """Validate this input snapshot. New receipts mark these as direct edges.

    Historical predecessors stay on their own records and are not copied into
    this request. Current-proof version conflicts are checked at merge sites.
    """
    live_sources(store,scope,versions)
    return dict(versions)


def source_payload(source):
    result = {k:source[k] for k in ('id','source_id','speaker_id','role','text','occurred_at','domain','version','origin')}
    result.update({k:deepcopy(source[k]) for k in ('status','spans','is_excerpt','original_length','calendar_timezone','corrected_spans','attention_spans','channel','scene','index_allowed','recap_allowed','session_id') if k in source})
    return result


def _calendar_proofs(value,refs,sources,precision):
    """Locate the whole calendar token in the source, not a clipped quote."""
    from . import source_views
    from .retrieval import _CALENDAR,_calendar_fields
    result={}
    for ref in refs:
        source=sources.get(ref['source_id'])
        if not source:continue
        try:locations=source_views._locate(ref,source,source_views._parts(source))
        except ValueError:continue
        for left,right,(offset,_,text) in locations:
            matches=re.finditer(re.escape(value),text) if precision=='instant' else _CALENDAR.finditer(text)
            for match in matches:
                a,b=match.span()
                if not left<=offset+a<offset+b<=right:continue
                if a and text[a-1].isdigit() or b<len(text) and text[b].isdigit():continue
                if precision=='instant':valid=not re.match(r'(?:\.\d|:\d|[+-]\d)',text[b:])
                elif precision=='month':valid=match.group()==value
                else:
                    year,month,day=_calendar_fields(match)
                    valid=bool(year and month and day and f'{year:04}-{month:02}-{day:02}'==value)
                    # An explicit clock/offset cannot be dropped in favour of
                    # a date interpreted in a different source calendar.
                    if re.match(r'(?:[Tt]|\s+\d{1,2}:)',text[b:]):valid=False
                if valid:result[ref['source_id']]=source
    return result


def date_boundary(value,refs,sources):
    """Only sources actually quoting this date provide its calendar context."""
    proofs=_calendar_proofs(value,refs,sources,'date')
    if not proofs:raise ValidationError('Calendar boundary lacks a quoted date source')
    zones={s.get('calendar_timezone','UTC') for s in proofs.values()}
    if len(zones)!=1:raise ValidationError('Calendar boundary has conflicting source timezones')
    zone=next(iter(zones))
    return dict(date=value,calendar_timezone=zone,instant=_calendar_date(value,zone),
        source_versions={sid:s['version'] for sid,s in proofs.items()})


def time_boundary(value,refs,sources):
    """Explicit timestamp offsets outrank the source's date-only calendar."""
    if isinstance(value,str) and len(value)==10:return date_boundary(value,refs,sources)
    instant=_time(value,'time boundary')
    proofs=_calendar_proofs(value,refs,sources,'instant')
    if not proofs:raise ValidationError('Time boundary lacks a literal source')
    return dict(text=value,precision='instant',instant=instant,
        source_versions={sid:s['version'] for sid,s in proofs.items()})


def month_boundaries(quote,refs,sources):
    """Expand an explicit year/month anchor, preserving its month precision."""
    from .retrieval import _CALENDAR,_calendar_fields
    match=_CALENDAR.fullmatch(quote) if isinstance(quote,str) else None
    if not match:raise ValidationError('Correction period requires one explicit year and month')
    year,month,day=_calendar_fields(match)
    if year is None or month is None or day is not None:
        raise ValidationError('Correction month requires its own explicit year')
    proofs=_calendar_proofs(quote,refs,sources,'month')
    if not proofs:raise ValidationError('Correction month lacks its whole quoted calendar anchor')
    zones={s.get('calendar_timezone','UTC') for s in proofs.values()}
    if len(zones)!=1:raise ValidationError('Correction month has conflicting source timezones')
    from datetime import date
    try:first=date(year,month,1).isoformat();last=date(year+(month==12),month%12+1,1).isoformat()
    except ValueError as exc:raise ValidationError('Invalid correction month') from exc
    zone=next(iter(zones))
    return {key:dict(date=value,precision='month',period_quote=quote,calendar_timezone=zone,
        instant=_calendar_date(value,zone),source_versions={sid:s['version'] for sid,s in proofs.items()})
        for key,value in (('start',first),('end',last))}


def recent_sources(store, scope, user_id, limit=8):
    rows = [j for j in records(store, scope, 'job') if j.get('user_id') == user_id and j['status'] != 'deleted'][-limit:]
    return [s for j in rows for s in live_sources(store, scope, j['source_versions']).values()]


def hold(store, scope, claim_ids, source_id, expected_revision):
    """Quarantine a model-proposed correction; never silently publish its replacement."""
    with store._transaction(scope, expected_revision):
        _hold(store,scope,claim_ids,source_id)


def _hold(store,scope,claim_ids,source_id,*,quotes=None,allow_historical=False,track_impact=True):
    """Transaction-owned primitive shared by claim and relation corrections."""
    source = store._record('sources', scope, source_id)
    if not source or source.get('status') != 'active' or source['role'] != 'user' or source['domain']!='reality':
        raise ValidationError('Correction needs a live host user source')
    from .claim_corrections import record_hold
    receipts=[]
    for cid in claim_ids:
        claim = store._required_claim(scope, cid)
        from .historical_corrections import is_target
        if claim['status'] != 'published' and not (allow_historical and is_target(store,scope,claim)):
            raise RevisionConflict('Correction target changed')
        receipts.append(record_hold(store,scope,claim,source,(quotes or {}).get(cid)))
        store._db.execute('INSERT OR IGNORE INTO recall_holds VALUES (?,?,?)', (scope, cid, source_id))
    if claim_ids:
        if track_impact:
            from .correction_impact import register
            register(store,scope,source,claim_ids=claim_ids)
        store._bump(scope, 'immediate_recall_hold', source_id, 'pending_review')
    return receipts


def holds(store, scope):
    with store._lock:
        from .claim_corrections import effective_holds
        return effective_holds(store,scope)


def state(store, scope):
    from .call_accounting import state as call_state
    from .background_status import state as worker_state
    from .legacy_intake import state as legacy_state
    from .claim_corrections import state as correction_state
    from .correction_search import queue as correction_queue
    from .semantic_index import state as embedding_state
    from .qualifier_backfill import coverage as qualifier_coverage
    from .qualifier_audit import coverage as audit_coverage
    from .identity_scope import coverage as identity_coverage
    from .context_topics import queue as topic_queue
    from .reflections import state as reflection_state
    from .note_importance import state as importance_state
    from .temporal_revisions import state as temporal_state
    from .knowledge_history import state as knowledge_state
    from .person_links import pending_holds
    from .person_splits import heads as split_heads,pending_holds as split_pending_holds,progress as split_progress
    split_roots=split_heads(store,scope)
    jobs = records(store, scope, 'job')
    counts = {}
    for job in jobs:
        counts[job['status']] = counts.get(job['status'], 0) + 1
    bridge_tasks=records(store,scope,'retrieval_bridge_audit');bridge_counts={}
    for task in bridge_tasks:
        bridge_counts[task['status']]=bridge_counts.get(task['status'],0)+1
    return {'counts':counts, 'call_accounting':call_state(store,scope), 'worker_stages':worker_state(store,scope), 'legacy_intake':legacy_state(store,scope), 'jobs':[{k:j.get(k) for k in
            ('id','status','intake_role','blocked_reason','attempts','published_ids','clarifications','error_type','batch_id')} for j in jobs[-20:]],
            'background_model_calls':sum(len(b.get('calls', [])) for kind in ('batch','qualifier_batch','qualifier_audit_batch','identity_scope_audit_batch','preference_topic_audit_batch','reflection_review_batch','correction_search_batch','legacy_evidence_audit_batch','retrieval_bridge_audit_batch') for b in records(store, scope, kind)),
            'qualifier_backfill':qualifier_coverage(store,scope),
            'qualifier_dependency_audit':audit_coverage(store,scope),
            'identity_scope_audit':identity_coverage(store,scope),
            'preference_topics':topic_queue('').coverage(store,scope),
            'ai_understanding':reflection_state(store,scope),
            'note_importance':importance_state(store,scope),
            'semantic_index':embedding_state(store,scope),
            'background_call_count_complete':not any(b.get('calls_complete') is False or b['status'] in {'running','deleted','abandoned'}
                                                      for kind in ('batch','qualifier_batch','qualifier_audit_batch','identity_scope_audit_batch','preference_topic_audit_batch','reflection_review_batch','correction_search_batch','legacy_evidence_audit_batch','retrieval_bridge_audit_batch') for b in records(store, scope, kind)),
            'clarification_answer_routes':[{k:r.get(k) for k in ('id','status','job_id','question_ids','waiting_on_job_ids')}
                for r in records(store,scope,'clarification_answer')[-20:]],
            'held_claim_ids':sorted({cid for cid, _ in holds(store, scope)}),
            'claim_corrections':correction_state(store,scope),
            'temporal_revisions':temporal_state(store,scope),
            'knowledge_history':knowledge_state(store,scope),
            'correction_search':correction_queue().coverage(store,scope),
            'correction_impact':[{k:r.get(k) for k in ('id','status','seed_claim_ids','reviewed_candidates','uncertain_ids','unopened_ids','search_coverage','search_complete')}
                for r in records(store,scope,'correction_impact')[-20:] if r.get('status')!='deleted'],
            'person_link_holds':pending_holds(store,scope),
            'retrieval_bridge_maintenance':{'scan':read(store,scope,'retrieval-bridge-audit-scan'),
                'counts':bridge_counts,
                'tasks':[{k:r.get(k) for k in ('id','status','target_id','attempts','reason_code')} for r in bridge_tasks[-20:]]},
            'source_reextractions':[{k:r.get(k) for k in ('id','status','deleted_claim_id','replacement_id','needs_fact_review')}
                for r in records(store,scope,'source_reextraction') if r.get('status')!='deleted'],
            'person_role_recoveries':[{k:r.get(k) for k in ('id','status','base_id','entity_id','replacement_id')}
                for r in records(store,scope,'person_role_recovery')],
            'qualifier_reviews':[{k:r.get(k) for k in ('id','status','claim_id','field','version')}
                for r in records(store,scope,'qualifier_review')],
            'person_splits':[dict(entity_id=eid,revision_id=h['revision_id'],targets=h['targets'],
                holds=[{k:r[k] for k in ('id','version','status')} for r in split_pending_holds(store,scope,eid)],
                **split_progress(store,scope,eid))
                for eid,h in split_roots.items()]}


FOREGROUND_LIMIT=2
FOREGROUND_TASKS={'turn_policy','recall_intent','foreground_reply','foreground_continue','reply_review'}


class CallBudgetExceeded(ValidationError):
    pass


def foreground_budget(calls):
    used=sum(c.get('task') in FOREGROUND_TASKS for c in calls)
    return dict(limit=FOREGROUND_LIMIT,used=used,remaining=max(0,FOREGROUND_LIMIT-used),
        includes_policy=True,embedding_calls_separate=True)


def call(model, task, prompt, payload, calls, *, response_observer=None):
    """One call, no hidden repair/reviewer loop. Failures count too."""
    if task in FOREGROUND_TASKS and not foreground_budget(calls)['remaining']:
        raise CallBudgetExceeded('Foreground call budget exhausted before provider invocation')
    started = time.monotonic()
    metric = {'task':task, 'input_chars':len(prompt) + len(_dump(payload)), 'status':'started'}
    from .call_accounting import TrackedCalls,usage
    tracked=isinstance(calls,TrackedCalls)
    if tracked:calls.begin(metric,getattr(model,'model_id',None))
    calls.append(metric)
    try:
        previous_usage=getattr(model,'last_usage',None)
        try:model.last_usage=None;previous_usage=None
        except (AttributeError,TypeError):pass
        metric['provider_invoked']=True
        from .read_phase import clear,suspended
        clear()
        with suspended():raw = model.generate(prompt, _dump({'task':task, **payload}))
        if response_observer is not None:response_observer(raw)
        current_usage=getattr(model,'last_usage',None)
        metric.update(status='returned', provider_returned=True, output_chars=len(raw),
            usage=usage(current_usage) if previous_usage is None or current_usage is not previous_usage else None)
        from .intake import _unique, _constant
        # Strip one whole JSON presentation fence, never repair JSON content or
        # search surrounding prose for a convenient-looking object.
        fenced = re.fullmatch(r'\s*```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n```\s*', raw)
        if fenced:
            raw = fenced.group(1)
            metric['normalizations'] = ['json_fence']
        data = json.loads(raw, object_pairs_hook=_unique, parse_constant=_constant)
        if not isinstance(data, dict):
            raise ValidationError('Expected a JSON object')
        return data
    except Exception as exc:
        metric.update(status='failed', error_type=type(exc).__name__)
        raise
    finally:
        metric['elapsed_seconds'] = round(time.monotonic() - started, 4)
        if tracked:
            try:calls.finish(metric)
            except Exception as exc:
                # The start receipt remains uncertain. Accounting failure must
                # not conceal a completed call or trigger a duplicate request.
                metric['accounting_error']=type(exc).__name__


class ModelLane:
    """Foreground wins at call boundaries. A running inference cannot be preempted.

    ponytail: one local model lane; separate provider capacity can replace it if
    waiting behind one in-flight background call becomes material in live tests.
    """
    def __init__(self):
        self.condition = threading.Condition()
        self.active = False
        self.foreground_waiters = 0
        self.host_busy = 0

    def foreground(self):
        """Host owns reply generation; reserve priority without calling a model."""
        from contextlib import contextmanager
        @contextmanager
        def reservation():
            with self.condition:self.host_busy += 1
            try:yield
            finally:
                with self.condition:
                    self.host_busy -= 1
                    self.condition.notify_all()
        return reservation()

    def wrap(self, model, background=False, cancelled=None):
        lane = self
        class Provider:
            model_id = model.model_id
            last_usage = None
            def generate(self, system, user):
                with lane.condition:
                    if not background:
                        lane.foreground_waiters += 1
                    try:
                        while lane.active or (background and (lane.foreground_waiters or lane.host_busy)):
                            if cancelled and cancelled():raise RuntimeError('BackgroundStoppedBeforeCall')
                            lane.condition.wait(.1 if cancelled else None)
                        if cancelled and cancelled():raise RuntimeError('BackgroundStoppedBeforeCall')
                        lane.active = True
                    finally:
                        if not background:
                            lane.foreground_waiters -= 1
                try:
                    result = model.generate(system, user)
                    self.last_usage = deepcopy(getattr(model, 'last_usage', None))
                    return result
                finally:
                    with lane.condition:
                        lane.active = False
                        lane.condition.notify_all()
        return Provider()


class BackgroundWorker:
    def __init__(self, store, scope, model_factory, *, quiet_seconds=3, embedder_factory=None, recap_participants=None, recap_idle_seconds=600, recap_pending_threshold=32, include_sources=False, quality_factory=None, quality_reviewer_factory=None, can_continue=None):
        self.store, self.scope, self.model_factory = store, scope, model_factory
        self.quiet_seconds = quiet_seconds
        self.embedder_factory = embedder_factory
        self.recap_participants = recap_participants
        self.recap_idle_seconds=recap_idle_seconds
        self.recap_pending_threshold=recap_pending_threshold
        self.last_index = 0
        self.indexing = {'calls':0, 'indexed':0, 'error_type':None}
        self.stage_errors = {}
        self.include_sources=include_sources
        self.quality_factory,self.quality_reviewer_factory=quality_factory,quality_reviewer_factory
        self.can_continue=can_continue or (lambda:True)
        self.last_turn = time.monotonic()
        self.stop_event = threading.Event()
        self.thread = None

    def wake(self):
        self.last_turn = time.monotonic()

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name='synthetic-memory-worker')
        self.thread.start()

    def _loop(self):
        while not self.stop_event.wait(.5):
            if time.monotonic() - self.last_turn < self.quiet_seconds:
                continue
            try:
                self.cycle()
            except Exception as exc:
                # Queue receipts carry model/validation errors; storage failures
                # leave the lease for recovery, never delete accepted raw input.
                self.stage_errors['_worker']=type(exc).__name__
                self.stop_event.wait(1)

    def cycle(self):
        """One bounded opportunity per stage, even while new intake continues."""
        from .batching import run_once
        from .qualifier_backfill import run_once as backfill_once
        from .qualifier_audit import run_once as audit_once
        from .identity_scope import run_once as identity_once
        from .recaps import run_once as recap_once
        from .context_topics import run_once as topics_once
        from .bridge_backfill import run_once as bridges_once
        stages=[('intake',lambda:run_once(self.store,self.scope,self.model_factory))]
        if self.quality_factory:
            from .post_quality import run_once as quality_once
            stages.append(('reply_quality',lambda:quality_once(self.store,self.scope,self.quality_factory,
                reviewer_factory=self.quality_reviewer_factory)))
        if self.recap_participants:
            from .legacy_evidence import run_once as legacy_evidence_once
            stages.append(('legacy_evidence',lambda:legacy_evidence_once(self.store,self.scope,self.model_factory,
                user_id=self.recap_participants[0],companion_id=self.recap_participants[1])))
        from .correction_search import run_once as correction_once
        stages.append(('correction_search',lambda:correction_once(self.store,self.scope,self.model_factory)))
        from .reflections import run_once as reflection_once
        stages.append(('reflection_review',lambda:reflection_once(self.store,self.scope,self.model_factory)))
        if self.recap_participants:
            from .note_memory import maintain as maintain_notes
            stages.append(('note_maintenance',lambda:maintain_notes(self.store,self.scope,
                user_id=self.recap_participants[0],companion_id=self.recap_participants[1])))
            stages.append(('recap',lambda:recap_once(self.store,self.scope,self.model_factory,
                user_id=self.recap_participants[0],companion_id=self.recap_participants[1],force=False,
                idle_seconds=max(0,time.monotonic()-self.last_turn),idle_threshold=self.recap_idle_seconds,
                pending_threshold=self.recap_pending_threshold)))
        stages.append(('qualifier_backfill',lambda:backfill_once(self.store,self.scope,self.model_factory)))
        stages.append(('identity_scope_audit',lambda:identity_once(self.store,self.scope,self.model_factory)))
        stages.append(('qualifier_dependency_audit',lambda:audit_once(self.store,self.scope,self.model_factory)))
        if self.recap_participants:
            stages.append(('preference_topics',lambda:topics_once(self.store,self.scope,self.model_factory,
                user_id=self.recap_participants[0])))
            stages.append(('retrieval_bridges',lambda:bridges_once(self.store,self.scope,self.model_factory,
                user_id=self.recap_participants[0])))
        from . import background_status
        with self.store._transaction(self.scope):
            write(self.store,self.scope,'worker-configuration','worker_configuration',
                dict(stages=[name for name,_ in stages]+(['embedding'] if self.embedder_factory else [])))
        self.stage_errors.pop('_worker',None)
        for name,run in stages:
            if self.stop_event.is_set() or not self.can_continue():break
            try:
                result=background_status.run(self.store,self.scope,name,run)
                status=(result or {}).get('status')
                problem=background_status.problem(result)
                if status in background_status.FAILURES or problem:self.stage_errors[name]=problem or 'StageResult:'+status
                else:self.stage_errors.pop(name,None)
            except Exception as exc:self.stage_errors[name]=type(exc).__name__
        if not self.stop_event.is_set() and self.can_continue() and self.embedder_factory and time.monotonic()-self.last_index>=30:
            self.last_index=time.monotonic();self.index_once()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
        return not self.thread or not self.thread.is_alive()

    def index_once(self):
        """One shared fact/note batch; retries and receipts survive restart."""
        if not self.embedder_factory:
            return
        try:
            from .semantic_index import run_once
            from . import background_status
            result=background_status.run(self.store,self.scope,'embedding',lambda:run_once(self.store,self.scope,self.embedder_factory,include_sources=self.include_sources))
            self._refresh_indexing()
            return result
        except Exception as exc:
            self.indexing['error_type'] = type(exc).__name__
            self._refresh_indexing()

    def _refresh_indexing(self):
        """Compatibility summaries project the latest stage, never a late result."""
        from .semantic_index import state
        with self.store._transaction(self.scope):
            stage=read(self.store,self.scope,'worker-stage:embedding')
            if not stage:return
            totals=state(self.store,self.scope)
            self.indexing.update(calls=totals['method_calls_started'],indexed=totals['indexed'],error_type=stage.get('last_error_type'))
            write(self.store,self.scope,'embedding-runner','embedding_runner',dict(status=stage['status'],
                error_type=self.indexing['error_type'],attempt_id=stage['attempt_id']))

"""Host-sent AI utterances enter the ordinary queue, never impersonate the user.

Qualification of a generated source is separate from source-text projection:
new claims extracted from that text must not make the source prove itself.
"""
from contextvars import ContextVar
from contextlib import contextmanager
import json
import time

from . import workflow, read_phase
from .store import RevisionConflict, ValidationError, _dump

_checking=ContextVar('generated_source_validation',default=None)


@read_phase.shared_memo
def _pending_sources(store,scope):
    return frozenset(sid for row in workflow.records(store,scope,'commitment_pending')
                     if row.get('status')=='pending' for sid in row.get('source_versions',{}))


def _ordinary_context(store,scope,*,_stored_inputs=False):
    from . import person_splits,qualifiers,causal_links,commitments,ephemeral,identity_lifecycle,reflections
    if (person_splits._proof_roots.get() or person_splits._proof_assignments.get()
        or qualifiers._checking.get() or causal_links._view_stack.get()
        or (commitments._evidence_read.get() and not _stored_inputs)
        or identity_lifecycle._checking.get() or reflections._visiting.get()
        or ephemeral.private_state(store,scope) is not None):return False
    # No source is being recursively checked: its intersection with any
    # pending directory is empty. This skips data, not a permission decision.
    checking_ids=checking_source_ids(store,scope)
    return not (checking_ids and checking_ids & _pending_sources(store,scope))


@read_phase.shared_memo
def _proof_deadline(store,scope):
    """Earliest clock boundary, including guards surviving erased cards."""
    from .store import _instant
    from .host_memory import _INPUT_TIMES
    now=time.time();future=[]
    # Read store-owned data here: public projection callbacks may write while a
    # transaction is capturing history. Deadline inspection must remain read-only.
    from .selection_inputs import metadata_claims
    for row in metadata_claims(store,scope):
        future.extend(_instant(row[k]).timestamp() for k in _INPUT_TIMES if row.get(k) and _instant(row[k]).timestamp()>now)
    from .source_retention import restriction_metadata
    for _,raw,kind,_ in restriction_metadata(store,scope):
        for row in json.loads(kind if kind in ('true','false') else raw) if kind is not None else []:
            future.extend(_instant(row[k]).timestamp() for k in _INPUT_TIMES if row.get(k) and _instant(row[k]).timestamp()>now)
    for row in workflow.records(store,scope,'identity_revision'):
        future.extend(_instant(row[k]).timestamp() for k in ('valid_from','valid_to','observed_at')
                      if row.get(k) and _instant(row[k]).timestamp()>now)
    return min(future,default=None)


@contextmanager
def selection(store,scope):
    """Extend only completed ordinary proofs across one eligibility traversal."""
    if _checking.get() is not None or not read_phase.active() or not _ordinary_context(store,scope):
        yield;return
    deadline=_proof_deadline(store,scope)
    if deadline is not None and time.time()>=deadline:
        read_phase.clear();deadline=_proof_deadline(store,scope)
    state=dict(visiting=set(),cache={},deferred=0,special=0,shared=True,
               stamp=(id(store),scope,store._db.total_changes,read_phase.epoch()),deadline=deadline)
    token=_checking.set(state)
    try:yield
    finally:_checking.reset(token)


def _key(store,scope,sid):return (id(store),scope,sid)


def reference_supported(store,scope,source):
    """A sent reply or sealed imported reply may refer to an existing person.

    This proves the utterance's attribution, not any identity asserted by it.
    Callers still allow reference only and require their normal name proofs.
    """
    if not source or source.get('role')!='assistant':return False
    if source.get('migration_original'):
        from .archive_boundary import original_view
        try:return bool(original_view(store,scope,source))
        except (ValidationError,RevisionConflict,KeyError,TypeError):return False
    from .provenance import event
    return source.get('delivery_stage')=='written_to_socket' and event(store,scope,source)


def checking(store,scope,source_ids):
    state=_checking.get()
    if not state:return False
    found=any(_key(store,scope,sid) in state['visiting'] for sid in source_ids)
    if found:state['deferred']+=1
    return found


def checking_source_ids(store,scope):
    state=_checking.get()
    return {sid for owner,room,sid in state['visiting'] if owner==id(store) and room==scope} if state else set()


def supported(store,scope,source):
    from .provenance import historical
    if source and source.get('provenance') is not None:
        return historical(store,scope,source) is True
    return _legacy_supported(store,scope,source)


def _legacy_supported(store,scope,source):
    """Validate source provenance without interpreting its extracted children.

    Memoization is confined to this synchronous validation, never to the next
    turn, clock tick, policy change or store. In-progress descendants fail shut.
    """
    if not source or source.get('status')!='active':return False
    material=source.get('material_dependencies')
    if source.get('role')!='assistant':return True
    if material is None and source.get('delivery_stage')!='written_to_socket':return True
    state=_checking.get();token=None
    if state is None:
        state={'visiting':set(),'cache':{},'deferred':0};token=_checking.set(state)
    key=_key(store,scope,source['id'])
    shared=state.get('shared',False)
    ordinary=not shared or read_phase.active() and _ordinary_context(store,scope)
    if shared:
        if not ordinary:state['special']+=1
        stamp=(id(store),scope,store._db.total_changes,read_phase.epoch())
        expired=state['deadline'] is not None and time.time()>=state['deadline']
        if expired:read_phase.clear();stamp=(id(store),scope,store._db.total_changes,read_phase.epoch())
        if state['stamp']!=stamp:
            state['cache'].clear();state['stamp']=stamp
            state['deadline']=_proof_deadline(store,scope) if read_phase.active() else None
        cache_key=(key,_dump(source))
    else:cache_key=key
    try:
        if shared and key in state['visiting']:
            state['deferred']+=1;return False
        if ordinary and cache_key in state['cache']:return state['cache'][cache_key]
        if checking(store,scope,[source['id']]):return False
        marker=state['deferred'];special=state.get('special',0);state['visiting'].add(key)
        stamp=(id(store),scope,store._db.total_changes,read_phase.epoch())
        try:
            from .freshness import assert_material_dependencies
            ancestors=workflow.live_sources(store,scope,source.get('source_versions',{}))
            if 'host_material_receipts' in source:
                from .host_memory import assert_sources
                from .commitments import utterance_history
                history=utterance_history(store,scope,source)
                assert_sources(store,scope,source.get('host_source_fingerprints',{}),_commitment_history=history)
                for receipt in source['host_material_receipts']:
                    assert_material_dependencies(store,scope,{'material_dependencies':receipt},allow_quiet=False,
                                                 _commitment_history=history)
                result=all(supported(store,scope,p) for p in ancestors.values())
            elif material is None:
                from .recaps import _legacy_source_live
                result=all(supported(store,scope,p) for p in ancestors.values()) and _legacy_source_live(
                    store,scope,source,exclude_derived=True)
            else:
                assert_material_dependencies(store,scope,{'material_dependencies':material},allow_quiet=False)
                result=True
        except (ValidationError,RevisionConflict,KeyError,TypeError):result=False
        finally:state['visiting'].remove(key)
        # An unrelated descendant visited while its parent was being checked
        # can be temporarily unavailable. Do not cache that transient negative.
        if shared:
            if (ordinary and marker==state['deferred'] and special==state['special']
                and stamp==(id(store),scope,store._db.total_changes,read_phase.epoch())
                and (state['deadline'] is None or time.time()<state['deadline'])):state['cache'][cache_key]=result
        elif result or marker==state['deferred']:state['cache'][cache_key]=result
        return result
    finally:
        if token is not None:_checking.reset(token)


def enqueue(store,scope,entry):
    """Caller holds transaction; only an actual sent host receipt is accepted."""
    if entry.get('status')!='sent':return None
    sid=entry['source_id'];key='job:assistant:'+entry['turn_id']
    previous=workflow.read(store,scope,key)
    if previous:return previous
    source=store.get_source(scope,sid)
    if (not source or source.get('status')!='active' or source.get('role')!='assistant'
            or source.get('speaker_id')!=entry['companion_id'] or source.get('origin')!='message'
            or source.get('delivery_stage')!='written_to_socket'):
        raise ValidationError('AI intake requires an actual host-sent assistant source')
    job=dict(id=key,kind='job',status='pending',source_versions={sid:source['version']},
        attempts=0,user_id=entry['user_id'],companion_id=entry['companion_id'],created_at=time.time(),
        available_at=0,calls=[],published_ids=[],clarifications=[],intake_role='assistant',
        assistant_entry_id=entry['id'],calendar_timezone=source.get('calendar_timezone','UTC'))
    from .provenance import special
    if special(source):
        job.update(status='special_access_not_extractable',retryable=False,
                   blocked_reason='special_access_not_extractable')
    workflow.write(store,scope,key,'job',job)
    store._bump(scope,'queue_assistant_utterance',sid,job['status'])
    return job


def _user_view(source):
    # Fresh user input remains available for extraction/correction. Erasure
    # guards are different: they outlive the old card and apply to re-intake.
    from .raw_corrections import intake_view
    from .attention_policy import extraction_source
    source=extraction_source(source)
    corrected=intake_view(source)
    if corrected is not None:return corrected
    if not source.get('retired_restrictions'):return source
    from .source_views import for_source
    views=for_source(source)['sources']
    if not views:raise RevisionConflict('User source has no permitted extraction span')
    return views[0]


def sources(store,scope,versions):
    """Input preserves erasure guards; AI also validates its seen material."""
    result=workflow.live_sources(store,scope,versions)
    from . import recaps
    for sid,source in list(result.items()):
        if source.get('migration_original'):
            from .archive_boundary import original_view
            result[sid]=original_view(store,scope,source)
            continue
        if source.get('role')!='assistant':
            result[sid]=_user_view(source)
            continue
        view=recaps.generation_source(store,scope,source)
        if view is None:raise RevisionConflict('Assistant source is not current for extraction')
        # Projection keeps quote metadata only. Carry this host-owned receipt
        # explicitly so the intake role guard also covers projected AI text.
        if 'delivery_stage' in source:view['delivery_stage']=source['delivery_stage']
        result[sid]=view
    return result


def refresh(store,scope):
    """Bounded old-sent backfill; waiting sources consume no model calls."""
    created=0
    for entry in workflow.unqueued_assistant_entries(store,scope):
        if entry.get('status')!='sent' or workflow.read(store,scope,'job:assistant:'+entry['turn_id']):continue
        enqueue(store,scope,entry);created+=1
        if created==16:break
    for job in workflow.records_in_states(store,scope,'job',
            ('pending','source_unavailable','needs_clarification','needs_review','error')):
        guarded=any((store.get_source(scope,sid) or {}).get('retired_restrictions') for sid in job.get('source_versions',{}))
        if (job.get('intake_role')!='assistant' and not guarded
                or job['status'] not in {'pending','source_unavailable','needs_clarification','needs_review','error'}):continue
        try:sources(store,scope,job['source_versions'])
        except RevisionConflict:status='source_unavailable'
        else:status=job.get('source_resume_status','pending') if job['status']=='source_unavailable' else job['status']
        if job['status']!=status:
            if status=='source_unavailable':job['source_resume_status']=job['status']
            else:job.pop('source_resume_status',None)
            job.update(status=status,blocked_reason=('retired_source_restriction' if guarded else 'generated_source_not_current') if status=='source_unavailable' else None)
            workflow.write(store,scope,job['id'],'job',job)


def assert_views(store,scope,snapshot,*,reproject=False):
    # Recheck source provenance, not its just-created extraction children:
    # one independently pending qualifier must not erase another intake group.
    current=workflow.live_sources(store,scope,{sid:s['version'] for sid,s in snapshot.items()})
    for sid,view in snapshot.items():
        raw=current[sid]
        if '_commitment_review_target' in view:
            from .commitments import assert_original
            assert_original(store,scope,view)
            continue
        if raw.get('migration_original'):
            from .archive_boundary import original_view
            if original_view(store,scope,raw)!=view:raise RevisionConflict('Migration original changed')
            continue
        if raw.get('role')!='assistant':
            if _user_view(raw)!=view:raise RevisionConflict('Intake source changed')
            continue
        if not supported(store,scope,raw):raise RevisionConflict('Assistant extraction provenance changed')
        if any(raw[k]!=view[k] for k in ('speaker_id','role','domain','version')):
            raise RevisionConflict('Assistant attribution changed')
        spans=view.get('spans') or [dict(start=0,end=len(view['text']),text=view['text'])]
        if any(raw['text'][r['start']:r['end']]!=r['text'] for r in spans):
            raise RevisionConflict('Assistant original text changed')
    if reproject:
        ai={sid:s['version'] for sid,s in snapshot.items() if s['role']=='assistant' and '_commitment_review_target' not in s}
        if any(view!=snapshot[sid] for sid,view in sources(store,scope,ai).items()):
            raise RevisionConflict('Assistant extraction view changed')

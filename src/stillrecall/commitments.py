"""Version-bound commitments. Semantics use the existing batch review only.

An acceptance is not a result; a transport receipt is not an external action.
This module never calls a model, sends a message, or schedules a reminder.
"""
from copy import deepcopy
from hashlib import sha256
from zoneinfo import ZoneInfo
import json
from types import MappingProxyType

from . import workflow, read_phase
from .store import ValidationError, RevisionConflict, _dump, _instant, _time

MODES = {'message_delivery', 'external_action', 'unknown'}
CHECKS = {'formation', 'fulfillment_mode', 'fulfillment_window', 'result', 'cancellation', 'uncertainty', 'distinct_obligation', 'independent_formation'}


class ReviewPending(ValidationError):
    """A missing semantic/formation decision, not a provider or storage error."""


def validate_payload(p, refs, sources, *, formation=None):
    if p.get('state') not in {'open', 'fulfilled', 'cancelled', 'unknown'}:
        raise ValidationError('Invalid commitment state')
    if p.get('fulfillment_mode', 'unknown') not in MODES:
        raise ValidationError('Invalid fulfillment mode')
    if p['state'] != 'fulfilled' and 'completion_evidence' in p:
        raise ValidationError('Only fulfilled commitments may carry completion evidence')
    cited = {r['source_id'] for r in refs}
    window = p.get('fulfillment_window')
    if window is not None:
        if not isinstance(window, dict) or set(window) != {'not_before', 'due_before', 'timezone', 'source_refs'}:
            raise ValidationError('Invalid fulfillment window')
        try:
            ZoneInfo(window['timezone'])
        except (ValueError, TypeError, KeyError):
            raise ValidationError('Invalid fulfillment timezone') from None
        bounds = [window[k] for k in ('not_before', 'due_before')]
        if not any(bounds):raise ValidationError('Empty fulfillment window must be null')
        for value in bounds:
            if value is not None:
                if not isinstance(value, str) or 'T' not in value or not (value.endswith('Z') or '+' in value[10:] or '-' in value[10:]):
                    raise ValidationError('Fulfillment bounds require explicit timezone')
                _time(value, 'fulfillment boundary')
        if all(bounds) and _instant(bounds[0]) >= _instant(bounds[1]):
            raise ValidationError('Fulfillment window is reversed')
        wr = window['source_refs']
        if not isinstance(wr, list) or not 1 <= len(wr) <= 4:
            raise ValidationError('Fulfillment window requires original evidence')
        for r in wr:
            if (not isinstance(r, dict) or set(r) != {'source_id', 'quote'} or r['source_id'] not in cited
                    or not isinstance(r['quote'], str) or not r['quote']
                    or r['quote'] not in sources[r['source_id']]['text']
                    or not any(x['source_id'] == r['source_id'] and r['quote'] in x['quote'] for x in refs)
                    or sources[r['source_id']].get('calendar_timezone', 'UTC') != window['timezone']):
                raise ValidationError('Unbound fulfillment time or timezone')
    proofs = p.get('completion_evidence')
    if p['state'] == 'fulfilled':
        if not isinstance(proofs, list) or not 1 <= len(proofs) <= 4:
            raise ValidationError('Fulfilled commitment requires completion evidence')
        for proof in proofs:
            if not isinstance(proof, dict):raise ValidationError('Invalid completion evidence')
            kind = proof.get('kind')
            fields = {'source_id', 'kind', 'receipt_id'} if kind == 'host_delivery' else {'source_id', 'kind'}
            if (set(proof) != fields or kind not in {'user_confirmation', 'user_self_report', 'tool_result', 'host_delivery'}
                    or proof.get('source_id') not in cited):
                raise ValidationError('Invalid completion evidence')
            if kind == 'host_delivery' and (p.get('fulfillment_mode') != 'message_delivery'
                    or not isinstance(proof['receipt_id'], str) or not proof['receipt_id']):
                raise ValidationError('Host delivery only proves message-delivery commitments')

    validate_deadline(p,refs,sources,formation=formation)


def initial_formation(p, refs):
    if p['state']=='open':return refs
    if p['state']=='fulfilled':
        results={r['source_id'] for r in p.get('completion_evidence',[])}
        return [r for r in refs if r['source_id'] not in results]
    return []


def validate_deadline(p, refs, sources, *, formation=None):
    due=(p.get('fulfillment_window') or {}).get('due_before')
    if not due:return
    formation=initial_formation(p,refs) if formation is None else formation
    if not formation:raise ReviewPending('commitment_formation_unresolved')
    for r in formation:
        sid=r['source_id'];quote=r['quote'];source=sources.get(sid)
        if (not source or source.get('status','active')!='active' or quote not in source['text']
                or not any(x['source_id']==sid and quote in x['quote'] for x in refs)):
            raise ReviewPending('commitment_formation_unresolved')
    latest=max(_instant(sources[r['source_id']]['occurred_at']) for r in formation)
    if _instant(due)<=latest:
        raise ValidationError('Commitment deadline must be after its complete formation evidence')


def formation_refs(store, c, _seen=frozenset()):
    """Read host-owned ancestry; never trust a proposed candidate's revises."""
    if not c or c.get('kind')!='commitment' or c['id'] in _seen:return []
    current=store.get_claim(c['scope_id'],c['id'])
    if not current or current.get('payload')!=c.get('payload') or current.get('source_refs')!=c.get('source_refs'):return []
    row=workflow.read(store,c['scope_id'],_key(c['id']))
    if row and (row.get('shape')!=_shape(c) or any(not (source:=store._record('sources',c['scope_id'],sid))
            or source['status']!='active' or source['version']!=v for sid,v in row['source_versions'].items())):return []
    if row and 'formation_source_refs' in row:
        roots=row['formation_source_refs']
    elif c.get('revises'):
        transition=workflow.read(store,c['scope_id'],'commitment-transition:'+c['id'])
        if not transition or transition.get('status')!='applied' or transition.get('after_id')!=c['id']:return []
        old=store.get_claim(c['scope_id'],transition['before']['id'])
        if (not old or old.get('status')!='superseded' or old.get('superseded_by')!=c['id']
                or old['version']!=transition['before']['version']+1):return []
        roots=formation_refs(store,old,_seen|{c['id']})
    elif c['payload']['state']=='unknown':
        timeout=workflow.read(store,c['scope_id'],'commitment-timeout:'+c['id']+':'+str(c['version']))
        roots=(timeout['before']['source_refs'] if timeout and timeout.get('status')=='applied'
               and _shape(timeout['after'])==_shape(c) and timeout['before']['payload']['state']=='open' else [])
    else:roots=initial_formation(c['payload'],c['source_refs'])
    if any(not any(r['source_id']==x['source_id'] and r['quote'] in x['quote'] for x in c['source_refs']) for r in roots):return []
    return [{k:r[k] for k in ('source_id','quote')} for r in roots]


def _sent_proof(store, scope, p, proof, *, _input_only=False):
    """Validate the canonical utterance event, not its later display status.

    The actual body and transport receipt must match. Quotation permission is
    checked by the separate evidence projection before any output.
    """
    from .source_inputs import current
    inputs=current(store,scope,proof['source_id'])
    source = inputs['source'] if inputs is not None else store._record('sources', scope, proof['source_id'])
    if _input_only:
        from .workflow_inputs import delivery
        receipt=delivery(store,scope,proof['receipt_id'])
    else:receipt = workflow.read(store, scope, proof['receipt_id'])
    if (not source or source['status'] != 'active' or source['domain'] != 'reality'
            or source['role'] != 'assistant' or source['speaker_id'] != p['promiser_id']
            or not receipt or receipt.get('kind') != 'host_delivery' or receipt.get('status') != 'sent'
            or receipt.get('evidence') != 'host_transport_confirmation' or not receipt.get('journaled')
            or receipt.get('companion_id') != p['promiser_id'] or receipt.get('user_id') != p['recipient_id']
            or source['id'] != 'assistant-source:' + receipt.get('turn_id', '')
            or source['text'] != receipt.get('body') or source.get('version') != 1
            or source.get('occurred_at') != receipt.get('resolved_at')):
        raise ValidationError('Completion needs an actual matching host send receipt')
    window = p.get('fulfillment_window') or {}
    sent = _instant(receipt['resolved_at'])
    if (window.get('not_before') and sent < _instant(window['not_before'])
            or window.get('due_before') and sent >= _instant(window['due_before'])):
        raise ValidationError('Delivery falls outside the agreed fulfillment window')
    return receipt


def host_proof(store,scope,p,proof):
    receipt=_sent_proof(store,scope,p,proof)
    # _sent_proof verifies the actual utterance, role, body and agreed window.
    # Its display permission is checked separately by the evidence projection.
    # Seeing a subsequently quiet background cannot undo an actual delivery.
    return receipt


def required_checks(c):
    p = c['payload']; result = {'formation'}
    if p.get('fulfillment_mode', 'unknown') != 'unknown':result.add('fulfillment_mode')
    if p.get('fulfillment_window') is not None:result.add('fulfillment_window')
    state = p['state']
    if state == 'fulfilled':result.add('result')
    if state == 'cancelled':result.add('cancellation')
    if state == 'unknown':result.add('uncertainty')
    return result


def require_review(c, review):
    if (not review or review.get('decision') != 'approve'
            or not required_checks(c) <= set(review.get('commitment_checks', []))):
        raise ValidationError('Commitment semantic review incomplete')


def _key(cid):return 'commitment-review:' + cid


def _shape(c):
    return sha256(_dump({k:c.get(k) for k in ('payload', 'source_refs', 'basis', 'domain')}).encode()).hexdigest()


def certify(store, c, batch_id, checks, *, formation=None):
    if not store._db.in_transaction:raise ValidationError('Commitment certification requires transaction')
    row = dict(id=_key(c['id']), kind='commitment_review', status='reviewed', claim_id=c['id'],
        claim_version=c['version'], shape=_shape(c), batch_id=batch_id, checks=sorted(checks),
        source_versions={r['source_id']:store._record('sources',c['scope_id'],r['source_id'])['version'] for r in c['source_refs']})
    row['formation_source_refs']=deepcopy(initial_formation(c['payload'],c['source_refs']) if formation is None else formation)
    workflow.write(store,c['scope_id'],row['id'],row['kind'],row)


def certificate(store, c):
    row = workflow.read(store,c['scope_id'],_key(c['id']))
    if not row or row.get('status') != 'reviewed' or row.get('claim_version') != c['version'] or row.get('shape') != _shape(c):
        return None
    if any(not (s:=store._source_fields(c['scope_id'],sid,('status','version'))) or s['status']!='active' or s['version']!=v
           for sid,v in row['source_versions'].items()):return None
    return row


def _plain_json(value):
    if type(value) is dict:return all(type(k) is str and _plain_json(v) for k,v in value.items())
    if type(value) is list:return all(_plain_json(v) for v in value)
    return value is None or type(value) in (str,int,float,bool)


from .stored_inputs import native_json_methods as _native_proof_json


@read_phase.shared_memo
def _live_snapshot(store, scope, encoded, int_limit):
    # These are fixed storage/event checks, not disclosure or graph traversal.
    return _live_uncached(store,json.loads(encoded),_receipt_inputs=True)


def live(store, c):
    if c['kind'] != 'commitment':return True
    from . import assistant_intake, source_inputs, provenance
    from .store import MemoryStore, _DEFAULT_RECORD_READER, _DEFAULT_SOURCE_FIELDS, _DEFAULT_PURE_INPUT_READERS
    from .stored_inputs import native_decoders
    state=assistant_intake._checking.get()
    if (read_phase.active() and type(store) is MemoryStore and not store._db.in_transaction
            and native_decoders() and _native_proof_json() and not provenance._projecting_state.get()
            and (state is None or not state.get('visiting'))
            and assistant_intake._ordinary_context(store,c['scope_id'])
            and type(store)._record is _DEFAULT_RECORD_READER and '_record' not in store.__dict__
            and type(store)._source_fields is _DEFAULT_SOURCE_FIELDS and '_source_fields' not in store.__dict__
            and type(store)._scope is _DEFAULT_PURE_INPUT_READERS['_scope'] and '_scope' not in store.__dict__
            and workflow.read is workflow._STORED_READ and source_inputs.current is source_inputs._NATIVE_CURRENT
            and (certificate,host_proof,_sent_proof,_shape,_key) == _LIVE_READERS):
        try:encoded=_dump(c) if _plain_json(c) else None
        except (ValueError,TypeError,RecursionError):encoded=None
        if encoded is not None:
            import sys
            return _live_snapshot(store,c['scope_id'],encoded,sys.get_int_max_str_digits())
    return _live_uncached(store,c)


def _live_uncached(store, c, *, _receipt_inputs=False):
    if c['kind'] != 'commitment':return True
    p = c['payload']
    if p['state'] != 'fulfilled' and 'completion_evidence' in p:return False
    row = workflow.read(store,c['scope_id'],_key(c['id']))

    # 证书只读一次，结果给下面两处检查共用；调用顺序和失败位置不变。
    # 不跨判定、不跨句、不落库。
    checked=[]
    def reviewed():
        if not checked:checked.append(certificate(store,c))
        return checked[0]
    if row is not None and not reviewed():return False
    # Old cards have no classification authority. Ordinary legacy cards remain
    # readable; host-delivery evidence always needs the reviewed certificate.
    for proof in p.get('completion_evidence', []):
        if proof.get('kind') == 'host_delivery':
            if not reviewed():return False
            try:
                if _receipt_inputs:_sent_proof(store,c['scope_id'],p,proof,_input_only=True)
                else:host_proof(store,c['scope_id'],p,proof)
            except (ValueError, KeyError, TypeError):return False
    return True


_LIVE_READERS = (certificate,host_proof,_sent_proof,_shape,_key)


def validate_transition(store, old, new, mode):
    if old['kind'] != 'commitment':return
    if new.get('kind') != 'commitment':raise ValidationError('Commitment cannot change kind')
    p, q = old['payload'],new['payload']
    host = any(r.get('kind')=='host_delivery' for r in q.get('completion_evidence',[]))
    if host and (p.get('fulfillment_mode','unknown') != 'message_delivery' or not certificate(store,old)):
        raise ValidationError('Host completion requires a previously reviewed message-delivery commitment')
    if host and (q.get('fulfillment_mode') != p.get('fulfillment_mode') or q.get('fulfillment_window') != p.get('fulfillment_window')):
        raise ValidationError('Cannot change terms and complete by host delivery together')
    if mode == 'change':
        if any(p.get(k) != q.get(k) for k in ('promiser_id','recipient_id','content')):
            raise ValidationError('State update must concern the same commitment')
        if p.get('fulfillment_mode','unknown') != q.get('fulfillment_mode','unknown') or p.get('fulfillment_window') != q.get('fulfillment_window'):
            raise ValidationError('Commitment terms require a separate reviewed revision')
        if p['state'] not in {'open','unknown'} or q['state'] not in {'fulfilled','cancelled','unknown'} or p['state']==q['state']:
            raise ValidationError('Invalid commitment state transition')
        prior = {r['source_id'] for r in old['source_refs']}
        added = [store.get_source(old['scope_id'],r['source_id']) for r in new['source_refs'] if r['source_id'] not in prior]
        if not added:raise ValidationError('Commitment state change requires new evidence')
        if q['state']=='cancelled' and not any(s and s['role']=='user' and s['speaker_id']==p['recipient_id'] for s in added):
            raise ValidationError('Cancellation needs its recipient, not a third party or AI echo')
        if q['state']=='fulfilled' and not any(r['source_id'] not in prior for r in q.get('completion_evidence',[])):
            raise ValidationError('Formation evidence cannot also prove later completion')


def require_current_target(c, decision, existing, *, review=None, ledger=None, proposed=(), batch_id=None, store=None):
    if c['kind']!='commitment' or decision['relation']!='new' or c['payload']['state']=='open':return
    packet=(review or {}).get('_commitment_comparison')
    if not packet or packet.get('shape')!=_shape(c) or not packet.get('allocated'):
        raise ReviewPending('commitment_comparison_not_supplied')
    if not {'independent_formation','distinct_obligation'}<=set(review.get('commitment_checks',[])):
        raise ReviewPending('commitment_independent_formation_pending')
    formation=packet.get('formation',[])
    if not formation:raise ReviewPending('commitment_formation_unresolved')
    p=c['payload'];result_ids={r['source_id'] for r in p.get('completion_evidence',[])}
    for r in formation:
        if r['source_id'] in result_ids or not any(x['source_id']==r['source_id'] and r['quote'] in x['quote'] for x in c['source_refs']):
            raise ValidationError('Formation needs separate cited evidence')
    if store is None:raise ReviewPending('commitment_formation_unresolved')
    scope=c.get('scope_id') or packet['scope']
    if not any(store.get_source(scope,r['source_id'])['speaker_id']==p['promiser_id'] for r in formation):
        raise ValidationError('Independent formation must include its promiser')
    roots={(r['source_id'],r['quote']) for r in formation}
    for cid,version in packet['peer_versions'].items():
        old=store.get_claim(scope,cid)
        if not old or old['version']!=version or old['status']!='published':
            raise RevisionConflict('Comparison candidate changed')
        if roots & {(r['source_id'],r['quote']) for r in formation_refs(store,old)}:
            raise ReviewPending('commitment_existing_target_required')
    validate_deadline(p,c['source_refs'],{r['source_id']:store.get_source(scope,r['source_id']) for r in c['source_refs']},formation=formation)


def change(store, scope, old, claim, *, effective_at=None):
    validate_transition(store,old,claim,'change')
    for field in ('archived','no_proactive','expires_at'):
        claim[field]=old.get(field)
    from .attention_policy import inherit_lineage
    inherit_lineage(old,claim)
    prior={r['source_id'] for r in old['source_refs']}
    added=[store.get_source(scope,r['source_id']) for r in claim['source_refs'] if r['source_id'] not in prior]
    # These are timestamps of the received cancellation/result itself, never
    # an invented time of an external action described in a later report.
    observed=max((s['occurred_at'] for s in added),key=_instant)
    if effective_at is not None:
        raise ValidationError('Commitment state update uses evidence observation time, not guessed event date')
    claim['valid_from']=observed
    result=store._revise_reviewed(scope,old['id'],claim,'change')
    key='commitment-transition:'+result['id']
    workflow.write(store,scope,key,'commitment_transition',dict(id=key,kind='commitment_transition',status='applied',
        before=deepcopy(old),after_id=result['id'],after_version=result['version'],
        source_ids=[s['id'] for s in added],
        completion_source_ids=[p['source_id'] for p in result['payload'].get('completion_evidence',[]) if p['kind']=='host_delivery']))
    return result


@read_phase.shared_memo
def _completion_index(store,scope):
    """Immutable candidate bytes only; version/receipt authority is rechecked."""
    store._scope(scope)
    index={}
    for (data,) in store._db.execute('SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY rowid',
                                    (scope,'commitment_transition')):
        row=json.loads(data)
        if row.get('status')=='applied':
            for sid in set(row.get('completion_source_ids',[])):index.setdefault(sid,[]).append(data)
    return MappingProxyType({sid:tuple(rows) for sid,rows in index.items()})


def utterance_history(store, scope, source):
    """Only the own-state update caused by this utterance may retain history.

    Completing a promise must not invalidate the message that completed it.
    Corrections, changed terms, unrelated facts and privacy gates are unchanged.
    The caller still runs every ordinary material/source permission check.
    """
    history={}
    rows=(map(json.loads,_completion_index(store,scope).get(source['id'],())) if read_phase.active()
          else workflow.records(store,scope,'commitment_transition'))
    for row in rows:
        if row.get('status')!='applied' or source['id'] not in row.get('completion_source_ids',[]):continue
        before=row['before'];old=store.get_claim(scope,before['id']);new=store.get_claim(scope,row['after_id'])
        if (not old or not new or old['status']!='superseded' or old.get('superseded_by')!=new['id']
                or old['version']!=before['version']+1 or new['version']!=row['after_version']
                or new['status']!='published' or not certificate(store,new)
                or new.get('revises')!={'claim_id':old['id'],'mode':'change'}
                or any(old.get(k)!=before.get(k) for k in ('payload','source_refs','archived','no_proactive','domain','expires_at'))
                or any(before['payload'].get(k)!=new['payload'].get(k) for k in ('content','promiser_id','recipient_id','fulfillment_mode','fulfillment_window'))):continue
        if new['payload']['state']!='fulfilled':continue
        proofs=[p for p in new['payload'].get('completion_evidence',[]) if p['kind']=='host_delivery' and p['source_id']==source['id']]
        if not proofs:continue
        try:
            for proof in proofs:_sent_proof(store,scope,new['payload'],proof)
        except (ValidationError,KeyError,TypeError):continue
        history[old['id']]=deepcopy(before)
    return history


def create_completed(store,scope,claim,batch_id,review,existing,*,proposed=()):
    """Same-batch formation and speech fulfillment are two atomic records."""
    p=claim['payload']
    require_current_target(claim,dict(relation='new'),existing,review=review,proposed=proposed,batch_id=batch_id,store=store)
    result_ids={r['source_id'] for r in p['completion_evidence']}
    original=[r for r in claim['source_refs'] if r['source_id'] not in result_ids]
    if not original or not any(store.get_source(scope,r['source_id'])['speaker_id']==p['promiser_id'] for r in original):
        raise ValidationError('Same-batch completion needs separate formation evidence')
    formed=deepcopy(claim);formed['id']+=':formation';formed['source_refs']=original
    formed['assertion']='\n'.join(r['quote'] for r in original)
    formed['payload']['state']='open';formed['payload'].pop('completion_evidence',None)
    latest=max(_instant(store.get_source(scope,r['source_id'])['occurred_at']) for r in original)
    earliest=min(_instant(store.get_source(scope,s)['occurred_at']) for s in result_ids)
    if earliest<latest:raise ValidationError('Completion predates formation')
    formed=store._validate_claim(formed);formed['status']='published'
    store._db.execute('INSERT INTO claims VALUES (?,?,?)',(scope,formed['id'],_dump(formed)))
    store._bump(scope,'joint_auto_publish',formed['id'],'published')
    certify(store,formed,batch_id,review['commitment_checks'])
    return change(store,scope,formed,claim)


from .read_phase import memo as _phase_memo

from contextvars import ContextVar
_evidence_read = ContextVar('commitment_evidence_read',default=False)

@_phase_memo
def evidence_index(store,scope):
    from . import person_links,causal_links
    token=_evidence_read.set(True)
    try:eligible={r['id']:r for r in store.eligible_claims(scope,proactive=False)}
    finally:_evidence_read.reset(token)
    restricted=[r for r in store.list_claims(scope) if r['id'] not in eligible or causal_links.quote_risk(store,scope,r,eligible)]
    return eligible,restricted+person_links.restricted_proofs(store,scope)


_NATIVE_EVIDENCE_INDEX = evidence_index


_fresh_transaction_view = ContextVar('fresh_commitment_evidence_view', default=None)


def fresh_transaction_read(fn):
    """Isolate the whole proof read, before any memo hit or local raw value."""
    from functools import wraps
    from . import read_phase,stored_inputs,eligibility_cache,provenance
    @wraps(fn)
    def wrapped(store,scope,*args,**kwargs):
        owned=(id(store),scope,id(read_phase._phase.get()))
        if (not store._db.in_transaction or provenance._projecting_state.get()
                or _fresh_transaction_view.get()==owned
                or not eligibility_cache.native_readonly(store,scope)):
            return fn(store,scope,*args,**kwargs)
        @read_phase.batch
        def read():
            token=_fresh_transaction_view.set((id(store),scope,id(read_phase._phase.get())))
            try:return fn(store,scope,*args,**kwargs)
            finally:_fresh_transaction_view.reset(token)
        with stored_inputs.disabled(),read_phase.suspended(local_phases=True):return read()
    return wrapped


@fresh_transaction_read
def evidence_for(store,scope,claim):
    """Exact source-local inputs to the unchanged background proof predicate.

    This is not a full eligible catalogue. Its only consumers check this card,
    its explicit dependencies and quotation restrictions on its own sources.
    """
    from . import eligibility_cache as cache, read_phase, causal_links, person_links, provenance, source_views
    def full():return evidence_index(store,scope)
    def allowed():
        return (evidence_index is _NATIVE_EVIDENCE_INDEX
                and causal_links.quote_risk is causal_links._NATIVE_QUOTE_RISK
                and cache.native_readonly(store,scope) and (not store._db.in_transaction or _fresh_transaction_view.get()==(id(store),scope,id(read_phase._phase.get())))
                and not provenance._projecting_state.get())
    if not allowed():return full()
    with store._lock:
        version=cache._version(store);phase=read_phase._phase.get();epoch=read_phase.epoch()
        try:
            points=cache._direct_boundaries(store,scope);window=cache._window(points)
            if window is None:return full()
            if not store._claim_source_inputs(scope)[1]:return full()
            rows=store.list_claims(scope)
            if source_views.restriction_index(rows) is None:return full()
            current=next((c for c in rows if c['id']==claim['id']),None)
            if current!=claim:return full()
            sources={r['source_id'] for r in claim['source_refs']}
            ids={claim['id']}|{d['claim_id'] for d in claim.get('dependencies',[])}
            ids.update(c['id'] for c in store._claims_for_sources(scope,sources))
            related=[c for c in rows if c['id'] in ids]
            # These quotation decisions may inspect reasons/conflicts elsewhere.
            if any(c.get('scope_id')!=scope for c in rows) or any(
                    c.get('kind')=='stance' or c.get('reason_gaps')
                    or type(c.get('payload')) is not dict or c['payload'].get('reason_ids')
                    for c in related):return full()
        except (ValueError,KeyError,TypeError,AttributeError,RecursionError):return full()
        def unchanged():
            return (allowed() and phase is read_phase._phase.get() and epoch==read_phase.epoch()
                    and version==cache._version(store) and window==cache._window(points))
        if not unchanged():
            read_phase.clear();return full()
        token=_evidence_read.set(True)
        try:
            eligible={c['id']:c for c in store._eligible_claims_uncached(scope,as_of=None,
                domains={'reality'},include_archived=False,proactive=False,_claim_inputs=related)}
        finally:_evidence_read.reset(token)
        restricted=[c for c in related if c['id'] not in eligible or causal_links.quote_risk(store,scope,c,eligible)]
        restricted+=person_links.restricted_proofs(store,scope)
        if not unchanged():
            read_phase.clear()
            raise RevisionConflict('Commitment evidence changed during validation')
        return eligible,restricted


@fresh_transaction_read
@_phase_memo
def original_view(store, scope, cid, sid, *, hold_context=None):
    """An exact old obligation's evidence, only for its background revision.

    Chat quietness does not erase formation evidence. Source erasure, other
    restricted assertions, identity proof and AI provenance still apply.
    """
    from . import assistant_intake, introductions, person_links, source_views, causal_links
    c=store.get_claim(scope,cid)
    if hold_context is not None:
        from .correction_contexts import context
        packet,reason=context(store,scope,cid,hold_context.get('user_id'))
        if reason or packet!=hold_context or packet['claim_id']!=cid:
            raise RevisionConflict('Commitment correction context changed')
    if (not c or c.get('kind')!='commitment' or c['status']!='published' or c['domain']!='reality'
            or c.get('historical_only') or not live(store,c) or (cid in store._held_claim_ids(scope) and hold_context is None)
            or not introductions.claim_live(store,scope,c,include_quiet=True)
            or not person_links.claim_supported(store,scope,c)):
        raise RevisionConflict('Commitment review target unavailable')
    raw=store.get_source(scope,sid)
    refs=[r for r in c['source_refs'] if r['source_id']==sid]
    if (not refs or not raw or raw['status']!='active' or raw['domain']!='reality'
            or raw.get('migration_original') or not assistant_intake.supported(store,scope,raw)):
        raise RevisionConflict('Commitment original unavailable')
    material=raw.get('material_dependencies') or {}
    if any(material.get(k) for k in ('quiet_grant','note_grant','historical_views')):
        raise RevisionConflict('Commitment original contains restricted recalled material')
    eligible,hard_restricted=evidence_for(store,scope,c)
    if any(d['claim_id'] not in eligible or eligible[d['claim_id']]['version']!=d['version'] for d in c.get('dependencies',[])):
        raise RevisionConflict('Commitment hard proof unavailable')
    restricted=[r for r in hard_restricted if r['id']!=cid]
    packet=source_views.for_claim(dict(c,source_refs=refs),{sid:raw},restricted_claims=restricted)
    if not packet['complete'] or len(packet['sources'])!=1:
        raise RevisionConflict('Commitment original overlaps a restricted assertion')
    view=packet['sources'][0]
    if 'delivery_stage' in raw:view['delivery_stage']=raw['delivery_stage']
    view['_commitment_review_target']={'id':cid,'version':c['version']}
    if hold_context is not None:view['_commitment_review_hold_context']=deepcopy(hold_context)
    return view


def assert_original(store,scope,view):
    target=view['_commitment_review_target']
    if original_view(store,scope,target['id'],view['id'],hold_context=view.get('_commitment_review_hold_context'))!=view:
        raise RevisionConflict('Commitment review original changed')


def held_projection(store,scope,claim,sources):
    """An AI promise's existing source may be read solely to review its hold."""
    from . import correction_contexts
    current=store.get_claim(scope,claim['id'])
    if not current or current['version']!=claim['version']:
        raise RevisionConflict('Commitment correction target changed')
    users={s['speaker_id'] for s in sources.values() if s['role']=='user'}
    for user in users:
        packet,reason=correction_contexts.context(store,scope,claim['id'],user)
        if reason or not any(sid in sources for _,sid in packet['holds']):continue
        originals=[original_view(store,scope,claim['id'],sid,hold_context=packet)
                   for sid in dict.fromkeys(r['source_id'] for r in current['source_refs'])]
        safe={k:deepcopy(current[k]) for k in ('id','version','status','kind','basis','domain','payload','source_refs',
            'valid_from','valid_until','observed_at','expires_at','archived','no_proactive') if k in current}
        return dict(safe,correction_review_only=True,review_sources=[workflow.source_payload(s) for s in originals])
    raise RevisionConflict('Commitment correction requires complete source-bound hold context')


def _source_deliveries(store, scope, sid):
    """Read the same receipts without retaining every historical body/tree."""
    from .store import MemoryStore
    from .stored_inputs import native_decoders, native_json_methods
    fields=('id','status','user_id','companion_id','resolved_at')
    from . import workflow_inputs
    if (type(store) is not MemoryStore or type(scope) is not str or type(sid) is not str
            or workflow.records is not workflow._STORED_RECORDS
            or not native_decoders() or not native_json_methods()):
        return [{k:r[k] for k in fields} for r in workflow.records(store,scope,'host_delivery')
                if r.get('status')=='sent' and 'assistant-source:'+r.get('turn_id','')==sid]
    receipts=[];error=None
    with store._lock:
        store._scope(scope)
        import sys
        rows=(workflow_inputs._rows(store,scope,'host_delivery',sys.get_int_max_str_digits())
              if workflow_inputs._native(store) else store._db.execute(
                "SELECT data FROM workflow_records WHERE scope_id=? AND kind=? ORDER BY rowid",
                (scope,'host_delivery')))
        for raw, in rows:
            r=json.loads(raw)
            # records() decoded the entire ledger before its caller filtered.
            # A later malformed JSON must still win over an earlier bad field.
            if error is not None:continue
            try:
                if r.get('status')=='sent' and 'assistant-source:'+r.get('turn_id','')==sid:
                    receipts.append({k:r[k] for k in fields})
            except (AttributeError,TypeError,KeyError) as exc:
                error=exc
        if error is not None:raise error
    return receipts


def context(store, scope, existing, sources, *, limit=32, include_deliveries=True):
    ids=[];receipts=[];originals={};targets={}
    for c in existing.values():
        if c['kind']!='commitment' or not live(store,c):continue
        hold_context=None
        if c.get('_correction_review_only'):
            from . import correction_contexts
            for user in {s['speaker_id'] for s in sources.values() if s['role']=='user'}:
                packet,reason=correction_contexts.context(store,scope,c['id'],user)
                if not reason and any(sid in sources for _,sid in packet['holds']):
                    hold_context=packet;break
            if hold_context is None:continue
        target_refs=[{k:r[k] for k in ('source_id','quote')} for r in c['source_refs']]
        pending_ids=set((pending(store,c) or {}).get('source_versions',{}))
        for sid in pending_ids:
            raw=store.get_source(scope,sid)
            target_refs.append(dict(source_id=sid,quote=raw['text']))
        targets[c['id']]=dict(claim_version=c['version'],source_refs=target_refs,pending_source_ids=sorted(pending_ids))
        for sid in dict.fromkeys(r['source_id'] for r in target_refs):
            if sid in sources or sid in originals:continue
            if len(ids)>=limit:break
            try:
                if sid in pending_ids:
                    from .assistant_intake import sources as source_views
                    raw=store.get_source(scope,sid);view=source_views(store,scope,{sid:raw['version']})[sid]
                else:view=original_view(store,scope,c['id'],sid,hold_context=hold_context)
            except (ValidationError,RevisionConflict):continue
            originals[sid]=view;ids.append(sid)
    if include_deliveries:
        for sid,source in sources.items():
            if source['role']!='assistant':continue
            receipts.extend(_source_deliveries(store,scope,sid))
    return dict(original_source_ids=ids,host_deliveries=receipts,targets=targets,
                original_sources=[workflow.source_payload(s) for s in originals.values()],_original_views=originals)


def bind_originals(data, context, originals, fresh):
    """Only matching commitment candidates may use these bounded old quotes.

    Reject noncandidate reuse before any identity/alias/relation mutation. The
    batch keeps one quote lookup, but it does not enlarge anyone else's input.
    """
    context_ids=set(originals)-set(fresh);allowed={}
    if not context_ids:return allowed
    ds={d.get('key'):d for d in data.get('decisions',[]) if isinstance(d,dict) and isinstance(d.get('key'),str)}
    def touches(value):
        if isinstance(value,dict):
            return (isinstance(value.get('source_id'),str) and value['source_id'] in context_ids) or any(touches(v) for v in value.values())
        if isinstance(value,list):return any(touches(v) for v in value)
        return isinstance(value,str) and value in context_ids
    for key,value in data.items():
        if key not in {'candidates','decisions'} and touches(value):
            raise ValidationError('Commitment originals cannot authorize another operation')
    for c in data.get('candidates',[]):
        if not isinstance(c,dict) or not isinstance(c.get('key'),str) or not isinstance(c.get('source_refs'),list):continue
        refs=c['source_refs']
        cited=[r for r in refs if isinstance(r,dict) and isinstance(r.get('source_id'),str) and r['source_id'] in context_ids]
        if not cited:continue
        d=ds.get(c['key'],{});target=context.get('targets',{}).get(d.get('old_id')) if isinstance(d.get('old_id'),str) else None
        if c.get('kind')!='commitment' or not target or d.get('relation') not in {'change','correction','duplicate'}:
            raise ValidationError('Original commitment context requires its own versioned target')
        for r in cited:
            source=originals[r['source_id']];binding=source.get('_commitment_review_target')
            if (not isinstance(r.get('quote'),str)
                    or not any(x['source_id']==r['source_id'] and r['quote'] in x['quote'] for x in target['source_refs'])):
                raise ValidationError('Commitment context cannot supply unrelated original text')
            allowed[r['source_id']]=source
    return allowed


def state_targets(store, scope, candidates, decisions, existing):
    result={}
    for c in candidates:
        d=decisions[c['key']]
        if c['kind']!='commitment' or d['relation']!='change':continue
        old=existing[d['old_id']]
        try:validate_transition(store,old,c,'change')
        except (ValidationError,KeyError,TypeError):continue
        result[c['key']]=old
    return result


def _pending_key(old,candidate):
    return 'commitment-pending:'+sha256(_dump([old['id'],old['version'],candidate['payload'],candidate['source_refs']]).encode()).hexdigest()


def hold_state(store, scope, old, candidate, batch_id):
    prior={r['source_id'] for r in old['source_refs']}
    fresh={r['source_id'] for r in candidate['source_refs']}-prior
    key=_pending_key(old,candidate)
    versions={sid:store.get_source(scope,sid)['version'] for sid in fresh}
    workflow.write(store,scope,key,'commitment_pending',dict(id=key,kind='commitment_pending',status='pending',
        claim_id=old['id'],claim_version=old['version'],source_versions=versions,batch_id=batch_id))


@read_phase.input_memo
def _pending_inputs(store,scope,int_limit):
    by_claim={}
    rows=workflow.records(store,scope,'commitment_pending')
    for row in rows:
        if type(row) is not dict:return None
        if row.get('status')!='pending':continue
        cid,version=row.get('claim_id'),row.get('claim_version')
        if type(cid) is not str or type(version) is not int:return None
        by_claim.setdefault((cid,version),[]).append(row)
    return MappingProxyType({key:tuple(value) for key,value in by_claim.items()})


def _pending_rows(store,c):
    from .store import MemoryStore,_DEFAULT_PURE_INPUT_READERS
    from .stored_inputs import native_decoders
    from . import assistant_intake,provenance
    if (type(store) is MemoryStore and read_phase.active() and not store._db.in_transaction
            and type(c) is dict and type(c.get('scope_id')) is str and type(c.get('id')) is str
            and type(c.get('version')) is int and native_decoders() and _native_proof_json()
            and workflow.records is workflow._STORED_RECORDS
            and type(store)._scope is _DEFAULT_PURE_INPUT_READERS['_scope'] and '_scope' not in store.__dict__
            and not provenance._projecting_state.get() and assistant_intake._ordinary_context(store,c['scope_id'])):
        import sys
        index=_pending_inputs(store,c['scope_id'],sys.get_int_max_str_digits())
        if index is not None:return deepcopy(index.get((c['id'],c['version']),()))
    return workflow.records(store,c['scope_id'],'commitment_pending')


def pending(store,c):
    rows=[r for r in _pending_rows(store,c)
        if r.get('status')=='pending' and r.get('claim_id')==c['id'] and r.get('claim_version')==c['version']
        and all((s:=store.get_source(c['scope_id'],sid)) and s['status']=='active' and s['version']==v
                for sid,v in r['source_versions'].items())]
    if not rows:return None
    return dict(rows=rows,source_versions={sid:v for r in rows for sid,v in r['source_versions'].items()})


def pending_blocks(store,c):
    if c.get('kind')!='commitment' or _evidence_read.get():return False
    row=pending(store,c)
    if not row:return False
    from .assistant_intake import checking_source_ids
    return not set(row['source_versions']) & checking_source_ids(store,c['scope_id'])


def settle_pending(store,scope,old,status,*,candidate):
    row=pending(store,old)
    if not row:return
    if status=='resolved':
        cited={r['source_id'] for r in candidate['source_refs']}
        if not row['source_versions'].keys()<=cited:
            raise ValidationError('Commitment update must review all pending evidence')
        rows=row['rows']
    else:
        rows=[r for r in row['rows'] if r['id']==_pending_key(old,candidate)]
    for item in rows:
        item['status']=status;workflow.write(store,scope,item['id'],'commitment_pending',item)


def timeout_due(store, c, now):
    if (c['kind']!='commitment' or c['status']!='published' or c['domain']!='reality'
            or c['payload']['state']!='open' or c['payload'].get('fulfillment_mode') not in {'message_delivery','external_action'}
            or not certificate(store,c) or pending(store,c) or c['id'] in store._held_claim_ids(c['scope_id'])
            or not store._dependencies_live(c,{})):return False
    due=(c['payload'].get('fulfillment_window') or {}).get('due_before')
    return bool(due and _instant(now)>=_instant(due))


def timeout(store, c, now, run_id):
    if not store._db.in_transaction or not timeout_due(store,c,now):
        raise RevisionConflict('Commitment deadline is no longer applicable')
    before=deepcopy(c); c=deepcopy(c)
    checks=certificate(store,c)['checks'];formation=formation_refs(store,c)
    c['payload']['state']='unknown';c['version']+=1
    key='commitment-timeout:'+c['id']+':'+str(c['version'])
    store._write_claim(c);store._invalidate(c['scope_id'],{c['id']})
    rev=store._bump(c['scope_id'],'commitment_timeout',c['id'],'unknown')
    workflow.write(store,c['scope_id'],key,'commitment_timeout',dict(id=key,kind='commitment_timeout',status='applied',
        claim_id=c['id'],claim_version=c['version'],before=before,after=deepcopy(c),now=now,run_id=run_id,
        operation_revision=rev,reason='deadline_elapsed_completion_unproven'))
    certify(store,c,run_id,checks,formation=formation)
    level=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(c['scope_id'],c['id'])).fetchone()
    if level:
        import json
        data=json.loads(level[0]);data['claim_version']=c['version']
        store._db.execute('UPDATE memory_levels SET data=? WHERE scope_id=? AND claim_id=?',(_dump(data),c['scope_id'],c['id']))
    return dict(action='commitment_timeout',claim_id=c['id'],applied_version=c['version'],after=deepcopy(c),timeout_id=key)


def quiet(store, c):
    if c.get('kind')!='commitment' or c['payload']['state']!='unknown' or not certificate(store,c):return False
    row=workflow.read(store,c['scope_id'],'commitment-timeout:'+c['id']+':'+str(c['version']))
    return bool(row and row.get('status')=='applied' and row.get('claim_version')==c['version']
                and _shape(row['after'])==_shape(c))


def quiet_source_ids(store, scope):
    from .selection_inputs import listed_claims
    return {r['source_id'] for c in listed_claims(store,scope) if c['status']=='published'
            and (quiet(store,c) or pending_blocks(store,c)) for r in c['source_refs']}


CONTEXT_RULE = '来源的session_id由宿主提供，表示实际会话窗口，不由文字或时间推测。同会话按实际顺序核对应关系；不同会话可共同查阅，但不能仅凭时间相邻把一处提议与另一处的‘好’接成承诺。跨窗口成立必须有明确指向该约定的原话；跨句成立的会话信息或指向不明时挂待澄清，不自行补关系。审核formation包含这项核对。\n'

PROMPT = CONTEXT_RULE + """
承诺共用规则（覆盖旧的AI承诺只能单句引用说明）：按新增待履行责任，不按‘我记着’字眼；接受对方请求也新增责任，纯复述不造承诺。
伙伴提议+用户接受、用户请求+伙伴应允，用同一候选共同引用两句原话，promiser仍为真正承担者。未回应、拒绝、反提议未被接受、不明指代不算已成立；用户接受不是结果确认。
commitment.payload可另含fulfillment_mode:message_delivery/external_action/unknown，以及fulfillment_window:null或{not_before:带时区时间或null,due_before:带时区时间或null,timezone:原来源时区,source_refs:支持时间的原话引用}。两边界不能都null；due_before为不含上界。只有一次合格发话就能完成才message_delivery，一次外部操作为external_action，持续/混合/不清为unknown。相对时间按原消息日期解释，不按后台日，不捏造‘明晚’的精确小时；无法确定窗口用null。记忆有效期不是约定期限。
仅fulfilled允许completion_evidence，其他状态连空数组也不要。host_delivery证据为{kind:host_delivery,source_id:实际AI原话ID,receipt_id:给定host_deliveries的id}，只证合格发话，绝不证外部动作；没有给定回执不能编。tool_result仍仅真实工具结果，不能拿发送回执换名。
commitment_context.original_source_ids只供支持已有承诺，不能当新的一次表达。隔批兑现/取消用decision.relation=change、old_id指同一已有承诺、effective_at=null；沿用原content/人/类别/窗口，保留成立出处并引本次结果/取消。completion只引结果，不把成立时的‘好’填进去。用户明确事后说不用了用cancelled；提议前拒绝不造cancelled，伙伴自称已做不构成外部结果。不能同次改类别再用回执结案；更正类别/时间另走correction。新旧状态只是一项的历史变化，不造两项当前承诺。
"""

REVIEW = CONTEXT_RULE + """
对每个commitment候选独立核形成约定的两方原话用途及真实责任人；接受提议不是已经完成。approve还需commitment_checks数组，逐项真正核过才列：formation；有已定类别列fulfillment_mode；有时间窗口列fulfillment_window；fulfilled必列result（核已发生结果而非接受）、cancelled必列cancellation、unknown必列uncertainty。缺项不可发布。
host_delivery只能核已定为message_delivery的承诺；外部操作不能借发出‘完成了’证明。类别按成立原文判断，不能因为已有回执倒推类别。一次符合不代表持续约定已完成。核每项内容/对象/条件/原日期时区/时机及同一承诺；只批实际支持的检查项，不因结构格式正确就批准。拒绝或待澄清仍用原decision/reason_code，不增加调用。
"""


PROMPT += """
新建终态承诺须有独立成立证据；找到同一项用change，不以换措辞绕new。due_before严格晚于完整成立出处的最晚消息时间，兑现/取消补证不算成立。候选目录是有界检索，不是全库排除证明。
"""

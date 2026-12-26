"""Durable send intent and explicit host reconciliation, without resending.

A socket write and SQLite commit cannot be atomic. Persist intent first; a
crash in between remains unknown until the trusted transport supplies evidence.
No model decides whether delivery happened. No transcript is copied here.
"""
from copy import deepcopy
from hashlib import sha256

from . import workflow, surfacing, recaps
from .freshness import assert_answer_eligible
from .store import ValidationError, RevisionConflict, _time


class DeliveryUncertain(ValidationError):
    pass


def _reply(store,scope,turn_id,digest=None):
    row=workflow.read(store,scope,'reply:'+turn_id)
    if not row or row['status']!='completed':raise RevisionConflict('Saved reply unavailable')
    result=row['result']
    if digest and sha256(result['reply'].encode()).hexdigest()!=digest:raise RevisionConflict('Saved reply changed')
    assert_answer_eligible(store,scope,result)
    return row


def begin(store,scope,result,*,now):
    """Commit before transport. Replays cannot silently resend an unknown turn."""
    if result.get('ephemeral') or not result.get('journal_turn_id'):return None
    tid=result['journal_turn_id'];key='delivery:'+tid
    with store._transaction(scope):
        saved=_reply(store,scope,tid)
        if saved['result']['reply']!=result['reply']:raise ValidationError('Send only the saved reply')
        digest=sha256(result['reply'].encode()).hexdigest()
        old=workflow.read(store,scope,key)
        if old:
            if old['status']=='deleted':raise RevisionConflict('Delivery evidence erased')
            if old['reply_sha256']!=digest:raise RevisionConflict('Delivery ID changed reply')
            if old['status']=='dispatching':raise DeliveryUncertain('Previous delivery is uncertain; host reconciliation is required before resend')
            if old['status']=='sent':return old
        row=dict(id=key,kind='delivery_receipt',status='dispatching',turn_id=tid,reply_sha256=digest,
                 attempt=old['attempt']+1 if old else 1,started_at=_time(now,'now'),
                 source_versions=deepcopy(saved['source_versions']),claim_versions=deepcopy(saved['claim_versions']))
        workflow.write(store,scope,key,'delivery_receipt',row)
        return row


def reconcile(store,scope,turn_id,*,attempt,delivered,now):
    """Trusted host evidence only. True appends once; false permits a later send."""
    if type(delivered) is not bool or type(attempt) is not int:raise ValidationError('Explicit host delivery evidence required')
    with store._transaction(scope):
        row=workflow.read(store,scope,'delivery:'+turn_id)
        if not row or row['status']=='deleted':raise RevisionConflict('Delivery evidence unavailable')
        if row['attempt']!=attempt:raise RevisionConflict('Delivery attempt changed')
        if row['status']=='sent':
            if not delivered:raise ValidationError('Confirmed delivery cannot be marked unsent')
            return row
        if row['status']=='not_sent' and not delivered:return row
        if row['status']!='dispatching':raise ValidationError('Delivery attempt already resolved')
        stamp=_time(now,'now')
        if delivered:
            saved=_reply(store,scope,turn_id,row['reply_sha256'])
            # Cooldown, actual AI journal, and receipt share one transaction.
            surfacing.mark_sent(store,scope,saved['result'],now=stamp,_within_transaction=True)
            recaps.record_sent(store,scope,saved['result'],now=stamp,_within_transaction=True)
        row.update(status='sent' if delivered else 'not_sent',resolved_at=stamp,
                   evidence='host_transport_confirmation',journaled=delivered)
        workflow.write(store,scope,row['id'],'delivery_receipt',row)
        return row


def confirm(store,scope,receipt,*,now):
    if receipt is None:return None
    return reconcile(store,scope,receipt['turn_id'],attempt=receipt['attempt'],delivered=True,now=now)


def state(store,scope):
    rows=workflow.records(store,scope,'delivery_receipt');counts={}
    for row in rows:counts[row['status']]=counts.get(row['status'],0)+1
    pending=[{k:r[k] for k in ('turn_id','attempt','started_at')} for r in rows if r['status']=='dispatching']
    return dict(counts=counts,uncertain_count=len(pending),pending=pending[:20],
                pending_window_complete=len(pending)<=20,automatic_resend=False,
                meaning='dispatching_is_in_flight_or_unknown_until_host_confirmation')

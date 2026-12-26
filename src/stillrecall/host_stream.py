"""In-flight segments of a single host_delivery. No transport or model calls.

The host serializes the prepare/transport handoff with permission changes.
Only prepare issues a fresh permit. Recovery needs no provider or live turn.
"""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from hashlib import sha256
from secrets import token_hex

from . import read_phase, workflow
from .store import RevisionConflict, ValidationError, _dump, _time
from .surfacing import utc_now


def _id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValidationError('Stable delivery identifier required')
    return value


def _hash(value):
    return sha256(_dump(value).encode()).hexdigest()


def binding(row):
    """Freeze the exposure boundary at request registration, before any output."""
    return _hash([row['context_epoch'], row['host_sources'], row['materials'],
                  sorted(row.get('recent_source_ids', ())), sorted(row.get('read_ids', ())),
                  len(row['exposures'])])


def _owner(host):
    return [host.scope, host.session_id, host.user_id, host.companion_id]


def _stream_id(host, tid, msg):
    return 'stream:' + tid + ':' + _hash([_owner(host), tid, _id(msg)])


def _turn_id(stream_id):
    name, sep, suffix = _id(stream_id).rpartition(':')
    if not sep or not name.startswith('stream:') or len(suffix) != 64:
        raise ValidationError('Invalid stream handle')
    return _id(name[7:])


def _status(record):
    s = record['stream']
    result = dict(status=s['status'], confirmed=[], pending=[], not_sent=[])
    for part in s['chunks']:
        key = {'sent':'confirmed', 'not_sent':'not_sent'}.get(part['status'], 'pending')
        result[key].append(part['seq'])
    return result


@contextmanager
def _delivery(host, stream_id, *, create=False, readonly=False):
    """Serialize transitions on host-send:<turn>. Never return stored prose."""
    tid = _turn_id(stream_id)
    store, scope = host.store, host.scope
    key = 'host-send:' + tid
    with store._lock:
        persistent = workflow.read(store, scope, 'host:' + tid) is not None
        row = None if persistent else host._turn(tid)
        if row is not None and row['storage'] != 'ephemeral':
            raise ValidationError('Decide storage before opening a stream')
        with store._transaction(scope) if persistent and not readonly else nullcontext():
            dirty = []
            record = workflow.read(store, scope, key) if persistent else deepcopy(row.get('receipt'))
            if record is None and create:
                current = host._turn(tid)
                if (current['storage'] == 'persist') != persistent:
                    raise RevisionConflict('Storage changed')
                if persistent:
                    pending = workflow.read(store, scope, 'host-followup:' + tid)
                    if pending and pending.get('status') != 'discarded':
                        raise RevisionConflict('Finish the bound whole draft first')
                dirty.append(True)
                record = dict(id=key, kind='host_delivery', status='streaming', turn_id=tid,
                              user_id=host.user_id, companion_id=host.companion_id,
                              session_id=host.session_id, source_versions={}, claim_versions={},
                              stream=dict(id=stream_id, chunks=[], calls=[], status='open'))
                if persistent and current['source_id']:
                    record['source_versions'][current['source_id']] = 1
            if (not record or record.get('status') == 'deleted'
                    or record.get('stream', {}).get('id') != stream_id
                    or [scope,record.get('session_id'),record.get('user_id'),record.get('companion_id')] != _owner(host)):
                raise RevisionConflict('Wrong, missing or erased delivery')
            # Mutable transition flag. Replays leave the durable row untouched.
            yield record, row, dirty
            if not dirty or readonly:
                return
            if persistent and record['status'] == 'streaming':
                workflow.write(store, scope, key, 'host_delivery', record)
        if tid in host._turns:
            host._turns[tid]['receipt'] = deepcopy(record)


def open_stream(host, *, turn, host_msg_id):
    stream_id = _stream_id(host, _id(turn), host_msg_id)
    with _delivery(host, stream_id, create=True):
        pass
    return stream_id


def stream_status(host, *, stream_id):
    with _delivery(host, stream_id, readonly=True) as (record, _, _dirty):
        return _status(record)


def _unresolved(s):
    return bool(s['chunks'] and s['chunks'][-1]['status'] in ('prepared','unknown'))


@read_phase.batch
def prepare_chunk(host, *, stream_id, chunk_id, seq, call_id, text, now=None):
    if type(seq) is not int or seq < 1 or not isinstance(text, str) or not 1 <= len(text) <= 24000:
        raise ValidationError('Invalid chunk')
    event = _hash([stream_id, _id(chunk_id), seq, _id(call_id), text])
    with _delivery(host, stream_id) as (record, _, dirty):
        s = record['stream']
        chunks = s['chunks']
        if seq <= len(chunks):
            if chunks[seq-1]['event'] != event:
                raise RevisionConflict('Chunk changed')
            return dict(replay=True, send_token=None)
        key = _hash(chunk_id)
        if (s['status'] != 'open' or seq != len(chunks)+1
                or chunks and chunks[-1]['status'] != 'sent'
                or any(p['key'] == key for p in chunks)):
            raise RevisionConflict('Chunk out of order or stream stopped')
        tid = record['turn_id']
        row = host._turn(tid)
        active = row.get('stream_invocation')
        if not active or active['id'] != call_id or active.get('binding') != binding(row):
            raise RevisionConflict('No current registered request for this segment')
        if 'check_external' in active:
            active['check_external']()
        request = row['generation_requests'][-1]
        if request.get('call_id') != call_id:
            raise RevisionConflict('Stale request')
        prefix = record.get('confirmed', {}).get('body', '')
        if len(prefix) + len(text) > 24000:
            raise ValidationError('Host body exceeds budget')
        intent = host._send_intent(tid, row, prefix+text, now or utc_now(), (), request['context_token'])
        if not s['calls'] or s['calls'][-1]['call_id'] != call_id:
            s['calls'].append(dict(call_id=call_id, first_seq=seq, start=len(prefix),
                request_digest=_hash(request), source_versions=dict(intent['source_versions']),
                claim_versions=dict(intent['claim_versions'])))
        chunks.append(dict(key=key, event=event, seq=seq,
                           call=len(s['calls'])-1, end=len(prefix)+len(text), status='prepared'))
        record.update(pending=intent, pending_exposure=host._exposure_input(row))
        # Erasure must also reach an in-flight body before confirmation.
        record['source_versions'].update(intent['source_versions'])
        record['claim_versions'].update(intent['claim_versions'])
        dirty.append(True)
        return dict(send_token=token_hex(24), replay=False)


def _finish(host, record, private):
    s = record['stream']
    if _unresolved(s):
        s['status'] = 'pending'
        return
    chunks = s['chunks']
    complete = (s['finish'] == 'complete' and bool(chunks) and chunks[-1]['status'] == 'sent')
    s['status'] = 'complete' if complete else 'partial'
    receipt = record.pop('confirmed', None)
    if not receipt:
        record.update(status='not_sent', journaled=False)
        if private is None:
            workflow.write(host.store, host.scope, record['id'], 'host_delivery', record)
        return
    # Drop the unconfirmed suffix. The exact pre-send view, including its
    # original permission fingerprints, remains authoritative for this prefix.
    receipt['stream'] = s
    exposure = record.pop('exposure')
    if private is None:
        host._save_intent(receipt, exposure)
    host._settle_send(receipt, True, s['last_sent_at'], private)
    record.clear()
    record.update(receipt)


def confirm_chunk(host, *, stream_id, chunk_id, status, transport_id=None, now=None):
    if status not in ('sent','not_sent','unknown'):
        raise ValidationError('Invalid transport outcome')
    transport = None if transport_id is None else _hash(_id(transport_id))
    key = _hash(_id(chunk_id))
    with _delivery(host, stream_id) as (record, private, dirty):
        s = record['stream']
        part = next((p for p in reversed(s['chunks']) if p['key'] == key), None)
        if not part or part.get('transport') not in (None,transport):
            raise RevisionConflict('Unknown chunk or conflicting transport')
        if part['status'] == status:
            return dict(ok=True, replay=True)
        if part['status'] not in ('prepared','unknown'):
            raise RevisionConflict('Confirmed transport cannot change')
        if transport is not None and any(p.get('transport') == transport and p is not part for p in s['chunks']):
            raise RevisionConflict('Transport evidence already used')
        part.update(status=status, transport=transport)
        dirty.append(True)
        if status != 'unknown':
            pending, exposure = record.pop('pending'), record.pop('pending_exposure')
            if status == 'sent':
                record.update(confirmed=pending, exposure=exposure)
                s['last_sent_at'] = part['sent_at'] = _time(now or utc_now(), 'now')
            else:
                if s['calls'][-1]['first_seq'] == part['seq']:
                    s['calls'].pop()
                    part.pop('call')
                if record.get('confirmed'):
                    for k in ('source_versions','claim_versions'):
                        record[k] = dict(record['confirmed'][k])
            if 'finish' in s:
                _finish(host, record, private)
        return dict(ok=True, replay=False)


def finish_stream(host, *, stream_id, status):
    if status not in ('complete','partial'):
        raise ValidationError('Invalid stream termination')
    with _delivery(host, stream_id) as (record, private, dirty):
        s = record['stream']
        if 'finish' in s:
            if status != s['finish']:
                raise RevisionConflict('Conflicting stream termination')
            return _status(record)
        s['finish'] = status
        _finish(host, record, private)
        dirty.append(True)
        result = _status(record)
    with read_phase.suspended():
        host.on_activity()
    host._release_turn_inputs(_turn_id(stream_id))
    return result

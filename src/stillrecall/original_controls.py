"""Stable host ID bindings. Status is never an authorization to read text."""
from hashlib import sha256

from . import attention_policy, ephemeral, provenance, read_phase, recaps, workflow
from .store import RevisionConflict, ValidationError, _dump, _string

_PURPOSES = ('recent', 'core', 'diary', 'window_progress')
_KIND = 'original_binding'


def _id(value, label, limit=256):
    if len(_string(value, label)) > limit:
        raise ValidationError('Original identifier too long')
    return value


def _digest(value):
    return sha256(_dump(value).encode()).hexdigest()


def _key(origin, original_id):
    return 'original:' + _digest([_id(origin, 'origin'), _id(original_id, 'original_id')])


def _version(value):
    if type(value) is not int or value < 1:
        raise ValidationError('Positive original version required')
    return value


def _owner(host):
    return [host.scope, host.user_id, host.companion_id]


def _identity(source):
    return _digest([source.get(k) for k in (
        'scope_id', 'id', 'source_id', 'speaker_id', 'role', 'session_id',
        'channel', 'scene', 'occurred_at', 'calendar_timezone', 'domain',
        'origin', 'version', 'text')])


def bind(host, origin, original_id, original_version, source):
    """Internal. Caller has proved source ownership inside its write transaction."""
    store, scope = host.store, host.scope
    if not store._db.in_transaction:
        raise ValidationError('Source binding requires a transaction')
    key = _key(origin, original_id)
    record = dict(id=key, kind=_KIND, status='bound', owner=_owner(host),
                  original_version=_version(original_version), identity=_identity(source),
                  admission=source.get('admission', 'live'),
                  source_versions={source['id']: source['version']})
    old = workflow.read(store, scope, key)
    if old is not None:
        if old != record:
            raise RevisionConflict('Original already bound differently or erased')
    else:
        workflow.write(store, scope, key, _KIND, record)
        store._bump(scope, 'bind_original', key, 'bound')
    return dict(replayed=old is not None, version=source['version'],
                original_version=original_version, admission=record['admission'])


def register(host, origin, original_id, *, turn_id, role, original_version, text_sha256):
    """Bind only the durable user utterance or its confirmed assistant message."""
    _id(turn_id, 'turn_id')
    if role not in ('user', 'assistant'):
        raise ValidationError('Original speaker required')
    user = role == 'user'
    store, scope = host.store, host.scope
    with store._transaction(scope):
        row = workflow.read(store, scope, ('host:' if user else 'host-send:') + turn_id)
        sid = ('intake-source:' if user else 'assistant-source:') + turn_id
        src = store._record('sources', scope, sid)
        if (not row or [scope, row.get('user_id'), row.get('companion_id')] != _owner(host)
                or row.get('session_id') != host.session_id or not src
                or src.get('id') != sid or src.get('source_id') != sid
                or src.get('status') != 'active' or src.get('scope_id') != scope
                or src.get('session_id') != host.session_id or src.get('role') != role
                or src.get('speaker_id') != (host.user_id if user else host.companion_id)
                or src.get('channel') not in host.channels
                or any(src.get(k) != v for k, v in row.get('source_context', {}).items())
                or src.get('migration_original') or src.get('admission', 'live') != 'live'
                or sha256(src['text'].encode()).hexdigest() != text_sha256):
            raise RevisionConflict('No matching host original')
        if user:
            if (row.get('storage') != 'persist' or row.get('status') != 'active'
                    or row.get('source_versions') != {sid: src['version']}
                    or row.get('envelope') != src.get('envelope')
                    or row['envelope'].get('text') != src['text']):
                raise RevisionConflict('Persistent owner utterance required')
        elif row.get('status') != 'sent' or not provenance.event(store, scope, src):
            raise RevisionConflict('Confirmed delivery required')
        return bind(host, origin, original_id, original_version, src)


def _resolve(host, key, item):
    row = workflow.read(host.store, host.scope, key)
    if row is None:
        item['mapping'] = 'unmapped'
        return
    if row.get('kind') != _KIND or row.get('id') != key:
        return
    if row.get('status') == 'deleted':
        item.update(mapping='mapped', storage='erased')
        return
    versions = row.get('source_versions')
    if (row.get('owner') != _owner(host) or row.get('status') != 'bound'
            or not isinstance(versions, dict) or len(versions) != 1):
        return
    sid, version = next(iter(versions.items()))
    src = host.store._record('sources', host.scope, sid)
    if (not src or src.get('status') != 'active' or src.get('version') != version
            or src.get('id') != sid or src.get('scope_id') != host.scope
            or row.get('identity') != _identity(src)
            or row.get('admission') != src.get('admission', 'live')):
        return
    item.update(mapping='mapped', storage='present', version=version,
                original_version=row['original_version'], admission=row['admission'])
    return src


@read_phase.batch
def _snapshot(host, origin, ids, purpose, scene):
    from .host_memory import source_fingerprint
    store, scope = host.store, host.scope
    items, sources = [], {}
    for oid in ids:
        item = dict(original_id=oid, mapping='conflict', storage=None, version=None,
                    original_version=None, visibility='denied', admission=None)
        items.append(item)
        src = _resolve(host, _key(origin, oid), item)
        if not src:
            continue
        channel = host.channels.get(src.get('channel'))
        if (not channel or channel['storage'] != 'persist' or not channel['allow_recall']
                or src.get('scene') != scene or src.get('domain') != 'reality'):
            continue
        if item['admission'] == 'historical_archive':
            item['visibility'] = 'explicit_only'
        elif item['admission'] == 'live':
            sources[oid] = src
    stamps = {}
    if sources:
        projection = recaps.projection_context(store, scope, _borrow=True,
                                               source_ids={s['id'] for s in sources.values()})
        for item in items:
            oid = item['original_id']
            if oid not in sources:
                continue
            src = sources[oid]
            view = recaps.generation_source(store, scope, src['id'], _projection=projection)
            if view:
                full = not view.get('is_excerpt') and view['text'] == src['text']
                item['visibility'] = 'ordinary' if full else 'partial'
            elif attention_policy.guards(src):
                item['visibility'] = 'explicit_only'
            stamps[oid] = [_identity(src), source_fingerprint(store, scope, src['id'])]
    digest = _digest(['original-controls-v1', _owner(host), host.session_id, origin,
                      purpose, scene, items, stamps])
    return dict(items=items, snapshot=digest), sources


def _lookup(host, origin, original_ids, purpose, *, scene='daily'):
    _id(scene, 'scene', 64)
    if purpose not in _PURPOSES or not isinstance(original_ids, (list, tuple)) or not 1 <= len(original_ids) <= 64:
        raise ValidationError('Bounded original IDs and known purpose required')
    ids = tuple(_id(i, 'original_id') for i in original_ids)
    if len(set(ids)) != len(ids):
        raise ValidationError('Duplicate original ID')
    store = host.store
    with store._lock:
        if ephemeral.private_state(store, host.scope) is not None:
            raise ValidationError('Persistent control lookup outside private overlays only')
        # An arbitrary caller's read transaction may predate revocation.
        # Always take our own current snapshot at this public boundary.
        if store._db.in_transaction:
            raise RevisionConflict('Fresh original control snapshot required')
        store._db.execute('BEGIN')
        try:
            return _snapshot(host, origin, ids, purpose, scene)
        finally:
            store._db.rollback()


def lookup(host, origin, original_ids, purpose, *, scene='daily'):
    result, _ = _lookup(host, origin, original_ids, purpose, scene=scene)
    return result


def check(host, origin, originals, purpose, *, snapshot, scene='daily'):
    """Recheck a page containing only the exact full originals to be used."""
    if not isinstance(originals, (list, tuple)) or not 1 <= len(originals) <= 64:
        raise ValidationError('Bounded originals required')
    rows = []
    for r in originals:
        if not isinstance(r, dict) or set(r) != {'original_id', 'original_version', 'text'}:
            raise ValidationError('Exact original input required')
        rows.append((r['original_id'], _version(r['original_version']), _string(r['text'], 'original text')))
    result, sources = _lookup(host, origin, [r[0] for r in rows], purpose, scene=scene)
    if result['snapshot'] != snapshot:
        raise RevisionConflict('Original control snapshot changed')
    for (oid, version, text), item in zip(rows, result['items']):
        if (item['visibility'] != 'ordinary' or item['admission'] != 'live'
                or item['original_version'] != version or sources[oid]['text'] != text):
            raise RevisionConflict('Whole host original is not permitted')
    return True

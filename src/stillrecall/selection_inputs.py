"""Empty-branch inputs for ordinary user-evidenced leaf cards.

This is a restricted algebraic case of the original eligibility predicate,
not a general permission index. All other records use the original predicate.
Nothing persists, and the original outer/time/output gates are untouched.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType

from . import read_phase
from .stored_inputs import memo as stored_memo

# These empty-branch implications apply to the original predicates only.
# Capture at module import, never after a callback has replaced a reader.
from . import provenance, raw_corrections, temporal_revisions, historical_corrections, introductions, person_splits, assistant_intake, commitments
_COMMITMENT_PREDICATES = tuple((module, name, getattr(module, name)) for module, names in (
    (provenance, ('for_claim', 'selection_source', 'selection_history', 'canonical_history', 'event')),
    (raw_corrections, ('overlaps', 'guards')),
    (temporal_revisions, ('time_live',)),
    (historical_corrections, ('excluded',)),
    (introductions, ('claim_live', '_entity_ids')),
    (person_splits, ('held_claims', 'blocked')),
    (assistant_intake, ('checking',)),
    (commitments, ('live', 'pending_blocks', 'quiet', 'pending')),
) for name in names)

_enabled = ContextVar('leaf_selection_inputs_enabled', default=True)
_EMPTY_LISTS = ('dependencies', 'identity_dependencies', 'historical_exclusions',
    'historical_boundary_contexts', 'temporal_unknown_fields')
_EMPTY_DICTS = ('historical_boundary_sources', 'temporal_heads')


def _metadata_borrow_allowed(store,scope):
    from . import assistant_intake,provenance
    from .store import MemoryStore,_DEFAULT_CLAIMS_READER
    from .stored_inputs import native_decoders
    return (_enabled.get() and read_phase.active() and type(store) is MemoryStore
            and type(store)._claims is _DEFAULT_CLAIMS_READER and '_claims' not in store.__dict__
            and native_decoders() and not provenance._projecting_state.get()
            and not assistant_intake.checking_source_ids(store,scope)
            and assistant_intake._ordinary_context(store,scope))


def metadata_claims(store,scope):
    """Owned raw cards for audited read-only loops; never a permission result.

    Consumers must not mutate these or return borrowed nested fields publicly.
    """
    return _metadata_claim_inputs(store,scope) if _metadata_borrow_allowed(store,scope) else store._claims(scope)


@read_phase.input_memo
@stored_memo('claims',scope_check=False)
def _metadata_claim_inputs(store,scope):
    # Retain original JSON types, decode/attention/error behavior and ordering.
    # _claims returns an independent object, exclusively owned by this memo.
    return store._claims(scope)


@contextmanager
def disabled():
    """Original traversal for whole-output offline comparison."""
    read_phase.clear(); token = _enabled.set(False)
    try: yield
    finally: _enabled.reset(token); read_phase.clear()


def listed_claims(store,scope,*,_ownership=False):
    """Private list_claims equivalent retaining its lock/scope/custom boundary."""
    from .store import MemoryStore,_DEFAULT_CAUSAL_QUERY_READERS
    borrowed=False
    if (type(store) is not MemoryStore or 'list_claims' in store.__dict__
            or type(store).list_claims is not _DEFAULT_CAUSAL_QUERY_READERS['list_claims']):
        rows=store.list_claims(scope)
    else:
        with store._lock:
            store._scope(scope)
            borrowed=_metadata_borrow_allowed(store,scope)
            rows=_metadata_claim_inputs(store,scope) if borrowed else store._claims(scope)
    return (rows,borrowed) if _ownership else rows


@read_phase.input_memo
def _plain_user_rows(store, scope, source_ids=None):
    from .store import _decode_record, _dump
    result = {}
    # Never decode all assistant material receipts to find ordinary user rows.
    # Malformed or nonmatching rows simply remain with the original reader.
    where='';parameters=(scope,)
    if source_ids is not None:
        if not source_ids:return MappingProxyType({})
        where=' AND id IN ('+','.join('?' for _ in source_ids)+')'
        parameters+=source_ids
    for sid, raw in store._db.execute('''SELECT id,data FROM sources
        WHERE scope_id=? AND CASE WHEN json_valid(data)
            THEN json_extract(data,'$.role') END='user' '''+where, parameters):
        try:
            s = _decode_record('sources', raw)
            if (s.get('id') != sid or s.get('scope_id') != scope
                    or s.get('status') != 'active' or s.get('role') != 'user'
                    or s.get('provenance') is not None
                    or type(s.get('retired_restrictions', [])) is not list
                    or s.get('retired_restrictions')
                    or s.get('scene') == 'private' or not s.get('index_allowed', True)
                    or not s.get('raw_index_allowed', True)):
                continue
            # Projected get_source validates the complete JSON, not just fields
            # consumed by the leaf predicate. Keep that error boundary.
            result[sid] = _dump(s)
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue
    return MappingProxyType(result)


def _preload_ids(store, values):
    """A SQL-safe full input set, or the original all-user preload."""
    import sqlite3
    try:
        ids=tuple(values)
        if any(type(sid) is not str for sid in ids):return None
        ids=tuple(sorted(set(ids)))
        # Python 3.10 uses the full reader when the SQL limit is unknown.
        if not hasattr(store._db, 'getlimit'):return None
        if len(ids)+1>store._db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER):return None
        for sid in ids:sid.encode('utf-8')
        return ids
    except (ValueError,TypeError,AttributeError,UnicodeError):return None


def _preload_rows(store,scope,source_ids):
    import sqlite3
    if source_ids is not None:
        try:return _plain_user_rows(store,scope,source_ids)
        except (sqlite3.Error,UnicodeError):pass
    return _plain_user_rows(store,scope)


def source_rows(store, scope, *, source_ids=None):
    """Canonical data for the existing whole-pool source reader, not views."""
    from . import assistant_intake, provenance
    from .store import _DEFAULT_SOURCE_READER
    if (not _enabled.get() or not read_phase.active()
            or provenance._projecting_state.get()
            or not assistant_intake._ordinary_context(store, scope)
            or assistant_intake.checking_source_ids(store, scope)
            or type(store).get_source is not _DEFAULT_SOURCE_READER
            or 'get_source' in store.__dict__):
        return {}
    return _preload_rows(store,scope,_preload_ids(store,source_ids) if source_ids is not None else None)


def prepare(store, scope, *, claim_inputs=None):
    from . import assistant_intake, person_splits, provenance
    from .store import MemoryStore,_DEFAULT_SOURCE_READER,_DEFAULT_RECORD_READER
    from .eligibility_cache import _version
    state = assistant_intake._checking.get()
    if (not _enabled.get() or not read_phase.active()
            or provenance._projecting_state.get()
            or not assistant_intake._ordinary_context(store, scope, _stored_inputs=True)
            or type(store) is not MemoryStore
            or type(store).get_source is not _DEFAULT_SOURCE_READER
            or type(store)._record is not _DEFAULT_RECORD_READER
            or any(k in store.__dict__ for k in ('get_source','_record'))
            or state is not None and state.get('visiting')):
        return None
    before = (_version(store), read_phase.epoch())
    # A source-local card query cannot take the leaf shortcut for any card
    # outside these inputs. Still include every reference, never a top-k or
    # matching subset. Unusual shapes keep the original whole-pool reader.
    source_ids=None
    if type(claim_inputs) is list:
        try:
            if all(type(c) is dict and type(c.get('source_refs')) is list
                   and all(type(r) is dict and type(r.get('source_id')) is str
                           for r in c['source_refs']) for c in claim_inputs):
                source_ids=_preload_ids(store,(r['source_id'] for c in claim_inputs for r in c['source_refs']))
        except (KeyError,TypeError,AttributeError):pass
    elif claim_inputs is None:
        from .store import _DEFAULT_CAUSAL_QUERY_READERS
        from .stored_inputs import native_decoders
        if (native_decoders() and all(name not in store.__dict__ and
                getattr(type(store),name) is _DEFAULT_CAUSAL_QUERY_READERS[name]
                for name in ('_claims','_claim_source_inputs'))):
            try:
                index,canonical=store._claim_source_inputs(scope)
                if canonical:source_ids=_preload_ids(store,index)
            except (ValueError,TypeError,KeyError,AttributeError,RecursionError):pass
    sources=_preload_rows(store,scope,source_ids)
    # These are live split controls; no inferred identity or age exclusions.
    try:
        held = person_splits.held_claims(store, scope)
        blocked = person_splits.blocked(store, scope)
    except (ValueError, TypeError, KeyError, AttributeError):
        # Preserve where the original predicate encounters damaged controls;
        # an excluded card must not cause an earlier unrelated exception.
        return None
    if before != (_version(store), read_phase.epoch()): return None
    return sources, held, blocked, state, before


def leaf(store, scope, claim, inputs):
    if inputs is None: return False
    from . import assistant_intake, introductions, provenance
    from .eligibility_cache import _version
    from .store import MemoryStore,_DEFAULT_SOURCE_READER,_DEFAULT_RECORD_READER
    sources, held, blocked, state, stamp = inputs
    if (not _enabled.get() or not read_phase.active()
            or provenance._projecting_state.get()
            or assistant_intake._checking.get() is not state
            or state is not None and state.get('visiting')
            or not assistant_intake._ordinary_context(store, scope, _stored_inputs=True)
            or type(store) is not MemoryStore
            or type(store).get_source is not _DEFAULT_SOURCE_READER
            or type(store)._record is not _DEFAULT_RECORD_READER
            or any(k in store.__dict__ for k in ('get_source','_record'))
            or stamp != (_version(store), read_phase.epoch())):
        return False
    try:
        if (claim['scope_id'] != scope or claim['kind'] not in {'fact','event','stance'}
                or any(type(claim.get(key, [])) is not list or claim.get(key)
                       for key in _EMPTY_LISTS)
                or any(type(claim.get(key, {})) is not dict or claim.get(key)
                       for key in _EMPTY_DICTS)
                or claim.get('person_assignment_id') or claim.get('historical_repair_of')
                or claim['id'] in held or introductions._entity_ids(claim) & blocked):
            return False
        hash((claim['scope_id'], claim['id'], claim['version']))
        refs = claim['source_refs']
        return type(refs) is list and all(r['source_id'] in sources for r in refs)
    except (KeyError, TypeError, AttributeError):
        return False


def commitment_leaf(store, scope, claim, inputs, *, proactive, memo=None):
    """Consume existing current exposure proofs once for a simple commitment.

    No new permission result is stored. False means run the original formula,
    not refuse the card. Dynamic holds, person splits and commitment evidence
    remain live; temporal/recursive/legacy branches never use this implication.
    """
    if inputs is None or claim.get('kind') != 'commitment':return False
    from . import assistant_intake, commitments, workflow, source_inputs
    from .eligibility_cache import _version
    from .stored_inputs import native_decoders, native_json_methods
    from .store import (MemoryStore, _DEFAULT_DEPENDENCIES_LIVE, _DEFAULT_CAUSAL_QUERY_READERS,
                        _DEFAULT_PURE_INPUT_READERS, _DEFAULT_SOURCE_FIELDS)
    sources, held, blocked, state, stamp = inputs

    def current():
        return (_enabled.get() and read_phase.active() and not provenance._projecting_state.get()
            and type(store) is MemoryStore and native_decoders() and native_json_methods()
            and assistant_intake._checking.get() is state
            and (state is None or state.get('shared') and not state.get('visiting')
                 and not state.get('deferred') and not state.get('special'))
            and assistant_intake._ordinary_context(store, scope)
            and type(store)._dependencies_live is _DEFAULT_DEPENDENCIES_LIVE
            and '_dependencies_live' not in store.__dict__
            and type(store)._source_fields is _DEFAULT_SOURCE_FIELDS and '_source_fields' not in store.__dict__
            and source_inputs.current is source_inputs._NATIVE_CURRENT
            and (commitments.certificate, commitments.host_proof, commitments._sent_proof,
                 commitments._shape, commitments._key) == commitments._LIVE_READERS
            and all(getattr(type(store), name) is fn and name not in store.__dict__
                    for name,fn in {**_DEFAULT_CAUSAL_QUERY_READERS, **_DEFAULT_PURE_INPUT_READERS}.items())
            and all(getattr(module,name) is fn for module,name,fn in _COMMITMENT_PREDICATES)
            and workflow.read is workflow._STORED_READ and workflow.records is workflow._STORED_RECORDS
            and stamp == (_version(store), read_phase.epoch()))

    if not current():return False
    try:
        if (type(scope) is not str or type(claim['scope_id']) is not str
                or type(claim['id']) is not str or type(claim['version']) is not int
                or claim['scope_id'] != scope or claim.get('basis') != 'direct'
                or any(type(claim.get(k, [])) is not list or claim.get(k)
                       for k in (*_EMPTY_LISTS, 'reason_gaps'))
                or any(type(claim.get(k, {})) is not dict or claim.get(k) for k in _EMPTY_DICTS)
                or claim.get('person_assignment_id') or claim.get('historical_repair_of')
                or claim.get('historical_only')
                or type(claim.get('payload')) is not dict
                or type(claim['payload'].get('reason_ids', [])) is not list
                or claim['payload'].get('reason_ids')
                or claim['id'] in held or introductions._entity_ids(claim) & blocked):return False
        refs=claim['source_refs']
        if type(refs) is not list or not refs or any(type(r) is not dict or
                type(r.get('source_id')) is not str for r in refs):return False
        key=(scope,claim['id'],claim['version']);hash(key)
        if memo is not None and key in memo:return False
    except (KeyError,TypeError,AttributeError):return False
    # These are the original dynamic predicates, including absent review,
    # newly inserted pending evidence, and the actual host delivery receipt.
    if (not commitments.live(store,claim) or commitments.pending_blocks(store,claim)
            or proactive and commitments.quiet(store,claim)):return False
    for ref in refs:
        sid=ref['source_id']
        if sid in sources:
            import json
            source=json.loads(sources[sid])
            if source.get('migration_original') or source.get('origin') != 'message':return False
            continue  # User acceptance keeps its own speaker; not the promiser.
        pair=provenance.canonical_history(store,scope,sid)
        if pair is None or pair[1] is not True:return False
        source=pair[0]
        if (source.get('id') != sid or source.get('scope_id') != scope
                or source.get('role') != 'assistant' or source.get('status') != 'active'
                or source.get('delivery_stage') != 'written_to_socket'
                or not source.get('provenance') or source.get('migration_original')
                or source.get('scene') == 'private'
                or type(source.get('retired_restrictions', [])) is not list
                or source.get('retired_restrictions')
                or source.get('speaker_id') != claim['payload'].get('promiser_id')):return False
    if not current():return False
    if memo is not None:memo[key]=True
    return True


def reader_inputs(store,scope,*,source_ids=None):
    """Lazily capture existing canonical data for a bounded proof traversal."""
    from .eligibility_cache import _version
    phase=read_phase._phase.get();stamp=(_version(store),read_phase.epoch())
    rows=source_rows(store,scope,source_ids=source_ids)
    if (not rows or phase is not read_phase._phase.get()
            or stamp!=(_version(store),read_phase.epoch())):return None
    return store,scope,phase,stamp,rows


def read_source(store,scope,sid,inputs,*,_borrow=False):
    from . import assistant_intake,provenance
    from .eligibility_cache import _version
    from .store import _DEFAULT_SOURCE_READER
    import json
    with store._lock:
        if (inputs is not None and isinstance(sid,str) and read_phase.active()
                and _enabled.get() and type(store).get_source is _DEFAULT_SOURCE_READER
                and 'get_source' not in store.__dict__ and not provenance._projecting_state.get()
                and assistant_intake._ordinary_context(store,scope)
                and not assistant_intake.checking_source_ids(store,scope)):
            owner,owner_scope,phase,stamp,rows=inputs
            if (owner is store and owner_scope==scope
                    and phase is read_phase._phase.get() and stamp==(_version(store),read_phase.epoch())
                    and sid in rows):
                store._scope(scope)
                from .stored_inputs import native_decoders
                if _borrow and native_decoders():
                    import sys
                    # Owned by this exact read phase; only introductions.live
                    # borrows it, and it never returns the source object.
                    key=('plain-user-source',id(store),scope,sid,stamp,sys.get_int_max_str_digits(),rows[sid])
                    if key not in phase:phase[key]=json.loads(rows[sid])
                    return phase[key]
                return json.loads(rows[sid])
        return store.get_source(scope,sid)

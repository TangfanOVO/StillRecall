"""Versioned direct exposure, distinct from a statement's factual evidence.

The host owns these receipts. A prior reply is an utterance, not an instruction
to re-prove every input to every ancestor. Disclosure still checks its direct
permissions; an exposure edge is never substituted for a factual source_ref.
"""
from copy import deepcopy
from hashlib import sha256
from contextvars import ContextVar

from . import workflow, read_phase
from .eligibility_cache import control_memo
from .stored_inputs import memo as stored_memo
from .store import ValidationError, RevisionConflict, _dump
from .literal_copies import literal_copy, literal_copy_spans
import json
import time
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone

VERSION = 2
STATE_VERSION = 10  # Hold clock inputs changed; rebuild prior derived states once.
_projecting_state=ContextVar('direct_control_state_projection',default=False)
IDENTITY_KINDS={'identity_mention','identity_revision','identity_head','identity_scope_review','person_assignment',
    'person_link','person_link_head','person_link_hold','person_split','person_split_head',
    'person_split_hold','person_role_recovery','claim_hold','claim_hold_release'}
SPECIAL = ('quiet_grant', 'quiet_source_reads', 'note_grant', 'historical_views', 'scene_views',
           'correction_read_grants', 'temporary_reflection_versions',
           'temporary_note_importance_receipts','control_proof_sources')
OBJECT_MAPS=('reflection_versions','recap_item_versions','person_link_versions',
    'person_hold_versions','person_split_hold_versions','reason_link_versions',
    'seen_reason_link_versions','note_importance_receipts')
IDENTITY_MAPS=('name_view_bindings','identity_alias_bindings','identity_binding_versions',
    'person_link_versions','person_hold_versions','person_split_hold_versions')
QUOTE_KINDS={'reason_link','reason_guard','qualifier_review','qualifier_guard',
             'person_link','person_link_head','person_link_hold','person_assignment',
             'person_split','person_split_head','person_split_hold','person_role_recovery'}


def _control_sources(store,scope,kind,row,claims=None):
    ids=set(row.get('source_versions',{}))|{r['source_id'] for r in row.get('source_refs',[])}
    if kind in {'reason_link','reason_guard','qualifier_review','qualifier_guard','claim_hold','claim_hold_release'}:
        for cid in (row.get('stance_id'),row.get('claim_id')):
            c=(claims or {}).get(cid) or (store.get_claim(scope,cid) if cid else None) or {}
            ids.update(r['source_id'] for r in c.get('source_refs',[]))
    if kind=='person_link_head':
        for r in workflow.records(store,scope,'person_link'):
            if r.get('slot')==row.get('slot'):ids.update(x['source_id'] for x in r.get('source_refs',[]))
    if kind=='person_split_head':
        for r in workflow.records(store,scope,'person_split'):
            if r.get('entity_id')==row.get('entity_id'):ids.update(x['source_id'] for x in r.get('source_refs',[]))
    if kind=='person_role_recovery':
        c=(claims or {}).get(row.get('base_id')) or (store.get_claim(scope,row['base_id']) if row.get('base_id') else None) or {}
        ids.update(r['source_id'] for r in c.get('source_refs',[]))
    return ids


HOLD_KINDS={'claim_hold','claim_hold_release'}


def _hold_identity_related(store,scope,targets):
    related=_hold_identity_targets(store,scope,targets)
    return related is None or bool(related)


def _hold_identity_targets(store,scope,targets):
    """Classify one synchronous set; None means original global checking."""
    from .store import MemoryStore,_DEFAULT_PURE_INPUT_READERS,_DEFAULT_CAUSAL_QUERY_READERS,_DEFAULT_HOLD_GRAPH_READERS
    from .stored_inputs import native_decoders
    try:targets=set(targets)
    except (TypeError,ValueError):return None
    if not targets:return frozenset()
    if (type(store) is not MemoryStore or not native_decoders()
            or workflow.records is not workflow._STORED_RECORDS or workflow.read is not workflow._STORED_READ
            or any(getattr(type(store),name) is not fn or name in store.__dict__
                for defaults in (_DEFAULT_PURE_INPUT_READERS,_DEFAULT_CAUSAL_QUERY_READERS,_DEFAULT_HOLD_GRAPH_READERS)
                for name,fn in defaults.items())
            or any(type(cid) is not str or not cid for cid in targets)):
        return None
    inputs=_identity_hold_inputs(store,scope)
    if inputs is None:return None
    return frozenset((targets-inputs[0])|(targets&inputs[1]))


@read_phase.shared_memo
@stored_memo('claims','controls','aliases')
def _identity_hold_graph(store,scope):
    """Opaque reverse input graph; a conservative superset of held closure.

    Dependencies and all reasons are followed backwards. All corroboration
    edges are undirected, even differing payloads: extra checks are allowed,
    but this input filter can never remove an actual affected identity.
    It contains no live permission or source-qualification result. Relevant
    claims/control/alias generations retire its existing operation-local reuse.
    """
    try:
        from .selection_inputs import metadata_claims
        rows=metadata_claims(store,scope)
        if any(type(c.get('id')) is not str or not c['id'] for c in rows):return None
        claims={c['id']:c for c in rows};roots=set()
        if len(claims)!=len(rows):return None
        for kind in IDENTITY_KINDS-HOLD_KINDS:
            for row in workflow.records(store,scope,kind):
                if type(row.get('id')) is not str:return None
                if kind=='identity_mention' and type(row.get('source_id')) is not str:return None
                roots.update(_control_sources(store,scope,kind,row,claims))
                if row.get('source_id') is not None:roots.add(row['source_id'])
                for alias in row.get('alias_bindings',[]):roots.add(alias['source_id'])
        roots.update(a['source_id'] for a in store.list_aliases(scope))
        if any(type(sid) is not str or not sid for sid in roots):return None
        reverse={};reached=set()
        for cid,c in claims.items():
            refs=c.get('source_refs')
            if not isinstance(refs,list) or not refs and c.get('status')!='deleted':return None
            refs=refs+c.get('person_split_original_refs',[])
            if any(type(r.get('source_id')) is not str for r in refs):return None
            if any(r['source_id'] in roots for r in refs):reached.add(cid)
            payload=c.get('payload')
            if payload is None and c.get('status')=='deleted':payload={}
            parents=[d['claim_id'] for d in c.get('dependencies',[])]+payload.get('reason_ids',[])
            if any(type(x) is not str for x in parents):return None
            reverse.setdefault(cid,set()).update(parents)
            peer=c.get('corroborates')
            if peer is not None:
                if type(peer) is not str:return None
                reverse[cid].add(peer);reverse.setdefault(peer,set()).add(cid)
        todo=list(reached)
        while todo:
            for cid in reverse.get(todo.pop(),()):
                if cid not in reached:reached.add(cid);todo.append(cid)
        return frozenset(claims),frozenset(reached),frozenset(roots)
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return None  # Original global checking/error path for unknown input.


@read_phase.shared_memo
def _identity_hold_inputs(store,scope):
    # Only the static ID graph crosses unrelated journal writes. Source
    # qualifications are current inputs and are checked in this phase.
    graph=_identity_hold_graph(store,scope)
    if graph is None:return None
    try:
        for sid in graph[2]:
            source=store._record('sources',scope,sid)
            if (not source or source.get('role')!='user' or source.get('origin') not in ('message','confirmed_form')
                    or source.get('provenance') is not None or source.get('material_dependencies') is not None
                    or source.get('migration_original') or source.get('source_versions') or source.get('source_refs')):
                return None
        return graph[:2]
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):return None


@read_phase.shared_memo
def _quote_controls(store,scope):
    """Index explicit quotation controls once; never invoke fact selection.

    The status of a reason quoted inside a stance is a permission dependency.
    The status of an ordinary unrelated background fact is not.
    """
    from .selection_inputs import metadata_claims
    claims={c['id']:c for c in metadata_claims(store,scope)};out={}
    def add(ids,value):
        marker=sha256(_dump(value).encode()).hexdigest()
        for sid in ids:out.setdefault(sid,[]).append(marker)
    for c in claims.values():
        reasons=c.get('payload',{}).get('reason_ids',[])
        if reasons:
            add([r['source_id'] for r in c.get('source_refs',[])],
                [dict(id=rid,**{k:claims.get(rid,{}).get(k) for k in ('status','version','domain','archived','no_proactive','valid_from','valid_until','expires_at')}) for rid in reasons])
    for kind in sorted(QUOTE_KINDS):
        for r in workflow.records(store,scope,kind):
            support=set(r.get('evidence_ids',[]))
            if kind=='reason_link':
                reason=claims.get(r.get('reason_id') or r.get('reason'),{})
                # A new, valid explanatory relationship is not a restriction
                # on the utterance used to establish that very relationship.
                if reason.get('status')=='published' and not reason.get('archived') and not reason.get('no_proactive'):
                    continue
                support.add(r.get('reason_id') or r.get('reason'))
            head=workflow.read(store,scope,'person-split-head:'+r['entity_id']) if kind=='person_split' and r.get('entity_id') else None
            add(_control_sources(store,scope,kind,r,claims),dict(record=r,head=head,support=[
                dict(id=cid,**{k:claims.get(cid,{}).get(k) for k in
                    ('status','version','domain','archived','no_proactive','valid_from','valid_until','expires_at')})
                for cid in sorted(support- {None})]))
    return {sid:tuple(sorted(values)) for sid,values in out.items()}


@read_phase.shared_memo
@stored_memo('claims','guards','controls','aliases')
def _control_time_inputs(store,scope):
    """Existing control boundaries indexed once; no reply-level lifetime."""
    from .store import _instant
    from .host_memory import _INPUT_TIMES
    from .source_retention import historical_guard
    from .selection_inputs import metadata_claims
    by_source={};identity_raw={};identity=set();holds=[];claims={c['id']:c for c in metadata_claims(store,scope)}
    def times(row):
        values={_instant(row[k]).timestamp() for k in (*_INPUT_TIMES,'valid_to','observed_at','temporal_confirmation_cutoff') if row.get(k)}
        for interval in row.get('historical_exclusions',[]):
            values.update(_instant(interval[k]).timestamp() for k in ('start','end') if interval.get(k))
        return values
    def add(ids,values):
        if values:
            for sid in ids:by_source.setdefault(sid,set()).update(values)
    for c in claims.values():
        add({r['source_id'] for r in c.get('source_refs',[])},times(c))
    from .source_retention import restriction_metadata
    for sid,raw,_,length in restriction_metadata(store,scope):
        if not length:continue
        for guard in json.loads(raw):
            add([sid],times(historical_guard(guard)))
            identity_raw.setdefault(sid,set()).update(times(guard))
    for c in claims.values():
        for rid in c.get('payload',{}).get('reason_ids',[]):
            add({r['source_id'] for r in c.get('source_refs',[])},times(claims.get(rid,{})))
    for kind in QUOTE_KINDS:
        for row in workflow.records(store,scope,kind):
            for cid in set(row.get('evidence_ids',[]))|{row.get('reason_id'),row.get('reason')}:
                add(_control_sources(store,scope,kind,row,claims),times(claims.get(cid,{})))
    # Equivalent/renamed identities have shared control scope. Only identity
    # evidence enters this small union, not all ordinary facts in the library.
    for kind in IDENTITY_KINDS:
        for row in workflow.records(store,scope,kind):
            points=times(row)
            for sid in _control_sources(store,scope,kind,row,claims):
                points.update(by_source.get(sid,()));points.update(identity_raw.get(sid,()))
            if kind in HOLD_KINDS:holds.append((row.get('claim_id'),tuple(sorted(points))))
            else:identity.update(points)
    for row in store.list_aliases(scope):
        identity.update(by_source.get(row['source_id'],()));identity.update(identity_raw.get(row['source_id'],()))
    base=({sid:tuple(sorted(v)) for sid,v in by_source.items()},tuple(sorted(identity)))
    return base,tuple(holds)


@read_phase.batch
@read_phase.shared_memo
def _control_times(store,scope):
    # Pure time fields retain their existing operation-local reuse. The graph
    # and source-role inputs are evaluated in this current synchronous phase,
    # including when a single get_source entered without a surrounding phase.
    base,holds=_control_time_inputs(store,scope)
    if not holds:return base
    # Even with every memo disabled, a single time-table computation reads
    # its input graph once, not once per historical hold. No result escapes it.
    related=_hold_identity_targets(store,scope,[cid for cid,_ in holds])
    identity=set(base[1])
    for cid,points in holds:
        if related is None or cid in related:identity.update(points)
    return base[0],tuple(sorted(identity))


def control_clock(store,scope,proof):
    """Bind a derived state to current applicable windows of its controls.

    This is a read of existing conditions, not a persisted permission result or
    an expires_at for an utterance. Unknown legacy products take the old check.
    """
    from .eligibility_cache import _window
    by_source,identity=_control_times(store,scope);points=set();visiting=set()
    def add_proof(p):
        for edge in p.get('direct_sources',[]):points.update(by_source.get(edge['source_id'],()))
        if p.get('identity_views') or p.get('identity'):points.update(identity)
        for obj in p.get('direct_objects',[]):
            oid=obj['id']
            if oid.startswith('entity-binding:'):points.update(identity);continue
            if oid.startswith('claim-control:'):
                row=store.get_claim(scope,oid.removeprefix('claim-control:')) or {}
            elif oid.startswith('note-priority:'):
                head=workflow.read(store,scope,'note-importance-head:'+oid.removeprefix('note-priority:')) or {}
                row=workflow.read(store,scope,head.get('action_id','')) or {}
                points.update(by_source.get(row.get('proof_id'),()))
            else:row=workflow.read(store,scope,oid) or {}
            for sid in set(row.get('source_versions',{}))|{r['source_id'] for r in row.get('source_refs',[])}:
                points.update(by_source.get(sid,()))
            if row.get('kind') in {'reflection','recap_item'}:
                nested=row.get('material_dependencies',{}).get('provenance')
                if not nested or oid in visiting:return False
                visiting.add(oid)
                if not add_proof(nested):return False
                visiting.remove(oid)
        return True
    if not add_proof(proof):return None
    points=tuple(sorted(points));window=_window(points)
    return sha256(_dump([points,window]).encode()).hexdigest() if window is not None else None


def install(store):
    """Rebuildable reverse edges; canonical receipts remain in existing records.

    Dirty IDs and edges participate in the same SQLite transaction as the edit.
    No recursive authority calculation or background model is run by a trigger.
    """
    store._db.executescript('''
        CREATE TABLE IF NOT EXISTS source_exposure_links (
            scope_id TEXT NOT NULL, owner_id TEXT NOT NULL, source_id TEXT NOT NULL,
            source_version INTEGER NOT NULL, purpose TEXT NOT NULL,
            PRIMARY KEY(scope_id,owner_id,source_id,source_version,purpose));
        CREATE INDEX IF NOT EXISTS source_exposure_reverse
            ON source_exposure_links(scope_id,source_id,owner_id);
        CREATE TEMP TABLE exposure_dirty(scope_id TEXT,id TEXT,PRIMARY KEY(scope_id,id));
        CREATE TABLE IF NOT EXISTS exposure_object_links (
            scope_id TEXT NOT NULL,owner_id TEXT NOT NULL,object_id TEXT NOT NULL,
            PRIMARY KEY(scope_id,owner_id,object_id));
        CREATE INDEX IF NOT EXISTS exposure_object_reverse ON exposure_object_links(scope_id,object_id,owner_id);
        CREATE TEMP TRIGGER exposure_object_source_insert AFTER INSERT ON main.sources BEGIN
            INSERT OR REPLACE INTO exposure_object_links
              SELECT NEW.scope_id,NEW.id,json_extract(value,'$.id')
              FROM json_each(NEW.data,'$.provenance.direct_objects'); END;
        CREATE TEMP TRIGGER exposure_object_source_update AFTER UPDATE ON main.sources BEGIN
            DELETE FROM exposure_object_links WHERE scope_id=NEW.scope_id AND owner_id=NEW.id;
            INSERT OR REPLACE INTO exposure_object_links
              SELECT NEW.scope_id,NEW.id,json_extract(value,'$.id')
              FROM json_each(NEW.data,'$.provenance.direct_objects');
            INSERT OR IGNORE INTO exposure_object_links
              SELECT NEW.scope_id,NEW.id,'identity-view-controls'
              WHERE json_array_length(NEW.data,'$.provenance.identity_views')>0; END;
        CREATE TEMP TRIGGER exposure_workflow_insert AFTER INSERT ON main.workflow_records
          WHEN NEW.kind IN ('reflection','recap_item','identity_mention','identity_revision','identity_head',
            'person_link','person_link_head','person_link_hold','person_split','person_split_head',
            'person_split_hold','reason_link','reason_guard','qualifier_guard','qualifier_review',
            'claim_correction_hold','attention_policy') BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT NEW.scope_id,key FROM json_each(NEW.data,'$.source_versions'); END;
        CREATE TEMP TRIGGER exposure_workflow_update AFTER UPDATE ON main.workflow_records
          WHEN NEW.kind IN ('reflection','recap_item','identity_mention','identity_revision','identity_head',
            'person_link','person_link_head','person_link_hold','person_split','person_split_head',
            'person_split_hold','reason_link','reason_guard','qualifier_guard','qualifier_review',
            'claim_correction_hold','attention_policy') BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT OLD.scope_id,key FROM json_each(OLD.data,'$.source_versions');
            INSERT OR IGNORE INTO exposure_dirty
              SELECT NEW.scope_id,key FROM json_each(NEW.data,'$.source_versions'); END;
        CREATE TEMP TRIGGER exposure_source_insert AFTER INSERT ON main.sources BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id);
            INSERT OR REPLACE INTO source_exposure_links
              SELECT NEW.scope_id,NEW.id,json_extract(value,'$.source_id'),
                json_extract(value,'$.version'),json_extract(value,'$.purpose')
              FROM json_each(NEW.data,'$.provenance.direct_sources'); END;
        CREATE TEMP TRIGGER exposure_source_update AFTER UPDATE ON main.sources BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id);
            DELETE FROM source_exposure_links WHERE scope_id=NEW.scope_id AND owner_id=NEW.id;
            INSERT OR REPLACE INTO source_exposure_links
              SELECT NEW.scope_id,NEW.id,json_extract(value,'$.source_id'),
                json_extract(value,'$.version'),json_extract(value,'$.purpose')
              FROM json_each(NEW.data,'$.provenance.direct_sources'); END;
        CREATE TEMP TRIGGER exposure_claim_insert AFTER INSERT ON main.claims BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'claim-control:' || NEW.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT NEW.scope_id,json_extract(value,'$.source_id') FROM json_each(NEW.data,'$.source_refs'); END;
        CREATE TEMP TRIGGER exposure_claim_update AFTER UPDATE ON main.claims BEGIN
            INSERT OR IGNORE INTO exposure_dirty
              SELECT OLD.scope_id,json_extract(value,'$.source_id') FROM json_each(OLD.data,'$.source_refs');
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'claim-control:' || NEW.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT NEW.scope_id,json_extract(value,'$.source_id') FROM json_each(NEW.data,'$.source_refs'); END;
    ''')
    # The index is derived and contains no prose. Reopen/restore can reconstruct
    # it without inventing direct relations for an unmarked legacy source.
    store._db.execute('''INSERT OR IGNORE INTO source_exposure_links
        SELECT s.scope_id,s.id,json_extract(e.value,'$.source_id'),
            json_extract(e.value,'$.version'),json_extract(e.value,'$.purpose')
        FROM sources s,json_each(s.data,'$.provenance.direct_sources') e''')
    store._db.execute('''INSERT OR IGNORE INTO exposure_object_links
        SELECT s.scope_id,s.id,json_extract(e.value,'$.id')
        FROM sources s,json_each(s.data,'$.provenance.direct_objects') e''')
    for r in store._db.execute("SELECT scope_id,id,kind,data FROM workflow_records WHERE kind IN ('reflection','recap_item')").fetchall():
        index_record(store,r['scope_id'],r['id'],r['kind'],json.loads(r['data']))
    # Every directly bound control has the same notification path, including
    # tombstones written without workflow.write. No body is copied into it.
    store._db.executescript('''
        CREATE TEMP TRIGGER exposure_any_record_insert AFTER INSERT ON main.workflow_records
          WHEN NEW.kind IN ('reflection','recap_item','identity_mention','identity_revision','identity_head','identity_scope_review','person_assignment','person_link','person_link_head','person_link_hold','person_split','person_split_head','person_split_hold','person_role_recovery','claim_hold','claim_hold_release','reason_link','reason_guard','qualifier_review','qualifier_guard','note_importance','note_importance_head','attention_policy') BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id); END;
        CREATE TEMP TRIGGER exposure_any_record_update AFTER UPDATE ON main.workflow_records
          WHEN NEW.kind IN ('reflection','recap_item','identity_mention','identity_revision','identity_head','identity_scope_review','person_assignment','person_link','person_link_head','person_link_hold','person_split','person_split_head','person_split_hold','person_role_recovery','claim_hold','claim_hold_release','reason_link','reason_guard','qualifier_review','qualifier_guard','note_importance','note_importance_head','attention_policy') BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,NEW.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT OLD.scope_id,'note-priority:' || json_extract(OLD.data,'$.note_id')
              WHERE OLD.kind IN ('note_importance','note_importance_head') AND json_extract(OLD.data,'$.note_id') IS NOT NULL;
            INSERT OR IGNORE INTO exposure_dirty
              SELECT NEW.scope_id,'identity-view-controls'
              WHERE OLD.kind IN ('identity_mention','identity_revision','identity_head','person_assignment','person_link','person_link_head','person_link_hold','person_split','person_split_head','person_split_hold','person_role_recovery'); END;
        CREATE TEMP TRIGGER exposure_any_record_delete AFTER DELETE ON main.workflow_records
          WHEN OLD.kind IN ('reflection','recap_item','identity_mention','identity_revision','identity_head','identity_scope_review','person_assignment','person_link','person_link_head','person_link_hold','person_split','person_split_head','person_split_hold','person_role_recovery','claim_hold','claim_hold_release','reason_link','reason_guard','qualifier_review','qualifier_guard','note_importance','note_importance_head','attention_policy') BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(OLD.scope_id,OLD.id);
            INSERT OR IGNORE INTO exposure_dirty
              SELECT OLD.scope_id,'note-priority:' || json_extract(OLD.data,'$.note_id')
              WHERE OLD.kind IN ('note_importance','note_importance_head') AND json_extract(OLD.data,'$.note_id') IS NOT NULL;
            INSERT OR IGNORE INTO exposure_dirty
              SELECT OLD.scope_id,'identity-view-controls'
              WHERE OLD.kind IN ('identity_mention','identity_revision','identity_head','person_assignment','person_link','person_link_head','person_link_hold','person_split','person_split_head','person_split_hold','person_role_recovery'); END;
        CREATE TEMP TRIGGER exposure_alias_insert AFTER INSERT ON main.aliases BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_alias_update AFTER UPDATE ON main.aliases BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_alias_delete AFTER DELETE ON main.aliases BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(OLD.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_entity_insert AFTER INSERT ON main.entities BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_entity_update AFTER UPDATE ON main.entities BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_entity_delete AFTER DELETE ON main.entities BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(OLD.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_identity_source_insert AFTER INSERT ON main.sources
          WHEN json_array_length(NEW.data,'$.provenance.identity_views')>0 BEGIN
            INSERT OR REPLACE INTO exposure_object_links VALUES(NEW.scope_id,NEW.id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_identity_source_update AFTER UPDATE ON main.sources
          WHEN json_array_length(NEW.data,'$.provenance.identity_views')>0 BEGIN
            INSERT OR REPLACE INTO exposure_object_links VALUES(NEW.scope_id,NEW.id,'identity-view-controls'); END;
    ''')
    store._db.execute('''INSERT OR IGNORE INTO exposure_object_links
        SELECT scope_id,id,'identity-view-controls' FROM sources
        WHERE json_array_length(data,'$.provenance.identity_views')>0''')
    # A trusted direct receipt can be reprocessed, but missing state never
    # silently means clear. Legacy receipts without v2 remain on compatibility.
    store._db.execute('''INSERT OR IGNORE INTO exposure_dirty
        SELECT s.scope_id,s.id FROM sources s LEFT JOIN workflow_records r
          ON r.scope_id=s.scope_id AND r.id='exposure-state:' || s.id
        WHERE json_extract(s.data,'$.provenance.processing_version')=?
          AND COALESCE(json_extract(r.data,'$.state_version'),0)!=?''',(VERSION,STATE_VERSION))
    # Scope reassessments and correction holds are also inputs to live name
    # bindings. Keep their notification next to the shared identity dependency.
    store._db.executescript('''
        CREATE TEMP TRIGGER exposure_identity_scope_insert AFTER INSERT ON main.workflow_records
          WHEN NEW.kind='identity_scope_review' BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_identity_scope_update AFTER UPDATE ON main.workflow_records
          WHEN OLD.kind='identity_scope_review' BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(NEW.scope_id,'identity-view-controls'); END;
        CREATE TEMP TRIGGER exposure_identity_scope_delete AFTER DELETE ON main.workflow_records
          WHEN OLD.kind='identity_scope_review' BEGIN
            INSERT OR IGNORE INTO exposure_dirty VALUES(OLD.scope_id,'identity-view-controls'); END;
    ''')


    # Store only opaque targets. BEFORE INSERT also sees the row erased by
    # REPLACE; UPDATE OR REPLACE can displace another key as well.
    store._db.execute('CREATE TEMP TABLE exposure_hold_dirty(scope_id TEXT,claim_id TEXT)')
    for action,refs in (('INSERT',('NEW',)),('UPDATE',('OLD','NEW')),('DELETE',('OLD',))):
        clauses=[]
        for ref in refs:
            clauses.append("INSERT INTO exposure_hold_dirty SELECT "+ref+".scope_id,CASE WHEN json_valid("+ref+".data) THEN json_extract("+ref+".data,'$.claim_id') END WHERE "+ref+".kind IN ('claim_hold','claim_hold_release');")
        if action in ('INSERT','UPDATE'):
            clauses.append("INSERT INTO exposure_hold_dirty SELECT scope_id,CASE WHEN json_valid(data) THEN json_extract(data,'$.claim_id') END FROM workflow_records WHERE scope_id=NEW.scope_id AND id=NEW.id AND kind IN ('claim_hold','claim_hold_release');")
        store._db.execute('CREATE TEMP TRIGGER exposure_hold_record_'+action+' BEFORE '+action+' ON main.workflow_records BEGIN '+''.join(clauses)+' END')
        clauses=['INSERT INTO exposure_hold_dirty VALUES ('+ref+'.scope_id,'+ref+'.claim_id);' for ref in refs]
        if action in ('INSERT','UPDATE'):
            clauses.append('INSERT INTO exposure_hold_dirty SELECT scope_id,claim_id FROM recall_holds WHERE scope_id=NEW.scope_id AND claim_id=NEW.claim_id AND source_id=NEW.source_id;')
        store._db.execute('CREATE TEMP TRIGGER exposure_hold_row_'+action+' BEFORE '+action+' ON main.recall_holds BEGIN '+''.join(clauses)+' END')


def _clock_events(store,dirty):
    """Time is a control event, not an utterance lifetime or a passed proof.

    Only control sources crossing a boundary notify the existing reverse
    edges. Reads still recheck current clocks without writing. The cursor is
    committed with the derived states and also handles rewind and reopen.
    """
    scopes={s for s,_ in dirty}|{r[0] for r in store._db.execute(
        "SELECT DISTINCT scope_id FROM workflow_records WHERE kind='source_exposure_state'")}
    ticks=[];now=[time.time(),datetime.now(timezone.utc).timestamp()]
    for scope in scopes:
        key='exposure-control-clock';old=workflow.read(store,scope,key) or {}
        previous=old.get('clocks')
        by_source,identity=_control_times(store,scope)
        points=sorted(set(identity).union(*by_source.values()))
        catalogue=sha256(_dump(points).encode()).hexdigest()
        positions=[[bisect_left(points,t),bisect_right(points,t)] for t in now]
        # Wall time advancing within an unchanged control window is not an
        # event. This also keeps frozen-clock QA on the same work path.
        if old.get('catalogue')==catalogue and old.get('positions')==positions:continue
        def crossed(points):
            return bool(points) and (not isinstance(previous,list) or len(previous)!=2 or
                any(a!=b and any(min(a,b)<=p<=max(a,b) for p in points)
                    for a,b in zip(previous,now)))
        dirty.extend((scope,sid) for sid,points in by_source.items() if crossed(points))
        if crossed(identity):dirty.append((scope,'identity-view-controls'))
        ticks.append((scope,dict(id=key,kind='source_control_clock',status='active',
            clocks=now,catalogue=catalogue,positions=positions)))
    return ticks


@read_phase.batch
def finish(store):
    """Finite direct-content propagation before COMMIT, one owner per event.

    A reply hidden because it saw a quiet source does not itself become another
    quiet root. Factual dependency propagation remains the claim graph's job.
    """
    dirty=store._db.execute('SELECT scope_id,id FROM exposure_dirty').fetchall()
    holds={}
    for scope,cid in store._db.execute('SELECT scope_id,claim_id FROM exposure_hold_dirty'):
        holds.setdefault(scope,set()).add(cid)
    for scope,targets in holds.items():
        if _hold_identity_related(store,scope,targets):dirty.append((scope,'identity-view-controls'))
    ticks=_clock_events(store,dirty)
    if not dirty:
        for scope,row in ticks:workflow.write(store,scope,row['id'],row['kind'],row)
        store._db.execute('DELETE FROM exposure_hold_dirty')
        return
    # Evidence changes notify their existing control key as well as the source
    # edge. Identity changes may affect equivalent peers; calculate that finite
    # scope once, not once for each old reply. Unrelated ordinary appends do not
    # invalidate the identity catalogue.
    scopes={scope for scope,_ in dirty}
    for scope in scopes:
        ids={oid for sc,oid in dirty if sc==scope}
        identity_changed='identity-view-controls' in ids
        for kind in IDENTITY_KINDS:
            for row in workflow.records(store,scope,kind):
                roots=_control_sources(store,scope,kind,row)
                if row['id'] in ids or ids&roots:
                    if kind not in HOLD_KINDS or _hold_identity_related(store,scope,{row.get('claim_id')}):
                        identity_changed=True
        if any(r['source_id'] in ids for r in store.list_aliases(scope)):identity_changed=True
        if identity_changed:
            dirty.append((scope,'identity-view-controls'))
            dirty.extend((scope,r[0]) for r in store._db.execute(
                "SELECT DISTINCT object_id FROM exposure_object_links WHERE scope_id=? AND object_id LIKE 'entity-binding:%'",(scope,)))
        for row in workflow.records(store,scope,'note_importance'):
            if row.get('proof_id') in ids and row.get('note_id'):
                dirty.append((scope,'note-priority:'+row['note_id']))
    affected={}
    for scope,oid in dirty:
        if oid.startswith('claim-control:'):affected.setdefault(scope,set()).add(oid.removeprefix('claim-control:'))
    for scope,ids in affected.items():
        for c in store._claims(scope):
            if ids.intersection(c.get('payload',{}).get('reason_ids',[])):
                dirty.extend((scope,r['source_id']) for r in c.get('source_refs',[]))
        claims={c['id']:c for c in store._claims(scope)}
        for kind in ('qualifier_review','qualifier_guard','reason_link'):
            for row in workflow.records(store,scope,kind):
                if ids.intersection(set(row.get('evidence_ids',[]))|{row.get('reason_id'),row.get('reason')}):
                    dirty.extend((scope,sid) for sid in _control_sources(store,scope,kind,row,claims))
    # A directly displayed card includes its source quotation controls even
    # when that original was not separately delivered as a raw-source item.
    for scope in scopes:
        ids={oid for sc,oid in dirty if sc==scope}
        dirty.extend((scope,'claim-control:'+c['id']) for c in store._claims(scope)
            if ids.intersection(r['source_id'] for r in c.get('source_refs',[])))
    owners=set()
    for scope,sid in dirty:
        owners.add((scope,sid))
        owners.update((scope,r[0]) for r in store._db.execute(
            'SELECT owner_id FROM source_exposure_links WHERE scope_id=? AND source_id=?',(scope,sid)))
        owners.update((scope,r[0]) for r in store._db.execute(
            'SELECT owner_id FROM exposure_object_links WHERE scope_id=? AND object_id=?',(scope,sid)))
    changes=[]
    # Products may directly quote a source; follow only product-reference
    # edges here. A withheld AI utterance never becomes a new quiet root.
    queue=list(owners)
    while queue:
        scope,oid=queue.pop()
        if store._record('sources',scope,oid):continue
        for r in store._db.execute('SELECT owner_id FROM exposure_object_links WHERE scope_id=? AND object_id=?',(scope,oid)):
            key=(scope,r[0])
            if key not in owners:owners.add(key);queue.append(key)
    for scope,sid in sorted(owners):
        source=store._record('sources',scope,sid)
        if not source or not source.get('provenance'):continue
        before_clock=control_clock(store,scope,source['provenance'])
        token=_projecting_state.set(True)
        try:
            assert_direct(store,scope,source['provenance'])
            status='restricted' if special(source) else 'clear'
        except (ValidationError,RevisionConflict,KeyError,TypeError):status='restricted'
        finally:_projecting_state.reset(token)
        after_clock=control_clock(store,scope,source['provenance'])
        row=dict(id='exposure-state:'+sid,kind='source_exposure_state',
            source_id=sid,source_version=source['version'],status=status,
            processing_version=VERSION,state_version=STATE_VERSION,
            control_clock=after_clock if before_clock==after_clock else None,
            proof_digest=sha256(_dump(source['provenance']).encode()).hexdigest())
        old=workflow.read(store,scope,row['id'])
        if old!=row:changes.append((scope,row))
    for scope,row in changes:workflow.write(store,scope,row['id'],'source_exposure_state',row)
    for scope,row in ticks:workflow.write(store,scope,row['id'],row['kind'],row)
    store._db.execute('DELETE FROM exposure_dirty')
    store._db.execute('DELETE FROM exposure_hold_dirty')


def merge_versions(target, values):
    """One current snapshot cannot silently choose the last conflicting ID."""
    for key, version in values.items():
        if key in target and target[key] != version:
            raise RevisionConflict('Conflicting versions in one current proof')
        target[key] = version
    return target


def recorded_status(store,scope,source):
    # This field is our own output, not an input to the status formula. Keep
    # every factual/proof field in the ordinary argument key.
    if isinstance(source,dict) and '_disclosure_state' in source:
        source={k:v for k,v in source.items() if k!='_disclosure_state'}
    return _recorded_status(store,scope,source,_projecting_state.get())


@control_memo
def _recorded_status(store,scope,source,projecting):
    """A derived row is usable only for exactly the current canonical receipt."""
    proof=source.get('provenance') or {}
    row=workflow.read(store,scope,'exposure-state:'+source['id']) or {}
    if not _state_matches(source,row,lambda:sha256(_dump(proof).encode()).hexdigest(),lambda:material_digest(source)):
        return 'pending'
    if projecting:return row.get('status','pending')
    clock=control_clock(store,scope,proof)
    unfinished=store._db.execute('SELECT 1 FROM exposure_dirty WHERE scope_id=? UNION ALL SELECT 1 FROM exposure_hold_dirty WHERE scope_id=? LIMIT 1',(scope,scope)).fetchone() is not None
    if unfinished or clock is None or row.get('control_clock')!=clock:
        # The clock changed without a write. Check the declared direct controls
        # now; this read neither extends authority nor writes a reply expiry.
        token=_projecting_state.set(True)
        try:
            assert_direct(store,scope,proof)
            return 'restricted' if special(source) else 'clear'
        except (ValidationError,RevisionConflict,KeyError,TypeError):return 'restricted'
        finally:_projecting_state.reset(token)
    return row.get('status','pending')


def _state_matches(source,row,proof_digest,materials_digest):
    """The original comparison, with source-local inputs supplied separately."""
    proof=source.get('provenance') or {}
    return not (row.get('processing_version')!=VERSION or row.get('state_version')!=STATE_VERSION
        or row.get('source_version')!=source['version'] or row.get('proof_digest')!=proof_digest()
        or proof.get('processing_version')!=VERSION
        or proof.get('materials_digest') is not None and proof['materials_digest']!=materials_digest())


def _canonical_inputs(store,scope,sid):
    # This gate must run BEFORE memo hits, including an in-phase switch into
    # provenance projection. The generic control memo has no such mode key.
    from .source_inputs import has_projection
    if not has_projection(store,scope,sid):return None
    return _canonical_inputs_cached(store,scope,sid)


@control_memo(json_result=True)
def _canonical_inputs_cached(store,scope,sid):
    return _canonical_inputs_current(store,scope,sid)


def _canonical_inputs_current(store,scope,sid):
    """Current source fields and inputs, before checking the utterance event."""
    from .source_inputs import current
    item=current(store,scope,sid)
    if item is None:return None
    source=item['source'];proof=source['provenance']
    row=workflow.read(store,scope,'exposure-state:'+sid) or {}
    if not _state_matches(source,row,lambda:item['proof_digest'],lambda:item['material_digest']):return None
    clock=control_clock(store,scope,item['clock_proof'])
    if (clock is None or row.get('control_clock')!=clock or row.get('status') not in {'clear','restricted'}
            or store._db.execute('SELECT 1 FROM exposure_dirty WHERE scope_id=? UNION ALL SELECT 1 FROM exposure_hold_dirty WHERE scope_id=? LIMIT 1',(scope,scope)).fetchone()):
        return None
    source['_disclosure_state']=row['status']
    # The complete inputs have now been compared. Readers consume only these
    # fields; do not repeatedly copy the per-edge clock proof into every hit.
    return dict(source=source,special=item['special'],recap_early_block=item['recap_early_block'],
                decode_int_limit=item.get('decode_int_limit'))


def selection_source(store,scope,sid,*,projected=False):
    """Only eligibility's source-field readers use this private projection.

    It cannot be passed to historical/supported or returned by a public API.
    All role, correction, dependency and commitment checks remain at callers.
    """
    item=_canonical_inputs(store,scope,sid)
    if item is not None:return item['source']
    return store.get_source(scope,sid) if projected else store._record('sources',scope,sid)


def _claim_excerpt_source(store,scope,sid):
    """Source fields for retrieval's reviewed-excerpt projection only.

    Keep the existing current disclosure comparison; omit only unused large
    receipt fields. Never pass this projection to historical/supported or a
    public complete-source API.
    """
    from . import read_phase,assistant_intake
    from .stored_inputs import native_decoders
    from .store import MemoryStore,_DEFAULT_SOURCE_READER,_DEFAULT_RECORD_READER
    if (type(store) is MemoryStore and type(scope) is str and type(sid) is str
            and read_phase.active() and native_decoders()
            and type(store).get_source is _DEFAULT_SOURCE_READER
            and type(store)._record is _DEFAULT_RECORD_READER
            and not any(k in store.__dict__ for k in ('get_source','_record'))
            and assistant_intake._checking.get() is None
            and assistant_intake._ordinary_context(store,scope) and not _projecting_state.get()):
        with store._lock:
            store._scope(scope)
            try:
                item=_canonical_inputs(store,scope,sid)
                import sys
                if item is not None and item.get('decode_int_limit')==sys.get_int_max_str_digits():
                    return item['source']
            except (ValueError,KeyError,TypeError,AttributeError,RecursionError):
                # An abnormal derived projection cannot suppress the original
                # read or turn its failure into an empty or authorized source.
                pass
    return store.get_source(scope,sid)

def selection_history(store,scope,sid):
    result=canonical_history(store,scope,sid)
    return result[1] if result is not None else historical(store,scope,store._record('sources',scope,sid))


def canonical_history(store,scope,sid,*,_for_index=False,_for_generation=False):
    """Private indexed inputs for the *existing* current-state branch only.

    None means use the entire original reader. No empty-control shortcut and
    no persistent permission result is introduced by this input projection.
    """
    from .source_inputs import has_projection
    if not has_projection(store,scope,sid):return None
    return _canonical_history_cached(store,scope,sid,_for_index=_for_index,_for_generation=_for_generation)


_CANONICAL_INPUT_READERS = (_canonical_inputs, _canonical_inputs_cached)


@control_memo
def _canonical_history_cached(store,scope,sid,*,_for_index=False,_for_generation=False):
    from .stored_inputs import native_decoders, native_json_methods
    from .source_inputs import has_projection
    # The outer memo already binds this same source to DB, context and clock.
    # Keep one formula; standalone field readers retain their own wrapper.
    item=((_canonical_inputs_current(store,scope,sid) if has_projection(store,scope,sid) else None)
          if (_canonical_inputs, _canonical_inputs_cached)==_CANONICAL_INPUT_READERS
          and native_decoders() and native_json_methods()
          else _canonical_inputs(store,scope,sid))
    if item is None:return None
    source=item['source']
    # source_views originally filters these before supported()/event(). Keep
    # that order even for malformed receipts behind an excluded source.
    if (_for_index and (source.get('domain')!='reality' or source.get('origin')!='message'
            or not source.get('index_allowed',True) or not source.get('raw_index_allowed',True))
            or (_for_index or _for_generation) and item['recap_early_block']):return source,False
    return source, bool(event(store,scope,source) and not item['special'] and source['_disclosure_state']=='clear')


@read_phase.shared_memo
def _plain_source_json(store,scope,sid):
    """Data-only routing, never a permission or a missing-proof inference.

    The original decoder and finite-JSON check apply to the whole record. A
    truthy proof is not serialized here: its original control/error order stays
    in the controlled reader. Immutable JSON also prevents caller mutation.
    """
    source=store._record('sources',scope,sid)
    if source is None:return True,None
    if source.get('provenance'):return False,None
    return True,_dump(source)


def canonical_source_json(store,scope,sid,projecting):
    plain,raw=_plain_source_json(store,scope,sid)
    return raw if plain else _controlled_source_json(store,scope,sid,projecting)


@control_memo
def _controlled_source_json(store,scope,sid,projecting):
    """Private canonical read, never a caller-supplied permission certificate.

    The mode is part of the key. The public store still decodes a fresh object,
    while writes, clocks, other connections and provider boundaries invalidate
    the existing synchronous control memo before any reuse.
    """
    source=store._record('sources',scope,sid)
    if source is None:return None
    if source.get('provenance'):
        source['_disclosure_state']=_recorded_status(store,scope,source,projecting)
    return _dump(source)


def special(source):
    materials = list(source.get('host_material_receipts', []))
    materials += [source.get('material_dependencies', {})]
    return any(any(m.get(k) for k in SPECIAL) for m in materials)


def event(store, scope, source):
    """Actual utterance only. This says nothing about truth or quote permission."""
    if not source or source.get('status') != 'active':
        return False
    if source.get('role') != 'assistant':
        return True
    if source.get('migration_original'):
        from .archive_boundary import original_view
        try:
            return bool(original_view(store, scope, source))
        except (ValidationError, RevisionConflict, KeyError, TypeError):
            return False
    if source.get('delivery_stage') != 'written_to_socket':
        # Existing explicitly supplied historical fixtures/imports retain their
        # provenance class. This is not a host delivery or completion receipt.
        return not source.get('host_material_receipts') and not source.get('material_dependencies')
    tid = source['id'].removeprefix('assistant-source:')
    from .workflow_inputs import event_fields
    row=event_fields(store,scope,'host-send:'+tid)
    if row is None:
        row = workflow.read_fields(store, scope, 'host-send:' + tid,
            ('status','journaled','evidence','companion_id','body','resolved_at'))
    if row is not None:
        return bool(row.get('status') == 'sent' and row.get('journaled')
            and row.get('evidence') == 'host_transport_confirmation'
            and row.get('companion_id') == source.get('speaker_id')
            and row.get('body') == source.get('text')
            and row.get('resolved_at') == source.get('occurred_at')
            and source.get('version') == 1)
    row = workflow.read_fields(store, scope, 'assistant:' + tid,
        ('status','source_id','companion_id','delivered_at'))
    return bool(row and row.get('status') == 'sent' and row.get('source_id') == source['id']
        and row.get('companion_id') == source.get('speaker_id')
        and row.get('delivered_at') == source.get('occurred_at'))


def _control_source(store, scope, sid, *, complete=False):
    """Current direct-control input, not a projected historical utterance.

    This private reader supplies no permission decision and never reaches a
    model. Callers still validate direct controls/quotes/identity themselves.
    """
    with store._lock:
        store._scope(scope)
        from .ephemeral import source_override
        overlay = source_override(store, scope, sid)
        if overlay is not None:return overlay
        if complete:return store._record('sources',scope,sid)
        return store._source_fields(scope,sid,('id','status','version','text',
            'retired_restrictions','channel','scene','domain','index_allowed','recap_allowed'))


@control_memo
def permission(store, scope, sid, *, quiet_policy=None, source=None):
    """Direct content controls, not the current truth/expiry of background facts.

    No eligible_claims, supported, or predecessor walk is permitted here.
    Attention controls and corrected spans remain independent guard reasons.
    """
    source = source or _control_source(store,scope, sid)
    if not source or source.get('status') != 'active':
        return {'status': 'unavailable'}
    from .source_retention import active,historical_guard
    guards = [g for original in source.get('retired_restrictions', [])
              if active(g:=historical_guard(original)) and not
              (quiet_policy and g.get('kind')=='attention_policy' and g.get('id')==quiet_policy)]
    controls = []
    for c in store._claims_for_sources(scope, {sid}):
        if quiet_policy and quiet_policy in c.get('attention_policy_ids',[]):
            c=deepcopy(c)
            c['no_proactive']=bool(c.get('attention_base_no_proactive')) or bool(set(c['attention_policy_ids'])-{quiet_policy})
        if c.get('no_proactive') or c.get('archived') or c.get('reason_gaps') or c.get('domain') not in (None,'reality'):
            controls.append({k:deepcopy(c[k]) for k in
                ('id', 'no_proactive', 'archived', 'domain', 'reason_gaps', 'source_refs') if k in c})
    return dict(status='active', version=source['version'], guards=guards,
                controls=sorted(controls, key=lambda c:c['id']),
                quotation_controls=list(_quote_controls(store,scope).get(sid,())),
                channel=source.get('channel'), scene=source.get('scene'),
                index_allowed=source.get('index_allowed', True),
                recap_allowed=source.get('recap_allowed', True),domain=source.get('domain'))


@read_phase.shared_memo
def _known_quotes(store,scope):
    from .selection_inputs import metadata_claims
    result={}
    for c in metadata_claims(store,scope):
        for r in c.get('source_refs',[]):
            if r.get('quote'):result.setdefault(r['source_id'],set()).add(r['quote'])
    return result


def copy_excerpts(store,scope,source):
    parts=set(_known_quotes(store,scope).get(source['id'],()))
    text=source.get('text','')
    for guard in source.get('retired_restrictions',[]):
        if guard.get('kind')=='raw_correction':
            for ref in guard.get('source_refs',[]):
                if ref.get('quote'):parts.add(ref['quote'])
            if type(guard.get('start')) is int and type(guard.get('end')) is int:
                parts.add(text[guard['start']:guard['end']])
    return parts


def copied_background(store,scope,sid,body):
    """Shared with erasure; no similarity or model guesses."""
    source=_control_source(store,scope,sid)
    return bool(source and literal_copy(source.get('text',''),body,copy_excerpts(store,scope,source)))


def _copy_permission(store,scope,sid,spans,*,quiet_policy=None):
    """Only proven, disjoint raw corrections are irrelevant to this copy.

    Deletion, quiet/privacy controls and unlocated/legacy restrictions retain
    their original scope. The host records every literal occurrence, not a
    model-selected fragment and not a guessed paraphrase.
    """
    source=_control_source(store,scope,sid)
    if not source or not spans:return permission(store,scope,sid,quiet_policy=quiet_policy)
    text=source.get('text','')
    if not isinstance(spans,list):raise RevisionConflict('Invalid copied source ranges')
    for span in spans:
        if not isinstance(span,dict):raise RevisionConflict('Invalid copied source range')
        a,b=span.get('start'),span.get('end')
        if not (type(a) is int and type(b) is int and 0<=a<b<=len(text)
                and span.get('quote')==text[a:b]):
            raise RevisionConflict('Invalid copied source range')
    def relevant(g):
        a,b=g.get('start'),g.get('end')
        if (g.get('kind')!='raw_correction' or g.get('source_version')!=source['version']
                or type(a) is not int or type(b) is not int or not 0<=a<b<=len(text)):
            return True
        return any(a<s['end'] and s['start']<b for s in spans)
    source={**source,'retired_restrictions':[g for g in source.get('retired_restrictions',[]) if relevant(g)]}
    return permission(store,scope,sid,source=source,quiet_policy=quiet_policy)


def controls_expression(store,scope,edge,body):
    return edge.get('purpose')!='recent_context' or copied_background(store,scope,edge['source_id'],body)


def erasure_sources(store, scope, root, originals, *, derived=()):
    """Expand the explicitly erased root once, then only evidenced derivatives.

    Background exposure to a collateral reply is not a new deletion root.
    Compare copies against their immediate parent's text, including a parent
    conservatively erased after paraphrasing the originally selected source.
    """
    by_id={s['id']:s for s in originals}
    children={}
    for source in originals:
        if source.get('role')!='assistant':continue
        for edge in (source.get('provenance') or {}).get('direct_sources',[]):
            if edge.get('scope_id',scope)==scope:
                children.setdefault(edge['source_id'],[]).append((source,edge))
    erased={root,*derived};todo=list(erased)
    while todo:
        parent_id=todo.pop()
        parent=by_id[parent_id]
        excerpts=None
        for child,edge in children.get(parent_id,()):
            if child['id'] in erased:continue
            derived=parent_id==root or edge.get('purpose')!='recent_context'
            if not derived:
                if excerpts is None:excerpts=copy_excerpts(store,scope,parent)
                derived=literal_copy(parent.get('text',''),child.get('text',''),excerpts)
            if derived:
                erased.add(child['id']);todo.append(child['id'])
    return erased


def capture(store, scope, versions, *, purpose='historical_expression', materials=(), exposed_versions=None, recent_source_ids=(), current_source_id=None, expression=''):
    """Called by trusted delivery/background adapters, never from model fields."""
    if purpose not in {'historical_expression', 'utterance', 'identity_attribution','recent_context'}:
        raise ValidationError('Unsupported direct provenance purpose')
    direct=dict(versions) if not materials or any('direct_source_versions' not in m for m in materials) else {}
    recent=set(recent_source_ids)-{current_source_id}
    for sid in recent:direct.pop(sid,None)
    for material in materials:merge_versions(direct,material.get('direct_source_versions',{}))
    if exposed_versions:merge_versions(direct,{sid:v for sid,v in exposed_versions.items() if sid not in recent})
    background={sid:versions[sid] for sid in recent if sid in versions and sid not in direct}
    merge_versions(direct,background)
    rows = []
    for sid, version in sorted(direct.items()):
        source = _control_source(store,scope, sid)
        if not source or source.get('status') != 'active' or source['version'] != version:
            raise RevisionConflict('Direct exposure source changed')
        spans=(literal_copy_spans(source.get('text',''),expression,copy_excerpts(store,scope,source))
               if sid in background else [])
        state = _copy_permission(store,scope,sid,spans)
        usage=('recent_context' if sid in background and not spans else purpose)
        edge=dict(scope_id=scope, source_id=sid, version=version, purpose=usage,
                         context_boundary={k:source.get(k) for k in ('channel','scene','domain')},
                         permission=sha256(_dump(state).encode()).hexdigest())
        if spans:edge['copied_spans']=spans
        rows.append(edge)
    objects={};identity_views=[]
    for material in materials:
        identity={}
        for cid in material.get('direct_claim_ids',[]):
            oid='claim-control:'+cid;objects[oid]=object_permission(store,scope,oid)
        for name in OBJECT_MAPS:
            for oid in material.get(name,{}):
                if name=='note_importance_receipts':oid='note-priority:'+oid
                objects[oid]=object_permission(store,scope,oid)
        eids=set(material.get('name_view_bindings',{}))|{r['entity_id'] for r in material.get('identity_alias_bindings',[]) if r.get('entity_id')}
        for eid in eids:
            oid='entity-binding:'+eid;objects[oid]=object_permission(store,scope,oid)
        for name in IDENTITY_MAPS:
            value=material.get(name)
            if not value:continue
            if isinstance(value,list):
                for item in value:
                    if item not in identity.setdefault(name,[]):identity[name].append(deepcopy(item))
            else:merge_versions(identity.setdefault(name,{}),deepcopy(value))
        if identity and identity not in identity_views:identity_views.append(identity)
    return dict(schema_version=VERSION, processing_version=VERSION,
                purpose=purpose, direct_sources=rows,
                direct_objects=[dict(id=k,permission=v) for k,v in sorted(objects.items())],identity_views=identity_views)


@control_memo
def object_permission(store,scope,oid,*,_visiting=()):
    """A directly exposed product/control, never its accumulated ancestors."""
    if oid.startswith('claim-control:'):
        c=store.get_claim(scope,oid.removeprefix('claim-control:')) or {}
        result={k:deepcopy(c[k]) for k in ('archived','no_proactive','domain','reason_gaps') if k in c}
        result['sources']=[permission(store,scope,sid) for sid in sorted({r['source_id'] for r in c.get('source_refs',[])})]
        return result
    if oid.startswith('entity-binding:'):
        from .identity_lifecycle import view_bindings,bound_entities
        eid=oid.removeprefix('entity-binding:')
        return view_bindings(store,scope,bound_entities(store,scope,[eid]))
    if oid.startswith('note-priority:'):
        nid=oid.removeprefix('note-priority:')
        head=workflow.read(store,scope,'note-importance-head:'+nid) or {}
        action=workflow.read(store,scope,head.get('action_id','')) or {}
        return dict(head=head,action={k:action.get(k) for k in ('id','status','proof_id','proof_version')},
            proof=permission(store,scope,action['proof_id']) if action.get('proof_id') else None)
    if oid in _visiting:raise RevisionConflict('Cyclic product exposure')
    row=workflow.read(store,scope,oid)
    if not row:return {'status':'unavailable'}
    fields=('kind','status','version','presentation','retention','memory_level','mode',
        'claim_id','target_id','slot','relation','no_proactive','archived')
    result={k:deepcopy(row[k]) for k in fields if k in row}
    if row.get('kind') in {'reflection','recap_item'}:
        # Product citations remain controls through a finite product graph.
        # Stop at utterance edges: a withheld AI reply is not a new quiet root.
        proof=row.get('material_dependencies',{}).get('provenance',{})
        if not proof:
            # Old products have an existing control receipt, not an empty input.
            # Preserve that conservative qualification until a trusted rewrite.
            from .reflections import available
            result['legacy_status']='available' if available(store,scope,row) else 'restricted'
            result['sources']=[permission(store,scope,sid) for sid in sorted(row.get('source_versions',{}))]
            return result
        result['sources']=[permission(store,scope,e['source_id']) for e in proof.get('direct_sources',[])]
        result['products']=[dict(id=e['id'],permission=sha256(_dump(
            object_permission(store,scope,e['id'],_visiting=(*_visiting,oid))).encode()).hexdigest())
            for e in proof.get('direct_objects',[])]
    return result


@control_memo
def assert_direct(store, scope, proof, *, quiet_policy=None):
    if (not isinstance(proof, dict) or proof.get('schema_version') != VERSION
            or proof.get('processing_version') != VERSION):
        raise RevisionConflict('Legacy exposure requires an explicit provenance review')
    seen = set()
    for edge in proof.get('direct_sources', []):
        key = (edge.get('scope_id'), edge.get('source_id'), edge.get('version'), edge.get('purpose'))
        if key in seen or key[0] != scope or key[3] not in {'historical_expression', 'utterance', 'identity_attribution','recent_context'}:
            raise RevisionConflict('Invalid direct exposure identity')
        seen.add(key)
        spans=edge.get('copied_spans',[])
        if key[3]=='recent_context' or spans:
            owner=_control_source(store,scope,proof.get('expression_source_id','')) or {}
            source=_control_source(store,scope,key[1]) or {}
            if not isinstance(spans,list):raise RevisionConflict('Invalid copied source ranges')
            # A later correction can identify a previously unregistered short
            # excerpt elsewhere in the same reply. Retain every original copy
            # range AND the now-known ones; partial quotation is no exemption.
            current=literal_copy_spans(source.get('text',''),owner.get('text',''),copy_excerpts(store,scope,source)) if source else []
            spans=spans+[s for s in current if s not in spans]
        if key[3]=='recent_context':
            if source.get('status')=='active' and edge.get('context_boundary')!={k:source.get(k) for k in ('channel','scene','domain')}:
                raise RevisionConflict('Recent context privacy/domain changed')
            if not spans:continue
        state = _copy_permission(store,scope,key[1],spans,quiet_policy=quiet_policy)
        if state.get('version') != key[2] or sha256(_dump(state).encode()).hexdigest() != edge.get('permission'):
            raise RevisionConflict('Direct exposed content permission changed')
    for obj in proof.get('direct_objects',[]):
        if _dump(object_permission(store,scope,obj['id']))!=_dump(obj['permission']):
            raise RevisionConflict('Directly exposed product or relation changed')
    for identity in proof.get('identity_views',[]) + ([proof['identity']] if proof.get('identity') else []):
        from .freshness import assert_identity_bindings
        assert_identity_bindings(store,scope,identity,include_quiet=quiet_policy is not None)


def quiet_dependents(store,scope,policy):
    """Opaque handles for exactly one direct exposure, never a transitive walk."""
    ids=set()
    for target in policy.get('targets',[]):
        ids.update(r[0] for r in store._db.execute(
            'SELECT owner_id FROM source_exposure_links WHERE scope_id=? AND source_id=?',
            (scope,target['source_id'])))
    rows=[]
    for sid in sorted(ids):
        s=_control_source(store,scope,sid,complete=True)
        if not s or s.get('status')!='active' or not s.get('provenance') or special(s):continue
        targets={t['source_id'] for t in policy.get('targets',[])}
        if not any(e['source_id'] in targets and controls_expression(store,scope,e,s['text'])
                   for e in s['provenance'].get('direct_sources',[])):continue
        try:assert_direct(store,scope,s['provenance'],quiet_policy=policy['id'])
        except (ValidationError,RevisionConflict,KeyError,TypeError):continue
        rows.append(dict(source_id=sid,source_version=s['version'],start=0,end=len(s['text'])))
    return rows


@control_memo
def historical(store, scope, source):
    if not event(store, scope, source) or special(source):
        return False
    proof = source.get('provenance')
    if proof is None:
        return None  # Explicit legacy path, never an implicit clean certificate.
    if proof.get('materials_digest') is not None and proof['materials_digest']!=material_digest(source):return False
    from .assistant_intake import _ordinary_context
    if not _projecting_state.get() and _ordinary_context(store,scope):
        status=recorded_status(store,scope,source)
        if status in {'clear','restricted'}:return status=='clear'
    try:
        assert_direct(store, scope, proof)
    except (ValidationError, RevisionConflict, KeyError, TypeError):
        return False
    return True


def for_claim(store, scope, claim, source):
    """Retain factual role/review checks on the claim; never inherit exposure.

    A commitment's reviewed AI action and a named speaker's reference consume
    an utterance event. Other claims still pass normal intake role/basis gates.
    This helper cannot turn an unreviewed AI assertion into a published fact.
    """
    if not source or source.get('status') != 'active':
        return False
    if source.get('role') != 'assistant':
        return True
    if not event(store, scope, source):
        return False
    if source.get('provenance') is None and source.get('source_versions'):
        try:workflow.live_sources(store,scope,source['source_versions'])
        except RevisionConflict:return False
    if source.get('delivery_stage')=='written_to_socket' and source.get('provenance') is None:
        from .assistant_intake import _legacy_supported
        if not _legacy_supported(store,scope,source):return False
    field={'commitment':'promiser_id','stance':'holder_id','fact':'subject_id'}.get(claim.get('kind'))
    if source.get('delivery_stage')=='written_to_socket' or source.get('migration_original'):
        if claim.get('kind') == 'event':
            from .event_evidence import reviewed_reply
            return reviewed_reply(store, scope, claim, source)
        # In all other cases the AI can only attest to its own expression.
        # This same program guard applies on every read, including old cards.
        return bool(field and claim.get('basis')=='direct'
                    and claim.get('payload',{}).get(field)==source.get('speaker_id'))
    return True


def historical_material(store, scope, material):
    """Freeze only this request's direct input; do not copy an ancestor proof."""
    if material.get('usage')=='historical_expression':
        # Passing the same checked envelope between background writers does
        # not create a new exposure, nor hash an envelope inside itself.
        assert_material_binding(material)
        assert_direct(store,scope,material.get('provenance'))
        return deepcopy(material)
    result = deepcopy(material)
    result['provenance'] = capture(store, scope, result.get('source_versions', {}),materials=[material])
    result['usage'] = 'historical_expression'
    result['provenance_binding']=sha256(_dump(material).encode()).hexdigest()
    return result


def material_digest(source):
    return sha256(_dump([source.get('host_material_receipts',[]),source.get('material_dependencies')]).encode()).hexdigest()


def assert_material_binding(material):
    body={k:v for k,v in material.items() if k not in {'provenance','usage','provenance_binding'}}
    if material.get('provenance_binding')!=sha256(_dump(body).encode()).hexdigest():
        raise RevisionConflict('Historical exposure envelope changed')


def index_record(store,scope,key,kind,record):
    """Maintain only derived reverse handles in the caller's transaction."""
    if kind in QUOTE_KINDS:
        for sid in _control_sources(store,scope,kind,record):
            store._db.execute('INSERT OR IGNORE INTO exposure_dirty VALUES (?,?)',(scope,sid))
    if kind in IDENTITY_KINDS-HOLD_KINDS:
        store._db.execute('INSERT OR IGNORE INTO exposure_dirty VALUES (?,?)',(scope,'identity-view-controls'))
        if record.get('entity_id'):
            store._db.execute('INSERT OR IGNORE INTO exposure_dirty VALUES (?,?)',
                (scope,'entity-binding:'+record['entity_id']))
    if kind in {'note_importance','note_importance_head'} and record.get('note_id'):
        store._db.execute('INSERT OR IGNORE INTO exposure_dirty VALUES (?,?)',(scope,'note-priority:'+record['note_id']))
    if kind not in {'reflection','recap_item'}:return
    proof=record.get('material_dependencies',{}).get('provenance',{})
    store._db.execute('DELETE FROM source_exposure_links WHERE scope_id=? AND owner_id=?',(scope,key))
    store._db.execute('DELETE FROM exposure_object_links WHERE scope_id=? AND owner_id=?',(scope,key))
    edges=proof.get('direct_sources',[]) if proof else [dict(source_id=sid,version=v,purpose='historical_expression') for sid,v in record.get('source_versions',{}).items()]
    for edge in edges:
        store._db.execute('INSERT OR REPLACE INTO source_exposure_links VALUES (?,?,?,?,?)',
            (scope,key,edge['source_id'],edge['version'],edge['purpose']))
    for obj in proof.get('direct_objects',[]):
        store._db.execute('INSERT OR REPLACE INTO exposure_object_links VALUES (?,?,?)',(scope,key,obj['id']))
    if proof.get('identity_views') or proof.get('identity'):
        store._db.execute('INSERT OR REPLACE INTO exposure_object_links VALUES (?,?,?)',(scope,key,'identity-view-controls'))

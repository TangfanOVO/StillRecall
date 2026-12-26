"""Host knowledge-time ledger, separate from message and valid time.

Only committed final records are captured. Old databases start a labelled
baseline now; no message date is backfilled as a system admission date.
Snapshots use the same erasable workflow ledger as reviews and checkpoints.
"""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from . import workflow
from .store import _dump, _instant, ValidationError, RevisionConflict


def wall_time():
    return datetime.now(timezone.utc).isoformat()


def install(store):
    # Connection-local change IDs participate in SQLite rollback/savepoints.
    # No second persistent queue, table migration or provider is needed.
    store._db.executescript('''
        CREATE TEMP TABLE knowledge_dirty(scope_id TEXT, kind TEXT, id TEXT,
            PRIMARY KEY(scope_id,kind,id));
        CREATE TEMP TRIGGER knowledge_claim_insert AFTER INSERT ON main.claims BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'claim',NEW.id); END;
        CREATE TEMP TRIGGER knowledge_claim_update AFTER UPDATE ON main.claims BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'claim',NEW.id); END;
        CREATE TEMP TRIGGER knowledge_source_insert AFTER INSERT ON main.sources BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'source',NEW.id); END;
        CREATE TEMP TRIGGER knowledge_hold_insert AFTER INSERT ON main.recall_holds BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'projection',''); END;
        CREATE TEMP TRIGGER knowledge_hold_delete AFTER DELETE ON main.recall_holds BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(OLD.scope_id,'projection',''); END;
        CREATE TEMP TRIGGER knowledge_policy_insert AFTER INSERT ON main.workflow_records
            WHEN NEW.kind IN ('identity_mention','identity_revision','identity_head','identity_scope_review',
                'person_link','person_link_head','person_link_hold','person_split','person_split_head',
                'person_split_hold','person_assignment','person_role_recovery','qualifier_review',
                'qualifier_guard','reason_link','reason_guard') BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'projection',''); END;
        CREATE TEMP TRIGGER knowledge_policy_update AFTER UPDATE ON main.workflow_records
            WHEN NEW.kind IN ('identity_mention','identity_revision','identity_head','identity_scope_review',
                'person_link','person_link_head','person_link_hold','person_split','person_split_head',
                'person_split_hold','person_assignment','person_role_recovery','qualifier_review',
                'qualifier_guard','reason_link','reason_guard') BEGIN
            INSERT OR IGNORE INTO knowledge_dirty VALUES(NEW.scope_id,'projection',''); END;
    ''')
    for row in store._db.execute('SELECT scope_id FROM scopes').fetchall():
        scope=row[0]
        if workflow.read(store,scope,'knowledge-epoch'):continue
        with store._transaction(scope):
            start(store,scope,legacy=True)
            store._db.execute("INSERT OR IGNORE INTO knowledge_dirty SELECT scope_id,'claim',id FROM claims WHERE scope_id=?",(scope,))


def start(store,scope,*,legacy=False):
    if workflow.read(store,scope,'knowledge-epoch'):return
    workflow.write(store,scope,'knowledge-epoch','knowledge_epoch',dict(
        id='knowledge-epoch',status='recorded',recorded_at=wall_time(),
        legacy_before_start_unknown=legacy,revision=store._scope(scope)['revision']))


def _proofs(store,scope,claim):
    from . import temporal_revisions, identity_scope
    versions={};claims={claim['id']:claim['version']}
    for ref in claim.get('source_refs',[]):
        source=store.get_source(scope,ref['source_id'])
        if source and source.get('status')=='active':versions[source['id']]=source['version']
    versions.update(claim.get('historical_boundary_sources',{}))
    versions.update(temporal_revisions.source_versions(store,scope,claim))
    for key in claim.get('historical_boundary_contexts',[]):
        versions.update((workflow.read(store,scope,key) or {}).get('source_versions',{}))
    for dep in claim.get('dependencies',[]):claims[dep['claim_id']]=dep['version']
    try:versions.update(identity_scope.claim_material(store,scope,[claim],include_quiet=True).get('source_versions',{}))
    except (ValidationError,KeyError):pass  # Current read still rechecks identity.
    return versions,claims


def projection(store,scope,claim,eligible):
    from . import qualifiers, introductions, person_links
    allowed=qualifiers.allowed_fields(store,scope,claim,eligible) if claim.get('kind')=='stance' else set()
    return dict(held=claim['id'] in store._held_claim_ids(scope),
        identity_available=introductions.claim_live(store,scope,claim,include_quiet=True) and person_links.claim_supported(store,scope,claim),
        allowed_fields=sorted(allowed),
        field_source_versions=qualifiers.proof_source_versions(store,scope,claim,allowed,eligible) if allowed else {})


def finish(store):
    """Called once immediately before COMMIT, inside the existing transaction."""
    dirty=store._db.execute('SELECT scope_id,kind,id FROM knowledge_dirty ORDER BY scope_id,kind,id').fetchall()
    if not dirty:return
    recorded_at=wall_time()
    # ponytail: a relation change scans this scope; replace with a reverse
    # dependency index when production-sized graphs are introduced.
    expanded={(scope,kind,cid) for scope,kind,cid in dirty if kind!='projection'}
    for scope,kind,_ in dirty:
        if kind=='projection':expanded.update((scope,'claim',c['id']) for c in store.list_claims(scope))
    dirty=sorted(expanded);checked=set();eligible={}
    for scope,_,_ in dirty:
        if scope in checked:continue
        checked.add(scope)
        head=workflow.read(store,scope,'knowledge-clock')
        epoch=workflow.read(store,scope,'knowledge-epoch')
        previous=(head or epoch or {}).get('recorded_at')
        if previous and _instant(recorded_at)<_instant(previous):
            workflow.write(store,scope,'knowledge-clock-issue','knowledge_clock_issue',dict(
                id='knowledge-clock-issue',status='unresolved',observed_at=recorded_at,
                previous_at=previous,reason='host_clock_regressed'))
        workflow.write(store,scope,'knowledge-clock','knowledge_clock',dict(id='knowledge-clock',status='recorded',
            recorded_at=max([recorded_at,previous] if previous else [recorded_at],key=_instant)))
    for scope,kind,cid in dirty:
        start(store,scope)
        if kind=='source':
            source=store.get_source(scope,cid)
            if not source or source.get('status')!='active':continue
            key='source-received:'+cid
            if not workflow.read(store,scope,key):
                workflow.write(store,scope,key,'source_received',dict(id=key,status='recorded',
                    source_versions={cid:source['version']},recorded_at=recorded_at,
                    revision=store._scope(scope)['revision']))
            continue
        claim=store.get_claim(scope,cid)
        if not claim:continue
        key='knowledge:'+uuid4().hex
        versions,claims=_proofs(store,scope,claim)
        # Only stance fields consume eligibility. Ordinary records still check
        # their own proofs, holds and identity through projection below.
        if claim.get('kind')=='stance' and scope not in eligible:
            eligible[scope]={c['id']:c for c in store.eligible_claims(scope,proactive=False)}
        view=projection(store,scope,claim,eligible.get(scope,{})) if claim.get('payload') else {}
        versions.update(view.get('field_source_versions',{}))
        prior_head=workflow.read(store,scope,'knowledge-head:'+cid)
        prior=workflow.read(store,scope,prior_head['snapshot_id']) if prior_head else None
        if prior and prior.get('status')=='recorded' and prior['claim']==claim and prior.get('projection')==view and prior['source_versions']==versions:continue
        workflow.write(store,scope,key,'knowledge_version',dict(id=key,status='recorded',
            claim_id=cid,claim_version=claim['version'],claim=deepcopy(claim),
            source_versions=versions,claim_versions=claims,recorded_at=recorded_at,
            revision=store._scope(scope)['revision'],projection=view))
        workflow.write(store,scope,'knowledge-head:'+cid,'knowledge_head',dict(id='knowledge-head:'+cid,
            status='recorded',claim_id=cid,snapshot_id=key))
    store._db.execute('DELETE FROM knowledge_dirty')


def rows(store,scope):
    return workflow.records(store,scope,'knowledge_version')


def at(store,scope,moment):
    """Committed library state then, not facts that were actually true then."""
    point=_instant(moment);epoch=workflow.read(store,scope,'knowledge-epoch')
    if workflow.read(store,scope,'knowledge-clock-issue'):
        return {},dict(complete=False,reason='system_clock_uncertain')
    if not epoch or point<_instant(epoch['recorded_at']):
        return {},dict(complete=False,reason='system_time_before_ledger',before_start_unknown=True)
    selected={}
    for row in rows(store,scope):
        if row.get('status')!='recorded' or _instant(row['recorded_at'])>point:continue
        cid=row['claim_id'];old=selected.get(cid)
        if old is None or (_instant(row['recorded_at']),row['revision'])>=(_instant(old['recorded_at']),old['revision']):selected[cid]=row
    # Erased entries remain opaque tombstones; absence does not prove ignorance.
    return selected,dict(complete=not any(r.get('status')=='deleted' for r in rows(store,scope)),
        reason='recorded_library_state',model_read_not_proven=True)


def state(store,scope):
    epoch=workflow.read(store,scope,'knowledge-epoch')
    return dict(started_at=(epoch or {}).get('recorded_at'),
        before_start_unknown=True,clock_status='needs_review' if workflow.read(store,scope,'knowledge-clock-issue') else 'recorded_host_clock',
        recorded_versions=sum(r.get('status')=='recorded' for r in rows(store,scope)))

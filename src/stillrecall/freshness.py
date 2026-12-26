"""Recheck adopted evidence at the answer's trusted time/policy view."""

from datetime import datetime, timezone
from hashlib import sha256

from .store import RevisionConflict, _dump, _instant
from .identity import eligible_aliases, matched_alias_evidence


def _causal_selection(store,scope,source_ids,*,_for_fingerprint=False):
    """Query owned related inputs through the unchanged eligibility predicate.

    This result is never a complete eligible catalogue. A distinct query key
    includes source IDs, not possibly duplicated JSON claim IDs. Reasons and
    special/custom readers retain the original complete query. Only the
    fingerprint formula can use an unassessed stance's empty dependency case;
    source projection's reason traversal retains the original fallback.
    """
    from . import read_phase,assistant_intake,provenance,eligibility_cache
    from .store import MemoryStore,_DEFAULT_CAUSAL_QUERY_READERS
    if (type(store) is not MemoryStore or not read_phase.active()
            or assistant_intake._checking.get() is not None or provenance._projecting_state.get()
            or not assistant_intake._ordinary_context(store,scope)
            or any(type(sid) is not str for sid in source_ids)
            or any(getattr(type(store),name) is not fn or name in store.__dict__
                   for name,fn in _DEFAULT_CAUSAL_QUERY_READERS.items())):return None
    with store._lock:
        store._scope(scope)
        version=eligibility_cache._version(store)
        try:
            # Full traversal's dependency memo is keyed by JSON claim ID.
            # A malformed unrelated row can alias a related row there. Only
            # canonical IDs across the existing index make a subset equivalent.
            if not store._claim_source_inputs(scope)[1]:return None
            claims=store._claims_for_sources(scope,source_ids)
        except (KeyError,TypeError,ValueError,AttributeError,RecursionError):return None
        related=[]
        for c in claims:
            refs=c.get('source_refs',[])
            if (type(refs) is not list or any(type(r) is not dict or type(r.get('source_id')) is not str
                                             for r in refs)):return None
            if not any(r['source_id'] in source_ids for r in refs):continue
            payload=c.get('payload',{})
            if (type(payload) is not dict
                    or type(payload.get('reason_ids',[])) is not list or payload.get('reason_ids')):return None
            if c.get('kind')=='stance':
                if not _for_fingerprint:return None
                from . import qualifiers,causal_links,workflow
                from .stored_inputs import native_decoders
                if (not native_decoders()
                        or (qualifiers.records,qualifiers.permissions,qualifiers.allowed_fields)!=qualifiers._UNASSESSED_READERS
                        or causal_links.quote_risk is not causal_links._NATIVE_QUOTE_RISK
                        or workflow.records is not workflow._STORED_RECORDS):return None
                # No record never grants a field: native permissions remains
                # unassessed/False and quote_risk returns before reading the
                # eligible map. Any matching row restores the full query.
                try:
                    if any(r.get('claim_id')==c['id'] for r in qualifiers.records(store,scope)):return None
                except (ValueError,KeyError,TypeError,AttributeError,RecursionError):return None
            related.append(c)
        if version!=eligibility_cache._version(store):return None
        def compute():
            current=version==eligibility_cache._version(store)
            if not current:read_phase.clear()
            return store._eligible_claims_uncached(scope,as_of=None,domains={'reality'},
                include_archived=False,proactive=True,_claim_inputs=related if current else None)
        selected=eligibility_cache.select(store,scope,
            ('source-causal-inputs',tuple(sorted(source_ids))),compute)
        if version!=eligibility_cache._version(store):
            read_phase.clear();return None
        return {c['id']:c for c in selected},related

def source_policy_digest(store, scope_id, source_ids, *, _claims=None):
    """Permissions attached to any part of seen sources, not factual truth.

    A newly restricted sibling passage must invalidate exposed free text. A
    correction to an unused fact must not be mistaken for a privacy change.
    """
    source_ids = set(source_ids)
    return _source_policy_digest(store,scope_id,source_ids,
        ((sid,store.get_source(scope_id,sid)) for sid in source_ids),_claims=_claims)


def _source_policy_digest(store,scope_id,source_ids,sources,*,_claims=None):
    """Private formula over canonical records owned by the current read batch.

    Public callers retain lazy canonical reads, including their exception and
    temporal order. This is not a caller-supplied permission certificate.
    """
    restricted = []
    from .source_retention import active as retention_active
    for sid, source in sources:
        source=source or {}
        for guard in source.get('retired_restrictions',[]):
            if retention_active(guard):restricted.append([guard['id'],sid,guard])
    now = datetime.now(timezone.utc)
    for c in (store._claims_for_sources(scope_id,source_ids) if hasattr(store,'_claims_for_sources') else store.list_claims(scope_id)) if _claims is None and source_ids else (_claims or []):
        refs = [r for r in c.get('source_refs', []) if r['source_id'] in source_ids]
        expired = bool(c.get('expires_at') and _instant(c['expires_at']) <= now)
        if refs and (c.get('archived') or c.get('no_proactive') or c.get('domain') != 'reality' or expired or c.get('reason_gaps')):
            row=[c['id'],c.get('archived'),c.get('no_proactive'),c.get('domain'),c.get('expires_at'),refs]
            if c.get('reason_gaps'):row.append(c['reason_gaps'])
            restricted.append(row)
    return sha256(_dump(sorted(restricted, key=lambda r:r[0])).encode()).hexdigest()


def source_causal_fingerprints(store,scope,source_ids):
    """Capture before generation; unlike privacy this follows emitted prose."""
    from . import read_phase,eligibility_cache,assistant_intake,provenance
    ids=tuple(dict.fromkeys(source_ids))
    if not ids:return {}
    # Absence is checked below: its database stamp must precede the lookup.
    version=eligibility_cache._version(store) if hasattr(store,'_db') else None
    inputs=_causal_selection(store,scope,ids,_for_fingerprint=True)
    if inputs is None:return _full_causal_fingerprints(store,scope,ids)
    state=read_phase._phase.get();epoch=read_phase.epoch()
    points=eligibility_cache._boundaries(store,scope);window=eligibility_cache._window(points)
    result=_causal_fingerprints_from_inputs(store,scope,ids,*inputs)
    if (window is not None and version==eligibility_cache._version(store)
            and read_phase.active() and read_phase._phase.get() is state and read_phase.epoch()==epoch
            and window==eligibility_cache._window(points)
            and assistant_intake._checking.get() is None and not provenance._projecting_state.get()
            and assistant_intake._ordinary_context(store,scope)):
        return result
    # A changed field review must never be interpreted against an older local
    # eligible graph. Discard the whole local result; execute the original once.
    read_phase.clear()
    return _full_causal_fingerprints(store,scope,ids)


def _full_causal_fingerprints(store,scope,source_ids):
    from .eligibility_cache import readonly
    from .selection_inputs import listed_claims
    eligible={c['id']:c for c in readonly(store,scope,proactive=True)}
    return _causal_fingerprints_from_inputs(store,scope,source_ids,eligible,listed_claims(store,scope))


def _causal_fingerprints_from_inputs(store,scope,source_ids,eligible,claims):
    from . import causal_links,qualifiers
    rows={sid:[] for sid in source_ids}
    for c in claims:
        bound={r['source_id'] for r in c.get('source_refs',[])} & rows.keys()
        if bound and c.get('temporal_heads'):
            for sid in bound:rows[sid].append('time:'+sha256(_dump(c['temporal_heads']).encode()).hexdigest())
        if bound and causal_links.quote_risk(store,scope,c,eligible):
            for sid in bound:rows[sid].append(c['id'])
        if bound and c.get('kind')=='stance':
            fields=sha256(_dump(qualifiers.permissions(store,scope,c,eligible)).encode()).hexdigest()
            for sid in bound:rows[sid].append('qualifiers:'+c['id']+':'+fields)
    # Relationship text can be stale without its original source being edited.
    # Use the same pre-generation quotation fingerprint lifecycle as causes.
    if hasattr(store,'_db'):
        from . import person_links
        for r in person_links.restricted_proofs(store,scope):
            for sid in {ref['source_id'] for ref in r['source_refs']} & rows.keys():
                rows[sid].append('person-proof:'+r['id'])
    return {sid:sha256(_dump(sorted(ids)).encode()).hexdigest() for sid,ids in rows.items()}


def assert_source_causal_views(store,scope,material):
    expected=material.get('source_causal_fingerprints')
    if expected is None:
        # Old receipts cannot distinguish free prose from controlled output.
        from . import causal_links
        ids=set(material.get('source_versions',{}))
        if any(causal_links.quote_risk(store,scope,c) and any(r['source_id'] in ids for r in c.get('source_refs',[]))
               for c in store.list_claims(scope)):
            raise RevisionConflict('Legacy exposed causal text requires a fresh view')
    elif source_causal_fingerprints(store,scope,expected)!=expected:
        raise RevisionConflict('Exposed causal text changed')


def assert_claim_source_views(store, scope_id, material, *, eligible=None, _commitment_history=None,_local_inputs=None):
    """Actually quoted qualifiers can change even when the core claim doesn't."""
    expected = material.get('support_claim_source_fingerprints',{})
    if not expected:
        return
    from .source_views import for_claim
    from . import causal_links
    if eligible is None:
        eligible = {c['id']:c for c in store.eligible_claims(scope_id,proactive=True)}
    if _local_inputs is None:
        restricted = causal_links.source_restrictions(store,scope_id,eligible)
    else:
        related,quiet=_local_inputs
        restricted=causal_links._restrictions_from_inputs(store,scope_id,eligible,related,
                                                        {c['id'] for c in quiet()})
    if _commitment_history:
        # The source being checked caused exactly this reviewed state change.
        # Its own new child cannot make the unchanged formation text disappear.
        own_successors={(store.get_claim(scope_id,cid) or {}).get('superseded_by') for cid in _commitment_history}
        restricted=[c for c in restricted if c['id'] not in own_successors]
    from . import person_links
    restricted+=person_links.restricted_proofs(store,scope_id)
    for cid, digest in expected.items():
        claim = eligible.get(cid)
        if not claim:
            raise RevisionConflict('Quoted proposition changed')
        sources = {r['source_id']:store.get_source(scope_id,r['source_id']) for r in claim['source_refs']}
        from .source_reextraction import quote_sources
        projection = for_claim(claim,quote_sources(store,scope_id,claim,sources,material.get('quiet_grant')),restricted_claims=restricted)
        if not projection['complete'] or sha256(_dump(projection['sources']).encode()).hexdigest() != digest:
            raise RevisionConflict('Quoted proposition context changed')


def assert_identity_bindings(store,scope_id,material,*,include_quiet=False):
    from .introductions import live,aliases_live,binding_receipt
    from .identity_lifecycle import assert_views,pointed_inputs
    from .person_links import assert_receipts,assert_hold_receipts
    assert_receipts(store,scope_id,material.get('person_link_versions',{}))
    assert_hold_receipts(store,scope_id,material.get('person_hold_versions',{}))
    from .person_splits import assert_hold_receipts as assert_split_holds
    assert_split_holds(store,scope_id,material.get('person_split_hold_versions',{}))
    assert_views(store,scope_id,material.get('name_view_bindings',{}),include_quiet=include_quiet)
    if not aliases_live(store,scope_id,material.get('identity_alias_bindings',[])):
        raise RevisionConflict('Selected alias mapping changed')
    if not material.get('identity_binding_versions'):return
    ids=material['identity_binding_versions']
    only_ids=tuple(ids) if type(ids) is dict and all(type(mid) is str for mid in ids) and pointed_inputs(store,scope_id) else None
    current=live(store,scope_id,include_quiet=include_quiet,only_ids=only_ids)
    for mid,expected in material['identity_binding_versions'].items():
        if mid not in current or expected!=binding_receipt(current[mid]):
            raise RevisionConflict('Introduced identity binding changed')


def _material_selection(store,scope,material):
    """Exact ordinary evidence roots; never a replacement for the recall pool."""
    from . import eligibility_cache,read_phase,provenance
    from .selection_inputs import metadata_claims
    if (not eligibility_cache.native_readonly(store,scope) or provenance._projecting_state.get()
            or any(material.get(k) for k in provenance.SPECIAL)
            or any(material.get(k) for k in ('quiet_grant','support_reason_view_fingerprints',
                'reason_link_versions','seen_reason_view_fingerprints','seen_reason_link_versions'))):return None
    with store._lock:
        version=eligibility_cache._version(store)
        try:
            if not store._claim_source_inputs(scope)[1]:return None
            rows=metadata_claims(store,scope)
            if any(c.get('scope_id')!=scope for c in rows):return None
            roots=set()
            for key in ('seen_claim_versions','support_claim_versions','support_claim_source_fingerprints'):
                values=material.get(key,{})
                if type(values) is not dict or any(type(cid) is not str for cid in values):return None
                roots.update(values)
            sources={r['source_id'] for c in rows if c['id'] in roots for r in c['source_refs']}
            roots.update(c['id'] for c in store._claims_for_sources(scope,sources))
            related=[c for c in rows if c['id'] in roots]
            if any(c.get('kind')=='stance' or c.get('reason_gaps')
                   or type(c.get('payload')) is not dict or c['payload'].get('reason_ids') for c in related):return None
            peers=[c for c in rows if c['id'] in roots or c.get('kind') in ('fact','stance')]
        except (ValueError,KeyError,TypeError,AttributeError,RecursionError):return None
        if version!=eligibility_cache._version(store):return None
        def selected(proactive):
            if version!=eligibility_cache._version(store):
                read_phase.clear()
                raise RevisionConflict('Evidence changed during material validation')
            def compute():
                current=version==eligibility_cache._version(store)
                if not current:
                    read_phase.clear()
                    raise RevisionConflict('Evidence changed during material validation')
                return store._eligible_claims_uncached(scope,as_of=None,domains={'reality'},
                    include_archived=False,proactive=proactive,
                    _claim_inputs=(related if proactive else peers) if current else None)
            result=eligibility_cache.select(store,scope,
                ('material-evidence',tuple(sorted(roots)),proactive),compute,_borrow=True)
            if version!=eligibility_cache._version(store):
                read_phase.clear()
                raise RevisionConflict('Evidence changed during material validation')
            return result
        eligible={c['id']:c for c in selected(True)}
        if version!=eligibility_cache._version(store):return None
        phase=read_phase._phase.get();epoch=read_phase.epoch()
        def quiet():
            def current():
                return (phase is read_phase._phase.get() and epoch==read_phase.epoch()
                    and eligibility_cache.native_readonly(store,scope) and not provenance._projecting_state.get())
            if not current():raise RevisionConflict('Material validation phase changed')
            result=selected(False)
            if not current():raise RevisionConflict('Material validation phase changed')
            return result
        return eligible,related,quiet


def assert_seen_claims(store,scope_id,material,eligible,*,_quiet_rows=None):
    """Free prose may use exposed context without citing an explicit fact."""
    seen=material.get('seen_claim_versions',{})
    if any(cid not in eligible or eligible[cid]['version']!=version for cid,version in seen.items()):
        raise RevisionConflict('Exposed background proposition changed')
    if seen:
        from .retrieval import build_conflict_groups
        from . import person_links
        from .eligibility_cache import readonly
        edges,_=person_links.graph(store,scope_id)
        if build_conflict_groups(_quiet_rows() if _quiet_rows else readonly(store,scope_id,proactive=False),set(seen),
                person_equivalence=person_links.representatives(edges)):
            raise RevisionConflict('Exposed background now has conflicting evidence')
        if any(not person_links.claim_supported(store,scope_id,eligible[cid]) for cid in seen):
            raise RevisionConflict('Exposed background identity changed')


def assert_material_dependencies(store, scope_id, result, *, allow_quiet=True, _commitment_history=None):
    """Revalidate the host's split-flow evidence and policy dependencies."""
    material = result.get('material_dependencies')
    if material is None:
        return
    if material.get('schema_version') != 1:
        raise RevisionConflict('Unknown material dependency contract')
    if material.get('usage')=='historical_expression':
        from .provenance import assert_direct,assert_material_binding,SPECIAL
        if any(material.get(k) for k in SPECIAL):
            raise RevisionConflict('Special access is not reusable historical authority')
        assert_material_binding(material)
        assert_direct(store,scope_id,material.get('provenance'))
        return
    from .claim_corrections import assert_receipts as assert_claim_holds
    assert_claim_holds(store,scope_id,material)
    if not allow_quiet and (material.get('control_proof_sources') or material.get('quiet_grant') or material.get('note_grant') or material.get('historical_views') or material.get('scene_views') or material.get('correction_read_grants') or material.get('quiet_source_reads')):
        raise RevisionConflict('Previous quiet read does not authorize this turn, including unattributed prose')
    from .correction_views import assert_grants
    assert_grants(store,scope_id,material.get('correction_read_grants',{}))
    from .temporal_reads import assert_receipts as assert_historical
    assert_historical(store,scope_id,material.get('historical_views',{}))
    from .scene_reads import assert_receipts as assert_scenes
    assert_scenes(store,scope_id,material.get('scene_views',{}))
    from .reflections import assert_versions
    from .note_memory import assert_grant
    from .note_importance import assert_receipts
    assert_receipts(store,scope_id,material.get('note_importance_receipts',{}))
    note_versions=assert_grant(store,scope_id,material['note_grant']) if material.get('note_grant') else {}
    assert_versions(store,scope_id,material.get('reflection_versions',{}),granted=note_versions)
    from .recap_products import assert_versions as assert_recap_versions
    assert_recap_versions(store,scope_id,material.get('recap_item_versions',{}))
    include_quiet=bool(allow_quiet and material.get('quiet_grant'))
    assert_identity_bindings(store,scope_id,material,include_quiet=include_quiet)
    _assert_identities(store,scope_id,material.get('support_identity_evidence',[]),('reality',),include_quiet=include_quiet)
    from .workflow import live_sources
    live_sources(store, scope_id, material['source_versions'])
    direct=material.get('host_input_fingerprints',{})
    if (not isinstance(direct,dict) or set(direct)-set(material['source_versions'])
        or any(not isinstance(v,str) or not v.startswith(('input-v2:','input-v3:')) for v in direct.values())):
        raise RevisionConflict('Invalid direct input receipt')
    if direct:
        from .host_memory import assert_sources
        assert_sources(store,scope_id,direct,_commitment_history=_commitment_history)
    if source_policy_digest(store, scope_id, set(material['source_versions'])-set(direct)) != material['source_policy_digest']:
        raise RevisionConflict('Exposed source policy changed')
    assert_source_causal_views(store,scope_id,material)
    from .recall_view import pool
    claim_fields=('quiet_grant','support_claim_versions','seen_claim_versions','support_claim_source_fingerprints',
                  'support_reason_view_fingerprints','reason_link_versions','seen_reason_view_fingerprints','seen_reason_link_versions')
    selection=_material_selection(store,scope_id,material) if not _commitment_history and any(material.get(k) for k in claim_fields) else None
    eligible=(selection[0] if selection is not None else
        pool(store,scope_id,material.get('quiet_grant') if allow_quiet else None,_readonly=True) if any(material.get(k) for k in claim_fields) else {})
    # Trusted own-utterance state transitions only; never supplied by a model
    # or by the public material object. All source/policy checks above remain.
    if _commitment_history:
        eligible=dict(eligible,**_commitment_history)
    assert_seen_claims(store,scope_id,material,eligible,_quiet_rows=selection[2] if selection else None)
    from .retrieval import build_conflict_groups
    from . import person_links
    conflicts=[]
    if material['support_claim_versions']:
        from .eligibility_cache import readonly
        edges,_=person_links.graph(store,scope_id)
        conflicts=build_conflict_groups(selection[2]() if selection else readonly(store,scope_id,proactive=False),set(material['support_claim_versions']),
            person_equivalence=person_links.representatives(edges))
    if any(set(g['peer_claim_ids']) & material['support_claim_versions'].keys() for g in conflicts):
        raise RevisionConflict('Adopted proposition now has conflicting evidence')
    for cid, version in material['support_claim_versions'].items():
        if cid not in eligible or eligible[cid]['version'] != version:
            raise RevisionConflict('Adopted proposition changed')
        if not person_links.claim_supported(store,scope_id,eligible[cid]):
            raise RevisionConflict('Adopted person relation context changed')
    assert_claim_source_views(store,scope_id,material,eligible=eligible,_commitment_history=_commitment_history,
                              _local_inputs=selection[1:] if selection else None)
    from . import causal_links
    causal_links.assert_views(store,scope_id,material.get('support_reason_view_fingerprints',{}),eligible)
    causal_links.assert_receipts(store,scope_id,material.get('reason_link_versions',{}),eligible)
    causal_links.assert_views(store,scope_id,material.get('seen_reason_view_fingerprints',{}),eligible)
    causal_links.assert_receipts(store,scope_id,material.get('seen_reason_link_versions',{}),eligible)
    if material.get('quiet_source_reads'):
        from .attention_policy import assert_reads
        assert_reads(store,scope_id,material['quiet_source_reads'])
    if material.get('support_source_fingerprints'):
        from .recaps import generation_source
        for sid, digest in material['support_source_fingerprints'].items():
            view = generation_source(store,scope_id,sid)
            if view is None or sha256(_dump(view).encode()).hexdigest() != digest:
                raise RevisionConflict('Adopted source view changed')


def _assert_identities(store,scope_id,identities,domains,*,include_quiet=False,as_of=None):
    if not identities:return
    entities=store.list_entities(scope_id,include_quiet=include_quiet,as_of=as_of) if hasattr(store,'_db') else store.list_entities(scope_id)
    current=matched_alias_evidence(eligible_aliases(store,scope_id,domains=domains,include_quiet=include_quiet,as_of=as_of),
        entities,[row['matched_form'] for row in identities])
    if any(row not in current for row in identities):
        raise RevisionConflict('Answer identity mapping is no longer confirmed in its source view')


def assert_answer_eligible(store, scope_id, result, *, allow_quiet=True):
    """Wall-clock expiry does not increment a scope revision.

    Call alongside the revision check before returning/sending an answer. The
    host owns ``view``; it must never be copied from a client request. An absent
    view defaults to current reality with archived and quiet memories excluded.
    Historical answers keep their explicit as_of, even after wall-clock expiry.
    """
    assert_material_dependencies(store, scope_id, result,allow_quiet=allow_quiet)
    if result.get('identity_material'):
        assert_identity_bindings(store,scope_id,result['identity_material'],include_quiet=not result.get('view',{}).get('proactive',True))
    view = result.get("view", {})
    if not isinstance(view, dict):
        raise RevisionConflict("Answer lacks a trusted eligibility view")
    if result.get('causal_dependencies'):
        from . import causal_links
        eligible={c['id']:c for c in store.eligible_claims(scope_id,as_of=view.get('as_of'),
            domains=view.get('domains',('reality',)),include_archived=view.get('include_archived',False),
            proactive=view.get('proactive',True))}
        deps=result['causal_dependencies']
        causal_links.assert_views(store,scope_id,deps.get('views',{}),eligible)
        causal_links.assert_receipts(store,scope_id,deps.get('receipts',{}),eligible)
    identities = result.get("identity_evidence", [])
    _assert_identities(store,scope_id,identities,view.get("domains", ("reality",)),
        include_quiet=bool(allow_quiet and result.get('material_dependencies',{}).get('quiet_grant')),as_of=view.get('as_of'))
    needed = set(result.get("selected_claim_ids", []))
    for field in ("evidence", "conflict_evidence"):
        needed.update(entry["claim_id"] for entry in result.get(field, []))
    if not needed:
        return
    def eligible_at(moment):
        grant=result.get('material_dependencies',{}).get('quiet_grant') if allow_quiet else None
        if grant:
            if moment is not None or view.get('domains',('reality',)) not in [('reality',),['reality']] or view.get('include_archived',False):
                raise RevisionConflict('Quiet grant does not authorize a different time or domain view')
            from .recall_view import pool
            return set(pool(store,scope_id,grant))
        return {claim["id"] for claim in store.eligible_claims(
            scope_id, as_of=moment, domains=view.get("domains", ("reality",)),
            include_archived=view.get("include_archived", False), proactive=view.get("proactive", True))}
    covered, cache = set(), {}
    for part in result.get("answer_parts", []):
        period = part.get("evidence_view")
        if period is None:
            continue
        adopted = set(part.get("support_ids", []) + part.get("context_ids", []) + part.get("conflict_claim_ids", []))
        if not isinstance(period, dict) or period.get("mode") not in {"current", "historical", "latest_recorded", "unresolved"}:
            raise RevisionConflict("Answer lacks a trusted part time view")
        if not adopted:
            continue
        samples = period.get("samples", [])
        if (not adopted <= set(period.get("eligible_claim_ids", []))
                or period["mode"] == "unresolved" or not samples
                or (period["mode"] == "current" and samples != [view.get("as_of")])
                or (period["mode"] == "historical" and any(not isinstance(s, str) for s in samples))
                or (period["mode"] == "latest_recorded" and any(s is not None and not isinstance(s, str) for s in samples))):
            raise RevisionConflict("Answer evidence is outside its part time view")
        eligible = set()
        for sample in samples:
            if sample not in cache:
                cache[sample] = eligible_at(sample)
            eligible.update(cache[sample])
        if not adopted <= eligible:
            raise RevisionConflict("Historical answer evidence is no longer eligible")
        from . import causal_links
        for snapshot in period.get('causal_views',[]):
            if snapshot['as_of'] not in samples:raise RevisionConflict('Qualifier receipt outside its time view')
            at={c['id']:c for c in store.eligible_claims(scope_id,as_of=snapshot['as_of'],
                domains=view.get('domains',('reality',)),include_archived=view.get('include_archived',False),
                proactive=view.get('proactive',True))}
            causal_links.assert_views(store,scope_id,{cid:digest for cid,digest in snapshot['views'].items() if cid in adopted},at)
        if period["mode"] == "latest_recorded":
            pool = set(period.get("record_pool_ids", []))
            if not period.get("order_applied") or not pool <= eligible:
                raise RevisionConflict("Record-order pool is no longer eligible")
        covered.update(adopted)
    if not needed - covered <= eligible_at(view.get("as_of")):
        raise RevisionConflict("Answer evidence is no longer eligible in its time/policy view")

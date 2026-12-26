"""Age only unsolicited preview candidates, never a fact or a normal answer.

The clock measures an admitted direct user message's recording age, not the
last time its subject was mentioned. Reading, embedding and organizing do not
write recency. This module sends no messages and changes no canonical records.
"""
from datetime import timedelta
from hashlib import sha256
import json

from .retrieval import build_conflict_groups
from .store import RevisionConflict, ValidationError, _instant, _time


def _admission_reason(store, claim, sources, moment, held=()):
    # Current-record gates at the host clock. Using eligible_claims(as_of=...)
    # would instead require an effective start and lose valid undated records.
    if claim["id"] in held:
        return "pending_correction"
    if claim["status"] != "published":
        return "not_published"
    if claim.get("domain") != "reality":
        return "outside_reality"
    if claim.get("basis") == "inferred":
        return "inferred_content"
    if claim.get("archived"):
        return "archived"
    if claim.get("no_proactive"):
        return "manual_quiet"
    if claim.get("valid_from") and moment < _instant(claim["valid_from"]):
        return "not_yet_effective"
    if any(claim.get(k) and moment >= _instant(claim[k]) for k in ("valid_until", "expires_at")):
        return "expired_or_ended"
    if not store._dependencies_live(claim, {}, moment=moment, domains={"reality"},
                                    include_archived=False, proactive=True):
        return "dependency_unavailable"
    if not sources or any(not s or s.get("scope_id") != claim["scope_id"] or s.get("status") != "active"
                          or s.get("domain") != "reality"
                          for s in sources):
        return "source_unavailable"
    return None


def plan_attention(store, scope_id, user_id, now, quiet_after_days=90, limit=6, *, claim_ids=None):
    """Return one complete <=128-record, version-bound unsolicited plan.

    ``user_id`` and ``now`` are host-owned. Source-age suppression is separate
    from manual quiet/archive policy and is never used by respond/retrieve.
    No source text or model-generated summary is copied into the plan.
    """
    now = _time(now, "now")
    moment = _instant(now)
    if type(quiet_after_days) is not int or not 1 <= quiet_after_days <= 3650:
        raise ValidationError("quiet_after_days must be an integer from 1 to 3650")
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValidationError("attention limit must be an integer from 1 to 128")
    with store._lock:
        revision = store.revision(scope_id)
        if not isinstance(user_id, str) or user_id not in {e["id"] for e in store.list_entities(scope_id)}:
            raise ValidationError("Attention user must be a registered host-selected entity in this scope")
        if claim_ids is not None and (not isinstance(claim_ids,list) or len(claim_ids)>128 or
                any(not isinstance(cid,str) for cid in claim_ids) or len(set(claim_ids)) != len(claim_ids)):
            raise ValidationError('Invalid attention page IDs')
        records = (store.list_claims(scope_id) if claim_ids is None else
                   [store.get_claim(scope_id,cid) for cid in claim_ids])
        if any(not c for c in records):
            raise RevisionConflict('Attention page unavailable')
        claims = sorted((c for c in records if c["status"] != "deleted"), key=lambda c: c["id"])
        if len(claims) > 128:
            raise ValidationError("attention_capacity_exceeded: complete snapshot exceeds 128 claims")
        sources = {ref["source_id"]: store.get_source(scope_id, ref["source_id"])
                   for c in claims for ref in c["source_refs"]}
        admitted, rows = [], []
        held=store._held_claim_ids(scope_id)
        for c in claims:
            bound = [sources[r["source_id"]] for r in c["source_refs"]]
            reason = _admission_reason(store, c, bound, moment, held)
            rows.append(dict(claim_id=c["id"], claim_version=c["version"], kind=c["kind"],
                disposition="excluded" if reason else "available", reason_codes=[reason] if reason else [],
                source_recorded_at=None, age_days=None, source_receipts=[]))
            if reason is None:
                admitted.append(c)
        # Keep every policy-admitted peer, including reports and old sources,
        # before any owner/directness/age filter could create a false winner.
        conflicts = build_conflict_groups(admitted)
        if claim_ids is not None:
            # Stream peer records across page boundaries; a peer on another
            # page cannot make this page look like the sole valid opinion.
            from .retrieval import _slot, _slot_value
            slots = {_slot(c) for c in admitted} - {None}
            peers, buckets = {}, {}
            for record in store._db.execute('SELECT data FROM claims WHERE scope_id=?', (scope_id,)):
                c = json.loads(record[0])
                if c['status'] == 'deleted' or _slot(c) not in slots:
                    continue
                bound = [store.get_source(scope_id,r['source_id']) for r in c['source_refs']]
                if _admission_reason(store,c,bound,moment,held) is None:
                    slot=_slot(c)
                    bucket=buckets.setdefault(slot,{'count':0,'values':set()})
                    bucket['count']+=1
                    value=sha256(_slot_value(c).encode()).hexdigest()
                    witness=value not in bucket['values'] and len(bucket['values'])<2
                    if witness:bucket['values'].add(value)
                    if witness or c['id'] in claim_ids:
                        peers[c['id']]={k:c[k] for k in ('id','scope_id','version','kind','basis','domain','payload')}
            conflicts = build_conflict_groups(peers.values(), set(claim_ids))
            for group in conflicts:
                slot=_slot(peers[group['peer_claim_ids'][0]])
                group['total_peer_count']=buckets[slot]['count']
                group['peers_complete']=len(group['peer_claim_ids'])==buckets[slot]['count']
        conflicted = {cid for group in conflicts for cid in group["peer_claim_ids"]}
        by_id = {c["id"]: c for c in claims}
        for row in rows:
            if row["disposition"] == "excluded":
                continue
            c = by_id[row["claim_id"]]
            if c["id"] in conflicted:
                row.update(disposition="held_conflict", reason_codes=["unresolved_conflict"])
                continue
            if c["basis"] != "direct":
                row.update(disposition="excluded", reason_codes=["not_direct_user_record"])
                continue
            if c["kind"] == "stance" and c["payload"]["holder_id"] != user_id:
                row.update(disposition="excluded", reason_codes=["different_stance_holder"])
                continue
            direct_sources = {r["source_id"]: sources[r["source_id"]] for r in c["source_refs"]
                if sources[r["source_id"]].get("speaker_id") == user_id
                and sources[r["source_id"]].get("role") == "user"
                and sources[r["source_id"]].get("origin", "message") == "message"}
            if not direct_sources:
                row.update(disposition="excluded", reason_codes=["no_direct_user_message_source"])
                continue
            try:
                dates = {sid: _instant(_time(s.get("occurred_at"), "source occurred_at"))
                         for sid, s in direct_sources.items()}
            except (ValueError, TypeError):
                row.update(disposition="excluded", reason_codes=["source_date_unknown"])
                continue
            if any(date > moment for date in dates.values()):
                row.update(disposition="excluded", reason_codes=["source_date_future"])
                continue
            latest = max(dates.values())
            row.update(source_recorded_at=latest.isoformat(), age_days=(moment-latest).days,
                source_receipts=[dict(source_id=sid, source_version=direct_sources[sid]["version"],
                                      recorded_at=direct_sources[sid]["occurred_at"])
                                 for sid in sorted(dates)])
            if moment >= latest + timedelta(days=quiet_after_days):
                row.update(disposition="deferred_age", reason_codes=["older_direct_source_record"])
        candidates = sorted((r for r in rows if r["disposition"] == "available"),
                            key=lambda r: (-_instant(r["source_recorded_at"]).timestamp(), r["claim_id"]))
        for row in candidates[:limit]:
            row["disposition"] = "selected"
        for row in candidates[limit:]:
            row["reason_codes"] = ["preview_limit"]
        store.assert_revision(scope_id, revision)
        return dict(schema_version=1, purpose="unsolicited_preview", scope_id=scope_id, user_id=user_id,
            snapshot_revision=revision, computed_at=now, quiet_after_days=quiet_after_days, limit=limit,
            complete=claim_ids is None, page_claim_ids=claim_ids, claim_count=len(claims), deleted_records_excluded=len(records)-len(claims),
            claim_versions={c["id"]: c["version"] for c in claims},
            source_versions={sid: s["version"] for sid, s in sources.items() if s is not None},
            selected_claim_ids=[r["claim_id"] for r in candidates[:limit]], rows=rows, conflict_groups=conflicts,
            age_basis="direct_user_message_source_recorded_at_not_last_mention",
            normal_answers_unchanged=True, automatic_messages_sent=0)


def assert_attention_current(store, scope_id, plan, *, now, quiet_after_days=None):
    """Recompute before consuming a stored plan; age/expiry can change silently."""
    if not isinstance(plan, dict) or plan.get("scope_id") != scope_id or plan.get("purpose") != "unsolicited_preview":
        raise RevisionConflict("Attention plan is not bound to this scope")
    if _instant(_time(now, "now")) < _instant(plan["computed_at"]):
        raise RevisionConflict("Attention clock is before the saved plan")
    store.assert_revision(scope_id, plan["snapshot_revision"])
    policy_days = plan["quiet_after_days"] if quiet_after_days is None else quiet_after_days
    if policy_days != plan["quiet_after_days"]:
        raise RevisionConflict("Attention policy changed")
    current = plan_attention(store, scope_id, plan["user_id"], now, policy_days, plan["limit"], claim_ids=plan.get('page_claim_ids'))
    classify = lambda value: [(r["claim_id"], r["disposition"], r["reason_codes"]) for r in value["rows"]]
    if (any(current[k] != plan[k] for k in ("claim_versions", "source_versions", "selected_claim_ids", "conflict_groups"))
            or classify(current) != classify(plan)):
        raise RevisionConflict("Attention candidates changed; recompute the plan")
    return current

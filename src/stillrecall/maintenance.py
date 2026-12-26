"""Deterministic, version-bound organization; never infer a change of feeling.

The saved cards are projections of existing records, not new memory claims.
Only explicitly enabled expired/superseded archival changes presentation, and
the store rechecks and records those reversible changes atomically.
"""

from collections import defaultdict
from datetime import timedelta
import json

from .store import RevisionConflict, ValidationError, _dump, _instant, _time
from .attention import plan_attention


DEFAULT_POLICY = {
    "enabled": True,
    "interval_seconds": 86400,
    "auto_archive_expired": False,
    "auto_archive_superseded": False,
    "protected_claim_ids": [],
    "quiet_after_days": 90,
}


def normalize_policy(policy=None):
    if policy is None:
        policy = {}
    if not isinstance(policy, dict) or set(policy) - set(DEFAULT_POLICY):
        raise ValidationError("Unknown maintenance policy field")
    result = dict(DEFAULT_POLICY, **policy)
    for key in ("enabled", "auto_archive_expired", "auto_archive_superseded"):
        if type(result[key]) is not bool:
            raise ValidationError(f"{key} must be boolean")
    interval = result["interval_seconds"]
    if type(interval) is not int or not 1 <= interval <= 31536000:
        raise ValidationError("interval_seconds must be 1..31536000")
    protected = result["protected_claim_ids"]
    if (not isinstance(protected, list) or len(protected) > 128
            or any(not isinstance(cid, str) or not cid.strip() for cid in protected)
            or len(set(protected)) != len(protected)):
        raise ValidationError("protected_claim_ids must be unique explicit claim IDs")
    result["protected_claim_ids"] = sorted(protected)
    days = result["quiet_after_days"]
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValidationError("quiet_after_days must be an integer from 1 to 3650")
    return result


def _run_order(run):
    # Two explicit runs may share a host timestamp; their insertion revision,
    # not the spelling of their IDs, identifies which settings were last used.
    return (_instant(run.get("input", {}).get("now") or "0001-01-01T00:00:00Z"),
            run.get("processing_revision", 0), run["run_id"])


def maintenance_due(runs, *, now, policy=None):
    """Compute the next due time from host time and persisted successful runs."""
    policy = normalize_policy(policy)
    instant = _instant(_time(now, "now"))
    result = dict(due=False, reason="disabled", last_run_id=None, next_due_at=None)
    if not policy["enabled"]:
        return result
    maintenance = [r for r in runs if r.get("kind") == "maintenance"]
    processing = [r for r in maintenance if r.get("status") == "processing"]
    if processing:
        return dict(result, reason="processing", last_run_id=processing[-1]["run_id"])
    finished = [r for r in maintenance if r.get("status") in {"ready", "decided"}]
    if not finished:
        return dict(result, due=True, reason="first_run")
    latest = max(finished, key=_run_order)
    last_at = _instant(latest["input"]["now"])
    next_at = last_at + timedelta(seconds=policy["interval_seconds"])
    result.update(last_run_id=latest["run_id"],
                  next_due_at=next_at.isoformat().replace("+00:00", "Z"))
    if instant < last_at:
        return dict(result, reason="clock_before_latest_run")
    if normalize_policy(latest["input"]["policy"]) != policy:
        return dict(result, due=True, reason="policy_changed")
    return dict(result, due=instant >= next_at,
                reason="interval_elapsed" if instant >= next_at else "interval_pending")


def _protected(claim, policy):
    reasons = []
    if claim["id"] in policy["protected_claim_ids"]:
        reasons.append("explicit_protection")
    if claim["kind"] == "stance":
        reasons.append("stance_requires_explicit_change")
    if claim["kind"] == "commitment" and claim["payload"]["state"] in {"open", "unknown"}:
        reasons.append("unresolved_commitment")
    return reasons


def _projection(claims, sources, now, policy):
    instant = _instant(now)
    by_status, cards, duplicate_keys = defaultdict(list), defaultdict(list), defaultdict(list)
    expired, validity_ended, protected, proposals = [], [], {}, []
    for c in claims:
        cid = c["id"]
        by_status[c["status"]].append(cid)
        is_expired = bool(c.get("expires_at") and _instant(c["expires_at"]) <= instant)
        if is_expired:
            expired.append(cid)
        if c.get("valid_until") and _instant(c["valid_until"]) <= instant:
            validity_ended.append(cid)
        protection = _protected(c, policy)
        if protection:
            protected[cid] = protection
        if c["status"] in {"published", "superseded"} and not protection and not c["archived"]:
            reason = ("expired" if is_expired and policy["auto_archive_expired"] else
                      "superseded" if c["status"] == "superseded" and policy["auto_archive_superseded"] else None)
            if reason:
                proposals.append(dict(proposal_id="archive-" + cid, claim_id=cid,
                    expected_claim_version=c["version"], action="archive", reason_code=reason))
        if c["status"] == "candidate":
            # Only exact same-source duplicates; repeated independent evidence is not a duplicate.
            key = {k: c.get(k) for k in ("kind", "assertion", "payload", "source_refs", "basis",
                "domain", "valid_from", "valid_until", "expires_at", "dependencies", "archived", "no_proactive")}
            duplicate_keys[json.dumps(key, ensure_ascii=False, sort_keys=True)].append(cid)
        if c["kind"] != "stance" or c["status"] not in {"published", "superseded"} or c["basis"] == "inferred":
            continue
        p = c["payload"]
        # Domain and evidential basis must not be collapsed into one attitude.
        key = (p["holder_id"], p["target_id"], _dump(p.get("aspect")), c["domain"], c["basis"])
        record = {k: c.get(k) for k in ("id", "version", "status", "assertion", "payload", "source_refs",
            "valid_from", "valid_until", "expires_at", "archived", "no_proactive", "revises", "superseded_by")}
        record["source_versions"] = {r["source_id"]: sources[r["source_id"]]["version"] for r in c["source_refs"]}
        record["source_occurred_at"] = {r["source_id"]: sources[r["source_id"]]["occurred_at"] for r in c["source_refs"]}
        cards[key].append(record)
    # A reviewed change may use different words for the same aspect. Join only
    # actual, reciprocal change edges; correction is not an earlier true phase.
    record_keys = {r["id"]: key for key, rows in cards.items() for r in rows}
    records_by_id = {r["id"]: r for rows in cards.values() for r in rows}
    roots = {key: key for key in cards}
    def root(key):
        while roots[key] != key:
            key = roots[key]
        return key
    change_links = []
    for new in records_by_id.values():
        revision = new.get("revises") or {}
        if not isinstance(revision, dict) or not isinstance(revision.get("claim_id"), str):
            continue
        old = records_by_id.get(revision.get("claim_id"))
        if (revision.get("mode") != "change" or not old
                or old["status"] != "superseded" or old.get("superseded_by") != new["id"]
                or not old.get("valid_until") or not new.get("valid_from")
                or _instant(old["valid_until"]) != _instant(new["valid_from"])):
            continue
        old_key, new_key = record_keys[old["id"]], record_keys[new["id"]]
        if old_key[:2] + old_key[3:] != new_key[:2] + new_key[3:]:
            continue
        left, right = sorted((root(old_key), root(new_key)))
        roots[right] = left
        change_links.append(dict(from_claim_id=old["id"], to_claim_id=new["id"],
                                 effective_at=new["valid_from"]))
    grouped = defaultdict(list)
    for key, records in cards.items():
        grouped[root(key)].extend(records)
    stance_cards = []
    for key, records in sorted(grouped.items()):
        records.sort(key=lambda r: r["id"])
        record_ids = {r["id"] for r in records}
        aspects = {_dump(r["payload"].get("aspect")) for r in records}
        published = [r for r in records if r["status"] == "published"]
        latest_pool = published or records
        source_time = lambda r: max(_instant(t) for t in r["source_occurred_at"].values())
        latest_time = max(source_time(r) for r in latest_pool)
        stance_cards.append(dict(holder_id=key[0], target_id=key[1], aspect=json.loads(key[2]),
            aspect_variants=[json.loads(a) for a in sorted(aspects)],
            change_links=[link for link in change_links if link["from_claim_id"] in record_ids],
            domain=key[3], basis=key[4],
            latest_recorded_claim_ids=[r["id"] for r in latest_pool if source_time(r) == latest_time],
            latest_order_basis="source_occurred_at_not_effective_time",
            latest_is_not_conflict_resolution=True,
            published_claim_ids=[r["id"] for r in published],
            historical_claim_ids=[r["id"] for r in records if r["status"] == "superseded"], records=records))
    projection = dict(schema_version=1, observed_at=now, complete=True, stance_cards=stance_cards,
        classifications=dict(by_status=dict(by_status), expired_claim_ids=expired,
            validity_ended_claim_ids=validity_ended, protected_claims=protected),
        duplicate_candidates=[dict(claim_ids=ids, reason_code="exact_same_source_candidate", action="review_only")
                              for ids in duplicate_keys.values() if len(ids) > 1])
    return projection, proposals


def plan_maintenance(store, scope_id, *, now, policy=None, attention_user_id=None, claim_ids=None):
    """Build a complete bounded view without modifying any claim or source."""
    now, policy = _time(now, "now"), normalize_policy(policy)
    revision = store.revision(scope_id)
    if claim_ids is not None and (not isinstance(claim_ids, list) or not 1 <= len(claim_ids) <= 128
            or any(not isinstance(cid, str) for cid in claim_ids) or len(set(claim_ids)) != len(claim_ids)):
        raise ValidationError('Invalid maintenance page IDs')
    selected = (store.list_claims(scope_id) if claim_ids is None else
                [store.get_claim(scope_id, cid) for cid in claim_ids])
    if any(not c or c['status'] == 'deleted' for c in selected) and claim_ids is not None:
        raise RevisionConflict('Maintenance page changed')
    claims = sorted((c for c in selected if c["status"] != "deleted"), key=lambda c: c["id"])
    # ponytail: one complete snapshot <=128 records; larger rooms need explicit paging, not silent truncation.
    if len(claims) > 128:
        raise ValidationError("maintenance_capacity_exceeded: complete snapshot exceeds 128 claims")
    ids = [c["id"] for c in claims]
    if any(not (c := store.get_claim(scope_id, cid)) or c['status'] == 'deleted' for cid in policy['protected_claim_ids']):
        raise ValidationError("Protected claim unavailable in this scope")
    sources = {ref["source_id"]: store.get_source(scope_id, ref["source_id"])
               for c in claims for ref in c["source_refs"]}
    if any(not s or s["status"] != "active" for s in sources.values()):
        raise RevisionConflict("Maintenance source unavailable")
    core_ids = []
    for c in claims:
        level = store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?', (scope_id,c['id'])).fetchone()
        level = json.loads(level[0]) if level else None
        if level and level['level'] == 'L3' and level['claim_version'] == c['version'] and all(
                sources[r['source_id']]['version'] == level['source_versions'].get(r['source_id']) for r in c['source_refs']):
            core_ids.append(c['id'])
    effective_policy = dict(policy, protected_claim_ids=sorted(set(policy["protected_claim_ids"]) | set(core_ids)))
    projection, proposals = _projection(claims, sources, now, effective_policy)
    from .commitments import timeout_due
    projection['classifications']['commitment_review_needed']=[dict(claim_id=c['id'],
        reason_code='legacy_nonfulfilled_completion_evidence') for c in claims
        if c['kind']=='commitment' and c['status']=='published' and c['payload']['state']!='fulfilled'
        and 'completion_evidence' in c['payload']]
    proposals.extend(dict(proposal_id='timeout-'+c['id'],claim_id=c['id'],expected_claim_version=c['version'],
                          action='commitment_timeout',reason_code='deadline_elapsed_completion_unproven')
                     for c in claims if timeout_due(store,c,now))
    input_data = dict(now=now, policy=policy, projection=projection, core_protected_claim_ids=core_ids)
    if claim_ids is not None:
        input_data['page_claim_ids'] = ids
        projection.update(complete=False, page_fragment=True)
    if attention_user_id is not None:
        projection["attention"] = plan_attention(store, scope_id, attention_user_id, now,
                                                 quiet_after_days=policy["quiet_after_days"], claim_ids=claim_ids)
        input_data["attention_user_id"] = attention_user_id
    if len(_dump(input_data)) > 65536:
        raise ValidationError("maintenance_capacity_exceeded: complete projection exceeds 65536 characters")
    store.assert_revision(scope_id, revision)
    return dict(scope_id=scope_id, revision=revision, claim_ids=ids, input=input_data, proposals=proposals)


def run_maintenance(store, scope_id, *, now, run_id, expected_revision, policy=None, force=False,
                    attention_user_id=None):
    """Persist actual cards; opt-in archival uses the store's reversible receipt."""
    now, policy = _time(now, "now"), normalize_policy(policy)
    if type(force) is not bool:
        raise ValidationError("force must be boolean")
    runs = store.list_review_runs(scope_id, kind="maintenance")
    previous = next((r for r in runs if r["run_id"] == run_id), None)
    due = maintenance_due(runs, now=now, policy=policy)
    if previous:
        if (previous.get("input", {}).get("now") != now or previous.get("input", {}).get("policy") != policy
                or previous.get("input", {}).get("attention_user_id") != attention_user_id):
            raise ValidationError("Run ID belongs to different or deleted input")
        return dict(executed=False, due=dict(due, due=False, reason="already_recorded"), run=previous)
    store.assert_revision(scope_id, expected_revision)
    if due["reason"] == "interval_pending":
        latest = next(r for r in runs if r["run_id"] == due["last_run_id"])
        if latest["input"].get("attention_user_id") != attention_user_id:
            due = dict(due, due=True, reason="attention_user_changed")
    if not due["due"] and (not force or due["reason"] in {"disabled", "processing", "clock_before_latest_run"}):
        return dict(executed=False, due=due, run=None)
    plan = plan_maintenance(store, scope_id, now=now, policy=policy, attention_user_id=attention_user_id)
    if plan["revision"] != expected_revision:
        raise RevisionConflict("Scope changed while planning maintenance")
    run, execute = store.begin_review_run(scope_id, run_id, "maintenance", plan["input"], plan["claim_ids"], expected_revision)
    if execute:
        try:
            store.finish_review_run(scope_id, run_id, run["attempt"], plan["proposals"],
                dict(planner="deterministic", generation_called=False, new_factual_claims=0,
                     projection_complete=True, duplicate_action="review_only"), run["processing_revision"])
            if plan["proposals"]:
                completed = store.get_review_run(scope_id, run_id)
                store.apply_maintenance_run(scope_id, run_id, expected_revision=completed["revision"])
        except RevisionConflict:
            store.fail_review_run(scope_id, run_id, run["attempt"], "stale", {"reason": "snapshot_changed"})
            raise
        except ValidationError:
            store.fail_review_run(scope_id, run_id, run["attempt"], "verification_error", {"reason": "maintenance_rejected"})
            raise
    return dict(executed=execute, due=due, run=store.get_review_run(scope_id, run_id))


def get_maintenance(store, scope_id, run_id, *, now):
    """Rebuild a view from verified current records, keeping the original audit.

    The store admits only the recorded run's own reversible archive effects;
    unrelated edits and deleted sources still invalidate the saved snapshot.
    This is a deterministic projection, never a new fact or model summary.
    """
    now = _time(now, "now")
    with store._lock:
        run = store.get_review_run(scope_id, run_id)
        if run["kind"] != "maintenance":
            raise ValidationError("Not a maintenance run")
        try:
            live = store.assert_review_run_current(scope_id, run_id)
            claims = [c for c in store.list_claims(scope_id) if c["status"] != "deleted"]
            if {c["id"] for c in claims} != set(live["claim_versions"]):
                raise RevisionConflict("Saved projection lacks newer claims")
            sources = {sid: store.get_source(scope_id, sid) for sid in live["source_versions"]}
            from .hierarchy import view as hierarchy_view
            core_ids = hierarchy_view(store, scope_id)["l3_claim_ids"]
            policy = normalize_policy(live["input"]["policy"])
            effective_policy = dict(policy, protected_claim_ids=sorted(set(policy["protected_claim_ids"]) | set(core_ids)))
            projection, _ = _projection(claims, sources, now, effective_policy)
            attention_user = live["input"].get("attention_user_id")
            if attention_user is not None:
                projection["attention"] = plan_attention(store, scope_id, attention_user, now,
                    quiet_after_days=normalize_policy(live["input"]["policy"])["quiet_after_days"])
            eligible = {c["id"] for c in store.eligible_claims(scope_id, proactive=True)}
            projection.update(observed_at=live["input"]["now"], checked_at=now,
                projection_origin="verified_current_records_with_own_run_effects",
                eligibility_view="current_store_time_reality_proactive",
                eligible_current_claim_ids=sorted(eligible & set(live["claim_versions"])))
            projection["classifications"]["archived_claim_ids"] = sorted(c["id"] for c in claims if c["archived"])
            for card in projection["stance_cards"]:
                card["eligible_current_claim_ids"] = [cid for cid in card["published_claim_ids"] if cid in eligible]
            store.assert_revision(scope_id, live["revision"])
            return dict(run=run, current=True, stale_reason=None, projection=projection)
        except RevisionConflict as exc:
            return dict(run=run, current=False, stale_reason=str(exc), projection=None)


def restore_maintenance(store, scope_id, *, run_id, expected_revision):
    """Restore only this run's unchanged archive receipts, never factual state."""
    return store.restore_maintenance_run(scope_id, run_id, expected_revision=expected_revision)


def recover_maintenance(store, scope_id, run_id, expected_revision):
    """Explicitly abandon an interrupted attempt; the caller may start a new run.

    This uses the shared store lock/attempt fence for the local single-process
    host. It never retries work, replays archival, or changes a memory claim.
    """
    with store._lock:
        store.assert_revision(scope_id, expected_revision)
        run = store.get_review_run(scope_id, run_id)
        if run["kind"] != "maintenance" or run["status"] != "processing":
            raise ValidationError("Only an interrupted processing maintenance run can be recovered")
        store.fail_review_run(scope_id, run_id, run["attempt"], "stale",
            {"reason": "explicit_recovery", "generation_called": False, "actions_replayed": False})
        return store.get_review_run(scope_id, run_id)

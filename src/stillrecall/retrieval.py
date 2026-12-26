"""Evidence retrieval only; similarity never certifies a generated answer."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import math
import re
import sqlite3
import unicodedata

from .identity import eligible_aliases, matched_alias_evidence


_DOMAINS = {"reality", "dream", "fiction", "hypothetical"}
_IDENTITY_WINDOW_LIMIT = 64
_ENTITY_FIELDS = {
    "stance": ("holder_id", "target_id"),
    "event": ("actor_id", "patient_id", "reporter_id"),
    "fact": ("subject_id",),
    "commitment": ("promiser_id", "recipient_id"),
}
_SOURCE_METADATA = ("id", "source_id", "scope_id", "speaker_id", "role", "occurred_at",
                    "domain", "version", "status", "origin")


def _normal(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def _tokens(text):
    """Chinese bigrams and Latin/digit words, without an external tokenizer."""
    result = set()
    for run in re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", _normal(text)):
        if re.fullmatch(r"[\u3400-\u9fff]+", run):
            result.update(run[i : i + 2] for i in range(max(1, len(run) - 1)))
        else:
            result.add(run)
    return result


def _time(value):
    if not isinstance(value, str):
        raise ValueError("timestamps must be ISO-8601 strings")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _vector(value):
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("vectors must be nonempty lists or tuples")
    # JSON numbers take the fast path. Numeric subclasses may have unhashable types.
    for x in value:
        if type(x) is float or type(x) is int:
            continue
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            raise ValueError("vectors must contain finite numbers")
    result = tuple(map(float, value))
    norm = math.hypot(*result)
    if not norm or not math.isfinite(norm):
        # An infinite or NaN member also makes the norm non-finite.
        if not all(map(math.isfinite, result)):
            raise ValueError("vectors must contain finite numbers")
        raise ValueError("vectors must have a finite nonzero norm")
    return tuple([x / norm for x in result])


def _claim_entities(claim):
    payload = claim["payload"]
    ids = {payload[key] for key in _ENTITY_FIELDS.get(claim["kind"], ()) if payload.get(key)}
    ids.update(payload.get("mentioned_ids", []))
    return ids


def _eligible(claim, scope_id, moment, historical, domains, archived, proactive):
    """Defence in depth; the store also checks dependency versions."""
    from .historical_corrections import excluded
    return (
        claim["scope_id"] == scope_id
        and claim["domain"] in domains
        and claim["status"] in ({"published", "superseded"} if historical else {"published"})
        and claim["basis"] != "inferred"
        and (historical or not claim.get('historical_only'))
        and (not historical or bool(claim.get("valid_from")))
        and (archived or not claim.get("archived"))
        and (not proactive or not claim.get("no_proactive"))
        and (not claim.get("valid_from") or _time(claim["valid_from"]) <= moment)
        and (not claim.get("valid_until") or moment < _time(claim["valid_until"]))
        and (not claim.get("expires_at") or moment < _time(claim["expires_at"]))
        and not excluded(claim,moment)
    )


def _mention_spans(query, name):
    name = _normal(name)
    if not name:
        return []
    # Latin names need word boundaries, but Chinese text may touch them directly.
    def word_character(char):
        return (char.isalnum() or char == "_") and not "\u3400" <= char <= "\u9fff"

    spans = []
    for match in re.finditer(re.escape(name), query):
        start, end = match.span()
        if word_character(name[0]) and start and word_character(query[start - 1]):
            continue
        if word_character(name[-1]) and end < len(query) and word_character(query[end]):
            continue
        spans.append((start, end))
    return spans


def _resolve(query, entities, aliases, explicit, context):
    known = {entity.get("entity_id", entity.get("id")) for entity in entities}
    for entity in (explicit, context):
        if entity is not None and entity not in known:
            raise ValueError("entity/context identity is not in the requested scope")
    if explicit is not None:
        return {explicit}, [], {"resolution": "explicit"}

    # Each surface form keeps its own candidate set. Two different named people
    # are not themselves ambiguity; one name assigned to two people is.
    forms = {}
    for entity in entities:
        key = _normal(entity["name"])
        forms.setdefault(key, {"confirmed": set(), "unconfirmed": set()})["confirmed"].add(
            entity.get("entity_id", entity.get("id"))
        )
    for alias in aliases:
        if alias["entity_id"] in known:
            key = _normal(alias["alias"])
            flag = "confirmed" if alias.get("confirmed") else "unconfirmed"
            forms.setdefault(key, {"confirmed": set(), "unconfirmed": set()})[flag].add(alias["entity_id"])

    occurrences = [(start, end, form) for form in forms for start, end in _mention_spans(query, form)]
    # A full name may contain a shorter alias; the full mention takes precedence.
    mentions = {form for start, end, form in occurrences if not any(
        other_start <= start and end <= other_end and (other_end - other_start) > (end - start)
        for other_start, other_end, _ in occurrences
    )}
    resolved, unresolved = set(), set()
    resolved_mentions, unresolved_mentions = [], []
    unconfirmed = []
    mention_order = sorted(mentions, key=lambda form: (min(start for start, _, value in occurrences if value == form), form))
    for index, form in enumerate(mention_order):
        mention = {"ref_id": f"mention:{index}", "text": form}
        candidates = forms[form]["confirmed"]
        if len(candidates) == 1:
            resolved.update(candidates)
            resolved_mentions.append({**mention, "entity_id": next(iter(candidates))})
        elif candidates:
            if context in candidates:
                resolved.add(context)
                resolved_mentions.append({**mention, "entity_id": context})
            else:
                unresolved.update(candidates)
                unresolved_mentions.append({**mention, "kind": "same_name", "candidate_entity_ids": sorted(candidates)})
        elif forms[form]["unconfirmed"]:
            # A prior referent cannot confirm a new nickname. Only explicit
            # human identity selection may bypass this clarification path.
            unresolved.update(forms[form]["unconfirmed"])
            unconfirmed.append(form)
            unresolved_mentions.append({**mention, "kind": "unconfirmed_alias",
                                        "candidate_entity_ids": sorted(forms[form]["unconfirmed"])})
    if not mentions and context is not None:
        return {context}, [], {"resolution": "context"}
    return resolved, sorted(unresolved), {
        "resolution": "confirmed_mentions" if resolved else "unresolved" if unresolved else "none",
        "matched_mentions": sorted(mentions),
        "unconfirmed_mentions": unconfirmed,
        "resolved_mentions": resolved_mentions,
        "unresolved_mentions": unresolved_mentions,
    }


def _slot(claim):
    if claim["basis"] not in {"direct", "reported"}:
        return None
    p = claim["payload"]
    if claim["kind"] == "stance" and p["polarity"] != "unknown":
        return ("stance", p["holder_id"], p["target_id"], p.get("aspect") or "", claim["domain"])
    if claim["kind"] == "fact":
        return ("fact", p["subject_id"], p["predicate"], claim["domain"])
    return None


def _slot_value(claim):
    p = claim["payload"]
    return json.dumps(p["polarity"] if claim["kind"] == "stance" else p["object"],
                      ensure_ascii=False, sort_keys=True)


def build_conflict_groups(claims, relevant_ids=None, *, person_equivalence=None):
    """Group already-admitted evidence without deciding question relevance.

    Callers must enforce scope, time, domain, source and version admission first.
    This groups direct and attributed reports using fact/stance slot semantics;
    it does not infer predicate cardinality or merge different relation names.
    A selected peer keeps every admitted peer and its version in the group.
    """

    # 分组结果与整池相同；没有 relevant 时仍整池（计数）。
    from .admission import values_view
    pool = values_view(claims)
    if pool is not None and relevant_ids is not None:
        relevant_ids = set(relevant_ids)
        claims = pool.slot_peers(relevant_ids, person_equivalence)
    else:
        claims = list(claims)
    if len({claim["scope_id"] for claim in claims}) > 1:
        raise ValueError("Conflict grouping requires a single admitted scope")
    relevant = None if relevant_ids is None else set(relevant_ids)
    buckets = {}
    for claim in claims:
        slot = _slot(claim)
        if slot is not None:
            if person_equivalence:
                slot=list(slot)
                for i in ((1,2) if slot[0]=='stance' else (1,)):
                    slot[i]=person_equivalence.get(slot[i],slot[i])
                slot=tuple(slot)
            buckets.setdefault(slot, []).append(claim)
    groups = []
    for key in sorted(buckets):
        peers = buckets[key]
        # A set-valued relation admits several objects. Every peer must carry
        # that reviewed meaning; one new tag cannot relax a legacy/single peer.
        if key[0]=='fact' and all(c['payload'].get('cardinality')=='multiple' for c in peers):
            continue
        ids = {claim["id"] for claim in peers}
        if (relevant is not None and not relevant & ids) or len({_slot_value(claim) for claim in peers}) <= 1:
            continue
        if key[0] == "fact":
            slot = {"kind": "fact", "subject_id": key[1], "predicate": key[2], "domain": key[-1]}
        else:
            slot = {"kind": "stance", "holder_id": key[1], "target_id": key[2], "aspect": key[3], "domain": key[-1]}
        versions = {claim["id"]: claim["version"] for claim in peers}
        cardinalities={c['payload'].get('cardinality') for c in peers} if key[0]=='fact' else set()
        basis=('legacy_missing' if cardinalities=={None} else 'mixed_or_unknown' if len(cardinalities)>1 or None in cardinalities else 'single') if key[0]=='fact' else 'opposing_stance'
        groups.append({"cardinality_basis":basis,"slot": slot, "peer_claim_ids": sorted(ids),
                       "peer_versions": {claim_id: versions[claim_id] for claim_id in sorted(ids)}})
    return groups


def _packet(scope_id, query, revision, status, diagnostics=None):
    return {"status": status, "scope_id": scope_id, "snapshot_revision": revision,
            "query": query, "items": [], "entity_candidates": [], "conflict_groups": [],
            "non_conflicting_claim_ids": [], "identity_evidence": [],
            "resolved_mentions": [], "unresolved_mentions": [], "identity_window_complete": False,
            "identity_probe": {"requested": False, "complete": False, "limit": _IDENTITY_WINDOW_LIMIT, "eligible_count": None},
            "diagnostics": diagnostics or {}}


def _claim_sources(store, scope_id, claim,*,restricted=None,eligible=None,_restriction_index=None):
    """Project only this claim's reviewed excerpts; never include source text.

    One original message can contain claims with different retrieval policies.
    The full message remains available through the explicit source-management API.
    """
    from . import causal_links
    narrowed=eligible is not None
    if eligible is None:eligible={c['id']:c for c in store.eligible_claims(scope_id)}
    if hasattr(store,'_db'):
        from . import person_links
        if not person_links.claim_supported(store,scope_id,claim):return None
    withheld=bool(claim.get('temporal_heads')) or causal_links.quote_risk(store,scope_id,claim,eligible)
    if restricted is None:
        restricted=causal_links.source_restrictions(store,scope_id,eligible,restrict_unselected=narrowed) if callable(getattr(store,'list_claims',None)) else []
    projected = {};raw_sources={}
    for ref in claim["source_refs"]:
        source_id = ref["source_id"]
        if source_id not in projected:
            from .provenance import _claim_excerpt_source
            source = _claim_excerpt_source(store, scope_id, source_id)
            if source is None or "text" not in source or source.get("scope_id", scope_id) != scope_id:
                return None
            raw_sources[source_id]=source
            projected[source_id] = {
                **{key: deepcopy(source[key]) for key in _SOURCE_METADATA if key in source},
                "content_kind": "claim_excerpts", "is_full_source": False, "excerpts": [],
            }
        if withheld:
            projected[source_id]['quotation_withheld']=True
            continue
        excerpt = {key: deepcopy(ref[key]) for key in ("quote", "start", "end") if key in ref}
        if excerpt not in projected[source_id]["excerpts"]:
            projected[source_id]["excerpts"].append(excerpt)
    if restricted and not withheld:
        from .source_views import for_claim
        if not for_claim(claim,raw_sources,restricted_claims=restricted,_restriction_index=_restriction_index)['complete']:
            from .source_views import only_quotation_blocked
            if not store._has_direct_stance_evidence(claim) and not only_quotation_blocked(claim,raw_sources,restricted):return None
            for source in projected.values():source.update(excerpts=[],quotation_withheld=True)
    return list(projected.values())


def _display_claim(claim,links=(),*,store=None,scope=None,eligible=None,sources=None):
    from . import causal_links
    withheld=causal_links.quote_risk(store,scope,claim,eligible) if store is not None else bool(claim.get('reason_gaps'))
    base=causal_links.original_ids(store,scope,claim) if store is not None else claim.get('payload',{}).get('reason_ids',[])
    quote_only=bool(sources and any(s.get('quotation_withheld') for s in sources))
    if not withheld and not quote_only and not links:return claim
    safe=deepcopy(claim)
    if claim.get('temporal_heads') and not withheld:
        from .temporal_revisions import project_content
        safe=project_content(safe)
    elif withheld or quote_only:
        from . import qualifiers
        safe=causal_links.project_expression(safe,causal_risk=withheld,
            allowed_fields=qualifiers.allowed_fields(store,scope,claim,eligible) if store is not None else ())
    if claim['kind']=='stance' or base or links:
        safe['canonical_reason_ids']=list(base)
        safe['payload']['reason_ids']=list(dict.fromkeys(base+[r['reason_id'] for r in links]))
    return safe


def _display_fields(claim):
    """Qualifier fields the legacy typed renderer actually emits."""
    if claim.get('aspect_withheld'):return set()
    fields={'aspect'} if claim['payload'].get('aspect') is not None else set()
    if claim.get('quotation_withheld'):return fields
    if claim['payload'].get('intensity') is not None:fields.add('intensity')
    if not claim.get('reason_gaps'):fields.add('quotation')
    return fields


def _without_entity_names(query, entities, aliases):
    """A person's name alone must never supply an event/action match."""
    text = _normal(query)
    forms = {e["name"] for e in entities}
    forms.update(a["alias"] for a in aliases if a.get("confirmed"))
    spans = [span for form in forms for span in _mention_spans(text, form)]
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return re.sub(r"[\W_]+", "", "".join(chars))


def _action_anchor(query_without_names, action):
    """Conservative ordered lexical evidence, not a semantic-event classifier.

    A complete action phrase or >=3 ordered content characters covering 75%
    of the action can route a correction. This tolerates e.g. a pronoun inserted
    between a verb and its object. Long/underspecified actions fail closed.
    """
    action = re.sub(r"[\W_]+", "", _normal(action))
    if not 2 <= len(action) <= 128 or len(query_without_names) > 4096:
        return False
    if action in query_without_names:
        return True
    previous = [0] * (len(action) + 1)
    for character in query_without_names:
        current = [0]
        for index, wanted in enumerate(action, 1):
            current.append(previous[index - 1] + 1 if character == wanted
                           else max(current[-1], previous[index]))
        previous = current
    return previous[-1] >= 3 and previous[-1] / len(action) >= 0.75


def _correction_routes(store, scope_id, query, resolved, entities, aliases, eligible,
                       *, domains, include_archived, proactive):
    """Use old identity fields only as a private routing index to new evidence.

    Every hop must be an explicit bidirectional correction, never a change.
    Old text/quotes never leave this helper. Valid-time truth comes solely from
    the eligible destination; an old date may itself have been corrected.
    """
    if not resolved or not callable(getattr(store, "list_claims", None)):
        return {}
    records = {c["id"]: c for c in store.list_claims(scope_id) if c.get("scope_id") == scope_id}
    query_action = _without_entity_names(query, entities, aliases)
    if not query_action:
        return {}
    visible, action_matches = {}, {}

    def anchor_visible(claim):
        if claim["id"] in visible:
            return visible[claim["id"]]
        allowed = (claim.get("status") == "retracted" and claim.get("kind") in {'event','fact','stance'}
                   and claim.get("domain") in domains and claim.get("basis") in {"direct", "reported"}
                   and (include_archived or not claim.get("archived"))
                   and (not proactive or not claim.get("no_proactive")))
        for dependency in claim.get("dependencies", []):
            parent = eligible.get(dependency["claim_id"])
            if parent is None or parent["version"] != dependency["version"]:
                allowed = False
        if allowed:
            allowed = bool(claim.get("source_refs"))
            for ref in claim.get("source_refs", []):
                source = store.get_source(scope_id, ref["source_id"])
                if (source is None or source.get("scope_id", scope_id) != scope_id
                        or source.get("status") == "deleted" or "text" not in source):
                    allowed = False
                    break
        visible[claim["id"]] = allowed
        return allowed

    routes = {}
    # Generic value navigation is deliberately narrower than semantic search:
    # a literal old value + same person/slot/time + explicit correction chain.
    # The retracted value is never returned as current answer material.
    for anchor in records.values():
        keys={'fact':('subject_id','predicate'),'stance':('holder_id','target_id','aspect')}.get(anchor.get('kind'))
        if not keys or not anchor_visible(anchor):continue
        payload=anchor['payload']
        if not any(payload.get(k) in resolved for k in keys if k.endswith('_id')):continue
        slot=payload.get('predicate' if anchor['kind']=='fact' else 'aspect','')
        if not isinstance(slot,str) or not _action_anchor(query_action,slot):continue
        fields=('object',) if anchor['kind']=='fact' else ('polarity','strength','quotation')
        values=[payload[k] for k in fields if isinstance(payload.get(k),str) and len(payload[k])>=2]
        if not any(_normal(v) in _normal(query_action) for v in values):continue
        node=anchor;chain=[];visited=set()
        while node['id'] not in visited and anchor_visible(node):
            visited.add(node['id']);chain.append(dict(claim_id=node['id'],version=node['version']))
            successor=records.get(node.get('superseded_by'))
            if (not successor or successor.get('kind')!=anchor['kind']
                or successor.get('revises')!={'claim_id':node['id'],'mode':'correction'}
                or any(successor['payload'].get(k)!=payload.get(k) for k in keys)
                or any(successor.get(k)!=anchor.get(k) for k in ('valid_from','valid_until'))):break
            target=eligible.get(successor['id'])
            if target:
                if any(target['payload'].get(k)!=v for k,v in payload.items() if k not in keys):
                    routes.setdefault(target['id'],[]).append(dict(from_claim_id=anchor['id'],from_claim_version=anchor['version'],
                        to_claim_id=target['id'],to_claim_version=target['version'],changed_roles=[],chain=chain))
                break
            node=successor
    for anchor in records.values():
        if anchor.get('kind')!='event':continue
        payload = anchor.get("payload", {})
        roles = [role for role in ("actor_id", "patient_id") if payload.get(role) in resolved]
        if not roles or not anchor_visible(anchor):
            continue
        action = _normal(payload["action"])
        if action not in action_matches:
            action_matches[action] = _action_anchor(query_action, action)
        if not action_matches[action]:
            continue
        node, chain, visited = anchor, [], set()
        while node["id"] not in visited and anchor_visible(node):
            visited.add(node["id"])
            chain.append({"claim_id": node["id"], "version": node["version"]})
            successor = records.get(node.get("superseded_by"))
            if (successor is None or successor.get("kind") != "event"
                    or successor.get("revises") != {"claim_id": node["id"], "mode": "correction"}
                    or _normal(successor["payload"]["action"]) != action):
                break
            target = eligible.get(successor["id"])
            if target is not None:
                changed = [role for role in roles if payload[role] != target["payload"].get(role)]
                if changed:
                    routes.setdefault(target["id"], []).append({
                        "from_claim_id": anchor["id"], "from_claim_version": anchor["version"],
                        "to_claim_id": target["id"], "to_claim_version": target["version"],
                        "changed_roles": changed, "chain": chain,
                    })
                break
            node = successor
    return routes


def _read(store, scope_id, query, revision, *, entity_id, context_entity_id, as_of,
          domains, include_archived, proactive, query_vector, model_id, limit, moment, identity_probe,
          claim_ids=None,person_equivalence=False,defer_identity=False,local_candidates=False,_claim_filter=None):
    # Hard admission precedes identity resolution, lexical scoring and embedding reads.
    from .eligibility_cache import readonly

    # 改用按需资格视图；候选出来后只对候选（及它们查到的原因/对立/兄弟卡）跑原公式。
    # 认人窗口、as_of、非本地候选照旧整池。_claim_filter 是内部的 claim_ids（quiet 用）。
    pool_view=None
    if local_candidates and as_of is None and not identity_probe and hasattr(store,'_db'):
        from . import admission
        pool_view=admission.view(store,scope_id,proactive=proactive,domains=domains,include_archived=include_archived)
    if pool_view is None:
        claims = readonly(store,scope_id,as_of=as_of,domains=domains,
                          include_archived=include_archived,proactive=proactive)
        claims = [c for c in claims if _eligible(c, scope_id, moment, as_of is not None,
                                               domains, include_archived, proactive)]
        admitted_pool={c['id']:c for c in claims}
        claims=[c for c in claims if (claim_ids is None or c['id'] in claim_ids)
                and (_claim_filter is None or _claim_filter(c['id']))]
    else:
        admitted_pool=pool_view.where(lambda c:_eligible(c, scope_id, moment, False,
                                                         domains, include_archived, proactive))
        claims=None
    entity_view=store.list_entities(scope_id,include_quiet=not proactive,as_of=as_of) if hasattr(store,'_db') else store.list_entities(scope_id)
    entities = [e for e in entity_view if e.get("scope_id", scope_id) == scope_id]
    aliases = eligible_aliases(store, scope_id, domains=domains,include_quiet=not proactive,as_of=as_of)
    resolved, ambiguous, diagnostics = _resolve(_normal(query), entities, aliases,
                                               entity_id, context_entity_id)
    if person_equivalence and as_of is None and hasattr(store,'_db'):
        from . import person_links
        links,blocked_people=person_links.view(store,scope_id,resolved)
        resolved=person_links.expand(links,resolved)
        diagnostics['person_link_versions']=person_links.receipts(links)
        diagnostics['person_link_blocked_people']=blocked_people
    candidate_ids=None
    if local_candidates and as_of is None and not identity_probe and hasattr(store,'_db'):
        from . import local_lookup
        candidate_ids=local_lookup.claim_ids(store,scope_id,query,vector=query_vector,model_id=model_id,entity_ids=resolved)
        if candidate_ids is not None and pool_view is not None:
            claims=[c for c in admitted_pool.within(candidate_ids).values()
                    if (claim_ids is None or c['id'] in claim_ids) and (_claim_filter is None or _claim_filter(c['id']))]
            diagnostics['coverage_scope']='checked_local_candidates_not_entire_memory'
        elif candidate_ids is not None:
            claims=[c for c in claims if c['id'] in candidate_ids]
            diagnostics['coverage_scope']='checked_local_candidates_not_entire_memory'
    if claims is None:
        # No local candidate set: the original whole pool (counted).
        claims=[c for c in admitted_pool.full().values() if (claim_ids is None or c['id'] in claim_ids)
                and (_claim_filter is None or _claim_filter(c['id']))]
    diagnostics.update({"evidence_only": True, "fully_answered": None,
                        "score_is_truth_probability": False, "eligible_count": len(claims)})
    packet = _packet(scope_id, query, revision, "no_match", diagnostics)
    packet["identity_probe"]["requested"] = identity_probe
    packet["entity_candidates"] = sorted(resolved | set(ambiguous))
    packet["resolved_mentions"] = deepcopy(diagnostics.get("resolved_mentions", []))
    packet["unresolved_mentions"] = deepcopy(diagnostics.get("unresolved_mentions", []))
    packet["identity_evidence"] = matched_alias_evidence(aliases, entities, diagnostics.get("matched_mentions", []))
    diagnostics["matched_confirmed_aliases"] = sorted({entry["alias"] for entry in packet["identity_evidence"]})
    if ambiguous and ((not identity_probe and not defer_identity) or diagnostics.get("unconfirmed_mentions")):
        packet["status"] = "ambiguous"
        if identity_probe:
            packet["identity_probe"]["blocked"] = "unconfirmed_alias"
        return packet

    if ambiguous and defer_identity:diagnostics["identity_deferred"]=True

    sources_by_claim = {}
    from . import causal_links
    claim_pool=admitted_pool
    # This catalogue is consumed only by the quotation loop below. An empty
    # candidate list still traverses identity/correction navigation, but has no
    # quoted source whose restrictions need projection.
    restricted=causal_links.source_restrictions(store,scope_id,claim_pool) if claims and callable(getattr(store,'list_claims',None)) else []
    from .source_views import restriction_index
    restriction_inputs=restriction_index(restricted)
    eligible = {}
    unavailable = []
    for claim in claims:
        sources = _claim_sources(store, scope_id, claim,restricted=restricted,eligible=claim_pool,
            _restriction_index=restriction_inputs)
        if sources:
            eligible[claim["id"]] = claim
            sources_by_claim[claim["id"]] = sources
        else:
            unavailable.append(claim["id"])
    if unavailable:
        diagnostics["unavailable_source_claim_ids"] = unavailable
    if identity_probe:
        complete = len(eligible) <= _IDENTITY_WINDOW_LIMIT
        packet["identity_window_complete"] = complete
        packet["identity_probe"].update(complete=complete, eligible_count=len(eligible))

    routes = _correction_routes(store, scope_id, query, resolved, entities, aliases, eligible,
                                domains=domains, include_archived=include_archived, proactive=proactive)
    if routes:
        diagnostics["correction_routes"] = [route for target in sorted(routes) for route in routes[target]]
        diagnostics["context_requires_clarification"] = True
    if len(routes) > 1:
        packet["status"] = "ambiguous"
        diagnostics["reason"] = "ambiguous_event"
        if not identity_probe:
            return packet

    index_views=None
    if query_vector is not None and hasattr(store,'_db'):
        from .semantic_index import claim_views
        index_views=claim_views(store,scope_id,claims=claim_pool if pool_view is not None else list(claim_pool.values()),
            _candidate_ids=set(eligible) if candidate_ids is not None else None)
    query_tokens = _tokens(query)
    matches = {}
    channel_scores = {"lexical": {}, "vector": {}, "entity": {}}
    from . import retrieval_bridges
    bridge_scores=retrieval_bridges.matches(store,scope_id,query,eligible,proactive=proactive) if hasattr(store,'_db') else {}
    channel_scores['bridge']=bridge_scores
    skipped_vectors = []
    # ponytail: linear scan for the isolated prototype; indexed candidates if scale warrants it.
    for claim_id, claim in eligible.items():
        entity_match = bool(resolved & _claim_entities(claim))
        source_match = bool(resolved & {source.get("speaker_id") for source in sources_by_claim[claim_id]})
        # A name in a question is a retrieval cue, not proof of responsibility.
        # Lexical/semantic lanes must still see other admitted people, otherwise
        # a false premise filters out the evidence that could correct it.
        matched_by, score = [], 0.0
        if claim_id in bridge_scores:
            matched_by.append('bridge');score+=bridge_scores[claim_id]
        if claim_id in routes:
            matched_by.append("correction_route")
            score += 2.0
        if entity_match:
            matched_by.append("entity")
            score += 2.0
        if source_match:
            matched_by.append("source_entity")
            if not entity_match:
                score += 2.0
        if entity_match or source_match:
            channel_scores["entity"][claim_id] = 1.0
        p = claim["payload"]
        text = claim["assertion"] + " " + " ".join(str(p[k]) for k in ("action", "aspect", "predicate", "object", "content") if k in p)
        overlap = query_tokens & _tokens(text)
        if overlap:
            matched_by.append("lexical")
            score += len(overlap) / len(query_tokens)
            channel_scores["lexical"][claim_id] = len(overlap) / len(query_tokens)
        if query_vector is not None:
            if index_views is not None:
                from .semantic_index import claim_embedding
                embedding=claim_embedding(store,scope_id,index_views[claim_id],model_id) if claim_id in index_views else None
            else:embedding = store.get_embedding(scope_id, claim_id, model_id)
            if embedding is not None:
                try:
                    vector = _vector(embedding["vector"])
                    valid = (embedding["model_id"] == model_id
                             and embedding.get("claim_version", embedding.get("version")) == claim["version"]
                             and len(vector) == len(query_vector))
                except (ValueError, KeyError, TypeError):
                    valid = False
                if not valid:
                    skipped_vectors.append(claim_id)
                else:
                    similarity = max(-1.0, min(1.0, sum(a * b for a, b in zip(query_vector, vector))))
                    if similarity > 0:
                        matched_by.append("vector")
                        score += similarity
                        channel_scores["vector"][claim_id] = similarity
        if matched_by:
            matches[claim_id] = (score, matched_by)
    if skipped_vectors:
        diagnostics["incompatible_embedding_claim_ids"] = skipped_vectors

    # Reserve opportunities for each recall lane instead of allowing a large
    # bundle of same-person facts to consume the entire budget. This only finds
    # candidates; the evidence reviewer must still check the specific event.
    lanes = [sorted(scores, key=lambda cid: (-scores[cid], -matches[cid][0], cid))
             for scores in channel_scores.values()]
    ranked = sorted(routes)
    seen = set(ranked)
    for offset in range(max((len(lane) for lane in lanes), default=0)):
        for lane in lanes:
            if offset < len(lane) and lane[offset] not in seen:
                ranked.append(lane[offset])
                seen.add(lane[offset])
    selected = sorted(eligible)[:_IDENTITY_WINDOW_LIMIT] if identity_probe else ranked[:limit]
    diagnostics["ranking"] = "eligible_identity_window" if identity_probe else "correction_then_interleaved_lexical_vector_entity_bridge"
    relevant = set(selected)
    if not identity_probe:
        for claim_id in selected:
            relevant.update(causal_links.original_ids(store,scope_id,eligible[claim_id]))

    # An incomplete probe is never grounds for unique identity. Keep its entire
    # evidence projection bounded, including conflict peers and linked reasons.
    conflicts = build_conflict_groups((eligible[cid] for cid in selected) if identity_probe else eligible.values(), relevant)
    if not identity_probe:
        for group in conflicts:
            for claim_id in group["peer_claim_ids"]:
                if claim_id not in selected:
                    selected.append(claim_id)
    if conflicts:
        # Preserve the previous diagnostic shape for existing evidence readers.
        diagnostics["conflict_groups"] = [group["peer_claim_ids"] for group in conflicts]
        diagnostics["limit_exceeded_to_preserve_conflict"] = len(selected) > limit

    for claim_id in selected:
        claim = eligible[claim_id]
        from . import causal_links,identity_scope
        links=causal_links.view(store,scope_id,claim,eligible,as_of=as_of,proactive=proactive) if causal_links.slots(claim) and hasattr(store,'_db') else []
        reasons, missing = [], []
        for reason_id in dict.fromkeys(causal_links.original_ids(store,scope_id,claim)+[r['reason_id'] for r in links]):
            if reason_id in eligible and (not identity_probe or reason_id in relevant):
                reason = deepcopy(_display_claim(eligible[reason_id],store=store,scope=scope_id,eligible=claim_pool,sources=sources_by_claim[reason_id]))
                reason["sources"] = sources_by_claim[reason_id]
                reason['identity_material']=identity_scope.claim_material(store,scope_id,[eligible[reason_id]],include_quiet=not proactive)
                if reason['kind']=='stance' or causal_links.slots(eligible[reason_id]):
                    reason['reason_view_fingerprint']=causal_links.view_fingerprint(store,scope_id,eligible[reason_id],eligible,
                        qualifier_fields=_display_fields(reason))
                reasons.append(reason)
            else:
                missing.append(reason_id)
        score, channels = matches.get(claim_id, (0.0, ["conflict_peer"]))
        displayed=deepcopy(_display_claim(claim,links,store=store,scope=scope_id,eligible=claim_pool,sources=sources_by_claim[claim_id]))
        packet["items"].append({"claim": displayed, "score": round(score, 8),
                                'identity_material':identity_scope.claim_material(store,scope_id,[claim]+[eligible[r['id']] for r in reasons],include_quiet=not proactive),
                                "matched_by": channels, "sources": sources_by_claim[claim_id],
                                "reasons": reasons, "missing_reason_ids": missing,
                                **({'reason_links':links,'reason_view_fingerprint':causal_links.view_fingerprint(store,scope_id,claim,eligible,links,
                                    qualifier_fields=_display_fields(displayed))}
                                   if causal_links.slots(claim) or claim['kind']=='stance' else {})})
    affected = set()
    for group in conflicts:
        peers = set(group["peer_claim_ids"])
        group["affected_item_ids"] = sorted(item["claim"]["id"] for item in packet["items"]
            if item["claim"]["id"] in peers or any(reason["id"] in peers for reason in item["reasons"]))
        affected.update(group["affected_item_ids"])
    packet["conflict_groups"] = conflicts
    # Excludes an item whose expanded reasons conflict too. Its independently
    # sourced primary claim can still be used after a controller removes those
    # reasons: peer_claim_ids distinguishes primary conflict from reason-only.
    packet["non_conflicting_claim_ids"] = [item["claim"]["id"] for item in packet["items"]
                                          if item["claim"]["id"] not in affected]
    packet["status"] = "ambiguous" if ambiguous or len(routes) > 1 else "conflict" if conflicts else "ok" if packet["items"] else "no_match"
    return packet


def retrieve(store, scope_id, query, *, entity_id=None, context_entity_id=None,
             as_of=None, domains=("reality",), include_archived=False, proactive=False,
             query_vector=None, model_id=None, limit=6, identity_probe=False, claim_ids=None,person_equivalence=False,defer_identity=False,local_candidates=False,
             _claim_filter=None):
    """Return a revision-bound evidence packet, never a free-form answer.

    defer_identity is an internal candidate-navigation option. It retains the
    ambiguous status and ranks conditional items; no role is thereby confirmed.
    Backend I/O failures return backend_error; invalid inputs still raise.
    A changing scope is retried once, with no mixed-version items returned.
    identity_probe is an internal host request for a bounded admission window,
    not identity confirmation. Ambiguous names remain ambiguous; incompleteness
    forbids unique resolution. It does not admit unconfirmed aliases or new scopes.
    """
    if not isinstance(scope_id, str) or not scope_id or not isinstance(query, str):
        raise ValueError("scope_id must be nonempty and query must be a string")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if not isinstance(include_archived, bool) or not isinstance(proactive, bool):
        raise ValueError("policy flags must be booleans")
    if type(identity_probe) is not bool:
        raise ValueError("identity_probe must be boolean")
    if type(defer_identity) is not bool:raise ValueError('defer_identity must be boolean')
    if type(person_equivalence) is not bool:raise ValueError('person_equivalence must be boolean')
    if type(local_candidates) is not bool:raise ValueError('local_candidates must be boolean')
    if claim_ids is not None:
        if not isinstance(claim_ids,(list,tuple,set,frozenset)) or any(not isinstance(cid,str) or not cid for cid in claim_ids):
            raise ValueError('claim_ids must be a narrowing collection of identifiers')
        claim_ids=frozenset(claim_ids)
    if isinstance(domains, str):
        raise ValueError("domains must be a sequence of domain names")
    domains = tuple(domains)
    if any(domain not in _DOMAINS for domain in domains):
        raise ValueError("unknown domain")
    if (query_vector is None) != (model_id is None):
        raise ValueError("query_vector and model_id must be provided together")
    if model_id is not None and (not isinstance(model_id, str) or not model_id):
        raise ValueError("model_id must be a nonempty string")
    vector = _vector(query_vector) if query_vector is not None else None
    moment = _time(as_of) if as_of is not None else datetime.now(timezone.utc)
    revision = None
    for attempt in range(2):
        try:
            revision = store.revision(scope_id)
            packet = _read(store, scope_id, query, revision, entity_id=entity_id,
                           context_entity_id=context_entity_id, as_of=as_of, domains=domains,
                           include_archived=include_archived, proactive=proactive,
                           query_vector=vector, model_id=model_id, limit=limit, moment=moment, identity_probe=identity_probe,
                           claim_ids=claim_ids,person_equivalence=person_equivalence,defer_identity=defer_identity,local_candidates=local_candidates,
                           _claim_filter=_claim_filter)
            after = store.revision(scope_id)
        except (sqlite3.Error, OSError) as error:
            return _packet(scope_id, query, revision, "backend_error",
                           {"reason": "storage_failure", "error_type": type(error).__name__,
                            "attempts": attempt + 1, "evidence_only": True})
        if after == revision:
            packet["diagnostics"]["attempts"] = attempt + 1
            return packet
    return _packet(scope_id, query, after, "backend_error",
                   {"reason": "stale_snapshot", "attempts": 2, "evidence_only": True})


_MONTH_NUMBER = r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})"
_CALENDAR = re.compile(
    r"(?P<iso>\d{4}-\d{2}(?:-\d{2})?)|"
    r"(?:(?P<year>\d{4})年)?(?P<month>" + _MONTH_NUMBER + r")月"
    r"(?:(?P<day>" + _MONTH_NUMBER + r")(?:日|号))?|(?P<year_only>\d{4})年")
_CURRENT_TIME = re.compile(r"现在|如今|目前|当前|此刻|今天|现在的")
_PAST_TIME = re.compile(r"以前|过去|从前|原来|早先|当时|曾经|最初")
_PERIOD_SUFFIXES = {"", "以前", "之前", "前", "以后", "之后", "后", "起", "至今", "到现在", "至现在"}
_TIME_TAILS = ("那一段时间", "那段时间", "那一天", "的时候", "那一段", "这一段", "那时候", "那会儿", "那天", "当天", "当时", "期间")


def _date_suffix(suffix, day):
    if suffix in _PERIOD_SUFFIXES:
        return suffix
    for tail in _TIME_TAILS:
        if suffix.endswith(tail):
            # A month plus 'that day' still lacks a day; never invent one.
            if tail in {"那天", "那一天", "当天"} and day is None:
                return None
            boundary = suffix[:-len(tail)].removesuffix("的").strip()
            if boundary in _PERIOD_SUFFIXES:
                return boundary
    return None


def _standalone_time_focus(text):
    """Compatibility for old plans whose entire focus is a time condition.

    A date embedded in an event/aspect is not automatically the time at which
    the user held an attitude. New plans should provide an explicit time_ref.
    """
    text = text.strip(" ，。！？?：:")
    if _CURRENT_TIME.fullmatch(text) or _PAST_TIME.fullmatch(text):
        return True
    match = _CALENDAR.match(text)
    if not match:
        return False
    try:
        return _date_suffix(text[match.end():], _calendar_fields(match)[2]) is not None
    except (KeyError, ValueError):
        return False


def _calendar_number(text):
    if text.isdigit():
        return int(text)
    digits = {c: i for i, c in enumerate("零一二三四五六七八九")}
    if "十" in text:
        tens, units = text.split("十")
        return 10 * (digits[tens] if tens else 1) + (digits[units] if units else 0)
    return digits[text]


def _calendar_fields(match):
    if match.group("iso"):
        numbers = [int(x) for x in match.group("iso").split("-")]
        return numbers[0], numbers[1], numbers[2] if len(numbers) == 3 else None
    if match.group("year_only"):
        return int(match.group("year_only")), None, None
    return (int(match.group("year")) if match.group("year") else None,
            _calendar_number(match.group("month")),
            _calendar_number(match.group("day")) if match.group("day") else None)


def _stance_period_request(text, question, now, *, calendar_zone=timezone.utc):
    """Resolve query wording, never a model-authored timestamp or source date.

    A year may be shared by multiple periods explicitly asked in one question.
    Records never supply a missing year: a nearby person's/aspect's interval
    cannot establish which year the user intended.
    """
    matches = list(_CALENDAR.finditer(text))
    if len(matches) > 1:
        return {"mode": "unresolved", "reason": "multiple_periods_in_one_part"}
    if matches:
        if _CURRENT_TIME.search(text) and not re.search(r"至今|到现在|至现在", text):
            return {"mode": "unresolved", "reason": "multiple_periods_in_one_part"}
        prefix, suffix = text[:matches[0].start()].strip(), text[matches[0].end():].strip()
        try:
            year, month, day = _calendar_fields(matches[0])
        except (KeyError, ValueError):
            return {"mode": "unresolved", "reason": "invalid_query_calendar"}
        suffix = _date_suffix(suffix, day)
        if prefix not in {"", "在", "从", "自", "于"} or suffix is None:
            return {"mode": "unresolved", "reason": "unsupported_time_anchor"}
        resolution = "query_calendar"
        if year is None:
            years = {int(m.group("year") or m.group("year_only") or m.group("iso")[:4])
                     for m in _CALENDAR.finditer(question)
                     if m.group("year") or m.group("year_only") or m.group("iso")}
            if len(years) != 1:
                return {"mode": "unresolved", "reason": "year_not_unique"}
            year = next(iter(years))
        try:
            from .store import _calendar_date, _instant
            zone_name=getattr(calendar_zone,'key',str(calendar_zone))
            start_day = datetime(year, month or 1, day or 1).date()
            if day is not None:
                end_day = start_day + timedelta(days=1)
            elif month is not None:
                end_day = datetime(year + (month == 12), month % 12 + 1, 1).date()
            else:
                end_day = datetime(year + 1, 1, 1).date()
            start=_instant(_calendar_date(start_day.isoformat(),zone_name)).astimezone(calendar_zone)
            end=_instant(_calendar_date(end_day.isoformat(),zone_name)).astimezone(calendar_zone)
        except (ValueError, OverflowError):
            return {"mode": "unresolved", "reason": "invalid_query_calendar"}
        if re.search(r"以前|之前|前", suffix):
            start, end = None, start
        elif re.search(r"以后|之后|后|起|至今|到现在|至现在", suffix):
            end = now + timedelta(microseconds=1)
        end = min(end, now + timedelta(microseconds=1))
        if start is not None and start >= end:
            return {"mode": "unresolved", "reason": "future_or_empty_period"}
        return {"mode": "historical", "start": start.isoformat() if start else None,
                "end": end.isoformat(), "resolution": resolution}
    if _CURRENT_TIME.search(text):
        return {"mode": "current"}
    if _PAST_TIME.search(text):
        return {"mode": "historical", "start": None, "end": now.isoformat(),
                "resolution": "recorded_previous_states", "previous_only": True}
    return {"mode": "unresolved", "reason": "unsupported_time_anchor"}


def _latest_record_groups(claims, recorded_at):
    """Compare recording order only within a canonical topic or reviewed change.

    No semantic aspect merging, current-feeling inference or conflict resolution.
    Equal source timestamps retain every tied record.
    """
    by_id = {c["id"]: c for c in claims}
    parents = {cid: cid for cid in by_id}
    def root(cid):
        while parents[cid] != cid:
            cid = parents[cid]
        return cid
    def join(a, b):
        parents[root(a)] = root(b)
    slots = {}
    for claim in claims:
        p = claim["payload"]
        key = (p["holder_id"], p["target_id"], p.get("aspect") or "", claim["domain"], claim["basis"])
        if key in slots:
            join(claim["id"], slots[key])
        slots[key] = claim["id"]
        edge = claim.get("revises")
        old = by_id.get(edge.get("claim_id")) if isinstance(edge, dict) and isinstance(edge.get("claim_id"), str) else None
        if (old and edge.get("mode") == "change" and old["status"] == "superseded"
                and old.get("superseded_by") == claim["id"]
                and old.get("valid_until") is not None
                and old["valid_until"] == claim.get("valid_from")):
            previous = old["payload"]
            if (p["holder_id"], p["target_id"], claim["domain"], claim["basis"]) == (
                    previous["holder_id"], previous["target_id"], old["domain"], old["basis"]):
                join(claim["id"], old["id"])
    groups = {}
    for cid in by_id:
        groups.setdefault(root(cid), []).append(cid)
    result = []
    for ids in groups.values():
        newest = max(_time(recorded_at[cid]) for cid in ids)
        result.append({"claim_ids": sorted(ids), "latest_ids": sorted(
            cid for cid in ids if _time(recorded_at[cid]) == newest)})
    return result


def retrieve_stance_periods(store, scope_id, question, parts, packet, *, as_of=None,
                           domains=("reality",), include_archived=False, proactive=False,
                           participants=None, generic_periods=False, calendar_zone=timezone.utc):
    """Enrich stance parts with separate, host-checked time views.

    This is a bounded read of existing reviewed records, not an inferred
    timeline. Only eligible_claims(as_of=...) can admit a historical record.
    A superseded record must have an actual change edge; correction/deletion
    never become history. Caller retains the same scope revision through use.
    """
    family = {"stance", "stance_reason", "intensity"}
    has_latest = any(p.get("time_mode") == "latest_recorded" for p in parts)
    if as_of is not None and not has_latest:
        return parts  # An explicit host view cannot be widened by question text.
    requested = []
    for part in parts:
        ref = part.get("time_ref")
        if ref is None and part["relation"] in family:
            focus = part["focus"]
            if _standalone_time_focus(focus):
                ref = focus
        requested.append(ref if generic_periods or part["relation"] in family or part.get("time_mode") == "latest_recorded" else None)
    if not any(requested):
        return parts
    store.assert_revision(scope_id, packet["snapshot_revision"])
    now = datetime.now(timezone.utc)
    records = [c for c in store.list_claims(scope_id) if c.get("scope_id") == scope_id]
    changes = {c["revises"]["claim_id"] for c in records
               if isinstance(c.get("revises"), dict) and c["revises"].get("mode") == "change"
               and isinstance(c["revises"].get("claim_id"), str)}
    people = set(packet.get("entity_candidates", []))
    slots = {_slot(i["claim"]) for i in packet["items"] if i["claim"]["kind"] == "stance"} - {None}
    tokens = _tokens(question)
    def matches_query(c):
        return (c["id"] in {i["claim"]["id"] for i in packet["items"]}
                or people & _claim_entities(c) or _slot(c) in slots
                or tokens & _tokens(c["assertion"] + " " + json.dumps(c["payload"], ensure_ascii=False)))
    candidates = [c for c in records if (generic_periods or has_latest or c.get("kind") == "stance")
                  and c.get("status") in {"published", "superseded"}
                  and (c["status"] != "superseded" or c["id"] in changes)
                  and c.get("domain") in domains and c.get("basis") in {"direct", "reported"}
                  and c.get("valid_from")
                  and (include_archived or not c.get("archived"))
                  and (not proactive or not c.get("no_proactive"))
                  and matches_query(c)]
    eligible_cache = {}
    def eligible_at(point):
        sample = point.isoformat() if point is not None else None
        if sample not in eligible_cache:
            eligible_cache[sample] = {c["id"]: c for c in store.eligible_claims(
                scope_id, as_of=sample, domains=domains, include_archived=include_archived,
                proactive=proactive) if _eligible(c, scope_id, point or now, point is not None, domains,
                                                 include_archived, proactive)
                and (c["status"] != "superseded" or c["id"] in changes)}
        return eligible_cache[sample]
    by_id = {c["id"]: c for c in records}
    def first_possible_point(claim, seen=frozenset()):
        # This only chooses a point to ask the authoritative eligibility gate.
        # It never grants permission itself. A dependency may begin later than
        # its child; neither its recording date nor an unknown start fills it.
        if claim["id"] in seen or not claim.get("valid_from"):
            return None
        point = _time(claim["valid_from"])
        for dep in claim.get("dependencies", []):
            parent = by_id.get(dep["claim_id"])
            start = first_possible_point(parent, seen | {claim["id"]}) if parent else None
            if start is None:
                return None
            point = max(point, start)
        return point
    from .historical_corrections import sample_points
    starts, admitted = {}, []
    for claim in candidates if as_of is None else []:
        point = first_possible_point(claim)
        if point is not None:
            point=next((p for p in sample_points(claim,point,now,by_id)
                if p<=now and claim['id'] in eligible_at(p)),None)
        if point is not None and _claim_sources(store, scope_id, claim,eligible=eligible_at(point)):
            starts[claim["id"]] = point
            admitted.append(claim)
            if len(admitted) > _IDENTITY_WINDOW_LIMIT:
                break  # Explicit incomplete view; never silently drop the tail.
    # Policy-blocked records must not even supply a year, count, or ambiguity
    # signal. Past qualification uses their actual effective time, not now.
    candidates = admitted
    base_ids = {i["claim"]["id"] for i in packet["items"]}
    base_ids.update(r["id"] for i in packet["items"] for r in i["reasons"])
    items = {i["claim"]["id"]: deepcopy(i) for i in packet["items"]}
    base_items=deepcopy(items)
    base_groups = deepcopy(packet.get("conflict_groups", []))
    all_groups, views = [], []
    latest_pool = None
    if has_latest:
        fixed_point = _time(as_of) if as_of is not None else None
        fixed_sample = fixed_point.isoformat() if fixed_point is not None else None
        latest_pool = {c["id"]: (c, fixed_sample) for c in eligible_at(fixed_point).values()
            if matches_query(c) and _claim_sources(store, scope_id, c)}
        for claim in candidates:
            latest_pool.setdefault(claim["id"], (claim, starts[claim["id"]].isoformat()))
    def make_item(live,eligible,matched_by):
        from . import causal_links,identity_scope
        sources = _claim_sources(store, scope_id, live,eligible=eligible)
        if not sources:
            return None
        reasons, missing = [], []
        for rid in dict.fromkeys(causal_links.original_ids(store,scope_id,live)):
            refs = _claim_sources(store, scope_id, eligible[rid],eligible=eligible) if rid in eligible else None
            if refs:
                reasons.append({**deepcopy(_display_claim(eligible[rid],store=store,scope=scope_id,eligible=eligible,sources=refs)), "sources": refs})
            else:
                missing.append(rid)
        entry = {"claim": deepcopy(_display_claim(live,store=store,scope=scope_id,eligible=eligible,sources=sources)), "sources": sources, "reasons": reasons,
                 'identity_material':identity_scope.claim_material(store,scope_id,[live]+[eligible[r['id']] for r in reasons],include_quiet=not proactive),
                 "missing_reason_ids": missing, "score": 0.0, "matched_by": [matched_by]}
        return entry
    def add_item(live, eligible, ids, matched_by):
        entry=make_item(live,eligible,matched_by)
        if entry is None:return False
        reasons=entry['reasons'];ids.update(r['id'] for r in reasons)
        if live["id"] in items:
            known = {r["id"] for r in items[live["id"]]["reasons"]}
            items[live["id"]]["reasons"].extend(r for r in reasons if r["id"] not in known)
        else:
            items[live["id"]] = entry
        ids.add(live["id"])
        return True
    answer_parts = []
    for index, (part, ref) in enumerate(zip(parts, requested)):
        part = deepcopy(part)
        holder = part.get("asked_holder")
        holder_id = (participants or {}).get(holder) if holder in {"user", "assistant"} else holder
        part_candidates = [c for c in candidates if (part['relation'] not in family or c["kind"] == "stance")
                           and (holder_id is None or c["payload"].get("holder_id") == holder_id)]
        spec = ({"mode": "latest_recorded", "resolution": "qualified_source_record_order"}
                if part.get("time_mode") == "latest_recorded" else
                _stance_period_request(ref, question, now,calendar_zone=calendar_zone) if ref else {"mode": "current"})
        if as_of is not None and spec["mode"] != "latest_recorded":
            spec = {"mode": "current", "resolution": "explicit_host_as_of"}
        if spec["mode"] == "latest_recorded" and _CALENDAR.search(ref):
            # A calendar-bounded "latest" is not the globally newest source.
            # Keep the unsatisfied constraint visible rather than dropping it.
            spec = {"mode": "unresolved", "reason": "combined_record_time_constraint"}
        if len(candidates) > _IDENTITY_WINDOW_LIMIT and spec["mode"] != "current":
            spec = {"mode": "unresolved", "reason": "historical_window_incomplete"}
        view = {**spec, "time_ref": ref, "part_index": index, "samples": []}
        ids = set()
        relevant_by_sample = {}
        if spec["mode"] == "current":
            ids = set(base_ids)
            view["samples"] = [as_of]
            all_groups.extend({**deepcopy(g), "part_indices": [index]} for g in base_groups)
        elif spec["mode"] in {"historical", "latest_recorded"}:
            if spec["mode"] == "latest_recorded":
                pool = {cid: entry for cid, entry in latest_pool.items()
                        if (part["relation"] not in family or entry[0]["kind"] == "stance")
                        and (holder_id is None or entry[0]["payload"].get("holder_id") == holder_id)}
                if len(pool) > _IDENTITY_WINDOW_LIMIT:
                    view.update(mode="unresolved", reason="historical_window_incomplete")
                    pool = {}
                recorded = {cid: max((s["occurred_at"] for s in _claim_sources(store, scope_id, entry[0])), key=_time)
                            for cid, entry in pool.items()}
                # Do not discard an older record before semantic review has
                # applied the question's content constraints (e.g. eyewitness,
                # explicit observation date). Source order is applied later.
                order_groups = _latest_record_groups([entry[0] for entry in pool.values()
                                                      if entry[0]["kind"] == "stance"], recorded)
                view.update(recorded_at=recorded, record_order_groups=order_groups,
                            record_pool_candidate_ids=sorted(pool), order_applied=False)
                for cid, (live, sample) in pool.items():
                    if add_item(live, eligible_cache[sample], ids, "record_order_candidate"):
                        relevant_by_sample.setdefault(sample, set()).add(cid)
                period_claims = []
            else:
                period_claims = part_candidates
            start = _time(spec["start"]) if spec.get("start") else None
            end = _time(spec["end"]) if spec.get("end") else now
            for claim in period_claims:
                if (spec.get("previous_only") and claim["status"] != "superseded"
                        and not (claim.get("valid_until") and _time(claim["valid_until"]) <= now)):
                    continue
                point = max(starts[claim["id"]], start) if start else starts[claim["id"]]
                until = min(end, _time(claim["valid_until"])) if claim.get("valid_until") else end
                if point >= until:
                    continue
                for point in sample_points(claim,point,until,by_id):
                    sample = point.isoformat()
                    eligible = eligible_at(point)
                    if claim["id"] not in eligible:
                        continue
                    live = eligible[claim["id"]]
                    if not add_item(live, eligible, ids, "historical_stance_view"):
                        continue
                    relevant_by_sample.setdefault(sample, set()).add(live["id"])
            for sample, relevant in relevant_by_sample.items():
                view["samples"].append(sample)
                # Compare simultaneous records, never two successive states.
                groups = build_conflict_groups(eligible_cache[sample].values(), relevant)
                for group in groups:
                    peers = set(group["peer_claim_ids"])
                    for cid in peers:
                        live = eligible_cache[sample][cid]
                        sources = _claim_sources(store, scope_id, live,eligible=eligible_cache[sample])
                        if sources:
                            items.setdefault(cid, {"claim": deepcopy(_display_claim(live,store=store,scope=scope_id,eligible=eligible_cache[sample],sources=sources)), "sources": sources,
                                "reasons": [], "missing_reason_ids": [], "score": 0.0,
                                "matched_by": ["historical_conflict_peer"]})
                            ids.add(cid)
                            if spec["mode"] == "latest_recorded":
                                view["recorded_at"][cid] = max((s["occurred_at"] for s in sources), key=_time)
                    all_groups.append({**group, "part_indices": [index]})
        if view["mode"] == "latest_recorded":
            source_views = {item["claim"]["id"]: item["sources"] for item in items.values()}
            source_views.update({reason["id"]: reason["sources"] for item in items.values() for reason in item["reasons"]})
            for cid in ids:
                view["recorded_at"][cid] = max((s["occurred_at"] for s in source_views[cid]), key=_time)
        view["eligible_claim_ids"] = sorted(ids)
        view['sample_claim_ids']={sample:sorted(cids) for sample,cids in relevant_by_sample.items()}
        from . import causal_links
        view['causal_views']=[];projected={}
        for sample in view['samples']:
            at=eligible_at(_time(sample) if sample is not None else None)
            snapshots={}
            for cid in sorted(ids):
                if cid not in at or cid in projected:continue
                entry=make_item(at[cid],at,'part_time_view')
                if entry is None:continue
                if spec['mode']=='current' and cid in base_ids:
                    if cid in base_items:entry=deepcopy(base_items[cid])
                projected[cid]=entry
                if at[cid]['kind']=='stance' or causal_links.slots(at[cid]):
                    snapshots[cid]=causal_links.view_fingerprint(store,scope_id,at[cid],at,
                        qualifier_fields=_display_fields(entry['claim']))
            if snapshots:view['causal_views'].append(dict(as_of=sample,views=snapshots))
        for cid,entry in projected.items():
            previous=items[cid].get('part_views',{}) if cid in items else {}
            # The shared directory defaults to the first actual requested view,
            # not an unused, wider current projection. Each part keeps its own.
            if not previous:items[cid]=deepcopy(entry)
            items[cid]['part_views']={**previous,str(index):entry}
        part["evidence_view"] = view
        part["eligible_claim_ids"] = sorted(ids)
        views.append(view)
        answer_parts.append(part)
    # ponytail: bounded in-memory historical projection; an index is needed if
    # more than 64 relevant stance records must be compared in a single query.
    if len(json.dumps(list(items.values()), ensure_ascii=False)) > 65536:
        for part, view in zip(answer_parts, views):
            if view["mode"] in {"historical", "latest_recorded"}:
                view.update(mode="unresolved", reason="historical_projection_too_large", samples=[], eligible_claim_ids=[])
                part["eligible_claim_ids"] = []
        items = {i["claim"]["id"]: i for i in packet["items"]}
        all_groups = [g for g in all_groups if all(views[i]["mode"] == "current" for i in g["part_indices"])]
    packet["items"] = list(items.values())
    packet["conflict_groups"] = all_groups
    packet["temporal_views"] = views
    packet["diagnostics"]["historical_stance_candidate_count"] = len(candidates)
    if packet["items"] and packet["status"] == "no_match":
        packet["status"] = "conflict" if all_groups else "ok"
    store.assert_revision(scope_id, packet["snapshot_revision"])
    return answer_parts

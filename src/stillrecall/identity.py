"""Source-backed alias identity metadata, separate from factual claim evidence.

Reviewed revisions may carry valid-time intervals. Legacy alias rows have no
such interval; source dates must not invent one for those old records.
Callers own the scope revision check around reading and using the result.
"""
import unicodedata


def _normal(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def eligible_aliases(store, scope_id, *, domains=("reality",),include_quiet=False,as_of=None):
    """Return alias rows whose actual source is active in this scope/domain.

    This list includes unconfirmed rows for clarification, not identity proof.
    No source text, unrelated source metadata, or fabricated time range leaves
    this helper. A source read failure propagates as a storage failure.
    """
    allowed = set(domains)
    result, sources = [], {}
    aliases=store.list_aliases(scope_id)
    # The small fake stores used by pure retrieval tests have no workflow DB.
    if hasattr(store,'_db'):
        from .introductions import alias_rows
        aliases=aliases+alias_rows(store,scope_id,include_quiet=include_quiet)
        from . import identity_lifecycle
        aliases=[a for a in aliases if identity_lifecycle.base_alias_allowed(store,scope_id,
            identity_lifecycle._slot('alias',a['entity_id'],a['alias']),at=as_of)]
        aliases+=identity_lifecycle.alias_rows(store,scope_id,at=as_of)
        from .person_splits import blocked
        ambiguous=blocked(store,scope_id)
        aliases=[a for a in aliases if a.get('entity_id') not in ambiguous]
    for alias in aliases:
        if (not isinstance(alias, dict) or alias.get("scope_id") != scope_id
                or any(not isinstance(alias.get(key), str) or not alias[key].strip()
                       for key in ("alias", "entity_id", "source_id"))
                or type(alias.get("confirmed")) is not bool):
            continue
        source_id = alias["source_id"]
        if source_id not in sources:
            sources[source_id] = store.get_source(scope_id, source_id)
        source = sources[source_id]
        if (not isinstance(source, dict) or source.get("scope_id") != scope_id
                or source.get("source_id", source.get("id")) != source_id
                or source.get("status") != "active" or source.get("domain") not in allowed
                or type(source.get("version")) is not int or source["version"] < 1
                or not isinstance(source.get("text"), str) or not source["text"].strip()):
            continue
        result.append({key: alias[key] for key in ("scope_id", "alias", "entity_id", "source_id", "confirmed")}
                      | {"source_version": source["version"], "source_domain": source["domain"]}
                      | {k:alias[k] for k in ('mention_id','mention_version','identity_binding_versions') if k in alias})
        result[-1].update({k:alias[k] for k in ('identity_revision_id','identity_revision_version','valid_from','valid_to','observed_at','onset_known','temporal_basis') if k in alias})
        if as_of is not None and 'identity_revision_id' in alias:result[-1]['as_of']=as_of
    return result


def matched_alias_evidence(aliases, entities, matched_forms):
    """Project only matched aliases with one globally confirmed identity.

    ``aliases`` must be the output of eligible_aliases; ``matched_forms`` comes
    from the host's actual mention resolution, including its full-name priority.
    Canonical-name collisions and alternate confirmed mappings block proof even
    when an independent trusted context disambiguates the current query.
    Multiple live sources can support the same mapping with separate receipts.
    """
    known = {entity.get("entity_id", entity.get("id")) for entity in entities}
    forms = {}
    for entity in entities:
        if isinstance(entity.get("name"), str) and entity["name"].strip():
            forms.setdefault(_normal(entity["name"]), set()).add(entity.get("entity_id", entity.get("id")))
    for alias in aliases:
        if alias["confirmed"] and alias["entity_id"] in known:
            forms.setdefault(_normal(alias["alias"]), set()).add(alias["entity_id"])
    matched = {_normal(form) for form in matched_forms}
    result, seen = [], set()
    for alias in aliases:
        form = _normal(alias["alias"])
        if (not alias["confirmed"] or alias["entity_id"] not in known or form not in matched
                or forms.get(form) != {alias["entity_id"]}):
            continue
        key = (alias["scope_id"], alias["alias"], alias["entity_id"], alias["source_id"],alias.get('mention_id'))
        if key in seen:
            continue
        seen.add(key)
        result.append({"kind": "confirmed_alias", "scope_id": alias["scope_id"], "alias": alias["alias"],
                       "matched_form": form, "entity_id": alias["entity_id"],
                       "source_id": alias["source_id"], "source_version": alias["source_version"],
                       "source_domain": alias["source_domain"], "temporal_basis": alias.get('temporal_basis',"current_mapping")}
                      | {k:alias[k] for k in ('mention_id','mention_version','identity_binding_versions') if k in alias})
        result[-1].update({k:alias[k] for k in ('identity_revision_id','identity_revision_version','valid_from','valid_to','observed_at','onset_known','as_of') if k in alias})
    return sorted(result, key=lambda row: (row["matched_form"], row["entity_id"], row["source_id"], row["alias"]))

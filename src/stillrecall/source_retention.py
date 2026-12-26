"""Opaque restrictions on surviving source ranges after claim erasure.

The original source remains user-owned audit data. Generation cannot forget a
retired card's stricter policy just because its text/identity was erased.
These guards are independent of any later extraction task or its completion.
"""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256

from .store import _dump,_instant
from .read_phase import shared_memo


@shared_memo
def restriction_metadata(store,scope):
    """Immutable original metadata, not a cached permission decision.

    Keep JSON types (including invalid legacy values) for each reader's
    existing interpretation. SQLite maintains the partial index on every
    write, rollback and reopen; ordinary unguarded sources are not scanned.
    """
    return tuple(tuple(row) for row in store._db.execute(
        "SELECT id,json_quote(json_extract(data,'$.retired_restrictions')),"
        "json_type(data,'$.retired_restrictions'),json_array_length(data,'$.retired_restrictions') "
        "FROM sources "
        "WHERE scope_id=? AND json_type(data,'$.retired_restrictions') IS NOT NULL",(scope,)))


_STORED_METADATA = restriction_metadata


def active(guard):
    now=datetime.now(timezone.utc)
    return bool(guard.get('archived') or guard.get('no_proactive') or guard.get('nonreality') or guard.get('fact_hidden')
        or guard.get('valid_from') and _instant(guard['valid_from'])>now
        or any(guard.get(k) and _instant(guard[k])<=now for k in
            ('expires_at','valid_until','current_superseded_at','historical_uncertain_after')))


def historical_guard(guard):
    """Separate an old fact's qualification from a restriction on its prose.

    Existing retirement records have a host-created retired-span ID. Unknown
    old records remain restrictive; the model cannot select this exemption.
    """
    g=deepcopy(guard)
    if g.get('kind')=='retired_fact' or (not g.get('kind') and
            str(g.get('id','')).startswith('retired-span:') and g.get('claim_id')):
        for k in ('fact_hidden','valid_from','expires_at','valid_until',
                  'current_superseded_at','historical_uncertain_after'):
            g.pop(k,None)
    return g


def historical_source(source):
    result=deepcopy(source)
    result['retired_restrictions']=[historical_guard(g) for g in source.get('retired_restrictions',[])]
    return result


def registration_source(source,*,include_quiet=False):
    """Name-only view for an established registration, never quote admission.

    Retirement/expiry of a fact cannot erase its previously established name.
    Privacy, archive, non-reality and not-yet-valid context still block names.
    """
    result=deepcopy(source)
    result['retired_restrictions']=[g for g in source.get('retired_restrictions',[])
        if g.get('archived') or g.get('nonreality') or g.get('no_proactive') and not include_quiet and (g.get('kind')!='attention_policy' or g.get('identity_hidden'))
        or g.get('valid_from') and _instant(g['valid_from'])>datetime.now(timezone.utc)]
    return result


def claim_source(source,claim):
    """An authorized successor may cite its original event, not the old role.

    Only host-proven identity-only retirement is exempt. All privacy, temporal
    and independent factual restrictions continue to apply to the same span.
    """
    ancestors=set(claim.get('identity_reassignment_ancestors',[]))
    quiet=set(claim.get('attention_policy_ids',[]))
    if not (ancestors or quiet) or not source.get('retired_restrictions'):return source
    result=deepcopy(source)
    for guard in result['retired_restrictions']:
        if guard.get('kind')=='attention_policy' and guard['id'] in quiet:
            from .attention_policy import _overlap
            # A broad card citation is not an authorization for several quiet
            # targets, including targets which have never become cards.
            peers=[g for g in source['retired_restrictions'] if g.get('kind')=='attention_policy'
                   and g['id'] in quiet and g.get('no_proactive')]
            matched={(g['start'],g['end']) for g in peers if any(r['source_id']==source['id'] and _overlap(source,r,g)
                     for r in claim.get('source_refs',[]))}
            if matched=={(guard['start'],guard['end'])}:
                guard['no_proactive']=False
        if guard.get('attribution_only') and guard.get('claim_id') in ancestors:guard['fact_hidden']=False
    return result


def denied_spans(source):
    return [dict(source_id=source.get('id',source.get('source_id')),start=g['start'],end=g['end'])
        for g in source.get('retired_restrictions',[]) if active(g)]


def capture_erasure(store,scope,claims,erased):
    """Called in the erasure transaction, before claim/source tombstones.

    Each guard retains only IDs, offsets and policy. Separate overlapping
    guards form a strict union; selecting one can never cancel its neighbor.
    """
    from . import source_views,person_recovery
    recoveries={r.get('deleted_claim_id'):r for r in person_recovery.records(store,scope)
        if r.get('status') in {'retired_identity','pending_review'}}
    changed={}
    for claim in claims:
        fact_hidden=claim.get('status') in {'retracted','superseded','needs_review'} or bool(claim.get('reason_gaps'))
        retirement=recoveries.get(claim['id'],{})
        base=store.get_claim(scope,retirement['base_id']) if retirement.get('base_id') else None
        if (retirement.get('deleted_claim_version')==claim['version']+1 and base
                and base.get('status')=='retracted' and base.get('version')==retirement.get('base_version') and base.get('payload')):
            # This is a proven role-only copy of a still-present base. Its
            # original factual restriction already blocks general source use;
            # the recovery receipt carries the latest fact holds/review state.
            # Do not turn that pending review into an irreversible source ban.
            fact_hidden=False
        attribution_only=bool(claim.get('status')=='retracted' and not claim.get('retraction') and not claim.get('reason_gaps')
            and retirement.get('status')=='retired_identity' and retirement.get('deleted_claim_version')==claim['version']+1)
        times={k:claim[k] for k in ('expires_at','valid_from','valid_until','current_superseded_at','historical_uncertain_after') if claim.get(k)}
        if not (claim.get('archived') or claim.get('no_proactive') or times or fact_hidden
                or claim.get('domain') not in (None,'reality')):continue
        for ref in claim.get('source_refs',[]):
            sid=ref['source_id']
            if sid in erased:continue
            source=changed.get(sid) or store.get_source(scope,sid)
            if not source or source.get('status')!='active':continue
            source=deepcopy(source)
            try:
                parts=source_views._parts(source)
                ranges=[source_views._context(p,a,b,reported=claim.get('basis')=='reported')
                    for a,b,p in source_views._locate(ref,source,parts,restricted=True)]
            except source_views._Blocked:
                # An unresolvable original restriction must not become a new
                # permission. The raw source remains available to its owner.
                ranges=[(0,len(source['text']))]
            for start,end in ranges:
                guard=dict(id='retired-span:'+sha256(_dump([scope,claim['id'],claim['version'],sid,start,end]).encode()).hexdigest()[:24],kind='retired_fact',
                    claim_id=claim['id'],claim_version=claim['version']+1,source_version=source['version'],
                    start=start,end=end,archived=bool(claim.get('archived')),no_proactive=bool(claim.get('no_proactive')),
                    nonreality=claim.get('domain') not in (None,'reality'),fact_hidden=fact_hidden,attribution_only=attribution_only,**times)
                current=source.setdefault('retired_restrictions',[])
                if not any(g['id']==guard['id'] for g in current):current.append(guard)
            changed[sid]=source
    for sid,source in changed.items():
        # Source version denotes immutable utterance content. Policy has its
        # own digest, as with restrictions previously stored on live claims.
        store._db.execute('UPDATE sources SET data=? WHERE scope_id=? AND id=?',(_dump(source),scope,sid))
    return sorted(changed)

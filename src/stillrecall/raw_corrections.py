"""Source-span corrections before extraction; originals remain audit data."""
from copy import deepcopy
from hashlib import sha256
import re

from . import workflow
from .store import ValidationError, RevisionConflict, _dump, _instant


def guards(source):
    return [g for g in source.get('retired_restrictions', []) if g.get('kind') == 'raw_correction']


def overlaps(source, ref):
    """Ambiguous bare quotes cannot select the uncorrected occurrence by luck."""
    rows = guards(source)
    if not rows:
        return False
    if 'start' in ref or 'end' in ref:
        ranges = [(ref.get('start'), ref.get('end'))]
        if any(type(x) is not int for pair in ranges for x in pair):
            return True
    else:
        quote = ref.get('quote')
        if not isinstance(quote, str) or not quote:
            return True
        ranges = [(m.start(), m.end()) for m in re.finditer(re.escape(quote), source['text'])]
        if not ranges:
            return True
    return any(a < g['end'] and g['start'] < b for a, b in ranges for g in rows)


def intake_view(source):
    """Only extraction may see corrected text, explicitly marked unusable.

    Existing privacy/erasure restrictions still project the whole input. This
    lets the joint plan understand an unaffected introduction in the same line.
    Candidate publication independently rejects the corrected ranges.
    """
    from .source_views import for_source
    rows = guards(source)
    if not rows:
        return None
    view = deepcopy(source)
    view['retired_restrictions'] = [g for g in view.get('retired_restrictions', [])
                                  if g.get('kind') != 'raw_correction']
    if view['retired_restrictions']:
        projected = for_source(view)['sources']
        if not projected:
            raise RevisionConflict('Corrected source has no permitted extraction context')
        view = projected[0]
    view['corrected_spans'] = [{k:g[k] for k in ('id', 'start', 'end', 'correction_source_id')}
                               for g in rows]
    return view


def introduction_view(source, ref):
    """A new identity needs an unaffected introduction, not only a live name."""
    if overlaps(source, ref):
        raise ValidationError('Introduction itself was corrected')
    result = deepcopy(source)
    result['retired_restrictions'] = [g for g in source.get('retired_restrictions', [])
                                     if g.get('kind') != 'raw_correction']
    return result


def correct(store, scope, *, source_id, source_version, start, end, quote,
            correction_source_id, correction_quote, user_id, companion_id,
            expected_revision, temporary=None, preserved_units=()):
    """Trusted host submits the main agent's bounded semantic decision."""
    with store._transaction(scope) if temporary is None else store._lock:
        source = store.get_source(scope, source_id)
        proof = store.get_source(scope, correction_source_id)
        if temporary is not None:
            source=deepcopy(temporary.get('raw_overrides',{}).get(source_id) or next((s for s in temporary['sources'] if s['id']==source_id),source))
            proof=next((s for s in temporary['sources'] if s['id']==correction_source_id),proof)
        if (not source or source.get('status') != 'active' or source['version'] != source_version
                or source['role'] not in {'user','assistant'}
                or source['speaker_id'] not in {user_id, companion_id}
                or source.get('domain') != 'reality'):
            raise RevisionConflict('Raw correction target unavailable')
        if (not proof or proof.get('status') != 'active' or proof['role'] != 'user'
                or proof['speaker_id'] != user_id or proof['domain'] != 'reality'
                or correction_source_id == source_id
                or _instant(proof['occurred_at']) < _instant(source['occurred_at'])):
            raise ValidationError('Correction requires a subsequent owner message')
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source['text'])
                or not isinstance(quote, str) or not quote or source['text'][start:end] != quote
                or not isinstance(correction_quote, str) or not correction_quote.strip()
                or correction_quote not in proof['text']):
            raise ValidationError('Correction spans must match host originals')
        from .source_views import for_claim
        if not for_claim({'source_refs':[dict(source_id=proof['id'], quote=correction_quote)]},
                         {proof['id']:proof})['complete']:
            raise ValidationError('Correction anchor is no longer available')
        units=[]
        if not isinstance(preserved_units,(list,tuple)) or len(preserved_units)>8:
            raise ValidationError('Bounded independent source units required')
        for item in preserved_units:
            if not isinstance(item,dict) or not {'quote'}<=set(item) or set(item)-{'quote','start','end'}:
                raise ValidationError('Invalid independent source unit')
            q=item['quote']
            if not isinstance(q,str) or not q.strip():raise ValidationError('Empty independent source unit')
            a=item.get('start',source['text'].find(q));b=item.get('end',a+len(q))
            if ('start' not in item and source['text'].count(q)!=1 or type(a) is not int or type(b) is not int
                    or not 0<=a<b<=len(source['text']) or source['text'][a:b]!=q or a<end and start<b):
                raise ValidationError('Independent unit must match an uncorrected original range')
            if any(a<u['end'] and u['start']<b for u in units):raise ValidationError('Independent units overlap')
            from .source_retention import denied_spans
            if any(a<g['end'] and g['start']<b for g in denied_spans(source)):
                raise ValidationError('Independent unit intersects an existing restriction')
            units.append(dict(start=a,end=b,source_version=source_version))
        units.sort(key=lambda u:u['start'])
        key = 'raw-correction:' + sha256(_dump([scope, source_id, source_version, start, end,
                                               correction_source_id, correction_quote, units]).encode()).hexdigest()[:32]
        previous = workflow.read(store, scope, key) if temporary is None else temporary.get('raw_corrections',{}).get(key)
        if previous:
            if previous['status'] != 'applied':
                raise RevisionConflict('Correction receipt was erased')
            return previous
        store.assert_revision(scope, expected_revision)
        guard = dict(id=key, kind='raw_correction', source_version=source_version,
                     start=start, end=end, fact_hidden=True, correction_source_id=correction_source_id,
                     preserved_units=units)
        source.setdefault('retired_restrictions', []).append(guard)
        if temporary is None:
            store._db.execute('UPDATE sources SET data=? WHERE scope_id=? AND id=?', (_dump(source), scope, source_id))
        current_guard={**source,'retired_restrictions':[guard]}
        targets = [c['id'] for c in store.list_claims(scope) if c['status'] in {'published','superseded'}
                   and any(r['source_id'] == source_id and overlaps(current_guard, r) for r in c.get('source_refs', []))]
        if targets and temporary is None:
            workflow._hold(store, scope, targets, correction_source_id, allow_historical=True,
                           quotes={cid:correction_quote for cid in targets})
        row = dict(id=key, kind='raw_correction', status='applied', target_source_id=source_id,
                   start=start, end=end, source_versions={source_id:source_version, correction_source_id:proof['version']},
                   claim_versions={}, held_claim_ids=targets, correction_source_id=correction_source_id,
                   preserved_units=deepcopy(units))
        if temporary is not None:
            from .ephemeral import suppress_claims
            suppress_claims(temporary,store,scope,targets)
            temporary.setdefault('raw_overrides',{})[source_id]=source
            temporary.setdefault('raw_corrections',{})[key]=row
            temporary['sources']=[source if s['id']==source_id else s for s in temporary['sources']]
            for mention in temporary.get('mentions',[]):
                if mention.get('source_id')==source_id:mention['_source']=deepcopy(source)
            return deepcopy(row)
        workflow.write(store, scope, key, 'raw_correction', row)
        from .correction_impact import register
        register(store,scope,proof,claim_ids=targets,raw_target=dict(source_id=source_id,start=start,end=end))
        store._bump(scope, 'raw_span_corrected', source_id, 'applied')
        return row

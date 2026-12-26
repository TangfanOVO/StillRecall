"""Pure generation views of source snapshots; this is not a storage policy engine.

The host supplies restricted claims/spans after deciding current permissions.
Only original spans leave this module. Full-source audit/management APIs remain
unchanged, and an excerpt input can never recover omitted text by its source ID.
Sentence expansion preserves local negation, quotation and connective context;
it does not prove semantic sufficiency or infer an unstated no-store permission.
"""
from copy import deepcopy


_META = ('id','source_id','speaker_id','role','version','domain','origin','occurred_at','status','calendar_timezone','channel','scene','index_allowed','recap_allowed','session_id')
_OPEN = {'“':'”', '‘':'’', '「':'」', '『':'』', '（':'）', '(' : ')', '[':']', '【':'】'}
_CLOSE = set(_OPEN.values()) | {'"'}
_END = set('。！？!?．.')
_CONTINUATIONS = ('但','不过','然而','其实','只是','而是','并不','并非','不是','不代表','不等于',
                  '这不','那不','上述','以上','前面','刚才','这里','这句话','那句话','这段','那段','——','—')
_GAP = '\n[原文中间另有未提供的内容]\n'


class _Blocked(ValueError):
    pass


def _parts(source):
    if source.get('status') != 'active':
        raise _Blocked('source_unavailable')
    if source.get('_disclosure_state') in {'restricted','pending'}:
        raise _Blocked('direct_exposure_restricted')
    if not isinstance(source.get('text'), str):
        raise _Blocked('source_text_unavailable')
    sid = source.get('id', source.get('source_id'))
    if not isinstance(sid, str) or source.get('source_id', sid) != sid:
        raise _Blocked('source_identity_mismatch')
    if not source.get('is_excerpt'):
        return [(0, len(source['text']), source['text'])]
    spans = source.get('spans')
    if not isinstance(spans, list) or not spans:
        raise _Blocked('excerpt_context_unavailable')
    parts = []
    for span in spans:
        start, end, text = span.get('start'), span.get('end'), span.get('text')
        if (type(start) is not int or type(end) is not int or start < 0 or end <= start
                or not isinstance(text, str) or len(text) != end-start
                or span.get('context_complete') is not True
                or (parts and start < parts[-1][1])):
            raise _Blocked('excerpt_context_unavailable')
        parts.append((start,end,text))
    if source['text'] != _GAP.join(p[2] for p in parts):
        raise _Blocked('excerpt_text_mismatch')
    return parts


def _sentences(text):
    result, stack, start = [], [], 0
    for i, ch in enumerate(text):
        if stack and ch == stack[-1] and not (ch == '"' and i and text[i-1] == '\\'):
            stack.pop()
        elif ch in _OPEN:
            stack.append(_OPEN[ch])
        elif ch == '"' and (i == 0 or text[i-1] != '\\'):
            stack.append('"')
        previous = i-1
        while previous >= 0 and text[previous] in _CLOSE:
            previous -= 1
        end = ch in _END or (ch in _CLOSE and previous >= 0 and text[previous] in _END)
        if ch == '.' and i > 0 and i+1 < len(text) and text[i-1].isdigit() and text[i+1].isdigit():
            end = False
        if end and not stack:
            result.append((start,i+1))
            start = i+1
    if start < len(text):
        result.append((start,len(text)))
    return result


def _units(source):
    """Host-bound semantic boundaries, never inferred from punctuation."""
    length=source.get('original_length',len(source.get('text','')))
    units=[u for g in source.get('retired_restrictions',[]) if g.get('kind')=='raw_correction' for u in g.get('preserved_units',[])]
    units+=source.get('_read_context_units',[])
    return sorted({(u['start'],u['end']) for u in units
        if u.get('source_version')==source.get('version') and type(u.get('start')) is int
        and type(u.get('end')) is int and 0<=u['start']<u['end']<=length})


def _context(part, start, end, *, reported=False, units=()):
    independent=[(a,b) for a,b in units if part[0]<=a<=start<end<=b<=part[1]]
    if independent:return min(independent,key=lambda u:u[1]-u[0])
    offset, _, text = part
    units = _sentences(text)
    covered = [i for i,(a,b) in enumerate(units) if offset+a < end and start < offset+b]
    if not covered:
        raise _Blocked('quote_context_unavailable')
    first, last = covered[0], covered[-1]
    # Introductory reported-speech attribution may sit in the previous sentence.
    if reported and first:
        first -= 1
    while first and text[units[first][0]:units[first][1]].lstrip().startswith(_CONTINUATIONS):
        first -= 1
    while last+1 < len(units) and text[units[last+1][0]:units[last+1][1]].lstrip().startswith(_CONTINUATIONS):
        last += 1
    return offset+units[first][0],offset+units[last][1]


def _locate(ref, source, parts, *, restricted=False):
    quote = ref.get('quote')
    if not isinstance(quote, str) or not quote:
        raise _Blocked('quote_unavailable')
    for field in ('role','speaker_id','origin'):
        if field in ref and ref[field] != source.get(field):
            raise _Blocked('source_attribution_mismatch')
    for field in ('source_version','version'):
        if field in ref and ref[field] != source.get('version'):
            raise _Blocked('source_version_mismatch')
    if 'start' in ref or 'end' in ref:
        start, end = ref.get('start'), ref.get('end')
        if type(start) is not int or type(end) is not int or start < 0 or end <= start:
            raise _Blocked('quote_span_mismatch')
        for part in parts:
            a,b,text = part
            if a <= start < end <= b and text[start-a:end-a] == quote:
                return [(start,end,part)]
        raise _Blocked('quote_span_unavailable')
    matches = []
    for part in parts:
        offset,_,text = part
        start = 0
        while (index := text.find(quote,start)) >= 0:
            matches.append((offset+index,offset+index+len(quote),part))
            start = index+1
    if not matches:
        raise _Blocked('quote_span_unavailable')
    if not restricted and len(matches) != 1:
        raise _Blocked('quote_span_ambiguous')
    return matches


def restriction_index(restricted):
    """Private lookup over an owned, already evaluated restriction list.

    No permission result, truncation or ID deduplication. Unsupported shapes
    retain the original reader and its error timing. Callers must not mutate
    this list or its records during the enclosing projection.
    """
    if type(restricted) not in (list,tuple):return None
    buckets={}
    for row in restricted:
        if type(row) is not dict:return None
        refs=row.get('source_refs',[])
        if type(refs) is not list or any(type(r) is not dict or type(r.get('source_id')) is not str for r in refs):return None
        attention=row.get('_attention_targets_only',False)
        if type(attention) is not bool:return None
        if attention:
            ids=row.get('attention_policy_ids',[])
            if type(ids) is not list or any(type(i) is not str for i in ids):return None
        for sid in dict.fromkeys(r['source_id'] for r in refs):
            buckets.setdefault(sid,[]).append(row)
    return restricted,buckets


def restriction_candidates(source,restricted,index):
    """Only the owner of the complete list can use its lookup."""
    from .admission import Restrictions
    if isinstance(restricted,Restrictions):

        # 限制行；_denied 本来就只看落在这句原话上的行。
        return restricted.for_source(source.get('id',source.get('source_id')) if type(source) is dict else None)
    if index is None or index[0] is not restricted or type(source) is not dict:return restricted
    guards=source.get('retired_restrictions',[])
    if type(guards) is not list or any(type(g) is not dict for g in guards):return restricted
    sid=source.get('id',source.get('source_id'))
    return index[1].get(sid,()) if type(sid) is str else restricted


def _denied(source, parts, restricted_claims, denied_spans, _restriction_index=None):
    from .source_retention import denied_spans as retired_spans
    sid = source.get('id',source.get('source_id'))
    denied = []
    for claim in restriction_candidates(source,restricted_claims,_restriction_index):
        if claim.get('_attention_targets_only'):
            # Only a complete source-local mapping may replace a broad card
            # citation. Real raw guards below still deny each closed target.
            ids=set(claim.get('attention_policy_ids',[]))
            from .attention_policy import _overlap
            refs=[r for r in claim.get('source_refs',[]) if r.get('source_id')==sid]
            guards=[g for g in source.get('retired_restrictions',[]) if g.get('kind')=='attention_policy'
                and g.get('source_version')==source.get('version')]
            if ids and refs and all(ids<={g['id'] for g in guards if _overlap(source,r,g)} for r in refs):continue
        for ref in claim.get('source_refs', []):
            if ref.get('source_id') != sid:
                continue
            try:
                locations = _locate(ref,source,parts,restricted=True)
            except _Blocked:
                # A restriction wholly outside an already-bounded view cannot
                # reintroduce that text; an unresolved in-view restriction fails closed.
                if source.get('is_excerpt') and type(ref.get('start')) is int and type(ref.get('end')) is int and not any(
                        a < ref['end'] and ref['start'] < b for a,b,_ in parts):
                    continue
                raise _Blocked('restriction_span_unresolved') from None
            for a,b,p in locations:
                expanded=[_context(p,a,b,reported=claim.get('basis') == 'reported',units=_units(source))]
                # Only excess *restriction context* can exclude a separately
                # certified unit. The original restricted quote and every real
                # guard remain denied; ordinary neighbouring requests stay whole.
                for x,y in _units(source):
                    if x<b and a<y:continue
                    expanded=[piece for lo,hi in expanded for piece in
                        ([(lo,min(hi,x))] if lo<x else [])+([(max(lo,y),hi)] if y<hi else [])
                        if piece[0]<piece[1]]
                denied.extend(expanded)
    for span in list(denied_spans)+retired_spans(source):
        if span.get('source_id') != sid:
            continue
        a,b = span.get('start'),span.get('end')
        if type(a) is not int or type(b) is not int or a < 0 or b <= a:
            raise _Blocked('restriction_span_unresolved')
        if not source.get('is_excerpt') and b > len(source['text']):
            raise _Blocked('restriction_span_unresolved')
        denied.append((a,b))
    return denied


def _view(source, parts, ranges):
    merged = []
    for a,b in sorted(set(ranges)):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    spans = []
    for a,b in merged:
        part = next((p for p in parts if p[0] <= a < b <= p[1]),None)
        if part is None:
            raise _Blocked('excerpt_context_unavailable')
        spans.append({'start':a,'end':b,'text':part[2][a-part[0]:b-part[0]],'context_complete':True})
    view = {k:deepcopy(source[k]) for k in _META if k in source}
    length = source.get('original_length',len(source['text']))
    view.update(text=_GAP.join(s['text'] for s in spans), spans=spans, original_length=length,
                is_excerpt=bool(source.get('is_excerpt') or merged != [(0,length)]))
    return view


def _project(source, refs, restricted_claims, denied_spans, *, reported=False, _restriction_index=None):
    sid = source.get('id',source.get('source_id'))
    blocked, ranges = [], []
    try:
        parts = _parts(source)
        denied = _denied(source,parts,restricted_claims,denied_spans,_restriction_index)
        requests = [(p[0]+a,p[0]+b,p) for p in parts for a,b in _sentences(p[2])
                    if p[2][a:b].strip()] if refs is None else []
        if refs is None:
            requests.extend((a,b,p) for a,b in _units(source) for p in parts if p[0]<=a<b<=p[1])
        if refs is not None:
            for ref in refs:
                try:
                    requests.extend(_locate(ref,source,parts))
                except _Blocked as exc:
                    blocked.append({'source_id':sid,'reason_code':str(exc)})
        for a,b,part in requests:
            start,end = _context(part,a,b,reported=reported,units=_units(source))
            if any(start < y and x < end for x,y in denied):
                blocked.append({'source_id':sid,'reason_code':'context_overlaps_restricted_span','start':start,'end':end})
            else:
                ranges.append((start,end))
        views = [_view(source,parts,ranges)] if ranges else []
        return {'sources':views,'blocked':blocked,'complete':not blocked}
    except _Blocked as exc:
        return {'sources':[],'blocked':[{'source_id':sid,'reason_code':str(exc)}],'complete':False}


def for_source(source, *, restricted_claims=(), denied_spans=()):
    """Project recent/recap text, retaining only independent permitted sentences.

    ``complete=False`` may still provide safe independent ``sources`` fragments.
    Restrictions are explicit host decisions, not guesses from message wording.
    """
    return _project(source,None,restricted_claims,denied_spans)


def for_claim(claim, sources, *, restricted_claims=(), denied_spans=(), _restriction_index=None):
    """Project a host-authorized claim's exact references and local context.

    The host must withhold a claim as factual evidence when ``complete=False``.
    ``sources`` maps opaque original source IDs to current source snapshots.
    """
    result = {'sources':[],'blocked':[],'complete':True}
    # Host-created identity corrections preserve the original utterance as
    # provenance. Its retracted attribution alone must not hide that utterance
    # from the corrected claim; privacy/expiry/other restricted claims still win.
    ancestry=set(claim.get('identity_reassignment_ancestors',[]))
    from .admission import Restrictions
    if ancestry and isinstance(restricted_claims,Restrictions):

        try:sids=[ref['source_id'] for ref in claim['source_refs']]
        except (KeyError,TypeError):restricted_claims.cover_all();sids=()
        restricted_claims=restricted_claims.for_sources(sids)
    if ancestry:
        _restriction_index=None
        restricted_claims=[c for c in restricted_claims if not (c.get('id') in ancestry and
            (c.get('attribution_only') or c.get('status') in {'retracted','needs_review'} and not c.get('archived')
             and not c.get('no_proactive') and c.get('domain')=='reality'))]
    if claim.get('status') == 'deleted' or not claim.get('source_refs'):
        return {'sources':[],'blocked':[{'source_id':None,'reason_code':'claim_evidence_unavailable'}],'complete':False}
    grouped = {}
    for ref in claim['source_refs']:
        grouped.setdefault(ref['source_id'],[]).append(ref)
    for sid,refs in grouped.items():
        source = sources.get(sid)
        if not source:
            part = {'sources':[],'blocked':[{'source_id':sid,'reason_code':'source_unavailable'}],'complete':False}
        elif source.get('id',source.get('source_id')) != sid:
            part = {'sources':[],'blocked':[{'source_id':sid,'reason_code':'source_identity_mismatch'}],'complete':False}
        else:
            from .source_retention import claim_source
            source=claim_source(source,claim)
            part = _project(source,refs,restricted_claims,denied_spans,reported=claim.get('basis') == 'reported',
                _restriction_index=_restriction_index)
        result['sources'].extend(part['sources'])
        result['blocked'].extend(part['blocked'])
        result['complete'] = result['complete'] and part['complete']
    return result


def only_quotation_blocked(claim,sources,restricted_claims):
    """A safe structured claim is not permission to expose the blocked words."""
    from .admission import Restrictions,_shadow
    if isinstance(restricted_claims,Restrictions):

        # 只拦原话的行就完整，拦它的那行必在本卡原话上，补齐本卡原话就够。前提不成立就整份算。
        lazy=restricted_claims
        if for_claim(claim,sources,restricted_claims=restricted_claims)['complete']:restricted_claims.cover_all()
        restricted_claims=restricted_claims.for_sources(())
        result=only_quotation_blocked(claim,sources,restricted_claims)
        if _shadow.get() and result!=only_quotation_blocked(claim,sources,lazy.shadow_full()):
            raise AssertionError('candidate-first only_quotation_blocked differs')
        return result
    hard=[c for c in restricted_claims if not c.get('_quotation_only')]
    return len(hard)<len(restricted_claims) and for_claim(claim,sources,restricted_claims=hard)['complete']

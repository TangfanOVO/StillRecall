"""Host-bound factual output; no extra model calls or arbitrary paraphrases.

This binds a selected proposition to roles, fields, view and source ranges. It
does not prove the original intake semantics or that the model chose the most
relevant proposition. Free conversational prose first passes a cheap tripwire;
delivery then requires reply_review for everything outside host-owned literals.
"""
from copy import deepcopy
import re

from .chat import _render_claim
from .store import ValidationError


def contract(package):
    claim = package['claim']
    payload = claim['payload']
    return dict(claim_id=claim['id'], fields=sorted(payload),
                roles={k:deepcopy(v) for k,v in payload.items()
                       if k.endswith('_id') or k == 'mentioned_ids'},
                time_view=deepcopy(package.get('time_view','current_record')),
                source_ids=sorted({r['source_id'] for r in claim['source_refs']} |
                                  {s['id'] for r in package.get('reason_links',[]) for s in r['proof_sources']}))


def render_reason_links(package,names):
    """A later reviewed explanation is separate from the original expression."""
    reasons={r['id']:r for r in package.get('reasons',[])}
    lines=[]
    for rid in package.get('canonical_reason_ids',[]):
        if rid in reasons:lines.append('仍有依据的原因记录：'+_render_claim(reasons[rid],names,include_qualification=False))
    for link in package.get('reason_links',[]):
        reason=reasons.get(link['reason_id'])
        if not reason:raise ValidationError('causal_reason_unavailable')
        lines.append('后来核准的原因记录：'+_render_claim(reason,names,include_qualification=False))
        for source in link['proof_sources']:
            role={'assistant':'AI','user':'用户'}[source['role']]
            lines.append(f"{names[source['speaker_id']]}（{role}）对此关系的获准原话片段："+
                         '；'.join('『'+s['text']+'』' for s in source['spans']))
    return ('\n'+'\n'.join(lines)) if lines else ''


def bind(segment, packages):
    """Legacy text is replaced by canonical rendering, never certified as true."""
    ids = segment['evidence_ids']
    if not ids or len(ids) != len(set(ids)) or any(cid not in packages for cid in ids):
        raise ValidationError('statement_evidence_unavailable')
    expected = [contract(packages[cid]) for cid in ids]
    if 'uses' in segment:
        uses = deepcopy(segment['uses'])
        if not isinstance(uses,list) or len(uses) != len(expected):
            raise ValidationError('statement_contract_mismatch')
        by_id = {}
        for row in uses:
            if not isinstance(row,dict) or set(row) != set(expected[0]) or not isinstance(row['claim_id'],str):
                raise ValidationError('statement_contract_mismatch')
            for key in ('fields','source_ids'):
                value=row[key]
                if (not isinstance(value,list) or any(not isinstance(v,str) for v in value)
                        or len(value)!=len(set(value))):
                    raise ValidationError('statement_contract_mismatch')
                row[key]=sorted(value)
            if row['claim_id'] in by_id:
                raise ValidationError('statement_contract_mismatch')
            by_id[row['claim_id']]=row
        if any(by_id.get(want['claim_id'])!=want for want in expected):
            raise ValidationError('statement_contract_mismatch')
    return expected


def render(package, names):
    # The delivery layer handles expression-only stances separately. Raw old
    # assertions/causes must not be passed into the general renderer.
    if package.get('expression_only'):
        raise ValidationError('expression_requires_narrow_renderer')
    claim = package['claim']
    text = '这条已核记录中，' + _render_claim(claim,names,include_qualification=False)
    # Qualifications belong to their real speaker and are not additional
    # narrator assertions. Never use the unprojected claim.assertion here.
    for source in package['sources']:
        if source.get('quotation_withheld'):continue
        parts = [span['text'] for span in source.get('spans',[])]
        if not parts:
            raise ValidationError('statement_source_ranges_missing')
        role = {'assistant':'AI','user':'用户','tool':'工具','system':'系统'}[source['role']]
        text += f"\n{names[source['speaker_id']]}（{role}）的获准原话片段：" + '；'.join(f'『{part}』' for part in parts)
    return text


def receipt(package, use, text):
    """Actual emitted fields and permitted ranges, captured before send."""
    return dict(**deepcopy(use), version=package['claim']['version'],
                kind=package['claim']['kind'], basis=package['claim']['basis'],
                domain=package['claim']['domain'], values=deepcopy(package['claim']['payload']),
                source_ranges=[dict(source_id=s['id'], version=s['version'],
                                    speaker_id=s['speaker_id'], role=s['role'],
                                    spans=deepcopy(s.get('spans',[])),
                                    quotation_withheld=bool(s.get('quotation_withheld')))
                               for s in package['sources']],
                reason_links=deepcopy(package.get('reason_links',[])),text=text)


_HISTORY = re.compile(r'上次|那次|以前|曾经|当时|去年|前年|你还记得|我记得|我们说好|你答应过|你说过|我说过|\d{4}年|'
                      r'\b(?:last (?:time|year|week)|used to|remember when|you (?:said|promised)|we agreed)\b', re.I)
_STANCE = re.compile(r'(?:你|他|她|您|他们|她们).{0,12}(?:一直|仍然|还是|已经|其实|不再|很|非常|不|没)?'
                     r'(?:喜欢|讨厌|反感|原谅|信任)|\b(?:you|she|he) (?:still |no longer |always )?(?:like|hate|trust|forgave)\b', re.I)
_ASSERT = re.compile(r'因为|所以|导致|做过|已经|仍然|还是|就是|偷|骗|撒谎|删|转发|借走|还给|完成|答应|原谅|喜欢|讨厌|反感|承诺|'
                     r'\b(?:stole|lied|deleted|forwarded|borrowed|returned|promised|because|completed)\b', re.I)
_PRONOUN_FACT = re.compile(r'(?:他|她|你)(?:们)?[^。！？!?\n]{0,12}(?:偷|骗|撒谎|删|转发|借走|还给|做过|完成|答应过)|'
                           r'\b(?:he|she|you)\b.{0,24}\b(?:stole|lied|deleted|forwarded|borrowed|returned|promised|completed)\b', re.I)


def free_text_issue(text, entities=(), *, allowed_questions=()):
    """Catch obvious undeclared facts, not a general semantic classifier.

    Ordinary present-tense comfort stays free. A question mark does not exempt
    a false premise. Only exact, already-bound clarification wording is exempt.
    """
    if text in allowed_questions:
        return None
    for clause in re.split(r'[，,。；;！？!?\n]',text):
        clause = clause.strip()
        # Exempt the non-assertive clause only, never the remainder of a reply.
        # A condition or promise of comfort cannot license an appended old case.
        if re.fullmatch(r'(?:你)?(?:如果|要是)(?:不)?喜欢(?:这样|这个|它)?|'
                        r'你(?:不需要|不用|不必)(?:马上|立刻|现在)?(?:原谅|喜欢|信任)(?:他|她|任何人)|'
                        r'我(?:不会|不想|不愿)(?:逼|要求|强迫)你(?:原谅|喜欢|信任)(?:他|她|任何人)|'
                        r'不管(?:以前|过去|之前)发生过什么',clause):
            continue
        if _HISTORY.search(clause):
            return 'undeclared_history'
        if _STANCE.search(clause):
            return 'undeclared_stance'
        if _PRONOUN_FACT.search(clause):
            return 'undeclared_person_fact'
        if _ASSERT.search(clause) and any(e['name'] and e['name'] in clause for e in entities):
            return 'undeclared_person_fact'
    return None

"""Bind a proposed preference to the user's own words before consolidation.

The host's source establishes scope. Model quotes only select evidence inside
that scope. No new claim, opposite preference or user question is generated.
"""
import re

from .recall_intent import _unquoted

# These are scope cues for Chinese messages, not a general semantic parser.
_PREFERENCE = re.compile(r'喜欢|喜爱|喜好|爱好|偏好|偏爱|口味|讨厌|厌恶|反感|钟爱|热爱|爱')
_MARKDOWN = re.compile(r'(?m)^[ \t]*[>＞][^\n]*')
_END = '，,。！？!?；;\n'
_PART = re.compile(r'[^，,。！？!?；;\n]+[，,。！？!?；;\n]*')
_CONTRAST = re.compile(r'(?:但是|可是|不过|然而|但)(?=[我你他她])')
_ATTRIBUTED = re.compile(r'(?:是|是由|这是|这话是)(?:你|他|她)(?:说|写|讲)|(?:你|他|她)的原话')
_TAG = re.compile(r'(?:这话|这句|那话|那句|这|那)?(?:又|也|真|到底)?(?:是)?'
                  r'(?:(?:你|他|她)(?:说的|写的|讲的|的原话)|真的|对|是|对不对|是不是|没错)(?:吗|吧|啊|呀|么|呢)?')
_NEGATIVE = re.compile(r'不|没|无|未|讨厌|厌恶|反感')
_DISLIKE = re.compile(r'讨厌|厌恶|反感')
_ASK = re.compile(r'[?？]|[吗么呢嘛]$|什么时候|怎么会|谁说')
_SPEECH = re.compile(r'说|讲过|声称|写道|转述|复述|引用|原话')
_OTHER = re.compile(r'你|他|她')
_QUOTE_INTRO = re.compile(r'(?:说|写|讲)(?:过|道)?[：:]\s*$')


def _visible(text):
    return _MARKDOWN.sub(lambda m: ' ' * len(m.group()), _unquoted(text))


def _direction(prefix, marker):
    # A negated dislike doesn't establish liking. Double negations and
    # intervening verbs need interpretation, not sign arithmetic.
    verbs = list(_SPEECH.finditer(prefix))
    if verbs:
        prefix = prefix[verbs[-1].end():]
    if _DISLIKE.fullmatch(marker):
        return 0 if re.search(r'(?:不|没|未)(?:太|再|怎么|是|有)?$', prefix) else -1
    if re.search(r'(?:不(?:太|再|怎么|那么|是很)?|没有那么|没有|未)$', prefix):
        return -1
    return 0 if _NEGATIVE.search(prefix) else 1


def _scope(text):
    masked = _CONTRAST.sub(lambda m: '，' * len(m.group()), _visible(text))
    parts = list(_PART.finditer(masked))
    inherit = True
    for i, m in enumerate(parts):
        body = m.group().rstrip(_END)
        # Carry the implicit subject forward even across a skipped clause.
        prior_self = inherit
        marker = _PREFERENCE.search(body)
        if not marker:
            continue
        owner = _holder(body[:marker.start()])
        if owner != 'omitted':
            inherit = owner == 'self'
        end = m.start() + len(m.group().rstrip('，,'))
        prev = parts[i - 1].group() if i else ''
        following = parts[i + 1].group() if i + 1 < len(parts) else ''
        if not body.strip() or _ATTRIBUTED.search(body):
            continue
        if m.group().endswith(('，', ',')) and _TAG.fullmatch(following.rstrip(_END).strip()):
            if _ASK.search(following) or _ATTRIBUTED.search(following) or _OTHER.search(following):
                continue
        prefix = body[:marker.start()]
        # Quotation by a different speaker, including a line break after
        # the colon. A speech verb alone says nothing about authorship.
        if _QUOTE_INTRO.search(prev.rstrip()) and not prev.lstrip().startswith('我'):
            continue
        verb = _SPEECH.search(prefix)
        if verb and (_OTHER.search(prefix[:verb.start()]) or
                     re.search(r'(?:没|未|从未)(?:有)?$', prefix[:verb.start()])):
            continue
        if _ASK.search(m.group().strip()):
            # A matrix question may contain a declarative complement.
            # Require review whenever the object and the question differ.
            if _ASK.search(prefix) or not (verb or _OTHER.search(body[marker.end():])):
                continue
        yield m.start(), end, body, prior_self


# Check the grammar around the evidence, not a list of names or products.
# An explicit subject must reach the predicate without an intervening noun.
_MODIFIERS = re.compile(
    r'(?:自己|本人|其实|确实|真的?|是|挺|倒|可|也|都|还|最|更|尤其|特别|非常|很|太|比较|'
    r'一直|仍然|依然|仍|现在|平时|才|就|并|不|再|没|有|那么|怎么|算|真心)*')
_JOIN = re.compile(r'以及|还有|[、和与跟]')
_CARRIER = re.compile(r'(?:的?是)?(?:吃|喝|听|看|用|去|读|玩|做|穿|坐)?')
_ENDING = re.compile(r'(?:了|的|啊|呀|啦|呢|吧|嘛|吗|哦|哇|！|!)*(?:这件事.*)?')
_LINK = re.compile(r'(?:但是|可是|不过|然而|但|而且|而|也|还|就|却|又)*')


def _holder(prefix):
    """Return self, omitted, or unknown for the subject of this predicate."""
    prefix = prefix.strip()
    if _MODIFIERS.fullmatch(prefix[_LINK.match(prefix).end():].strip()):
        return 'omitted'
    for m in re.finditer(r'我们(?:俩)?|我|人家', prefix):
        tail = prefix[m.end():].strip()
        if _MODIFIERS.fullmatch(tail) or re.fullmatch(r'[和跟与].+都', tail):
            return 'self'
    return 'unknown'


def _object_slot(left, right):
    """Match a whole list member, including a short verb complement."""
    before = _JOIN.split(left)[-1].strip()
    return bool(_CARRIER.fullmatch(before) and
                (_JOIN.match(right.lstrip()) or _ENDING.fullmatch(right.strip())))


def _predicates(masked):
    """Keep each predicate with its own subject and list of objects."""
    previous = None
    for m in _PREFERENCE.finditer(masked):
        if previous is None:
            prefix = masked[:m.start()]
        else:
            between = masked[previous.end():m.start()]
            link = re.search(r'(?:但是|可是|不过|然而|但|却|又|也|还|而|我|不)[^•]*$', between)
            if not link:
                # A verb-like character within a noun is not a new clause.
                continue
            yield prefix, previous, previous.end() + link.start()
            prefix = link.group()
        previous = m
    if previous is not None:
        yield prefix, previous, len(masked)


def _supports(phrase, body, targets, sign, *, inherit=True):
    if not all(isinstance(t, str) and t for t in targets):
        return False
    # Protect complete object spans before scanning for verbs. Use the
    # original offsets even for titles inside quotation marks.
    obj = r'(?:的)?'.join(re.escape(t) for t in targets)
    spans = [m.span() for m in re.finditer(obj, body)]
    spans += [m.span() for m in re.finditer(r'\x00+', body)
              if len(targets) == 1 and phrase[m.start():m.end()].strip('“”‘’「」『』"\'') == targets[0]]
    if not spans:
        return False
    masked = list(body)
    for start, end in spans:
        masked[start:end] = '•' * (end - start)
    masked = ''.join(masked)
    for i, (before, m, limit) in enumerate(_predicates(masked)):
        # An item before the verb can be the topic, not the subject.
        # Keep the prior subject for that reading until the item is removed.
        prior_self = inherit
        holder = _holder(before)
        if holder != 'omitted':
            inherit = holder == 'self'
        if _direction(before, m.group()) != sign:
            continue
        for start, end in spans:
            if m.end() <= start < limit and inherit:
                if _object_slot(masked[m.end():start], masked[end:limit]):
                    return True
            elif not i and end <= m.start() and _ENDING.fullmatch(masked[m.end():].strip()):
                # Fronted topic, e.g. 画画和做陶器我都喜欢.
                suffix = masked[end:m.start()]
                if masked[:start].strip() == '我对' and _MODIFIERS.fullmatch(suffix):
                    return True
                if _JOIN.match(suffix) and holder == 'self':
                    suffix = suffix[suffix.rfind('我'):]
                if suffix and _object_slot(masked[:start], '') and (
                        _holder(suffix) == 'self' or (prior_self and _holder(suffix) == 'omitted')):
                    return True
    return False


def _slices(text, targets, sign):
    for start, end, body, inherit in _scope(text):
        clause = text[start:end].strip()
        marker = _PREFERENCE.search(body)
        if _supports(text[start:end], body, targets, sign, inherit=inherit):
            yield clause
        elif marker.end() == len(body.rstrip()) and not any(v in body for v in targets):
            # A reply can affirm its own preceding question by ellipsis.
            # Only the contiguous pair can supply the missing object.
            before = text[:start].rstrip()
            if not before.endswith(('?', '？', '，', ',')):
                continue
            q = max(before.rfind('?'), before.rfind('？'))
            if q < 0 or re.search(r'[。！!；;\n]', before[q + 1:]) or _PREFERENCE.search(before[q + 1:]):
                continue
            left = max(before.rfind(ch, 0, q) for ch in '。！？?!；;\n') + 1
            pair = text[left:end].strip()
            question = before[left:q]
            if (_holder(body[:marker.start()]) == 'self'
                    and _supports(question, _visible(question), targets, sign)
                    and _direction(body[:marker.start()], marker.group()) == sign):
                yield pair


def _plain_stance(text):
    if _visible(text) != text or _ASK.search(text) or _SPEECH.search(text):
        return False
    # An adverb between a first-person subject and a verb is compatible
    # with a direct stance. A possessive noun such as 我朋友 is not.
    clauses = [part for part in _PART.findall(text) if _PREFERENCE.search(part)]
    return bool(clauses) and all(
        re.search(r'^(?:所以|因为|现在)?我(?:仍然|仍|依然|一直|现在|很|也|确实|还|太|不|再|没那么)*$'
                  r'|^(?:现在)?我对.+$', part[:_PREFERENCE.search(part).start()])
        or (i > 0 and re.fullmatch(r'(?:但|还是|也|不)+', part[:_PREFERENCE.search(part).start()]))
        for i, part in enumerate(clauses))


def _fields(candidate, sources, store, scope, *, reviewing=False):
    if candidate['domain'] != 'reality' or candidate['kind'] not in ('fact', 'stance'):
        return None
    p = candidate['payload']
    refs = [sources[r['source_id']] for r in candidate['source_refs']]
    if candidate['kind'] == 'stance':
        # Person stances already have their own holder, aspect, intensity,
        # reason and quotation review. Preserve that contract and the full
        # evidence graph for a direct first-person stance. Only disambiguate
        # possible quoted, indirect or contested expressions here.
        if not any(s['role'] == 'user' and _PREFERENCE.search(s['text']) for s in refs):
            return None
        if (p.get('aspect') or p.get('reason_keys') or p.get('intensity')) and all(
                _plain_stance(s['text']) for s in refs):
            # A typed qualifier may be normalized. Check its direction
            # separately without shortening the existing quotation graph.
            sign = -1 if p['polarity'] == 'negative' else 1
            if not reviewing or all(
                    any(_direction(body[:m.start()], m.group()) == sign
                        for _, _, body, _ in _scope(ref['quote']) for m in _PREFERENCE.finditer(body))
                    for ref in candidate['source_refs']):
                return None
        with store._lock:
            value = store._entity(scope, p['target_id'])['name']
        targets = [value] + ([str(p['aspect'])] if p.get('aspect') else [])
        return p['holder_id'], targets, -1 if p['polarity'] == 'negative' else 1
    value = str(p['object'])
    if not _PREFERENCE.search(str(p['predicate'])) and not any(
            value in part and _PREFERENCE.search(part) for s in refs for part in _PART.findall(s['text'])):
        return None
    return p['subject_id'], [value], -1 if _NEGATIVE.search(str(p['predicate'])) else 1


def bind(candidate, sources, store, scope):
    """Narrow the proposal, never changing the original message or other rows."""
    fields = _fields(candidate, sources, store, scope)
    if not fields:
        return True
    owner, targets, sign = fields
    # The account that owns the store may not be the speaker.
    if candidate['basis'] == 'reported' and all(
            sources[r['source_id']]['speaker_id'] != owner for r in candidate['source_refs']):
        return True
    bound = []
    for ref in candidate['source_refs']:
        src = sources[ref['source_id']]
        if src['speaker_id'] != owner:
            return False
        if src['role'] != 'user':
            continue
        text, quote = src['text'], ref['quote']
        spans = list(_slices(text, targets, sign))
        # Preserve object and polarity. Never adopt a wider, different
        # occurrence just because the extractor clipped a misleading quote.
        match = next((span for span in spans if span in quote or
                      (span.rstrip(_END) in quote and text.count(span.rstrip(_END)) == 1) or
                      (quote in span and all(t in quote for t in targets) and text.count(quote) == 1)), None)
        if not match or len(match) > 2000:
            return False
        if match not in quote and match.rstrip(_END) in quote:
            match = match.rstrip(_END)
        revised = dict(ref, quote=match)
        if revised not in bound:
            bound.append(revised)
    if not bound:
        return True
    intensity = candidate['payload'].get('intensity')
    if intensity and not any(intensity['original_wording'] in r['quote'] for r in bound):
        return False
    candidate['source_refs'] = bound
    return True


GUIDANCE = """先看完整原话和前一句，逐项判断说话人是否在表达自己的喜好。前一句只供理解，证据只从当前原话里取。
别人喜欢、纠正误记、转述、假设、表演、反话、质疑都不能单独证明本人喜欢或讨厌。否定一方也不等于承认反面。
本人可以强调、重申、口语自称、与别人共同喜欢，也可能在追问对方为何忘记自己说过的话。分清质疑喜好本身和强调已经说过。
提取出的分句只是待核材料。支持时逐字照抄该分句，保留原来的自称、语气、条件、否定和对象。当前消息内先问再明确肯定时，若答句省了对象，连同前面的问句抄。禁止改写、概括或拼接。
每个对象独立判断。无法逐字举证、语义不确定或候选扩大了原意时，只舍弃这一项。"""

REVIEW = """
对 preference_checks 中列出的 key，额外执行以下核对。current 和 previous 指向 sources 里的消息编号。按 source_refs 顺序核对每条完整消息以及候选 quote。
""" + GUIDANCE + """
这些 key 的复核结果额外附 self_quotes 字段，值为按 source_refs 顺序逐字抄出的字符串数组。全部有依据才 approve，否则 reject，理由用 unsupported_content，self_quotes 为空数组。其余 key 保持原有格式。"""


def checklist(candidates, sources, store, scope):
    """Link only messages already visible to this review, in the same conversation."""
    previous = {}
    last = None
    for sid, src in sources.items():
        if last is not None:
            prior = sources[last]
            if (all(prior.get(k) == src.get(k) for k in ('session_id', 'scene', 'channel', 'domain'))
                    and str(prior.get('occurred_at', '')) <= str(src.get('occurred_at', ''))):
                previous[sid] = last
        last = sid
    checks = {}
    for c in candidates:
        if not all(r['source_id'] in sources for r in c['source_refs']):
            continue
        fields = _fields(c, sources, store, scope, reviewing=True)
        if not fields:
            continue
        owner, targets, sign = fields
        if not all(sources[r['source_id']]['role'] == 'user' and
                   sources[r['source_id']]['speaker_id'] == owner for r in c['source_refs']):
            continue
        checks[c['key']] = dict(targets=targets, direction=sign, messages=[
            dict(current=r['source_id'], previous=previous.get(r['source_id'])) for r in c['source_refs']])
    return checks


def copied(candidate, sources, store, scope, quotes):
    """The reviewer can select a literal excerpt but never replace the host's evidence."""
    fields = _fields(candidate, sources, store, scope)
    refs = candidate['source_refs']
    if not fields or not isinstance(quotes, list) or not refs or len(refs) != len(quotes):
        return False
    owner, targets, sign = fields
    for ref, proof in zip(refs, quotes):
        src = sources[ref['source_id']]
        if src['role'] != 'user' or src['speaker_id'] != owner or src['domain'] != 'reality':
            return False
        span = ref['quote']
        if not isinstance(proof, str) or not proof.strip() or proof not in span or span not in src['text']:
            return False
        if not all(isinstance(value, str) and value in proof for value in targets):
            return False
        if not any(span == s or span == s.rstrip(_END) for s in _slices(src['text'], targets, sign)):
            return False
        # A person's name on the subject side cannot become the target
        # just because the current user is the one who typed the message.
        marker = _PREFERENCE.search(_visible(span))
        if (marker and targets[0] in span[:marker.start()] and '我' not in span[:marker.start()]
                and span[marker.end():].rstrip(_END) == '我'):
            return False
        if not any(_slices(proof, targets, sign)):
            return False
    return True


def reviewed(candidate, sources, store, scope, row):
    """Compatibility for old adapters that can approve a plain literal declaration only."""
    if 'self_quotes' in row:
        return copied(candidate, sources, store, scope, row['self_quotes'])
    if candidate['kind'] != 'fact':
        return False
    p = candidate['payload']
    # Legacy adapters can only confirm literal, unqualified assertions.
    # A free-form predicate is untrusted too. Never treat it as a cue.
    verb = p['predicate']
    if not isinstance(verb, str) or not (verb == '爱吃' or _PREFERENCE.fullmatch(verb.removeprefix('不'))):
        return False
    quotes = []
    for ref in candidate['source_refs']:
        q = ref['quote']
        text = sources[ref['source_id']]['text']
        before = text.partition(q)[0].rstrip()
        contrast = any(m.end() == len(before) for m in _CONTRAST.finditer(before + q))
        if before and before[-1] not in '。！？?!；;\n' and not contrast:
            # An additive clause may follow another explicit self-report.
            prior = _PART.findall(before)
            if not prior or not re.match(r'我(?:也|确实|其实)?' + re.escape(verb), prior[-1]):
                return False
        match = re.fullmatch(r'(?:我(?:也|确实|其实)?|也)' + re.escape(verb) + r'(.+)', q.rstrip('。！!'))
        if not match:
            return False
        objects = [o.strip('“”「」') for o in match[1].split('和')]
        if p['object'] not in objects or not all(objects):
            return False
        quotes.append(q)
    return copied(candidate, sources, store, scope, quotes)

"""Bind a proposed preference to the user's own words before consolidation.

The host's source establishes scope. Model quotes only select evidence inside
that scope. No new claim, opposite preference or user question is generated.
"""
import re

from .recall_intent import _unquoted

# These are scope cues for Chinese messages, not a general semantic parser.
_REPORT = re.compile(r'说|讲过|声称|写(?:道|过|的)|提到|转述|复述|引用|原话|以为|(?:你|他|她)(?:觉得|认为|记得)')
_QUESTION = re.compile(r'[?？]|[吗么呢嘛](?=\s*(?:[。！!，,；;\n]|$))|难道|怎么会|为什么|何时|什么时候|怎么可能|是不是|是否|哪(?:里|儿|有|次)|谁说')
_PREFERENCE = re.compile(r'喜欢|喜爱|喜好|爱好|偏好|偏爱|口味|讨厌|厌恶|反感|钟爱|热爱|爱')
_NEGATIVE = re.compile(r'不(?:太|再|怎么|那么|是很)?(?:喜欢|喜爱|爱)|讨厌|厌恶|反感|没(?:有)?那么喜欢')
_MARKDOWN = re.compile(r'(?m)^[ \t]*[>＞][^\n]*')
_END = '，,。！？!?；;\n'
_PART = re.compile(r'[^，,。！？!?；;\n]+[，,。！？!?；;\n]*')
_CONTRAST = re.compile(r'(?:但是|可是|不过|然而|但)(?=[我你他她])')
_ATTRIBUTED = re.compile(r'(?:是|是由|这是|这话是)(?:你|他|她)(?:说|写|讲)|(?:你|他|她)的原话')
_INTRO = re.compile(r'(?:说|讲|写|提到|转述|引用|原话)(?:过|道|的是)?[：:，,]\s*$')
# Only a complete tag qualifies the preceding clause. A following topic
# such as "你说的那件事我没试过" has its own object and must remain local.
_TAG = re.compile(r'(?:这话|这句|那话|那句|这|那)?(?:又|也|真|到底)?(?:是)?'
                  r'(?:(?:你|他|她)(?:说的|写的|讲的|的原话)|真的|对|是|对不对|是不是|没错)(?:吗|吧|啊|呀|么|呢)?')
_SELF = re.compile(r'(?:我(?!们)|本人)')
_FOLLOW = re.compile(r'^(?:也|还|更|同样|并且|而且|又|但|却|只|最|不)')


def _statements(visible):
    """Yield verbatim intervals. A coordinated clause may inherit a subject
    only from an assertion, never across an attribution or a question.
    """
    # A change of speaker after a contrast can start its own clause even
    # when the user omitted the comma. Keep all source offsets unchanged.
    boundaries = _CONTRAST.sub(lambda m: '，' * len(m.group()), visible)
    parts = list(_PART.finditer(boundaries))
    start = None
    for i, match in enumerate(parts):
        part = match.group()
        body = part.rstrip(_END)
        comma = part.endswith(('，', ','))
        marker = _PREFERENCE.search(body)
        if (not marker or _QUESTION.search(part) or _REPORT.search(body[:marker.start()])
                or _ATTRIBUTED.search(body)
                or (i and _INTRO.search(parts[i-1].group()))
                or (comma and i+1 < len(parts) and _TAG.fullmatch(parts[i+1].group().rstrip(_END).strip()))):
            start = None
            continue
        prefix = body[:marker.start()]
        if _SELF.search(prefix) and not re.search(r'你|他|她|假如|如果|要是|假设', prefix):
            start = match.start()
        elif start is None or not _FOLLOW.match(body.lstrip()):
            start = None
            continue
        end = match.start() + len(part.rstrip('，,'))
        yield start, match.start(), end, body
        if not comma:
            start = None


def _positions(value, phrase, body):
    # A quoted title can be an object, but inner words of a quoted claim
    # cannot become the object of an outside preference.
    if value:
        for match in re.finditer(re.escape(value), body):
            yield match.start()
    for match in re.finditer(r'\x00+', body):
        if phrase[match.start():match.end()].strip('“”‘’「」『』"\'') == value:
            yield match.start()


def _supports(phrase, body, targets, negative):
    # Attach polarity to the relation nearest the target, not to the whole
    # message ("I like X but dislike Y"). An object can be fronted.
    markers = list(_PREFERENCE.finditer(body))
    positions = [list(_positions(value, phrase, body)) for value in targets]
    if not all(positions):
        return False
    for i, marker in enumerate(markers):
        left = markers[i-1].end() if i else 0
        right = markers[i+1].start() if i+1 < len(markers) else len(body)
        if negative != bool(_NEGATIVE.search(body[left:marker.end()])):
            continue
        lo = marker.end() if i else 0
        if all(any(lo <= pos < right for pos in offsets) for offsets in positions):
            return True
    return False


def _bound_quote(text, visible, quote, targets, negative):
    for start, local, end, body in _statements(visible):
        if not _supports(text[local:end], body, targets, negative):
            continue
        # Do not expand the model's evidence. Keep punctuation when available
        # so identical words in a report and an answer remain distinguishable.
        clause = text[start:end].strip()
        for span in (clause, clause.rstrip(_END)):
            if span and span in quote and text.count(span) == 1:
                return span
        if quote in clause and text.count(quote) == 1 and all(v in quote for v in targets):
            return quote
    return None


def bind(candidate, sources, store, scope):
    """Keep unsupported proposals in history only, without updating the profile."""
    if candidate['domain'] != 'reality' or candidate['kind'] not in ('fact', 'stance'):
        return True
    p = candidate['payload']
    stance = candidate['kind'] == 'stance'
    owner = p['holder_id' if stance else 'subject_id']
    refs = []
    for ref in candidate['source_refs']:
        src = sources[ref['source_id']]
        refs.append(ref)
        if src['role'] != 'user' or src['speaker_id'] != owner:
            continue
        text = src['text']
        visible = _MARKDOWN.sub(lambda m: ' ' * len(m.group()), _unquoted(text))
        if visible == text and not (_REPORT.search(text) or _QUESTION.search(text)):
            continue
        if stance:
            with store._lock:
                target = store._entity(scope, p['target_id'])['name']
            targets = [target] + ([str(p['aspect'])] if p.get('aspect') else [])
            negative = p['polarity'] == 'negative'
        else:
            value = str(p['object'])
            # Classification does not depend solely on the model's predicate.
            if not _PREFERENCE.search(str(p['predicate'])) and not any(
                    value in part and _PREFERENCE.search(part) for part in _PART.findall(text)):
                continue
            targets = [value]
            negative = bool(_NEGATIVE.search(str(p['predicate'])))
        quote = _bound_quote(text, visible, ref['quote'], targets, negative)
        if not quote:
            return False
        refs[-1] = dict(ref, quote=quote)
    intensity = p.get('intensity')
    if intensity and not any(intensity['original_wording'] in ref['quote'] for ref in refs):
        return False
    candidate['source_refs'] = refs
    return True

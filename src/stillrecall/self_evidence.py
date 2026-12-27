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
_SPEECH = re.compile(r'说|讲(?!究|话|座|故事)|声称|写道|转述|复述|引用|原话')
_OTHER = re.compile(r'你|他|她')
_QUOTE_INTRO = re.compile(r'(?:说|写|讲)(?:过|道)?[：:]\s*$')
# Fixed phrases whose 不 or 没 leaves the preference itself untouched.
_NEUTRAL = re.compile(r'没想到|想不到|不得不(?:说|承认)|不瞒你说|不骗你|不知道?(?:为什么|为啥|怎么)|怪不得|'
                      r'不管怎么?(?:样|说)|不光|不但|不仅|不止|不是(?:都|早就?|已经|明明)?(?:知道|晓得|清楚)')
# 小满说我喜欢踩水，说得没错 turns someone else's words into the speaker's own.
_ENDORSED = re.compile(r'(?:这话|这|那)?(?:倒是?|确实|还真)?(?:[说讲]得)?(?:很|挺|真|一点)?(?:没错|不错|没说错|对|不假|准|是真的)(?:的|了|啊|呀|呢)*|确实(?:是|如此|这样)?')
# A listener in 我跟你讲过 does not make 你 the speaker. Negating the
# report still applies to the whole clause, even with a trailing 确实.
_LISTENER = r'(?:跟|和|对|向)(?:你|他|她)们?(?:都|早就?)?'
_I_TOLD = re.compile(r'我(?:可|又|都|早就?|已经|明明|刚才?|不是|是)*' + _LISTENER)
# The recipient of a denied report may also be named (没跟小满说).
_DENIED_REPORT = re.compile(r'(?:没|未)有?(?:[跟和对向][^\W\d_]{1,12})?(?:' + _SPEECH.pattern + ')')
# Only a reminder addressed to the listener implies shared knowledge.
_KNOWN = re.compile(r'(?:你们?[^我你他她]*)?(?:忘了|忘记了?|记得|知道|晓得)')
# Under these verbs 我喜欢 is supposed, written down or wished for.
_SUPPOSED = re.compile(r'以为|[记写说看想听认]成|当(?:成|作|是|着)?$|梦[见到里中]|假装|装作|但愿|希望|巴不得|恨不得|好像|仿佛|据说|听说|默认|谣|如果|要是|假如|假设|倘若|万一|除非|'
                       r'[上里面](?:都|还|也)?[写印标登贴刻记填](?:着|的是?)?|台词')
_OPINION = re.compile(r'觉得|认为|猜|怀疑|断定')
# Reading lines aloud. A question about a rehearsal isn't an instruction.
_READING = re.compile(r'(?:照着?|跟着?我)(?:念|读|说)|[念读背][^，,。！？!?；;\n]{0,6}台词|台词[是里写]')
# 小满说，我喜欢踩水 may be her words. 老实说 and 我跟你说 only introduce mine.
_TOLD = re.compile(r'(?:说|讲|写|念叨|喊|唱)(?:过|道|了|着)?$|(?:替|帮|代)[^我]{1,6}(?:答|说|回|写|问)的?$')
_OWN_WORDS = re.compile(r'(?:.*[，,。！？!?；;\n])?(?:我(?!妈|爸|哥|姐|弟|妹|朋友|同学|同事|家|替|帮|代).*|(?:不管|无论|随便|任凭).*|.*(?:老实|所以|总|不得不|坦白|话|再|可以|应该|比如|按理|认真|严格|'
                        r'简单|来|实话|这么|那么|真心|过来|要我|听我|不瞒你|别|就是|不好|难)|跟你|和你|对你)(?:说|讲)')
_KIN = (r'(?:男朋友|女朋友|朋友|闺蜜|同学|同事|室友|舍友|老师|老板|邻居|老公|老婆|对象|孩子|儿子|女儿|'
        r'妈妈?|爸爸?|爷爷|奶奶|外公|外婆|姥姥|姥爷|叔叔|阿姨|舅舅|姑姑|[表堂]?(?:哥哥?|姐姐?|弟弟?|妹妹?)|师[兄姐弟妹]|猫|狗)')
_TOPIC = r'(?:还有|以及|加上|包括|至于|轮到|换成|说到|而|但是?|不过|可是?)?'
_PARTICLE = r'(?:嘛|呢|啊|呀|哈|么|吧)?'
_SELF_TOPIC = re.compile(_TOPIC + r'(?:我们?|咱们?)(?:俩|两个|自己|本人|个人|这个?人|这边)?' + _PARTICLE)


def _visible(text):
    return _MARKDOWN.sub(lambda m: ' ' * len(m.group()), _unquoted(text))


def _direction(prefix, marker):
    # A negated dislike doesn't establish liking. Double negations and
    # intervening verbs need interpretation, not sign arithmetic.
    verbs = list(_SPEECH.finditer(prefix))
    if verbs:
        prefix = prefix[verbs[-1].end():]
    prefix = _NEUTRAL.sub('', prefix)
    if _DISLIKE.fullmatch(marker):
        return 0 if re.search(r'(?:不|没|未)(?:太|再|怎么|是|有)?$', prefix) else -1
    if re.search(r'(?:不(?:太|再|怎么|咋|大|那么|是很|是太|是特别)?|没有那么|没有|未)$', prefix):
        return -1
    return 0 if _NEGATIVE.search(prefix) else 1


def _topic(body, names):
    """Tell whose turn a clause such as 我嘛 or 小满呢 opens, if it opens one."""
    body = body.strip()
    if _SELF_TOPIC.fullmatch(body):
        return True
    known = '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True) if n)
    other = (r'(?:[我你他她咱]们?)?(?:家|的|那个|这个)*' + _KIN + (r'(?:%s)?' % known if known else '')
             + r'|[你他她]们?' + (r'|' + known if known else ''))
    # A name nobody registered still reads as a person after 我朋友 or 我同学.
    return False if re.fullmatch(_TOPIC + r'(?:' + other + r'|[我你他她]们?的?' + _KIN + r'[^\W\d_]{1,3}'
                                 r'|[我你他她咱]们?家(?!附近|楼|里|门|旁|那|这|外|对面)[^\W\d_]{1,3})'
                                 r'(?:自己|本人|这个?人)?' + _PARTICLE, body) else None


def _supposed(prefix):
    """Check what stands outside the innermost 我, never the statement itself."""
    outer = prefix[:max(prefix.rfind('我'), prefix.rfind('人家'))] if re.search('我|人家', prefix) else prefix
    opinion = _OPINION.search(outer)
    return bool(_SUPPOSED.search(outer) or opinion and _holder(outer[:opinion.start()]) == 'unknown')


def _scope(text, names=()):
    masked = _CONTRAST.sub(lambda m: '，' * len(m.group()), _visible(text))
    parts = list(_PART.finditer(masked))
    inherit = True
    reading = False
    for i, m in enumerate(parts):
        body = m.group().rstrip(_END)
        if i and not parts[i - 1].group().endswith(('，', ',')):
            reading = False
        marker = _PREFERENCE.search(body)
        # In 我喜欢念台词 the activity is the object, not a rehearsal cue.
        lead = body[:marker.start()] if marker else body
        reading = reading or bool(_READING.search(lead)) and not _ASK.search(m.group().strip())
        # Carry the implicit subject forward even across a skipped clause.
        prior_self = inherit
        if not marker:
            turn = _topic(body, names)
            # 我怕冷，喜欢待在家. The clause already says who is speaking.
            if turn is None and re.match(_TOPIC + r'我(?!们?的|家|' + _KIN + ')', body.strip()):
                turn = True
            inherit = inherit if turn is None else turn
            continue
        owner = _holder(body[:marker.start()])
        if owner != 'omitted':
            inherit = owner == 'self'
        end = m.start() + len(m.group().rstrip('，,'))
        prev = parts[i - 1].group() if i else ''
        following = parts[i + 1].group() if i + 1 < len(parts) else ''
        if reading or not body.strip() or _ATTRIBUTED.search(body) or _supposed(body[:marker.start()]):
            continue
        if m.group().endswith(('，', ',')) and _TAG.fullmatch(following.rstrip(_END).strip()):
            if _ASK.search(following) or _ATTRIBUTED.search(following) or _OTHER.search(following):
                continue
        prefix = body[:marker.start()]
        # Quotation by a different speaker, including a line break after
        # the colon. A speech verb alone says nothing about authorship.
        if _QUOTE_INTRO.search(prev.rstrip()) and not prev.lstrip().startswith('我'):
            continue
        told = prev.rstrip('，, ')
        if prev.endswith(('，', ',')) and _TOLD.search(told) and not _OWN_WORDS.fullmatch(told):
            continue
        verb = _SPEECH.search(prefix)
        endorsed = (m.group().endswith(('，', ',')) and not _ASK.search(following)
                    and _ENDORSED.fullmatch(following.rstrip(_END).strip()))
        if endorsed:
            end = parts[i + 1].start() + len(following.rstrip('，,'))
        asking = _ASK.search(m.group().strip())
        if verb:
            lead = prefix[:verb.start()]
            if _DENIED_REPORT.search(prefix):
                continue
            if _I_TOLD.fullmatch(lead):
                # A second report or a question about whether I ever said
                # it cannot use the first-person exception.
                if (_SPEECH.search(prefix, verb.end())
                        or (asking or _ASK.search(body)) and not _RESTATED.match(prefix)):
                    continue
            elif not endorsed and (_OTHER.search(lead) or
                    _holder(lead) == 'unknown' and not _OWN_WORDS.fullmatch(prefix[:verb.end()])):
                continue
        if asking:
            # A matrix question may contain a declarative complement.
            # Require review whenever the object and the question differ.
            outer, myself, _ = prefix.rpartition('我')
            known = myself and _KNOWN.fullmatch(outer)
            if _ASK.search(prefix) or not (known or verb or _OTHER.search(body[marker.end():])):
                continue
        yield m.start(), end, body, prior_self


# Check the grammar around the evidence, not a list of names or products.
# An explicit subject must reach the predicate without an intervening noun.
_MODIFIERS = re.compile(
    r'(?:自己|本人|其实|确实|真的?|是|挺|倒|可|也|都|还|最|更|尤其|特别|非常|很|太|比较|'
    r'一直|仍然|依然|仍|现在|平时|本来就|才|就|并|不|再|没|有|那么|怎么|算|'
    r'(?:原来)?(?:这么|如此)|蛮|超级?|好|巨|贼|可太|有点儿?|有些|相当|十分|格外|更加|极其|老|特|越来越|从来|一点儿?|丝毫|又|从小|打小|一向|向来|始终|总是|最近|已经|早就|'
    r'当然|果然|明明|偏偏?|只|唯独|简直|实在|的确|着实|根本|压根儿?|完全|反正|同样|一样|咋|大|没想到|不得不说|不仅|不但|不光|不只|打?(?:心底|心眼|心)里|(?:发自内心|由衷|真心)地?|([^\W\d_])\1地)*')
_JOIN = re.compile(r'以及|还有|[、和与跟]')
_CARRIER = re.compile(r'(?:上了?|的?是)?(?:吃|喝|听|看|用|去|读|玩|做|穿|坐)?')
_ENDING = re.compile(r'(?:就行|就对|(?:胜过|多过|多于|超过|比)[^，,]+|[很好]久|[^，,]{1,3}年|喜欢得[^，,]+)?(?:了|的|啊|呀|啦|呢|吧|嘛|吗|哦|哇|！|!)*(?:这件事.*)?')
_BARE = re.compile(r'(?:吃|喝|听|看|用|去|读|玩|做|穿)?(?:的|啊|呀|呢|哦|啦|哈|了|得很)*')
_LINK = re.compile(r'(?:但是|可是|不过|然而|但|而且|而|也|还|就|却|又)*')


_ADMIT = re.compile(r'(?:说|讲|答|回答|觉得|承认|发现|确定)(?:了|过|是)?')


def _modifiers(text, lead=''):
    # Overlapping words such as 偏 and 偏偏 make long repeats expensive to match.
    # Nobody needs more than this between 我 and 喜欢. Longer runs stay unknown.
    return len(text) <= 24 and re.fullmatch(lead + _MODIFIERS.pattern, text)


def _holder(prefix):
    """Return self, omitted, or unknown for the subject of this predicate."""
    prefix = prefix.strip()
    if _modifiers(prefix[_LINK.match(prefix).end():].strip()):
        return 'omitted'
    for m in re.finditer(r'我们(?:俩)?|我|人家', prefix):
        tail = prefix[m.end():].strip()
        # 我说喜欢 and 我承认喜欢 still leave 我 as the one who likes it.
        said = _ADMIT.search(tail)
        if said and _modifiers(tail[:said.start()]) and _modifiers(tail[said.end():]):
            return 'self'
        if _modifiers(tail) or _modifiers(tail, r'[和跟与].+(?:都|一样|一起)'):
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
                if masked[:start].strip() == '我对' and _modifiers(suffix):
                    return True
                if _JOIN.match(suffix) and holder == 'self':
                    suffix = suffix[suffix.rfind('我'):]
                if suffix and _object_slot(masked[:start], '') and (
                        _holder(suffix) == 'self' or (prior_self and _holder(suffix) == 'omitted')):
                    return True
    return False


def _shared(text, targets):
    """Is the target the one object that this unfinished sentence talks about liking?

    Whose preference it was, and which way, doesn't matter: 小满不喜欢踩水，我喜欢.
    """
    masked = _visible(text)
    # 雨声，我喜欢 names the object first, as a clause of its own.
    first = re.fullmatch(r'(.+?)(?:嘛|呢|啊|呀)?', masked.rstrip(_END))
    if len(targets) == 1 and first and first[1].strip() == targets[0]:
        return True
    # A new topic or another object between the two halves breaks the link.
    parts = _PART.findall(masked)
    if not parts or not all(targets) or any(_PREFERENCE.search(p) for p in parts[:-1]):
        return False
    body = parts[-1].rstrip(_END)
    for m in re.finditer(r'(?:的)?'.join(re.escape(t) for t in targets), body):
        hidden = body[:m.start()] + '•' * len(m.group()) + body[m.end():]
        for _, verb, limit in _predicates(hidden):
            if (verb.end() <= m.start() < limit and limit == len(hidden)
                    and _CARRIER.fullmatch(hidden[verb.end():m.start()].strip())
                    and _ENDING.fullmatch(hidden[m.end():].strip())):
                return True
    return False


def _slices(text, targets, sign, names=()):
    for start, end, body, inherit in _scope(text, names):
        clause = text[start:end].strip()
        marker = _PREFERENCE.search(body)
        if _supports(text[start:end], body, targets, sign, inherit=inherit):
            yield clause
        elif _BARE.fullmatch(body[marker.end():].strip()) and not any(v in body for v in targets):
            # A reply can affirm its own preceding question by ellipsis.
            # Only the contiguous pair can supply the missing object.
            before = text[:start].rstrip()
            if not before.endswith(('?', '？', '，', ',')):
                continue
            prefix = body[:marker.start()]
            left = max(text.rfind(ch, 0, start) for ch in '。！？?!；;\n') + 1
            if (_holder(prefix) == 'self' and _direction(prefix, marker.group()) == sign
                    and _shared(text[left:start], targets)):
                yield text[left:end].strip()
                continue
            q = max(before.rfind('?'), before.rfind('？'))
            if q < 0 or not re.fullmatch(r'(?:嗯+|是|对|没错)?[呀啊的啦]*[，, ]*', before[q + 1:].strip()):
                continue
            left = max(before.rfind(ch, 0, q) for ch in '。！？?!；;\n') + 1
            pair = text[left:end].strip()
            question = before[left:q]
            mine = _holder(body[:marker.start()])
            if ((mine == 'self' or mine == 'omitted' and '问我' in question)
                    and _shared(question, targets)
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


def _names(store, scope, owner):
    if store is None:
        return ()
    return tuple(e['name'] for e in store.list_entities(scope) if e['id'] != owner and e.get('name'))


def _previous(sources):
    """Pair each message with the one before it in the same conversation."""
    previous, last = {}, None
    for sid, src in sources.items():
        if last is not None:
            prior = sources[last]
            if (all(prior.get(k) == src.get(k) for k in ('session_id', 'scene', 'channel', 'domain'))
                    and str(prior.get('occurred_at', '')) <= str(src.get('occurred_at', ''))):
                previous[sid] = last
        last = sid
    return previous


def _asked_to_read(text):
    """Did this message hand over a line to read aloud? Questions about one don't."""
    for part in _PART.findall(_visible(text)):
        reading = _READING.search(part)
        if not reading:
            continue
        lead = part[:reading.start()]
        if _PREFERENCE.search(lead):
            continue
        if re.search(r'请|麻烦|轮到你|该你', lead) or (
                not _ASK.search(part.strip()) and not re.search(r'[我他她]|昨天|刚才|已经', lead)):
            return True
    return False


# Only an explicit return to the speaker ends a requested performance.
_BACK_TO_SELF = re.compile(r'(?:^|[。！？!?；;\n，,])\s*(?:说回我自己|说回我本人|跳出角色|退出角色)\s*[，,：:。！!；;\n]')


def _covers(text, span, proof, targets, sign, names):
    """Preserve the same evidence even if the reviewer copied extra words."""
    core = span.rstrip(_END)
    if not core or proof not in text:
        return False
    if proof in span:
        # A short reaffirmation may omit its introduction. An answer that
        # depends on a question, an object or an endorsement needs both halves.
        if core not in proof and len(_PART.findall(span)) != 1:
            return False
        return any(_slices(proof, targets, sign, names))
    # A wider excerpt must identify the same occurrence, including its
    # subject and direction. A repeated fragment elsewhere is ambiguous.
    return (core in proof and text.count(core) == 1
            and any(s.rstrip(_END) == core for s in _slices(proof, targets, sign, names)))


# Hints name a sentence shape the program can read. They never approve anything.
_RESTATED = re.compile(r'我(?:可|又)?不(?:是|都)(?:早就?|已经|都)?(?:跟你|和你|对你)?(?:说|讲|告诉)过?')
_REMEMBER = re.compile(r'(?:记得|知道|忘[了记]?)(?:了|的)?(?:(?:我[^，,。！？!?；;\n]*)?(?:吧|吗|么|没有?))?\s*[？?]')


def _outside(quote):
    """Return words standing before the innermost 我, when the program can't place them."""
    for part in _PART.findall(_visible(quote)):
        marker = _PREFERENCE.search(part)
        prefix = part[:marker.start()] if marker else ''
        outer = prefix[:max(prefix.rfind('我'), 0)].strip()
        if outer and _holder(outer) == 'unknown' and not _OWN_WORDS.fullmatch(outer):
            return outer
    return None


def _cue(text, quote):
    # Say how the shape usually reads and what would overturn it. An open
    # question alone made a small reviewer drop plain restatements.
    if _RESTATED.search(quote) and _ASK.search(quote):
        return '这种反问通常是本人在强调自己说过，喜好算本人的，整句照抄。后文改口、否认，或说的是别人，才拒绝。'
    if _REMEMBER.search(quote):
        return '通常是问对方还记不记得，喜好由说话人自己讲出，算本人的。后文改口、否认，或说的是别人，才拒绝。'
    parts = [p for p in _PART.findall(quote) if _PREFERENCE.search(p)]
    if len(parts) > 1 and _BARE.fullmatch(parts[-1][_PREFERENCE.search(parts[-1]).end():].rstrip(_END)):
        return '末句通常是本人的回答，省去的对象在前文。对象唯一明确就算有依据，连同前文一起抄。对象对不上、后文改口，或是反话，才拒绝。'
    at = text.find(quote)
    opening = text[max(text.rfind(ch, 0, at) for ch in '。！？?!；;\n') + 1:at].strip('，, ')
    marker = _PREFERENCE.search(quote)
    if opening and marker and _holder(quote[:marker.start()]) == 'omitted':
        return '这一小句没写主语，请沿前文核对说的是谁。'
    if any(_ENDORSED.fullmatch(p.rstrip(_END).strip()) for p in _PART.findall(quote)[1:]):
        return '后半句通常是本人认下前半句的说法，喜好算本人的，整句照抄。认同的是另一句话，或是反话、敷衍，才拒绝。'
    outer = _outside(quote)
    if outer:
        return f'核对「我」前面的 {len(outer)} 个字，区分转述、书面内容、假设、代答和本人自述。'
    return None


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
    names = _names(store, scope, owner)
    for ref in candidate['source_refs']:
        src = sources[ref['source_id']]
        if src['speaker_id'] != owner:
            return False
        if src['role'] != 'user':
            continue
        text, quote = src['text'], ref['quote']
        spans = list(_slices(text, targets, sign, names))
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
对 preference_checks 中列出的 key，额外执行以下核对。current 和 previous 指向 sources 里的消息编号。按 source_refs 顺序核对每条完整消息以及候选 quote。可选的 cue 只提示核对位置，不能作为证据或结论。
""" + GUIDANCE + """
这些 key 的复核结果额外附 self_quotes 字段，值为按 source_refs 顺序逐字抄出的字符串数组。全部有依据才 approve，否则 reject，理由用 unsupported_content，self_quotes 为空数组。其余 key 保持原有格式。"""


def checklist(candidates, sources, store, scope):
    """Link only messages already visible to this review, in the same conversation."""
    previous = _previous(sources)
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
        messages = []
        for r in c['source_refs']:
            message = dict(current=r['source_id'], previous=previous.get(r['source_id']))
            cue = _cue(sources[r['source_id']]['text'], r['quote'])
            messages.append(dict(message, cue=cue) if cue else message)
        checks[c['key']] = dict(targets=targets, direction=sign, messages=messages)
    return checks


def copied(candidate, sources, store, scope, quotes):
    """The reviewer can select a literal excerpt but never replace the host's evidence."""
    fields = _fields(candidate, sources, store, scope)
    refs = candidate['source_refs']
    if not fields or not isinstance(quotes, list) or not refs or len(refs) != len(quotes):
        return False
    owner, targets, sign = fields
    names, previous = _names(store, scope, owner), _previous(sources)
    for ref, proof in zip(refs, quotes):
        src = sources[ref['source_id']]
        if src['role'] != 'user' or src['speaker_id'] != owner or src['domain'] != 'reality':
            return False
        span = ref['quote']
        if not isinstance(proof, str) or not proof.strip() or span not in src['text']:
            return False
        before = previous.get(ref['source_id'])
        if before is not None and _asked_to_read(sources[before]['text']):
            if not _BACK_TO_SELF.search(_visible(src['text'][:src['text'].find(span)])):
                return False
        if not all(isinstance(value, str) and value in proof for value in targets):
            return False
        if not any(span == s or span == s.rstrip(_END) for s in _slices(src['text'], targets, sign, names)):
            return False
        # A person's name on the subject side cannot become the target
        # just because the current user is the one who typed the message.
        marker = _PREFERENCE.search(_visible(span))
        if (marker and targets[0] in span[:marker.start()] and '我' not in span[:marker.start()]
                and span[marker.end():].rstrip(_END) == '我'):
            return False
        if not _covers(src['text'], span, proof, targets, sign, names):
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

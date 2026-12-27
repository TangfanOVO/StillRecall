"""Ground event actions in a single source clause before the normal review.

A lexical match is not a taxonomy. Store the witnessed phrase even when a
model offers a shorter label. Only the answering model needs to generalize.
"""
import re

from .recall_intent import _unquoted
from .self_evidence import _PREFERENCE

PLAN = """
发生过的动作逐件写作 event。action 从同一人的一个分句逐字取完整动作和对象，保留肯否、数量、时段和改变原意的条件，source_refs 引完整原话。一次发生的事别改填成喜好或静态 fact。多个动作分别提取，只提有依据的部分。
条件和计划可以跨句，另起一句明确发生的事照留。报名又退、预订后取消，保留当时的事和后续变化。明确接答单一问题时，先按本人答句原词提 event，例如“吃了”或“没吃”，由宿主核对紧邻的问题。
"""
REVIEW = """
事件逐项独立核对原话。谁在何时实际做了什么？动作、对象、做法、数量须有同一处依据，只有问句、意愿或他人的回答时留空。保留已知的独立动作；不能从别人的事、别的时间或别的物品借细节。否认某一类中的一种，仍可能有其他种。条件覆盖的后续计划仍是计划，计划本身也无法证明后来放弃了。核对普通 fact 的对象和谓词是否同时成立，区分曾经做过和现在仍然有效。问答合并时由用户答句确定肯否，紧邻的助手问句只定位对象和时间，时间以提问时为准。
"""
LOOKUP = """
回想用户提过的计划、前后变化或还没说完的事，即使没有事实卡，也从相关 source_hooks 选择可读的 source_ids 看原话。接话缺少指代时可用 source_neighborhoods 一起读前后句。近期对话里的原文可直接参考。
"""
ANSWER = """
回忆事件时可以用原话或原话确定包含的更概括说法。吃了烤鱼可以说吃了鱼；只提鱼就保留鱼，做法留空。否定和条件照原意保留。用户跳过的问题仍然未知，先前助手的猜测和追问也不能补成用户的回答。菜名等完整名称按原词保留，仅凭名字里的字无法判断成分。有后续变化时带上变化，接话里的相对时间按提问日期理解。一起翻出的原话可能各说各的。每件事都可以单独聊，只有原话明确相连才说是同一次、为了什么或因为什么。计划按当时的条件说，别从结果倒推条件。只知道一部分就聊那部分，其余的感受和经过留给对方说。若用户正问结果而只找到计划，先说记得的计划，再说结果还不知道，顺口问一句就好。
"""

_PART = re.compile(r'([^，,。！？!?；;\n]+)([，,。！？!?；;\n]*)')
_LINK = re.compile(r'^(?:然后|接着|后来|不过|但是|而且|结果|其实|但|还|也|又|就|却|才|只|刚刚|已经|确实|终于|刚)\s*')
_TIME = re.compile(r'^(?:[昨今明前后那当]天|[上下中]午|早上|晚上|昨晚|今晚|昨夜|'
                   r'[上这下本]?周[一二三四五六日天末]?|上个月|上次|刚才|以前|\d+[年月日号点])\s*')
_CONDITION = re.compile(r'如果|假如|假设|要是|只要|万一')
_UNCERTAIN = re.compile(r'也许|可能|好像|(?:吗|么|嘛|呢)$')
_LIMIT = re.compile(r'不|没|未|别|勿|想|要|准备|打算|希望|计划|差点|险些|据说|听说|以为|以防|问')
_OTHER = re.compile(r'^(?:他|她|你|您|我们|大家|朋友|同学|同事|别人|有人|我的?朋友|我的?同事|我的?同学)')
_HAN = re.compile('[一-鿿]')


def _bare(text):
    # Prefixes only. Never remove words from inside an action or object.
    for _ in range(8):
        word = _LINK.match(text) or _TIME.match(text)
        if not word:
            break
        text = text[word.end():]
    return text


_PROSPECT = re.compile(r'打算|计划|假想|希望|准备(?:去|要|在)|原本想|本来想|差点|险些|或许|也许|可能')
# A fresh, independently asserted occurrence may end a conditional. A period,
# a time phrase or a repeated subject by itself is not evidence of a reset.
_RESTART = re.compile(r'^(?:不过|但是|其实|后来|结果|事实上|回家时|刚才|刚刚|今天|昨[天晚]|我|本人|已经|确实|早就)')
_CHANGE = re.compile(r'^(?:后来|之后|最后|结果|不过|但是|随后|但|又|我|已经|还是|却)*(?:退|撤|取消|作废|改成|改为|换成|放弃|停止|结束|没去|没成)')
_WATCH = re.compile(r'^(?:我|本人)(?:亲眼)?(?:看见|看到|看着|目睹)(?=.)')


def _contexts(visible, names):
    scoped, inherited = False, True
    for m in _PART.finditer(visible):
        raw, sep = m.groups()
        body = raw.strip()
        lead = _bare(body)
        explicit = lead.startswith(('我', '本人'))
        begins = _CONDITION.search(body) or _PROSPECT.search(body)
        if begins:
            scoped = True
        elif (scoped and _RESTART.match(body) and re.search(r'了|过|已经|刚刚|确实', body)
              and not re.search(r'就|才|再|会|要|想|应该|可以|的话|以后|之后|[了过]再', body)):
            scoped = False
        if _OTHER.match(lead) or lead.startswith(names):
            inherited = False
        elif explicit:
            inherited = True
        start = m.start() + len(raw) - len(raw.lstrip())
        valid = (body and not scoped and not _UNCERTAIN.search(body)
                 and '?' not in sep and '？' not in sep and '\x00' not in body
                 and not body.startswith(('>', '＞')))
        phrase = lead.removeprefix('本人').removeprefix('我') if explicit else body
        yield start, start + len(body), body, phrase if inherited else '', bool(valid)
        if sep.strip('，,'):
            inherited = True
        elif _UNCERTAIN.search(body):
            inherited = False


def _clauses(text, ref, names):
    """Use the whole statement for scope, but only the cited span for evidence."""
    visible = _unquoted(text)
    quote = ref["quote"]
    start = text.find(quote)
    if start < 0:
        return
    if text.find(quote, start + 1) >= 0:
        # Identical complete repetitions agree. A clipped occurrence beside
        # another context (e.g. a question or negation) remains ambiguous.
        if (len(text) > 2000 or visible != text or
                not all(m[1].strip() == quote.strip() and not set(m[2]) & {'?', '？'}
                        for m in _PART.finditer(text))):
            return
        # Pin the repeated statement unambiguously at read time. Never
        # enlarge a reference to include a different statement.
        ref['quote'] = text
        start, quote = 0, text
    end = start + len(quote)
    parts = list(_contexts(visible, names))
    for i, (lo, hi, body, phrase, valid) in enumerate(parts):
        if not valid or not (start <= lo and hi <= end):
            continue
        # Keep adjacent changes visible even if the proposer clipped the quote.
        left, right = lo, hi
        if i and _CHANGE.match(body) and parts[i-1][4]:
            left = parts[i-1][0]
        for j in range(i + 1, len(parts)):
            _, last, following, _, ok = parts[j]
            if not ok or not _CHANGE.match(following):
                break
            right = last
        yield body, phrase, (min(start, left), max(end, right)), right != hi


def _fact_witness(obj, actor, own, refs, sources, names):
    """A static label must not launder a hypothetical, revoked or clipped event."""
    others = tuple(n for eid, n in names.items() if eid != actor)
    for ref in refs:
        src = sources[ref['source_id']]
        if src['role'] != 'user' or own and src['speaker_id'] != actor:
            continue
        for body, phrase, _, revised in _clauses(src['text'], ref, others):
            if revised or obj not in body or own and (not phrase or _WATCH.match(_bare(body))):
                continue
            if not own and names.get(actor) and names[actor] not in ref['quote']:
                continue
            before, _, after = body.partition(obj)
            if _LIMIT.search(before):
                continue
            # Don't infer the content of a compound from a substring.
            if (len(obj) == 1 or '了' in before or '过' in before) and after and _HAN.match(after):
                if not re.fullmatch(r'[了过里上下内外边旁呀啊呢吧啦]+', after):
                    continue
            return True
    return False


def _restore(phrase, proposal):
    if phrase == proposal:
        return phrase
    if not phrase or not proposal or _LIMIT.search(phrase):
        return None
    # An aspect particle may move. Do not manufacture one or change the object.
    if '了' in phrase and phrase.replace('了', '', 1) == proposal.replace('了', '', 1):
        return phrase
    # The shorter proposal is only a locator. Never infer a category by
    # substring or publish a cut-down word. Require the SAME verb and ending.
    verb, aspect, obj = phrase.partition('了')
    if aspect and verb and obj and proposal.startswith(verb):
        tail = proposal[len(verb):].removeprefix('了')
        if tail and obj.endswith(tail):
            return phrase
    if not aspect or not obj or proposal.endswith('了'):
        full = phrase.removesuffix('了').replace('了', '', 1)
        brief = proposal.removesuffix('了').replace('了', '', 1)
        if (len(brief) >= 2 and len(brief) < len(full) and brief[0] == full[0]
                and full.endswith(brief[1:]) and ('了' not in proposal or '了' in phrase)):
            return phrase
    return None


def _self_action(proposal, phrase):
    if not phrase:
        return None
    for verb in (phrase, _bare(phrase)):
        restored = _restore(verb, proposal)
        if restored:
            # Lookup may skip a discourse prefix. A restricting particle,
            # however, is part of the claim we actually submit for review.
            return phrase if re.search(r'只|才|就', phrase[:len(phrase)-len(verb)]) else restored
    return None


def _fact_action(payload, refs):
    # Treat a split verb and object like a single action. Keep the
    # preference and attribution protocols separate.
    verb, obj = payload['predicate'], payload['object']
    if not isinstance(verb, str) or not isinstance(obj, str) or not verb or not obj:
        return None
    if _PREFERENCE.search(verb) or verb.startswith(('说', '提到', '转述')):
        return None
    if ('了' in verb or verb.endswith('过') or
            any(verb + a in r['quote'] for r in refs for a in ('了', '过')) or
            any('我' + verb in r['quote'] or verb + obj in r['quote'] for r in refs)):
        return verb + obj
    return None


def _reported(body, actor_name, action, resolved, *, literal_only):
    """Locate an explicitly named event, leaving role resolution to the host."""
    lead = _bare(body)
    # Inverted subject, as in “取走包裹的是小禾”.
    verb, sep, who = lead.partition('的是')
    if sep and actor_name and who == actor_name:
        exact = re.sub(r'^(?:纠正|更正)[：:]\s*', '', verb)
        if exact and (exact == action or exact == action.replace('掉', '', 1)):
            return exact
        return None
    if actor_name and lead.startswith(actor_name):
        phrase = lead[len(actor_name):]
    elif resolved and lead.startswith(('他', '她')):
        phrase = lead[1:]
    else:
        return None
    literal = _self_action(action, phrase)
    if literal:
        return literal
    if '我的' in phrase and phrase.replace('我的', '', 1) == action:
        return phrase
    # A resolved person's proposal can carry a stale object from a prior
    # message. Only recover the verbatim action of one unambiguous clause.
    if (not literal_only and resolved and len(phrase) > 2
            and re.match(r"^.([走回出进来去开掉完到])", phrase)
            and action.startswith(phrase[:2]) and len(action) > 2
            and not _LIMIT.search(phrase) and not _LIMIT.search(action)):
        return phrase
    return None


def bind(candidate, sources, *, manual=False, names, bindings=(), standalone=False):
    """Only mutate a fresh proposal, never evidence, history, or a sibling."""
    kind, p = candidate['kind'], candidate['payload']
    if candidate['domain'] != 'reality' or kind not in ('event', 'fact'):
        return True
    refs = candidate['source_refs']
    actor = p.get('actor_id', p.get('subject_id'))
    own = any(sources[r['source_id']]['speaker_id'] == actor for r in refs)
    # Explicitly manual third-party proposals can express a resolved role
    # with a paraphrase. The unattended routes always require a witness.
    if manual and not own and (candidate['basis'] == 'reported' or 'patient_id' in p):
        return True
    if kind == 'fact':
        obj = p['object']
        if (not manual and own and isinstance(obj, str)
                and any(sources[r['source_id']]['role'] == 'user' and _HAN.search(r['quote']) for r in refs)
                and not any(obj in r['quote'] for r in refs if sources[r['source_id']]['speaker_id'] == actor)):
            return False
        action = _fact_action(p, refs)
        if (not manual and not action and isinstance(obj, str) and obj and _HAN.search(obj)
                and isinstance(p['predicate'], str) and not _PREFERENCE.search(p['predicate'])
                and not p['predicate'].startswith(('说', '提到', '转述'))
                and any(sources[r['source_id']]['role'] == 'user' for r in refs)
                and not _fact_witness(obj, actor, own, refs, sources, names)):
            return False
    else:
        action = p['action']
    if not isinstance(action, str) or not action.strip():
        return True  # Leave malformed payloads to the normal schema checks.
    others = tuple(name for eid, name in names.items() if eid != actor)
    resolved = any(b['field'] == 'actor_id' and b['entity_id'] == actor for b in bindings)
    # A literal replacement of a stale object is only safe for a new,
    # independent event with one identified actor and no attached detail.
    recover = (standalone and kind == 'event' and resolved and len(refs) == 1
               and set(p) <= {'actor_id', 'action', 'patient_id'}
               and not candidate.get('qualifiers') and not candidate.get('qualifier_fields')
               and not any(b['field'] != 'actor_id' for b in bindings)
               and p.get('patient_id') in (None, sources[refs[0]['source_id']]['speaker_id']))
    matches = set()
    recovered = set()
    for ref in refs:
        src = sources[ref['source_id']]
        if src['role'] != 'user' or (own and src['speaker_id'] != actor):
            continue
        for body, phrase, span, revised in _clauses(src['text'], ref, others):
            if kind == 'fact' and revised:
                continue
            if kind == 'event' and span[1] - span[0] > len(ref['quote']):
                expanded = src['text'][slice(*span)]
                if len(expanded) > 2000 or src.get('is_excerpt'):
                    continue
                ref['quote'] = expanded
            if own and _HAN.search(body):
                supported = _self_action(action, phrase)
                if not supported and action.startswith('我') and '我' in body:
                    supported = _self_action(action[1:], phrase)
                if supported:
                    matches.add(supported)
            else:
                # A personal report about the speaker does not witness the
                # same action by someone else mentioned elsewhere.
                if not own:
                    lead = _bare(body)
                    observed = _WATCH.match(lead)
                    if observed and names.get(actor) and lead[observed.end():].startswith(names[actor]):
                        witness = _reported(lead[observed.end():], names[actor], action, False, literal_only=True)
                        if witness:
                            matches.add(witness)
                        continue
                    if lead.startswith(('我', '本人')):
                        # A manually reviewed reason for an attitude may name
                        # a third party inline, e.g. 我讨厌某人擅自拆纸盒.
                        if manual and _PREFERENCE.search(lead) and lead.endswith(action):
                            matches.add(action)
                        continue
                    witness = _reported(body, names.get(actor), action, resolved, literal_only=True)
                    if witness:
                        matches.add(witness)
                        continue
                    if recover:
                        raw = _reported(body, names.get(actor), action, resolved, literal_only=False)
                        if raw:
                            recovered.add(raw)
                    if lead.startswith(others) and not (actor in names and lead.startswith(names[actor])):
                        continue
                for clause in (body, body.replace('了', '', 1)):
                    if clause.endswith(action) and not _LIMIT.search(clause[:-len(action)]):
                        matches.add(action)
    if action in matches:
        return True
    if kind == 'fact' and len(matches) == 1:
        return next(iter(matches)).replace('了', '', 1) == action.replace('了', '', 1)
    if not matches and len(recovered) == 1:
        p['action'] = recovered.pop()
        if '我' not in p['action']:
            p.pop('patient_id', None)
        return True
    if kind == 'event' and len(matches) == 1:
        p['action'] = matches.pop()
        return True
    return False


# Short replies have a different evidence shape. The answer supplies the
# assertion. A single adjacent, delivered question can supply its arguments.
_REPLY = re.compile(r'^(?:我)?(?P<answer>没(?:有)?[一-鿿]{1,2}|[一-鿿]{1,2}[了过])(?P<tail>[，,。！!；;\n].*)?$', re.S)
_QUESTION = re.compile(r'^你(?P<body>[一-鿿0-9]+)吗[?？]?$')
_COMPOUND = re.compile(r'还是|或者|以及|然后|之后|是不是|有没有|一边|一起|和|与|或|又|再|也|都|才|就|还|但|并|让|帮|给|被|把|我|你|他|她|谁|们|想|要|会|能|可|不|未|没|吗|的|得|过|了')


def _reply_terms(question, answer, names):
    q, a = _QUESTION.fullmatch(question.strip()), _REPLY.fullmatch(answer.strip())
    if not q or not a:
        return None
    short = a['answer']
    negative = short.startswith('没')
    verb = short.removeprefix('没').removeprefix('有') if negative else short[:-1]
    # The reply must stand on its own. Allow a brief description, but
    # never import the question's arguments across a second assertion.
    tail = (a['tail'] or '').strip(' ，,。！!；;\n')
    if not verb or _COMPOUND.search(verb) or _PREFERENCE.search(verb):
        return None
    if tail and (not re.fullmatch(r'(?:有点|有些|挺|很|太)[一-鿿]{1,4}', tail)
                 or verb in tail or _LIMIT.search(tail) or _UNCERTAIN.search(tail)):
        return None
    body = q['body']
    when = _TIME.match(body)
    time = when[0] if when else ''
    vp = body[len(time):]
    if not vp.startswith(verb):
        return None
    obj = vp[len(verb):]
    aspect = obj[:1] if obj.startswith(('了', '过')) else obj[-1:] if obj.endswith('了') else ''
    if aspect:
        obj = obj[1:] if obj.startswith(aspect) else obj[:-1]
    if (not obj or len(obj) > 12 or _COMPOUND.search(obj) or verb in obj
            or any(n and n in obj for n in names)
            or (aspect == '过') != short.endswith('过')):
        return None
    return short, time + short + obj, short + obj


def _previous_question(store, scope, answer, participants, sources):
    from . import assistant_intake, workflow
    from .provenance import special
    from .store import _instant, RevisionConflict
    # Order by recorded arrival, never proposal order. An intervening source,
    # even a tombstone or an omitted turn, breaks the pair.
    row = store._db.execute("""
        SELECT id FROM workflow_records WHERE scope_id=? AND kind='source_received'
        AND rowid < (SELECT rowid FROM workflow_records WHERE scope_id=? AND id=?)
        ORDER BY rowid DESC LIMIT 1""", (scope, scope, 'source-received:' + answer['id'])).fetchone()
    if not row or not row[0].startswith('source-received:assistant-source:'):
        return None
    sid = row[0].removeprefix('source-received:')
    entry = workflow.read(store, scope, 'assistant:' + sid.removeprefix('assistant-source:'))
    if (not entry or entry.get('status') != 'sent' or entry.get('source_id') != sid
            or (entry.get('user_id'), entry.get('companion_id')) != participants):
        return None
    raw = store.get_source(scope, sid)
    if (not raw or raw.get('status') != 'active' or special(raw)
            or raw.get('delivery_stage') != 'written_to_socket'
            or raw.get('session_id') != answer['session_id'] or raw.get('speaker_id') != participants[1]
            or _instant(raw['occurred_at']) >= _instant(answer['occurred_at'])
            or any(raw.get(k, v) != answer.get(k, v) for k, v in (
                ('domain', 'reality'), ('channel', 'default'), ('scene', 'daily'), ('calendar_timezone', 'UTC')))):
        return None
    try:
        question = sources.get(sid) or assistant_intake.sources(store, scope, {sid: raw['version']})[sid]
    except RevisionConflict:
        return None
    if (question.get('role') == 'assistant' and question.get('delivery_stage') == 'written_to_socket'
            and not question.get('is_excerpt') and question['text'] == raw['text']
            and question.get('index_allowed', True) and not question.get('migration_original')):
        return question


def prepare_reply(store, scope, row, sources, participants, names, *, unbound=None):
    """Validate original references before separating the user's own words."""
    from .intake import _refs
    if (len(participants) != 2 or row.get('kind') != 'event' or row.get('basis') != 'direct'
            or row.get('domain') != 'reality' or not isinstance(row.get('payload'), dict)
            or set(row['payload']) != {'actor_id', 'action'} or row['payload']['actor_id'] != participants[0]):
        return row, None
    refs = _refs(row.get('source_refs'), sources)
    users = [sources[r['source_id']] for r in refs if sources[r['source_id']]['role'] == 'user']
    if len(users) != 1 or len(refs) > 2:
        return row, None
    answer = users[0]
    if (answer.get('role') != 'user' or answer['speaker_id'] != participants[0] or not answer.get('session_id')
            or answer['domain'] != 'reality' or answer['origin'] != 'message'
            or answer.get('migration_original') or answer.get('is_excerpt')
            or answer.get('corrected_spans') or answer.get('retired_restrictions')
            or not answer.get('index_allowed', True) or len(answer['text']) > 2000
            or (len(refs) == 1 and not _REPLY.fullmatch(answer['text'].strip()))):
        return row, None
    question = _previous_question(store, scope, answer, participants, sources)
    if not question or any(r['source_id'] not in (answer['id'], question['id']) for r in refs):
        return row, None
    terms = _reply_terms(question['text'], answer['text'], names)
    if not terms or row['payload']['action'] not in terms:
        # An isolated answer to a question doesn't identify its actor.
        # Falling back to the ordinary event path would assign a third
        # person's action to the speaker. Leave other clauses independent.
        short = _REPLY.fullmatch(answer['text'].strip())
        is_question = question['text'].rstrip().endswith(('?', '？', '吗'))
        if (short and is_question and unbound is not None
                and row['payload']['action'] in (short['answer'], '我' + short['answer'])
                and not answer['text'].lstrip().startswith('我')):
            unbound.add(row['key'])
        # A question with no matching short reply proves nothing. A separate
        # full statement can still pass on the user's own words alone.
        if len(refs) == 2 and is_question:
            return {**row, 'source_refs': [r for r in refs if r['source_id'] == answer['id']]}, None
        return row, None
    short, action, _ = terms
    if not any(r['source_id'] == answer['id'] and r['quote'].strip().startswith((short, '我' + short)) for r in refs):
        return row, None
    # Run the normal speaker and event checks on the short answer alone.
    # The approved context is restored before the independent reviewer sees it.
    answer_ref = dict(source_id=answer['id'], quote=answer['text'])
    return {**row, 'payload': dict(row['payload'], action=short),
            'source_refs': [answer_ref]}, (question, action)


def reviewed_reply(store, scope, claim, question):
    """Recheck the same narrow question/answer shape on every read."""
    refs, payload = claim.get('source_refs', []), claim.get('payload', {})
    if (claim.get('decision_origin') != 'joint_model_targeted_review'
            or claim.get('basis') != 'direct' or claim.get('domain') != 'reality'
            or set(payload) != {'actor_id', 'action'} or len(refs) != 2
            or refs[0]['source_id'] != question['id'] or question.get('migration_original')):
        return False
    q = store._record('sources', scope, question['id'])
    a = store._record('sources', scope, refs[1]['source_id'])
    if (not q or not a or not a.get('text') or len(a['text']) > 2000 or a.get('status') != 'active' or q.get('text') != refs[0]['quote']
            or a.get('text') != refs[1]['quote']):
        return False
    pair = (payload['actor_id'], q['speaker_id'])
    row = dict(kind='event', domain='reality', basis='direct', payload=payload,
               source_refs=[dict(source_id=a['id'], quote=a['text'])])
    _, proof = prepare_reply(store, scope, row, {q['id']: q, a['id']: a}, pair, ())
    return bool(proof and proof[1] == payload['action'])

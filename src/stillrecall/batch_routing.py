"""Evidence-bound ordinary routing within the existing joint proposal call.

This checks attribution/shape, not semantic truth. Non-person classification
remains a proposal by the extraction model, never absence from the registry.
Missing or malformed routing keeps the conservative independent-review path.
"""
import re

PROMPT='''
可在同一次 batch_plan 给 routine_claims:[{key:候选key,source_id,quote,frame:self_fact/self_preference/object_fact,subject_quote,object_quote,object_kind:object/place/food/activity/property}]。
仅用于清楚独立的物品事实、本人明确的非人对象偏好。quote必须是候选自己引用的完整独立分句，subject_quote/object_quote逐字取其中；不是自信分数。self_*主体原词用我/我的/本人；object_fact主体原词须是明确的非人物件/地点。object_quote必须也在candidate.payload.object中。
非人类型由完整原话语义判断，不能因为人物表没有名字就当物品。人名、昵称、拟人身份、他人归属、关系态度、未解指代、转述、假设、纠错或冲突不给routine项。首次出现的人也必须提出person或unresolved提及，人物态度不能伪装fact免审。
普通非人日常偏好可用fact保存完整的偏好原话，包括否定和程度；已有stance不得改成fact绕审核。涉及人物、原因、方面限定、纠错或旧新变化，保留原结构和审核。一个来源的另一独立句涉及人物，不妨碍无关完整物品句独立提取。没有依据就省略该项，宿主走已有审核，不追加分类调用。
“我喜欢/我讨厌/我的”只说明主语，不能证明整句没有别人；他人所有物、他人动作、赠借关系、亲属和未解人称同样不免审。同一批后句纠正前句时，按完整时间顺序理解，不能把已否定的前句作为当前事实提取；原目标未确定就待核，不能伪装为两个互不相关的新事实。
'''

_FIELDS={'key','source_id','quote','frame','subject_quote','object_quote','object_kind'}
_FRAMES={'self_fact','self_preference','object_fact'}
_OBJECTS={'object','place','food','activity','property'}
_BOUNDARIES='。！？!?；;\n'
_SELF={'我','我的','本人'}
_PERSON_PRONOUNS={'我','你','他','她','我们','你们','他们','她们','对方','别人','某人'}
# Vetoes on an exemption, not semantic identity recognition. Apply to every
# frame, including preferences about someone else's belongings or actions.
_OTHER_PERSON=re.compile(r'(?<![其吉])他|[你您她]|我们|咱们|'
    r'同事|朋友|同学|同桌|邻居|[室舍]友|同伴|先生|女士|老师|医生|作者|作家|某人|别人|对方|'
    r'爸爸|妈妈|父亲|母亲|爷爷|奶奶|姥姥|姥爷|外公|外婆|舅舅|姨妈|阿姨|叔叔|伯父|伯母|姑姑|姑妈|婶婶|婶娘|[舅姨叔伯姑婶](?=家|的)|'
    r'哥哥|姐姐|弟弟|妹妹|[堂表][兄弟姐妹]|丈夫|妻子|男友|女友|老公|老婆')
_TRANSFER=re.compile(r'(?:送|借|赠|托|交|还)(?:给|来|的)|赠送|赠予')
_REVISION=re.compile(r'(?:说|记|写|听|认|弄|搞).{0,3}(?:错|反)|更正|纠正|纠错|撤回|作废|改口|其实|不是.{0,40}而是')


def human_context(text):
    return bool(_OTHER_PERSON.search(text) or _TRANSFER.search(text))


def slot_groups(candidates):
    """Use existing proposition slots; never fuzzy-merge names or predicates."""
    from .retrieval import _slot,_slot_value
    buckets={}
    for c in candidates:
        slot=_slot(c)
        if slot is not None:buckets.setdefault(slot,[]).append(c)
    return [dict(slot=list(slot),keys=[c['key'] for c in peers],
                 multiple=slot[0]=='fact' and all(c['payload'].get('cardinality')=='multiple' for c in peers))
            for slot,peers in buckets.items() if len({_slot_value(c) for c in peers})>1]


def revision_contexts(data,candidates,sources):
    """Bounded suspicion within the ordered intake batch; review decides truth.

    Include a correction even if extraction produced no replacement. Do not
    send a later independent candidate or another room/speaker to that review.
    """
    proposed={r.get('key') for r in data.get('decisions',[]) if isinstance(r,dict)
              and r.get('relation') in {'correction','change','withdraw'}}
    proposed_sources={r['source_id'] for c in candidates if c['key'] in proposed for r in c['source_refs']}
    order={sid:i for i,sid in enumerate(sources)}
    def boundary(s):return (s['speaker_id'],s.get('channel'),s.get('scene'))
    signals={sid:s for sid,s in sources.items() if s['role']=='user' and s.get('domain','reality')=='reality'
             and (sid in proposed_sources or _REVISION.search(s['text']))}
    return {c['key']:[sid for sid,s in signals.items() if any(
        order[r['source_id']]<=order[sid] and boundary(sources[r['source_id']])==boundary(s)
        for r in c['source_refs'])] for c in candidates}


def _clause(text,quote):
    if not quote.strip() or text.count(quote)!=1:return False
    a=text.index(quote);b=a+len(quote)
    left=text[:a].rstrip();right=text[b:].lstrip()
    return ((not left or left[-1] in _BOUNDARIES) and
            (not right or quote[-1] in _BOUNDARIES or right[0] in _BOUNDARIES))


def ordinary(candidate,row,sources,entities,mentions=()):
    if not isinstance(row,dict) or set(row)!=_FIELDS:return 'missing_or_invalid_route'
    if any(not isinstance(v,str) or not v.strip() for v in row.values()):return 'invalid_route_fields'
    if row['key']!=candidate['key'] or row['frame'] not in _FRAMES or row['object_kind'] not in _OBJECTS:
        return 'not_ordinary_category'
    p=candidate['payload'];refs=candidate['source_refs']
    if (candidate['kind']!='fact' or candidate['basis']!='direct' or candidate['domain']!='reality'
        or len(refs)!=1 or refs[0]['source_id']!=row['source_id'] or refs[0]['quote']!=row['quote']):
        return 'not_single_direct_fact'
    source=sources.get(row['source_id']);q=row['quote']
    if (not source or source['role']!='user' or source.get('domain','reality')!='reality'
        or p.get('subject_id')!=source['speaker_id'] or not _clause(source['text'],q)):
        return 'speaker_or_clause_unbound'
    subject,obj=row['subject_quote'],row['object_quote']
    if (subject not in q or obj not in q or obj in _PERSON_PRONOUNS or
        not isinstance(p.get('object'),str) or obj not in p['object']):return 'object_or_subject_unbound'
    if not q.lstrip().startswith(subject):return 'subject_not_clause_lead'
    if row['frame'].startswith('self_') and subject not in _SELF:return 'not_explicit_self_statement'
    if human_context(q):return 'human_context_requires_review'
    if re.search(r'^(?:我|本人)(?:和|与|跟|及|、|被|让|遭到|遭受)',q):
        return 'compound_or_passive_subject'
    if row['frame']=='object_fact' and (subject in _PERSON_PRONOUNS or re.search(r'[我你她]|(?:^|[，,。；\s])他(?:的|说|认为|觉得|喜欢|讨厌)',q)):
        return 'personal_object_statement'
    if row['frame']=='object_fact' and re.search(r'喜欢|讨厌|憎恨|怨恨|钟爱|嫌弃',q):
        return 'nonself_attitude_requires_review'
    # Even a model's ordinary label cannot crop reported speech into self-talk.
    if _REVISION.search(q) or re.search(r'[“”「」"?？]|如果|假如|要是|假设|不是',q):return 'qualified_or_corrective_statement'
    if '说' in q or ('觉得' in q and not q.startswith('我觉得')):return 'possible_reported_statement'
    if any(e.get('kind','person') in {'person','companion','agent'} and e['id']!=source['speaker_id']
           and e.get('name') and e['name'] in q for e in entities):return 'known_person_in_clause'
    for m in mentions if isinstance(mentions,list) else ():
        if not isinstance(m,dict) or m.get('source_id')!=row['source_id']:continue
        name=m.get('name')
        if isinstance(name,str) and name in q and (m.get('mode')=='unresolved' or m.get('entity_kind','person')=='person'):
            return 'person_or_unresolved_mention'
    return None


def routes(data,candidates,sources,entities):
    rows=data.get('routine_claims',[]);rows=rows if isinstance(rows,list) and len(rows)<=16 else []
    rows=[r for r in rows if isinstance(r,dict)]
    allowed=set();receipts={}
    for c in candidates:
        matches=[r for r in rows if r.get('key')==c['key']]
        reason=(ordinary(c,matches[0],sources,entities,data.get('mentions',[])) if len(matches)==1
                else 'missing_or_duplicate_route')
        if reason is None:allowed.add(c['key'])
        receipts[c['key']]=dict(ordinary_evidence=reason is None,reason=reason or 'bound_ordinary_clause')
    return allowed,receipts

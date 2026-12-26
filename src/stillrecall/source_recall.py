"""A version-bound, optional background judgment; never inferred from silence.

This only suppresses exact repeated originals in proactive discovery. It does
not change source permissions, truth, recent context, or explicit reading.
"""
from hashlib import sha256
import unicodedata

from . import workflow
from .store import _dump

PROMPT = """
提取卡片与主动回忆共用这一条保留规则：过了眼前这一阵，这句话还有哪部分成立、以后用得上？有价值的历史经历也算，不要求状态永久持续。
整句只表达当下状态、此刻动作或应声，过后没有可用部分：只留L1原话流水，不造L2/L3卡片，同次明确判no_proactive_recall。重复多少次都不因此升格，不凭重复推习惯、长期喜好或感受。
有一部分有后续价值，就只把那部分做成卡片，整句判normal。具体经历及后果、固定安排、与特定事物相关的反应、关系、喜恶、边界、承诺、纠错及认识/证据范围都可能值得保留；不能因随口、情绪化或持续时间短而丢掉。引用仍保留必要的说话人、否定、条件和依据，不能截出错误命题。
只留流水并不删除原话或近期上下文，明确追问仍可查原话；本次不整理已有旧卡。normal仅表示不启用重复过滤，不强制每句都做卡片。
可在同一次 batch_plan 附 source_recall:[{source_id,quote,decision}]；quote 必须是该 sources 项的整条原话，不是片段。
decision 仅 normal / no_proactive_recall。只有结合本批上下文明确按上述保留规则判整条仅留流水且没有未解歧义，才用no_proactive_recall；该句不报候选，也不要仅为凑覆盖报unextracted_content。
有可保留部分仍normal并按原规则提取；提取不到、拿不准、指代未明、等审核、原话有遮挡，都不能判无需主动回忆。含隐含具体遭遇、关系或感受但需澄清的，保留其已知部分与最小问题，不当作无信息。
这个字段不保存事实、不免除任何审核；它只帮助主动目录少递与当前输入完全重复的无信息旧话。未给字段默认正常检索；不得用 candidates 为空代替语义判断。不另发判断请求。
"""


def key(sid):
    return 'source-recall:'+sha256(sid.encode()).hexdigest()


def normalized(text):
    return ''.join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith('P'))


def _snapshot(store,scope,versions,claims):
    sources={sid:store.get_source(scope,sid) for sid in versions}
    facts={cid:store.get_claim(scope,cid) for cid in claims}
    if (any(not s or s.get('status')!='active' or s['version']!=versions[sid] for sid,s in sources.items())
            or any(not c or c.get('status')=='deleted' or c['version']!=claims[cid] for cid,c in facts.items())):
        return None
    # Canonical source includes retired restrictions: corrections can change
    # them without incrementing source.version. No raw text in this receipt.
    return sha256(_dump([sources,facts]).encode()).hexdigest()


def processing_digest(source):
    """The source's own extraction input, never a neighbour's fact status."""
    if not source or source.get('status')!='active':return None
    fields=('id','version','text','role','speaker_id','domain','occurred_at','channel','scene')
    return sha256(_dump([{k:source.get(k) for k in fields},
        [g for g in source.get('retired_restrictions',[]) if g.get('kind')=='raw_correction']]).encode()).hexdigest()


def processing_complete(source,record,job):
    if not source or not record or not job:return False
    if job.get('source_versions',{}).get(source['id'])!=source['version']:return False
    # New receipts bind successful local processing independently of optional
    # recall judgments. Old receipts have no authority for an edited input.
    if record.get('processing_complete') is not None:
        return bool(record['processing_complete'] and record.get('processing_digest')==processing_digest(source))
    return bool(job.get('status')=='completed' and record.get('status')=='completed'
        and record.get('assessment_source_digest')==_snapshot_source(source))


def _snapshot_source(source):
    return sha256(_dump([{source['id']:source},{}]).encode()).hexdigest()


def begin(store,scope,batch,sources,jobs):
    """Called in the committed claim transaction, before any model call."""
    targets=set(sources)&{sid for j in jobs for sid in j['source_versions']}
    fingerprint=_snapshot(store,scope,batch['source_versions'],batch['claim_versions'])
    for sid in targets:
        previous=workflow.read(store,scope,key(sid)) or {}
        row=dict(id=key(sid),kind='source_recall',source_id=sid,status='processing',
            generation=previous.get('generation',0)+1,batch_id=batch['id'],
            source_versions=dict(batch['source_versions']),claim_versions=dict(batch['claim_versions']),
            context_digest=fingerprint,processing_digest=processing_digest(store.get_source(scope,sid)),assessment_source_digest=_snapshot(store,scope,{sid:sources[sid]['version']},{}))
        workflow.write(store,scope,row['id'],'source_recall',row)


def _refs(value):
    if isinstance(value,dict):
        found={value['source_id']} if isinstance(value.get('source_id'),str) else set()
        return found|set().union(*(_refs(v) for v in value.values()))
    if isinstance(value,list):return set().union(*(_refs(v) for v in value))
    return set()


def _has_claim(store,scope,sid):
    from .selection_inputs import listed_claims
    return any(any(r['source_id']==sid for r in c.get('source_refs',[]))
               for c in listed_claims(store,scope))


def _invalid_source_refs(value,sources):
    if isinstance(value,dict):
        if 'source_id' in value and (not isinstance(value['source_id'],str) or value['source_id'] not in sources):return True
        if 'source_refs' in value and (not isinstance(value['source_refs'],list) or any(
                not isinstance(r,dict) or 'source_id' not in r for r in value['source_refs'])):return True
        return any(_invalid_source_refs(v,sources) for v in value.values())
    if isinstance(value,list):return any(_invalid_source_refs(v,sources) for v in value)
    return False


def _source_scope(item,candidates,sources,*,decision=False):
    """Resolve only explicit source/candidate references; None means unknown.

    Local operation keys define operations, not candidate references. In
    particular preference_topics uses candidate_key whereas decisions uses key.
    """
    if not isinstance(item,dict) or _invalid_source_refs(item,sources):return None
    refs=_refs(item)
    if not refs<=sources.keys():return None
    keys=[]
    if decision:keys.append(item.get('key'))
    if 'candidate_key' in item:keys.append(item['candidate_key'])
    if item.get('candidate_keys') is not None:
        if not isinstance(item['candidate_keys'],list):return None
        keys.extend(item['candidate_keys'])
    for key_ in keys:
        if not isinstance(key_,str) or key_ not in candidates or candidates[key_] is None:return None
        refs|=candidates[key_]
    return refs or None


def _scopes(batch,data,sources):
    """Separate local failures and memory work without narrowing version pins."""
    all_sources=set(sources)
    candidates={}
    if not isinstance(data.get('candidates',[]),list):return all_sources,all_sources
    for c in data.get('candidates',[]):
        if not isinstance(c,dict) or not isinstance(c.get('key'),str):
            return all_sources,all_sources
        k=c['key'];refs=_refs(c)
        candidates[k]=refs if k not in candidates and refs and not _invalid_source_refs(c,sources) else None
    groups=[refs for refs in candidates.values() if refs]

    def rows_scope(value,*,decision=False):
        if not isinstance(value,list):return set(all_sources)
        affected=set()
        for item in value:
            refs=_source_scope(item,candidates,sources,decision=decision)
            if refs is None:return set(all_sources)
            affected|=refs
        return affected

    # A finalized batch may be 'error' solely because one local publication
    # failed. Global inference/format/lease failures never call finish.
    problems=set()
    if batch.get('status') not in {'completed','error','needs_review'} or (
            batch.get('status') in {'error','needs_review'} and not batch.get('system_pending')):
        problems|=all_sources
    for value in (batch.get('system_pending',[]),batch.get('clarifications',[]),data.get('issues',[])):
        problems|=rows_scope(value)
    # Sharing a candidate is an existing, explicit dependency between sources.
    while True:
        expanded=problems|set().union(*(g for g in groups if g&problems))
        if expanded==problems:break
        problems=expanded
    involved=set()
    for field,value in data.items():
        if field in {'schema_version','source_recall'} or not value:continue
        involved|=rows_scope(value,decision=field=='decisions')
    return problems,involved


def finish(store,scope,batch,sources,jobs,data):
    """Persist explicit safe outcomes. Invalid optional metadata fails open."""
    raw=data.get('source_recall',[])
    rows=raw if isinstance(raw,list) and len(raw)<=len(sources) else []
    outcomes=[]
    problems,involved=_scopes(batch,data,sources)
    for sid,source in sources.items():
        row=workflow.read(store,scope,key(sid))
        if not row or row.get('batch_id')!=batch['id'] or row.get('status')!='processing':continue
        owned=[j for j in jobs if sid in j['source_versions']]
        candidates=[r for r in rows if isinstance(r,dict) and r.get('source_id')==sid]
        decision='unknown';reason='missing_or_invalid_decision'
        if len(candidates)==1:
            proposal=candidates[0]
            if (set(proposal)=={'source_id','quote','decision'} and proposal['quote']==source['text']
                    and isinstance(proposal['decision'],str) and proposal['decision'] in {'normal','no_proactive_recall'}
                    and not source.get('is_excerpt') and not source.get('corrected_spans')):
                decision=proposal['decision'];reason='explicit_background_decision'
        # Completing local processing is not a lasting permission to suppress
        # recall. A successfully changed neighbour can invalidate the latter
        # without turning this already-assessed utterance into a backlog item.
        row['assessment_complete']=bool(decision=='no_proactive_recall' and owned
            and all(j['status']=='completed' for j in owned) and sid not in problems|involved
            and not _has_claim(store,scope,sid) and row.get('assessment_source_digest')
            ==_snapshot(store,scope,{sid:source['version']},{}))
        row['processing_complete']=bool(owned and sid not in problems
            and all(j['status']=='completed' or (j.get('completed_groups') and
                not any(sid in _refs(item) for item in [*j.get('system_pending',[]),*j.get('clarifications',[])])) for j in owned)
            and row.get('processing_digest')==processing_digest(store.get_source(scope,sid)))
        current=_snapshot(store,scope,row['source_versions'],row['claim_versions'])
        if (sid in problems or not owned or any(j['status']!='completed' for j in owned)
                or current is None or current!=row['context_digest']):
            decision='unknown';reason='processing_incomplete_or_changed'
        elif decision=='no_proactive_recall' and (sid in involved or _has_claim(store,scope,sid)):
            decision='unknown';reason='source_has_memory_work'
        row.update(status='completed',decision=decision,reason_code=reason)
        workflow.write(store,scope,row['id'],'source_recall',row)
        outcomes.append(dict(source_id=sid,decision=decision,reason_code=reason,generation=row['generation']))
    return outcomes


def assessed_without_memory(store,scope,sid,version):
    """Current source-local completion only; never a recall permission."""
    row=workflow.read(store,scope,key(sid)) or {}
    return bool(row.get('status')=='completed' and row.get('assessment_complete')
        and row.get('source_versions',{}).get(sid)==version
        and row.get('assessment_source_digest')==_snapshot(store,scope,{sid:version},{}))


def suppresses(store,scope,sid,query):
    row=workflow.read(store,scope,key(sid))
    if not row or row.get('status')!='completed' or row.get('decision')!='no_proactive_recall':return False
    source=store.get_source(scope,sid)
    if not source or not normalized(query) or normalized(query)!=normalized(source.get('text','')):return False
    if _has_claim(store,scope,sid):return False
    current=_snapshot(store,scope,row['source_versions'],row['claim_versions'])
    return current is not None and current==row.get('context_digest')

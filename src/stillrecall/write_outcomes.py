"""Compact background outcomes, projected from the existing durable ledger.

These are processing receipts, never facts. Only a confirmed host delivery
consumes a version; planning, failed sends and process restarts do not.
"""
from hashlib import sha256
import json
from . import workflow, semantic_index, recaps, read_phase
from .store import _dump, _indexed_rows, _instant


_DELIVERY_FIELDS=('status','session_id','user_id','companion_id','source_context','write_outcome_versions')
_TURN_FIELDS=('id','status','session_id','user_id','companion_id','source_versions')
_JOB_FIELDS=('id','status','source_versions','user_id','companion_id','created_at','published_ids',
             'completed_groups','clarifications','attempts','intake_role')
_INPUT_INDEXES={('host_delivery',_DELIVERY_FIELDS):'workflow_delivery_inputs',
                ('host_turn',_TURN_FIELDS):'workflow_turn_inputs',
                ('job',_JOB_FIELDS):'workflow_job_inputs'}


def _columns(fields):
    paths=["'$."+field+"'" for field in fields]
    return ','.join(['json_extract(data,'+','.join(paths)+')']+
                     ['json_type(data,'+path+')' for path in paths])


def install_input_index(store):
    # SQLite owns exactly the same scalar/JSON values consumed by _records.
    for (kind,fields),name in _INPUT_INDEXES.items():
        prefix=("scope_id,json_extract(data,'$.user_id'),json_extract(data,'$.companion_id'),"
                if kind=='job' else
                "scope_id,json_extract(data,'$.status'),json_extract(data,'$.session_id'),"
                "json_extract(data,'$.user_id'),json_extract(data,'$.companion_id'),")
        store._db.execute('CREATE INDEX IF NOT EXISTS '+name+' ON workflow_records('
            +prefix+_columns(fields)+") WHERE kind='"+kind+"'")


@read_phase.json_memo
def _records(store, scope, kind, fields, where, values):
    """Internal SQL projection; no limit, permission or receipt decision.

    Paths/conditions are constants below. json_extract with multiple paths
    preserves JSON types; the type columns preserve missing versus null.
    """
    columns=_columns(fields)
    with store._lock:
        store._scope(scope)
        predicate='kind=?';args=(scope,kind,*values)
        index_name=(_INPUT_INDEXES.get((kind,fields)) if type(kind) is str and type(fields) is tuple
                    and all(type(field) is str for field in fields) else None)
        if index_name:
            predicate="kind='"+kind+"'";args=(scope,*values)
        query='SELECT '+columns+' FROM workflow_records WHERE scope_id=? AND '+predicate+' AND '+where+' ORDER BY rowid'
        rows=(_indexed_rows(store._db,query,args,'workflow_records',index_name)
              if index_name else store._db.execute(query,args))
        result=[]
        for row in rows:
            projected=json.loads(row[0])
            result.append({field:projected[i] for i,field in enumerate(fields) if row[i+1] is not None})
        return result


def _impact_positions(inventories):
    """Only input positions; defer fields/errors until their original match."""
    from .stored_inputs import native_decoders
    if (workflow.records is not workflow._STORED_RECORDS or not native_decoders()
            or type(inventories) is not list):return None
    positions={}
    for i,row in enumerate(inventories):
        if type(row) is not dict:return None
        status=row.get('status')
        if status is not None and type(status) is not str:return None
        if status=='deleted':continue
        sid=row.get('correction_source_id')
        if type(sid) is not str:return None
        positions.setdefault(sid,[]).append(i)
    return positions


def _matching_impacts(inventories,positions,roots):
    if positions is None or type(roots) is not dict or any(type(sid) is not str for sid in roots):
        return [r for r in inventories if r.get('status')!='deleted' and r.get('correction_source_id') in roots]
    # A row has one source key; sorting positions restores the original order,
    # including duplicate records. No content is deduplicated or pre-evaluated.
    return [inventories[i] for i in sorted(i for sid in roots for i in positions.get(sid,()))]


def _regular_job(job):
    """Only reorder native scalar metadata, never malformed task records."""
    published=job.get('published_ids',[]);groups=job.get('completed_groups',[])
    return (type(job.get('id')) is str and type(job.get('created_at',0)) in (int,float)
        and type(published) is list and all(type(cid) is str for cid in published)
        and type(groups) is list and all(type(g) is dict and
            (not g.get('relations') or type(g['relations']) is dict and
             all(type(v) is str for v in g['relations'].values())) for g in groups))


def collect(store, scope, *, session_id, user_id, companion_id, channel, scene,
            exclude_source, model_id=None, limit=6):
    owners = {}
    same_turn="json_extract(data,'$.status')=? AND json_extract(data,'$.session_id') IS ? AND json_extract(data,'$.user_id') IS ? AND json_extract(data,'$.companion_id') IS ?"
    for turn in _records(store,scope,'host_turn',
            _TURN_FIELDS,
            same_turn,('active',session_id,user_id,companion_id)):
        if (turn.get('status') == 'active' and turn.get('session_id') == session_id
                and turn.get('user_id') == user_id and turn.get('companion_id') == companion_id):
            owners.update({sid: turn['id'] for sid in turn.get('source_versions', {})})
            owners['assistant-source:'+turn['id'].removeprefix('host:')]=turn['id']
    seen = set(); legacy_tasks = set()
    for delivery in _records(store,scope,'host_delivery',
            _DELIVERY_FIELDS,
            same_turn,('sent',session_id,user_id,companion_id)):
        if (delivery.get('status') == 'sent' and delivery.get('session_id') == session_id
                and delivery.get('user_id') == user_id and delivery.get('companion_id') == companion_id
                and delivery.get('source_context', {}).get('channel') == channel
                and delivery.get('source_context', {}).get('scene') == scene):
            told = delivery.get('write_outcome_versions', {})
            seen.update(told.values())
            # 早期回执使用无前缀的版本号。
            legacy_tasks.update(tid for tid, v in told.items() if not (type(v) is str and v.startswith(_PROGRESS)))
    candidates = []; checked_sources = set()
    projection = None
    def allowed(source, roots):
        nonlocal projection
        if (not source or source.get('status') != 'active' or source.get('version') != roots[source['id']]
                or source.get('channel') != channel or source.get('scene') != scene
                or not source.get('index_allowed', True) or not source.get('raw_index_allowed', True)):
            return False
        if projection is None:projection=recaps.projection_context(store, scope,_borrow=True)
        return bool(recaps.generation_source(store,scope,source['id'],_projection=projection))

    for job in _records(store,scope,'job',
            _JOB_FIELDS,
            "json_extract(data,'$.status') IS NOT 'deleted' AND json_extract(data,'$.user_id') IS ? AND json_extract(data,'$.companion_id') IS ?",
            (user_id,companion_id)):
        roots = job.get('source_versions', {})
        if (job.get('status') == 'deleted' or not roots or exclude_source in roots
                or job.get('user_id') != user_id or job.get('companion_id') != companion_id
                or not set(roots) <= owners.keys()):
            continue
        if not _regular_job(job):
            from .provenance import selection_source
            sources = [selection_source(store,scope,sid,projected=True) for sid in roots]
            if any(not allowed(s,roots) for s in sources):continue
            checked_sources.add(id(job))
        candidates.append(job)
    # Inspect only bounded recent outcomes. No full prose or provider error
    # strings enter the model. Older work remains in the existing queue UI.
    candidates.sort(key=lambda j: (j.get('created_at', 0), j['id']), reverse=True)
    views = semantic_index.claim_views(store, scope) if model_id and candidates else {}

    work = _vector_work(store, scope, model_id) if model_id and candidates else {}
    inventories=workflow.records(store,scope,'correction_impact') if candidates else []
    impact_positions=_impact_positions(inventories)

    # 处理进度版本，不再为全部候选任务判卡此刻能不能用；主动资格只给要展示的任务。
    eligible = None
    def current():
        nonlocal eligible
        if eligible is None:
            from .eligibility_cache import readonly
            from . import admission
            lazy = admission.view(store,scope,proactive=True)
            eligible = lazy if lazy is not None else {c['id'] for c in readonly(store,scope,proactive=True)}
        return eligible
    def sent():
        # 常规比对未命中时，再定位写入旧格式版本号的送达记录。
        turns = {}
        for delivery in _records(store,scope,'host_delivery',('turn_id','source_context','write_outcome_versions'),
                same_turn,('sent',session_id,user_id,companion_id)):
            if (delivery.get('source_context', {}).get('channel') == channel
                    and delivery.get('source_context', {}).get('scene') == scene):
                for tid, v in delivery.get('write_outcome_versions', {}).items():
                    if not (type(v) is str and v.startswith(_PROGRESS)): turns.setdefault(tid, []).append(delivery.get('turn_id'))
        return turns
    prepared = []
    for job in candidates:
        inventory = _inventory(_matching_impacts(inventories,impact_positions,job['source_versions']))
        prepared.append((job, inventory, _progress_version(store, scope, job, inventory, model_id, work)))
    told = _legacy_told(store, scope, [p for p in prepared if p[2] not in seen and p[0]['id'] in legacy_tasks],
                        model_id, views, seen, current, sent)
    shown = []; unshown = 0
    for job, inventory, version in prepared:
        if version in seen or job['id'] in told: continue
        if id(job) not in checked_sources:
            from .provenance import selection_source
            roots=job['source_versions']
            sources=[selection_source(store,scope,sid,projected=True) for sid in roots]
            if any(not allowed(s,roots) for s in sources):continue
        if len(shown) >= limit: unshown += 1; continue
        shown.append((job, inventory, version))
    items = []; dependencies = set()
    if shown:
        eligible = current()
        if not isinstance(eligible, set):
            eligible.prefetch([cid for job, _, _ in shown for cid in job.get('published_ids', [])])
    for job, inventory, version in shown:
        claims = [store.get_claim(scope, cid) for cid in job.get('published_ids', [])]
        live = [c for c in claims if c and c.get('status') == 'published' and c['id'] in eligible]
        item = _original_item(store, scope, job, claims, live, model_id, views, inventory)
        item['version'] = version
        items.append(item); dependencies.update(job['source_versions'])
    return dict(items=items, omitted=unshown, meaning='processing_only_not_fact_evidence'), dependencies


_PROGRESS = 'progress-v1:'


def _inventory(impacts):
    return [dict(status=r['status'],
        confirmed=sum(v['status']=='confirmed_held' for v in r.get('reviewed_candidates',{}).values()),
        uncertain=len(r.get('uncertain_ids',[])),coverage=r.get('search_coverage','not_scanned')) for r in impacts]


def _deduplicated(job):
    groups = job.get('completed_groups', [])
    return bool(groups) and all(g.get('status') == 'replayed' or
        bool(g.get('relations')) and set(g['relations'].values())=={'duplicate'} for g in groups)


def _vector_state(store, scope, view, model_id):
    if semantic_index.claim_embedding(store, scope, view, model_id): return 'ready'
    task = workflow.read(store, scope, semantic_index._item('claim', view, model_id)['id']) or {}
    return 'failed' if task.get('status') in {'error', 'exhausted', 'oversized'} else 'waiting'


_WORK = {'indexed': 'ready', 'error': 'failed', 'exhausted': 'failed', 'oversized': 'failed'}


def _vector_work(store, scope, model_id):
    """每张卡在这个模型下的向量任务记录（任务编号, 状态归类）。

    不读 claim_views、卡此刻的状态和版本、向量表那一行；卡到期、撤回、隐藏都不碰这些记录。
    """
    work = {}
    for task in _records(store, scope, 'embedding_task', ('id', 'item_id', 'status'),
            "json_extract(data,'$.item_kind') IS 'claim' AND json_extract(data,'$.model_id') IS ?", (model_id,)):
        work.setdefault(task.get('item_id'), []).append((task.get('id'), _WORK.get(task.get('status'), 'waiting')))
    return {cid: sorted(rows) for cid, rows in work.items()}


def _progress_version(store, scope, job, inventory, model_id, work):
    """任务自己的处理结果；不含卡片此刻资格和卡片版本。"""
    published = list(job.get('published_ids', []))
    index = 'not_configured'
    if model_id:

        # 失败的卡一到期就从汇总里掉出去、旧任务被重报 pending。改看本任务各卡的向量任务记录。
        index = [[cid, work.get(cid, [])] for cid in published]
    progress = dict(task_id=job['id'], intake_role=job.get('intake_role','user'), stage=job.get('status', 'unknown'),
                    deduplicated=_deduplicated(job), published_ids=published,
                    needs_clarification=bool(job.get('clarifications')), correction_inventory=inventory, index=index)
    return _PROGRESS + sha256(_dump([progress, job.get('attempts', 0), job.get('source_versions')]).encode()).hexdigest()


def _original_item(store, scope, job, claims, live, model_id, views, inventory):
    """原第 160–188 行的条目公式，逐字保留（键的顺序也是，旧版本哈希靠它）。"""
    deduplicated = _deduplicated(job)
    stage = job.get('status', 'unknown')
    outcome = ('deduplicated' if deduplicated else 'published' if live else 'no_memory_created') if stage == 'completed' else stage
    index = 'not_configured' if not model_id else 'not_applicable' if not live else 'ready'
    failed = 0; waiting = 0
    for claim in live if model_id else ():
        view = views.get(claim['id'])
        if not view:
            waiting += 1; continue
        state = _vector_state(store, scope, view, model_id)
        if state == 'ready': continue
        if state == 'failed': failed += 1
        else: waiting += 1
    if failed: index = 'failed'
    elif waiting: index = 'pending'
    item = dict(task_id=job['id'], intake_role=job.get('intake_role','user'),raw_storage='saved', processing=outcome,
                published_count=len(live), prior_publications_unavailable=len(claims)-len(live),
                needs_clarification=bool(job.get('clarifications')), index=index,
                retryable=stage in {'pending', 'error'} or index in {'pending', 'failed'})
    item['correction_inventory'] = inventory
    return item


def _legacy_version(store, scope, job, claims, live, model_id, views, inventory):
    item = _original_item(store, scope, job, claims, live, model_id, views, inventory)
    return sha256(_dump([item, job.get('attempts', 0), job.get('source_versions'),
                         [(c['id'], c['version']) for c in live]]).encode()).hexdigest()


def _legacy_told(store, scope, rows, model_id, views, seen, current, sent):
    """旧格式送达记录当时是否已用同样的处理进度告知过；返回已告知的任务编号。"""
    from itertools import combinations
    told = set(); misses = []
    for job, inventory, _ in rows:
        claims = [store.get_claim(scope, cid) for cid in job.get('published_ids', [])]
        published = [c for c in claims if c and c.get('status') == 'published']
        if _legacy_version(store, scope, job, claims, published, model_id, views, inventory) in seen:
            told.add(job['id']); continue
        misses.append((job, inventory, claims, published))
    if not misses: return told

    # 送达那一刻每张卡的状态和版本，知识时间账里本来就有；一句只查一次。
    turns = sent()
    then = _cards_when_sent(store, scope, {t for job, *_ in misses for t in turns.get(job['id'], ())},
                            {cid for job, *_ in misses for cid in job.get('published_ids', [])})
    for job, inventory, claims, published in misses:
        version = lambda live: _legacy_version(store, scope, job, claims, live, model_id, views, inventory)
        now = [(c['id'], c['version']) for c in published]
        for turn in turns.get(job['id'], ()):
            cards = [then.get((turn, cid)) for cid in job.get('published_ids', [])]
            if any(c is None for c in cards): continue
            live = [c for c in cards if c.get('status') == 'published']
            if [(c['id'], c['version']) for c in live] != now and version(live) in seen: break
        else:
            if len(published) <= 6:
                if not any(version(list(subset)) in seen
                           for size in range(len(published) - 1, -1, -1) for subset in combinations(published, size)):
                    continue
            else:
                eligible = current()
                if not isinstance(eligible, set): eligible.prefetch([c['id'] for c in published])
                if version([c for c in published if c['id'] in eligible]) not in seen: continue
        told.add(job['id'])
    return told


def _cards_when_sent(store, scope, turns, card_ids):
    """每次送达提交时，这些卡在知识时间账里的最后一条（整张卡）。

    送达那一刻＝确认送达时写进原话流水的 AI 原话在账里的 source-received 记录（库版本号、时刻）。
    账有时钟倒退记录、送达早于账的起点、卡的账被擦除，都不给结果（这次证明不了）。
    """
    if not turns or not card_ids or workflow.read(store, scope, 'knowledge-clock-issue'): return {}
    epoch = workflow.read(store, scope, 'knowledge-epoch')
    points = {}
    for turn in turns:
        row = workflow.read(store, scope, 'source-received:assistant-source:' + str(turn)) or {}
        if (row.get('status') == 'recorded' and type(row.get('revision')) is int and epoch
                and _instant(row['recorded_at']) >= _instant(epoch['recorded_at'])):
            points[turn] = (row['revision'], _instant(row['recorded_at']))
    if not points: return {}
    ids = sorted(card_ids); entries = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for row in _records(store, scope, 'knowledge_version', ('claim_id', 'status', 'revision', 'recorded_at', 'claim'),
                "json_extract(data,'$.claim_id') IN (" + ','.join('?' * len(part)) + ')', tuple(part)):
            entries.setdefault(row.get('claim_id'), []).append(row)
    result = {}
    for cid, rows in entries.items():
        if any(r.get('status') != 'recorded' for r in rows): continue
        for turn, (revision, moment) in points.items():
            last = None
            for r in rows:  # 账按写入顺序；同一库版本号、同一时刻的取后写的那条
                if r['revision'] <= revision and _instant(r['recorded_at']) <= moment and (
                        last is None or (r['revision'], _instant(r['recorded_at'])) >= (last['revision'], _instant(last['recorded_at']))):
                    last = r
            if last: result[turn, cid] = last['claim']
    return result

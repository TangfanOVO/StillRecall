"""Per-turn historical reads, separate from the current-record evidence pool.

Reuses the existing valid-time selector and evidence gate. A sample is a point
at which a record is supported, not proof of an entire month or of what the
system knew then. No provider calls or writes happen here. Semantic relevance
is still the replying model's responsibility; receipts prove scope and provenance.
"""
from copy import deepcopy
from hashlib import sha256

from . import recall_view, introductions
from .retrieval import retrieve, retrieve_stance_periods, build_conflict_groups, _time
from .store import ValidationError, RevisionConflict, _dump, _calendar_timezone as timezone


def requests(prepared, rows):
    if not isinstance(rows,list) or len(rows)>6:raise ValidationError('Historical read budget exceeded')
    seen=set()
    for row in rows:
        if (not isinstance(row,dict) or not {'request_quote','time_ref'}<=set(row)
                or set(row)-{'request_quote','time_ref','relation','asked_holder','identity_refs','view'}
                or row.get('view','valid_at') not in {'valid_at','expressed_at','known_at'}
                or not recall_view.bound_request(prepared['query'],row['request_quote'])
                or len(row['request_quote'])>2000
                or not isinstance(row['time_ref'],str) or not row['time_ref'].strip()
                or row['time_ref'] not in recall_view._unquoted(row['request_quote'])
                or row.get('relation','fact') not in {'fact','event','stance','stance_reason','intensity','commitment'}
                or row.get('asked_holder') not in (None,'user','assistant')):
            raise ValidationError('Historical read lacks a current question and time anchor')
        if row.get('asked_holder') and row.get('relation') not in {'stance','stance_reason','intensity'}:
            raise ValidationError('Historical holder only binds an attitude')
        key=_dump(row)
        if key in seen:raise ValidationError('Duplicate historical read')
        seen.add(key)
    return rows


def _conflicts(store, scope, sample, ids):
    from . import person_links
    edges,_=person_links.graph(store,scope)
    return build_conflict_groups(store.eligible_claims(scope,as_of=sample,proactive=False),set(ids),
                                person_equivalence=person_links.representatives(edges))


def _digest(package):
    return sha256(_dump(package).encode()).hexdigest()


def admit(store, scope, prepared, rows, *, limit=6):
    """Read at most the remaining shared budget; retain explicit partial coverage."""
    from . import delivery
    with store._lock:
        from .freshness import assert_material_dependencies
        assert_material_dependencies(store,scope,{'material_dependencies':delivery._material_dependencies(
            prepared,delivery.materials(store,scope,prepared,'hybrid'))})
        return _admit(store,scope,prepared,rows,limit=limit)


def _admit(store, scope, prepared, rows, *, limit):
    from . import delivery
    requests(prepared,rows)
    zone=timezone(prepared.get('calendar_timezone','UTC'))
    opened={};coverage=[];receipts={}
    for index,row in enumerate(rows):
        part={'quote':prepared['query'],'focus':row['request_quote'],'relation':row.get('relation','fact'),
              'asked_holder':row.get('asked_holder'),'time_ref':row['time_ref']}
        packet=retrieve(store,scope,row['request_quote'],proactive=True,defer_identity=True,
            query_vector=prepared.get('query_vector'),model_id=prepared.get('embedding_model_id'))
        if packet['status']=='backend_error':
            coverage.append(dict(request_index=index,request_quote=row['request_quote'],time_ref=row['time_ref'],
                mode='unresolved',reason='backend_unavailable',opened_ids=[],complete=False,
                not_found_is_not_absent=True,calendar_timezone=str(zone)))
            continue
        if row.get('view','valid_at')!='valid_at':
            from . import recorded_reads
            extra,bound,info=recorded_reads.admit(store,scope,prepared,row,index,packet,limit=max(0,limit-len(opened)))
            opened.update(extra);receipts.update(bound);coverage.append(info)
            continue
        # Current records provide navigation only; they cannot fill a past view.
        packet['items']=[];packet['conflict_groups']=[]
        parts=retrieve_stance_periods(store,scope,prepared['query'],[part],packet,
            participants={'user':prepared['participants']['user_id'],'assistant':prepared['participants']['companion_id']},
            generic_periods=True,calendar_zone=zone)
        view=parts[0].get('evidence_view',{'mode':'unresolved','reason':'unsupported_time_anchor'})
        info={'request_index':index,'request_quote':row['request_quote'],'time_ref':row['time_ref'],
              'mode':view['mode'],'calendar_timezone':str(zone),'opened_ids':[],
              'complete':False,'whole_library_searched':False,'not_found_is_not_absent':True}
        coverage.append(info)
        if view['mode']!='historical':
            info['reason']=view.get('reason','use_current_record_view');continue
        info.update(start=view.get('start'),end=view.get('end'))
        withheld=[];candidates=[]
        # Samples retain separate projections: never flatten (time, claim) into
        # the ordinary claim-id map, even when one claim occurs in two requests.
        for sample in view['samples']:
            at={c['id']:c for c in store.eligible_claims(scope,as_of=sample,proactive=False)}
            for cid in view.get('sample_claim_ids',{}).get(sample,view['eligible_claim_ids']):
                if cid not in at:continue
                claim=at[cid]
                if (row.get('relation') in {'stance','stance_reason','intensity'} and claim['kind']!='stance'):
                    continue
                if any(s==sample and c['id']==cid for s,c in candidates):continue
                candidates.append((sample,claim))
        # The underlying selector is bounded and reports overflow explicitly.
        for sample,claim in candidates:
            if len(opened)>=limit:
                withheld.append('read_budget');continue
            try:
                package=delivery.evidence(store,scope,claim,None,as_of=sample)
                if _conflicts(store,scope,sample,package['support_claim_versions']):
                    withheld.append('conflict_at_requested_time');continue
                bindings=introductions.authorize(store,scope,prepared,delivery._package_people(package),row.get('identity_refs'))
            except RevisionConflict:raise
            except ValidationError:
                withheld.append('identity_or_evidence_unavailable');continue
            handle='history:'+sha256(_dump([prepared['turn_id'],index,sample,claim['id']]).encode()).hexdigest()[:24]
            time_view={'mode':'valid_at','as_of':sample,'time_ref':row['time_ref'],
                       'request_quote':row['request_quote'],'query_start':view.get('start'),
                       'query_end':view.get('end'),'calendar_timezone':str(zone),
                       'point_is_not_whole_period':True,'system_knowledge_time':False}
            package['time_view']=time_view
            package['statement_contract']=delivery.statements.contract(package)
            opened[handle]=package;info['opened_ids'].append(handle)
            receipts[handle]={'claim_id':claim['id'],'time_view':deepcopy(time_view),'package_digest':_digest(package)}
            for binding in bindings.values():
                prepared['used_person_link_versions'].update(binding.get('person_link_versions',{}))
        info['withheld_reasons']=sorted(set(withheld))
        info['complete']=not withheld and view['mode']=='historical'
        if not info['opened_ids']:info['reason']=withheld[0] if withheld else 'no_eligible_evidence_in_requested_view'
    prepared['historical_evidence']=opened
    prepared['historical_receipts']=receipts
    prepared['historical_coverage']=coverage
    # Erasure and the call ledger need these roots, but they are never added to
    # current claims, current source excerpts or current support-claim receipts.
    for package in opened.values():prepared['source_versions'].update(package['source_versions'])
    from .freshness import source_policy_digest,source_causal_fingerprints
    prepared['source_policy_digest']=source_policy_digest(store,scope,prepared['source_versions'])
    prepared['source_causal_fingerprints']=source_causal_fingerprints(store,scope,prepared['source_versions'])
    return opened


def assert_receipts(store, scope, receipts):
    from . import delivery
    if not isinstance(receipts,dict) or len(receipts)>6:raise RevisionConflict('Invalid historical receipt budget')
    for row in receipts.values():
        try:
            if row['time_view'].get('mode') in {'expressed_at','known_at'}:
                from .recorded_reads import assert_receipt
                assert_receipt(store,scope,row)
                continue
            view=row['time_view'];sample=view['as_of']
            if view['mode']!='valid_at' or not view['point_is_not_whole_period'] or view['system_knowledge_time']:
                raise ValidationError('Historical time contract changed')
            if view['query_start'] and _time(sample)<_time(view['query_start']):raise ValidationError('Historical sample before request')
            if _time(sample)>=_time(view['query_end']):raise ValidationError('Historical sample after request')
            claim=store.get_claim(scope,row['claim_id'])
            if not claim:raise ValidationError('Historical claim removed')
            package=delivery.evidence(store,scope,claim,None,as_of=sample)
            package['time_view']=deepcopy(view);package['statement_contract']=delivery.statements.contract(package)
            if _digest(package)!=row['package_digest'] or _conflicts(store,scope,sample,package['support_claim_versions']):
                raise ValidationError('Historical evidence or conflict changed')
            from .freshness import assert_identity_bindings
            assert_identity_bindings(store,scope,package,include_quiet=True)
        except (ValidationError,KeyError,TypeError,ValueError) as exc:
            raise RevisionConflict('Historical evidence no longer has the same authorized view') from exc


def render(store, scope, package, names):
    from . import delivery
    view=package['time_view']
    if view['mode'] in {'expressed_at','known_at'}:
        from .recorded_reads import render as recorded_render
        return recorded_render(package,names)
    line=(delivery._stance_expression(store,scope,package['claim'],names=names)+
          delivery.statements.render_reason_links(package,names) if package.get('expression_only')
          else delivery.statements.render(package,names))
    return (f"关于『{view['time_ref']}』，以下是记录在 {view['as_of']} 所支持的状态"
            '（不据此推定整个时段，也不表示当时系统已经知道）：\n'+line)


def unanswered(coverage, selected):
    """An uncompleted part stays local; unrelated candidate conflicts stay quiet."""
    issues=[];lines=[]
    for row in coverage:
        if set(row['opened_ids'])&set(selected):continue
        reason=row.get('reason','not_selected')
        message=('还没确定是哪一年' if reason=='year_not_unique' else
                 '缺少那时的系统入库时间记录，不能拿原话日期补上' if reason=='system_time_before_ledger' else
                 '系统记账时钟曾倒退，暂不能确定入库时间' if reason=='system_clock_uncertain' else
                 '还有材料没读完' if reason=='read_budget' else
                 '还没查到在该时间可用的证据，不代表没有记录' if reason=='no_eligible_evidence_in_requested_view' else
                 '还没核清时间、人物和证据的对应关系')
        lines.append(f"『{row['time_ref']}』这部分{message}，先不补结论。")
        issues.append({'request_index':row['request_index'],'reason':reason})
    return lines,issues

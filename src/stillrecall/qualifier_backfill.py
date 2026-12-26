"""Paged old-record field review, separate from conversations and fact creation.

Only a changed input can reopen an unresolved review. Transport/format failures
have bounded retries. Coverage distinguishes scanning from successful review.
"""
from hashlib import sha256
import json
import time
import uuid

from . import workflow,qualifiers,source_views
from .store import ValidationError,RevisionConflict,_dump,_instant

SCAN_SIZE=32
PAGE_SIZE=8
CHAR_BUDGET=24000
LEASE_SECONDS=900
CONTEXT_PROTOCOL=1
CONTEXT_LIMIT=64
_SCAN='qualifier-backfill-scan'


def _hash(value):return sha256(_dump(value).encode()).hexdigest()
def _key(cid):return 'qualifier-task:'+_hash(cid)[:24]


def _scan_current(store,scope,scan):
    return bool(scan and scan.get('context_protocol')==CONTEXT_PROTOCOL and scan.get('complete_revision')==store.revision(scope)
        and (scan.get('next_transition') is None or time.time()<scan['next_transition']))


def _directory(store,scope):
    # ponytail: eligibility still scans the local ledger. Stable-ID pages bound
    # persisted work and prompts; a shared dirty index is needed at server scale.
    all_claims={c['id']:c for c in store.list_claims(scope)}
    eligible={c['id']:c for c in store.eligible_claims(scope,proactive=False)}
    restricted=[c for cid,c in all_claims.items() if cid not in eligible]
    return all_claims,eligible,restricted


def _related(claim,other):
    # Navigation only: a shared target never asserts the same event or cause.
    target=claim['payload'].get('target_id')
    return bool(target and target in [v for k,v in other.get('payload',{}).items() if k.endswith('_id')])


def _stamp(store,scope,claim,all_claims,eligible,restricted):
    refs={r['source_id'] for r in claim['source_refs']}
    context=[c for c in all_claims.values() if c['id']!=claim['id'] and _related(claim,c)]
    ids={claim['id']}|{c['id'] for c in context}
    reviews=[r for r in qualifiers.records(store,scope)+qualifiers.guards(store,scope) if r['claim_id'] in ids]
    # Hashes only; no shadow copy of deleted source text in task ledgers.
    return _hash([CONTEXT_PROTOCOL,claim,reviews,[(sid,store.get_source(scope,sid)) for sid in sorted(refs)],
        sorted(context,key=lambda c:c['id']),sorted((cid,sid) for cid,sid in workflow.holds(store,scope) if cid in ids),
        [(c['id'],c['id'] in eligible,_view(store,scope,c,restricted) if c['id'] in eligible else None) for c in sorted(context,key=lambda c:c['id'])],
        claim['id'] in eligible,bool(_view(store,scope,claim,restricted)),qualifiers.permissions(store,scope,claim,eligible)])


def _view(store,scope,claim,restricted):
    sources={r['source_id']:store.get_source(scope,r['source_id']) for r in claim['source_refs']}
    # Derived AI text must retain its actual upstream permission. An active SQL
    # source is not sufficient proof for reviewing an invalidated AI copy.
    from .recaps import generation_source
    for sid,source in list(sources.items()):
        if source and source.get('role')=='assistant':sources[sid]=generation_source(store,scope,sid)
    if any(not s for s in sources.values()):return None
    view=source_views.for_claim(claim,sources,restricted_claims=restricted)
    if not view['complete']:return None
    merged={}
    _merge_sources(store,scope,merged,view['sources'])
    for proofs in qualifiers.retained_corrections(store,scope,claim).values():
        _merge_sources(store,scope,merged,proofs)
    return list(merged.values())


def _missing(store,scope,claim,eligible):
    return sorted(f for f,row in qualifiers.permissions(store,scope,claim,eligible).items() if not row['allowed'])


def _merge_sources(store,scope,sources,views):
    for view in views:
        sid=view['id']
        if sid in sources:
            raw=store.get_source(scope,sid)
            ranges=[(s['start'],s['end']) for v in (sources[sid],view) for s in v['spans']]
            view=source_views._view(raw,source_views._parts(raw),ranges)
        sources[sid]=view


def _sync_one(store,scope,claim,all_claims,eligible,restricted,now):
    key=_key(claim['id']);prior=workflow.read(store,scope,key)
    digest=_stamp(store,scope,claim,all_claims,eligible,restricted)
    reason=None
    if claim['id'] not in eligible:reason='source_or_policy_unavailable'
    elif not _view(store,scope,claim,restricted):
        reason='ai_ancestor_unverified' if any((store.get_source(scope,r['source_id']) or {}).get('role')=='assistant' for r in claim['source_refs']) else 'source_context_unavailable'
    if (prior and prior.get('digest')==digest and prior.get('status')!='deleted'
        and (prior['status']=='excluded')==bool(reason)):return prior
    missing=_missing(store,scope,claim,eligible)
    status='excluded' if reason else 'queued' if missing else 'reviewed'
    row=dict(id=key,kind='qualifier_task',claim_id=claim['id'],digest=digest,status=status,
        fields=missing,attempts=0,available_at=now,updated_at=now,reason_code=reason,
        context_cursor='',context_epoch=uuid.uuid4().hex,context_candidates={},context_pages=0,context_scanned=0,
        context_unavailable=0,context_oversized=0,context_exhausted=False,
        claim_versions={claim['id']:claim['version']},source_versions={r['source_id']:(store.get_source(scope,r['source_id']) or {}).get('version') for r in claim['source_refs']})
    workflow.write(store,scope,key,'qualifier_task',row)
    return row


def scan_page(store,scope,*,now=None):
    now=time.time() if now is None else now
    with store._transaction(scope):
        revision=store.revision(scope);scan=workflow.read(store,scope,_SCAN)
        if _scan_current(store,scope,scan):return scan
        if not scan or scan.get('status')=='completed' or scan.get('context_protocol')!=CONTEXT_PROTOCOL:
            scan=dict(id=_SCAN,kind='qualifier_scan',status='scanning',cursor='',round=(scan or {}).get('round',0)+1,
                started_revision=revision,visited=0,context_protocol=CONTEXT_PROTOCOL)
        all_claims,eligible,restricted=_directory(store,scope)
        if not scan['cursor']:
            wall_now=time.time()
            times=[_instant(c[k]).timestamp() for c in all_claims.values() if c['status']!='deleted'
                for k in ('valid_from','valid_until','expires_at') if c.get(k)]
            scan['next_transition']=min((t for t in times if t>wall_now),default=None)
        rows=store._db.execute("SELECT id,data FROM claims WHERE scope_id=? AND id>? AND json_extract(data,'$.kind')='stance' ORDER BY id LIMIT ?",
            (scope,scan['cursor'],SCAN_SIZE+1)).fetchall()
        for row in rows[:SCAN_SIZE]:
            claim=json.loads(row['data']);scan['cursor']=row['id'];scan['visited']+=1
            if claim['status']=='deleted':continue
            _sync_one(store,scope,claim,all_claims,eligible,restricted,now)
        if len(rows)<=SCAN_SIZE:
            scan['status']='completed'
            # A write behind the cursor forces another pass, never a false
            # whole-library completion at the last page of a mixed snapshot.
            scan['complete_revision']=revision if scan['started_revision']==revision else None
        workflow.write(store,scope,_SCAN,'qualifier_scan',scan)
        return scan


def coverage(store,scope):
    scan=workflow.read(store,scope,_SCAN);counts={};rows=workflow.records(store,scope,'qualifier_task')
    for row in rows:
        state=row['status'];counts[state]=counts.get(state,0)+1
    current=_scan_current(store,scope,scan)
    return dict(scan_current=current,scan=scan,counts=counts,
        recent_tasks=[{k:r.get(k) for k in ('claim_id','status','fields','reason_code','attempts','error_type',
            'context_pages','context_scanned','context_exhausted','context_unavailable','context_oversized')} for r in rows[-20:]],
        task_window_complete=len(rows)<=20,
        assessment_complete=current and not any(n for k,n in counts.items() if k not in {'reviewed','deleted'}))


def _prepare(store,scope,now):
    scan_page(store,scope,now=now)
    with store._transaction(scope):
        tasks=workflow.records(store,scope,'qualifier_task')
        for row in tasks:
            if row['status']=='running' and row.get('lease_until',0)<=now:
                batch=workflow.read(store,scope,row.get('batch_id',''))
                if batch and batch['status']=='running':
                    batch.update(status='abandoned',calls_complete=False);workflow.write(store,scope,batch['id'],'qualifier_batch',batch)
                row.update(status='queued' if row['attempts']<3 else 'error',available_at=now)
                workflow.write(store,scope,row['id'],'qualifier_task',row)
        due=sorted((r for r in tasks if r['status']=='queued' and r['available_at']<=now),key=lambda r:(r['available_at'],r['claim_id']))
        if not due:return None
        all_claims,eligible,restricted=_directory(store,scope)
        selected=[];existing={};sources={};size=0
        for row in due:
            if selected and (selected[0].get('dedicated_context') or row.get('dedicated_context')):continue
            claim=all_claims.get(row['claim_id'])
            if not claim or claim['status']=='deleted':continue
            row=_sync_one(store,scope,claim,all_claims,eligible,restricted,now)
            if row['status']!='queued':continue
            view=_view(store,scope,claim,restricted)
            carry={cid:eligible[cid] for candidates in row.get('context_candidates',{}).values() for cid,version in candidates.items()
                if cid in eligible and eligible[cid]['version']==version}
            carry_views={cid:_view(store,scope,c,restricted) for cid,c in carry.items()}
            carry={cid:c for cid,c in carry.items() if carry_views[cid]}
            amount=len(_dump([claim,view]))+sum(len(_dump([c,carry_views[cid]])) for cid,c in carry.items() if cid not in existing)
            if amount>CHAR_BUDGET:
                row.update(status='blocked',reason_code='carried_context_capacity' if carry else 'single_record_capacity');workflow.write(store,scope,row['id'],'qualifier_task',row);continue
            if len(selected)>=PAGE_SIZE or size+amount>CHAR_BUDGET or len(set(existing)|set(carry)|{claim['id']})>CONTEXT_LIMIT:continue
            selected.append(row);existing[claim['id']]=claim;size+=amount
            _merge_sources(store,scope,sources,view)
            for cid,c in carry.items():
                existing[cid]=c;_merge_sources(store,scope,sources,carry_views[cid])
        if not selected:return None
        pages={}
        for row in selected:
            owner=existing[row['claim_id']];cursor=row.get('context_cursor','')
            page=dict(epoch=row['context_epoch'],after=cursor,next=cursor,scanned=0,included=0,offered_ids=[],
                carried_ids=sorted({cid for cs in row.get('context_candidates',{}).values() for cid in cs if cid in existing}),
                unavailable=0,oversized=0,exhausted=True)
            own_size=len(_dump([owner,_view(store,scope,owner,restricted)]))
            related=sorted((c for c in eligible.values() if c['id']!=owner['id'] and c['id']>cursor and _related(owner,c)),key=lambda c:c['id'])
            for c in related:
                view=_view(store,scope,c,restricted)
                amount=len(_dump([c,view]))
                if not view:page['unavailable']+=1
                elif own_size+amount>CHAR_BUDGET:page['oversized']+=1
                else:
                    if c['id'] not in existing:
                        # A batch-full record has not been examined. Never
                        # skip it to fit a later, smaller record past the cursor.
                        if len(existing)>=CONTEXT_LIMIT or size+amount>CHAR_BUDGET:page['exhausted']=False;break
                        existing[c['id']]=c;size+=amount
                        _merge_sources(store,scope,sources,view)
                    page['included']+=1
                    page['offered_ids'].append(c['id'])
                page['next']=c['id'];page['scanned']+=1
            pages[row['claim_id']]=page
        if len(selected)==1 and selected[0].get('dedicated_context'):
            row=selected[0];page=pages[row['claim_id']]
            if not page['exhausted'] and not page['scanned']:
                # The prior zero-progress page already let the model reduce
                # its opaque shortlist. The unchanged dedicated page still
                # cannot hold the joint proof: report capacity, never poll.
                row.update(status='blocked',reason_code='carried_context_capacity',updated_at=now)
                workflow.write(store,scope,row['id'],'qualifier_task',row)
                return None
        bid='qualifier-batch-'+uuid.uuid4().hex
        for row in selected:
            row.update(status='running',attempts=row['attempts']+1,lease_until=now+LEASE_SECONDS,batch_id=bid)
            workflow.write(store,scope,row['id'],'qualifier_task',row)
        batch=dict(id=bid,kind='qualifier_batch',status='running',calls=[],calls_complete=False,
            task_ids=[r['id'] for r in selected],source_versions={sid:s['version'] for sid,s in sources.items()},
            claim_versions={cid:c['version'] for cid,c in existing.items()},context_pages=pages,
            context_complete=all(p['exhausted'] and not p['after'] and not p['unavailable'] and not p['oversized'] for p in pages.values()))
        batch['source_versions']=workflow.context_source_versions(store,scope,batch['source_versions'])
        workflow.write(store,scope,bid,'qualifier_batch',batch)
        return selected,existing,sources,batch


def _candidates(data,selected,existing):
    """Opaque navigation hints only; never a remembered summary or approval."""
    values=data.get('context_candidates',[]);targets={r['claim_id']:set(r['fields']) for r in selected};found={};errors=set()
    if not isinstance(values,list) or len(values)>PAGE_SIZE*3:raise ValidationError('Invalid context candidates')
    for value in values:
        cid=value.get('claim_id') if isinstance(value,dict) else None
        try:
            if (not isinstance(value,dict) or set(value)!={'claim_id','field','evidence_ids'} or cid not in targets
                or value['field'] not in targets[cid] or value['field'] in found.get(cid,{})):raise ValidationError('Invalid candidate field')
            ids=value['evidence_ids']
            if not isinstance(ids,list) or len(ids)>8 or any(not isinstance(x,str) or x==cid or x not in existing for x in ids) or len(ids)!=len(set(ids)):
                raise ValidationError('Candidate evidence not offered')
            found.setdefault(cid,{})[value['field']]={eid:existing[eid]['version'] for eid in ids}
        except (ValueError,KeyError,TypeError):
            if isinstance(cid,str) and cid in targets:errors.add(cid)
            else:raise ValidationError('Unbound candidate target')
    return found,errors


def _inputs_live(store,scope,batch,existing,sources):
    """Recheck before each external stage, not only before final writes."""
    with store._transaction(scope):
        current=workflow.read(store,scope,batch['id'])
        if not current or current['status']!='running':raise RevisionConflict('Backfill receipt changed')
        for tid in batch['task_ids']:
            task=workflow.read(store,scope,tid)
            if not task or task['status']!='running' or task.get('batch_id')!=batch['id']:raise RevisionConflict('Backfill lease changed')
        workflow.live_sources(store,scope,batch['source_versions'])
        all_claims,eligible,restricted=_directory(store,scope);latest={}
        for cid,claim in existing.items():
            if cid not in eligible or all_claims.get(cid)!=claim:raise RevisionConflict('Backfill input changed')
            views=_view(store,scope,claim,restricted)
            if not views:raise RevisionConflict('Backfill context unavailable')
            _merge_sources(store,scope,latest,views)
        if latest!=sources:raise RevisionConflict('Backfill source projection changed')


def run_once(store,scope,model_factory,*,now=None):
    now=time.time() if now is None else now
    prepared=_prepare(store,scope,now)
    if not prepared:return dict(status='idle',calls=[],coverage=coverage(store,scope))
    selected,existing,sources,batch=prepared;batch_id=batch['id']
    from .batching import _PROMPT,_REVIEW,_reviews
    targets={r['claim_id'] for r in selected}
    try:
        from .call_accounting import track
        batch['calls']=track(store,scope,batch_id,batch,batch['calls'])
        model=model_factory()
        _inputs_live(store,scope,batch,existing,sources)
        retained={cid:{field:[s['id'] for s in views] for field,views in qualifiers.retained_corrections(store,scope,c).items()}
            for cid,c in existing.items() if cid in targets}
        data=workflow.call(model,'batch_plan',_PROMPT+'\n本任务是旧字段补审，不是新聊天。只给qualifier_reviews及可选context_candidates；candidates/decisions/issues为空，不改人物、事件、因果、强度或层级。只能改review_targets本轮列出的字段，已核字段不能顺带降级。待核可明确pending，无需追问用户。只能用给出的存活来源与existing证据。qualifier_guards中的字段曾依赖具体证据，删源/撤回不等于独立；只能用新的有效linked证据补审，否则pending。仅retained_dependency_corrections标明的字段已有经过独立审核的误关联纠错，可重读列出的sources与原表达后复核independent；此任务不能新建dependency_corrections或改原表达。context_pages是每个目标本页的导航范围，不是同事件证明；页面末尾也不等于所有证明同时在眼前。尚需合起来核对的片段可在pending字段给context_candidates:[{claim_id,field,evidence_ids}]，每字段最多8个本轮existing编号，显式替换该字段保留的候选；不写推测摘要，不把分别看过当成联合证明。只有本轮实际提供的完整联合证据能提议linked并经审核放行。',
            dict(schema_version=1,maintenance_kind='qualifier_backfill',sources=[workflow.source_payload(s) for s in sources.values()],
                qualifier_guards=[{k:r[k] for k in ('claim_id','field','status')} for r in qualifiers.guards(store,scope) if r['claim_id'] in targets],
                retained_dependency_corrections=retained,
                existing=list(existing.values()),review_targets=[dict(claim_id=r['claim_id'],fields=r['fields']) for r in selected],
                context_candidates={r['claim_id']:r.get('context_candidates',{}) for r in selected},
                context_pages=batch['context_pages'],existing_window_complete=batch['context_complete']),batch['calls'])
        if (not isinstance(data,dict) or set(data)-{'schema_version','candidates','decisions','issues','qualifier_reviews','context_candidates'}
            or data.get('schema_version',1)!=1 or any(data.get(k,[]) for k in ('candidates','decisions','issues'))):
            raise ValidationError('Old qualifier review cannot create or rewrite facts')
        proposals,errors=qualifiers.propose_existing(store,scope,data,existing,sources,include_quiet=True)
        proposals=[r for r in proposals if r['claim_id'] in targets]
        candidates,candidate_errors=_candidates(data,selected,existing)
        target_fields={r['claim_id']:set(r['fields']) for r in selected}
        for proposal in proposals:
            # This job repairs missing fields. A wider re-review must be a
            # separate host target, never a model-expanded mutation scope.
            proposal['qualifiers']={f:r for f,r in proposal['qualifiers'].items() if f in target_fields[proposal['claim_id']]}
        _inputs_live(store,scope,batch,existing,sources)
        decisions={}
        if proposals:
            response=workflow.call(model,'batch_review',_REVIEW+'\ncontext_candidates仅是导航线索，未获事实批准；必须读本轮sources/ existing的完整联合证明。context_pages表示翻页范围，扫到末页不等于证据充分。',
                dict(maintenance_kind='qualifier_backfill',sources=[workflow.source_payload(s) for s in sources.values()],existing=list(existing.values()),
                     context_candidates=candidates,context_pages=batch['context_pages'],existing_window_complete=batch['context_complete'],
                     retained_dependency_corrections=retained,
                     risky=[dict(candidate=r,decision={'relation':'review_qualifiers'}) for r in proposals]),batch['calls'])
            decisions=_reviews(response,{r['key'] for r in proposals})
        with store._transaction(scope):
            current=workflow.read(store,scope,batch['id'])
            if not current or current['status']!='running':raise RevisionConflict('Backfill receipt changed')
            for row in selected:
                live=workflow.read(store,scope,row['id'])
                if not live or live.get('batch_id')!=batch['id'] or live['status']!='running':raise RevisionConflict('Backfill lease changed')
            outcomes=[];stale=set();all_claims,eligible,restricted=_directory(store,scope)
            changed={r['claim_id'] for r in selected if _stamp(store,scope,all_claims[r['claim_id']],all_claims,eligible,restricted)!=r['digest']}
            malformed=({r.get('claim_id') for r in errors}&targets)|candidate_errors
            assessed={r['claim_id']:set(r['qualifiers']) for r in proposals}
            review_blocked={r['claim_id'] for r in proposals if decisions[r['key']]['decision']!='approve'}
            for proposal in proposals:
                review=decisions[proposal['key']]
                if review['decision']!='approve' or proposal['claim_id'] in malformed:continue
                cid=proposal['claim_id'];c=all_claims.get(cid)
                supports={eid for r in proposal['qualifiers'].values() for eid in r['evidence_ids']}
                ids={cid}|supports|{eid for cs in candidates.get(cid,{}).values() for eid in cs}
                if any(eid not in eligible or all_claims.get(eid)!=existing.get(eid) for eid in ids):stale.add(cid);continue
                try:
                    proof_ids={r['source_id'] for eid in ids for r in existing[eid]['source_refs']}
                    workflow.live_sources(store,scope,{sid:batch['source_versions'][sid] for sid in proof_ids})
                    if any(not _view(store,scope,all_claims[eid],restricted) for eid in ids):raise RevisionConflict('Backfill context changed')
                except (KeyError,RevisionConflict):stale.add(cid);continue
                approved=qualifiers.apply(store,scope,c,proposal['qualifiers'],review.get('qualifier_fields',[]),batch_id)
                outcomes.extend({k:r[k] for k in ('id','claim_id','field','status','version')} for r in approved)
            all_claims,eligible,restricted=_directory(store,scope)
            for row in selected:
                c=all_claims[row['claim_id']];missing=_missing(store,scope,c,eligible)
                omitted=bool(set(missing)-assessed.get(c['id'],set()))
                retry=c['id'] in stale or c['id'] in malformed or omitted
                page=batch['context_pages'][c['id']]
                if c['id'] in changed:
                    # Evidence inserted behind the cursor, elapsed validity or
                    # changed permissions require a fresh navigation epoch.
                    row.update(context_cursor='',context_epoch=uuid.uuid4().hex,context_candidates={},context_pages=0,context_scanned=0,
                        context_unavailable=0,context_oversized=0,context_exhausted=False,attempts=0,dedicated_context=False)
                elif not retry and c['id'] not in review_blocked:
                    row.update(context_cursor=page['next'],context_pages=row.get('context_pages',0)+1,
                        context_scanned=row.get('context_scanned',0)+page['scanned'],
                        context_unavailable=row.get('context_unavailable',0)+page['unavailable'],
                        context_oversized=row.get('context_oversized',0)+page['oversized'],context_exhausted=page['exhausted'],
                        dedicated_context=not page['exhausted'] and not page['scanned'])
                    props=next((p['qualifiers'] for p in proposals if p['claim_id']==c['id']),{})
                    carry={f:cs for f,cs in row.get('context_candidates',{}).items() if f in missing}
                    carry.update({f:cs for f,cs in candidates.get(c['id'],{}).items() if f in missing and props.get(f,{}).get('basis')=='pending'})
                    row['context_candidates']=carry
                more=bool(missing and not retry and c['id'] not in review_blocked and not row.get('context_exhausted'))
                row.update(status=('queued' if row['attempts']<3 else 'error') if retry else ('waiting' if missing else 'reviewed'),fields=missing,
                    digest=_stamp(store,scope,c,all_claims,eligible,restricted),available_at=now+10*row['attempts'],updated_at=now,
                    reason_code='changed_during_review' if c['id'] in stale else 'invalid_or_omitted_assessment' if retry else 'review_not_approved' if c['id'] in review_blocked else (
                        ('context_capacity' if row.get('context_oversized') else 'context_unavailable' if row.get('context_unavailable') else 'needs_evidence_or_assessment') if missing else None))
                if (c['id'] in changed and missing) or more:
                    row.update(status='queued',attempts=0,available_at=now,reason_code='context_changed' if c['id'] in changed else 'context_next_page')
                workflow.write(store,scope,row['id'],'qualifier_task',row)
            batch.update(status='partial' if stale else 'completed',calls_complete=True,outcomes=outcomes,error_count=len(errors),stale_claim_ids=sorted(stale))
            workflow.write(store,scope,batch['id'],'qualifier_batch',batch)
    except Exception as exc:
        with store._transaction(scope):
            current=workflow.read(store,scope,batch['id'])
            if current and current['status']=='running':
                batch.update(status='stale' if isinstance(exc,RevisionConflict) else 'error',calls_complete=True,error_type=type(exc).__name__)
                workflow.write(store,scope,batch['id'],'qualifier_batch',batch)
            else:batch=dict(status=(current or {}).get('status','stale'),calls=batch['calls'])
            for row in selected:
                live=workflow.read(store,scope,row['id'])
                if live and live.get('batch_id')==batch_id and live['status']=='running':
                    live.update(status='queued' if live['attempts']<3 else 'error',available_at=now+10*live['attempts'],error_type=type(exc).__name__)
                    workflow.write(store,scope,live['id'],'qualifier_task',live)
    return {**batch,'coverage':coverage(store,scope)}

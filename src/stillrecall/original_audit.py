"""Shared bounded queue for independently reviewed original-evidence scopes.

Adapters own meaning and permissions. This scheduler only owns durable progress,
leases, retry limits and the pre-call/commit snapshots. No facts are fabricated.
"""
from hashlib import sha256
import time
import uuid

from . import workflow,read_phase
from .store import RevisionConflict,_dump,_instant


def plain_withdrawal(claim,held):
    return (claim.get('status')=='retracted' and claim.get('basis')=='direct'
        and claim.get('domain')=='reality' and not claim.get('archived') and not claim.get('no_proactive')
        and not any(claim.get(k) for k in ('expires_at','valid_until','current_superseded_at','historical_uncertain_after'))
        and claim['id'] not in held)


class AuditQueue:
    def __init__(self,name,targets,context,metadata,plans,apply,prompt,review_prompt,*,scan_size=32,page_size=8,char_budget=24000,lease_seconds=900,completed_status='released',resolve_target=None):
        self.name=name;self.prefix=name.replace('_','-');self.scan_id=self.prefix+'-scan'
        self.targets=targets;self.context=context;self.metadata=metadata;self.plans=plans;self.apply=apply
        self.prompt=prompt;self.review_prompt=review_prompt
        self.scan_size=scan_size;self.page_size=page_size;self.char_budget=char_budget;self.lease_seconds=lease_seconds
        self.completed_status=completed_status;self.resolve_target=resolve_target

    def sync(self,store,scope,target,now,prepared=None):
        context,reason=prepared if prepared is not None else self.context(store,scope,target)
        key=self.prefix+':'+sha256(_dump(target['id']).encode()).hexdigest()[:24]
        prior=workflow.read(store,scope,key)
        digest=context['digest'] if context else sha256(_dump([target,reason]).encode()).hexdigest()
        if prior and prior.get('digest')==digest and prior['status']!='deleted':return prior,context
        row=dict(id=key,kind=self.name,target_id=target['id'],digest=digest,
            status='excluded' if reason else self.completed_status if context['packet'].get('already_released') or context['packet'].get('already_complete') else 'queued',
            reason_code=reason,attempts=0,available_at=now,updated_at=now,**self.metadata(store,scope,target))
        workflow.write(store,scope,key,self.name,row)
        return row,context

    def stamp(self,store,scope):
        with store._lock:
            return (store.revision(scope),store._db.total_changes,
                    store._db.execute('PRAGMA data_version').fetchone()[0])

    @read_phase.batch
    def scan_page(self,store,scope,*,now=None):
        now=time.time() if now is None else now
        stamp=self.stamp(store,scope);revision=stamp[0];scan=workflow.read(store,scope,self.scan_id)
        if (scan and scan['status']=='completed' and scan.get('complete_revision')==revision
            and (scan.get('next_transition') is None or time.time()<scan['next_transition'])):return scan
        if not scan or scan['status']=='completed':
            scan=dict(id=self.scan_id,kind=self.name+'_scan',status='scanning',cursor='',visited=0,
                started_revision=revision,round=(scan or {}).get('round',0)+1)
        remaining=sorted((g for g in self.targets(store,scope) if g['id']>scan['cursor']),key=lambda g:g['id'])
        prepared=[(t,self.context(store,scope,t)) for t in remaining[:self.scan_size]]
        times=[_instant(c[k]).timestamp() for c in store.list_claims(scope)
            for k in ('valid_from','valid_until','expires_at','current_superseded_at','historical_uncertain_after') if c.get(k)]
        with store._transaction(scope):
            if self.stamp(store,scope)!=stamp:raise RevisionConflict('Audit scan changed during preparation')
            for target,context in prepared:
                self.sync(store,scope,target,now,context);scan['cursor']=target['id'];scan['visited']+=1
            if len(remaining)<=self.scan_size:
                scan.update(status='completed',complete_revision=scan['started_revision'],next_transition=min((t for t in times if t>time.time()),default=None))
            workflow.write(store,scope,self.scan_id,self.name+'_scan',scan)
        return scan

    def coverage(self,store,scope):
        counts={}
        for r in workflow.records(store,scope,self.name):counts[r['status']]=counts.get(r['status'],0)+1
        return dict(scan=workflow.read(store,scope,self.scan_id),counts=counts)

    @read_phase.batch
    def prepare(self,store,scope,now):
        self.scan_page(store,scope,now=now)
        stamp=self.stamp(store,scope)
        task_rows=workflow.records(store,scope,self.name)
        targets=({t['id']:t for r in task_rows if (t:=self.resolve_target(store,scope,r))} if self.resolve_target
                 else {g['id']:g for g in self.targets(store,scope)})
        planned=[];size=0
        tasks=sorted(task_rows,key=lambda r:(
            targets.get(r.get('target_id',r.get('guard_id')),{}).get('priority',0),r.get('available_at',0),r['id']))
        # Context building is outside the write transaction and bounded even
        # when most queued tasks turn out to be stale or oversized.
        for row in tasks:
            tid=row.get('target_id',row.get('guard_id'))
            expired=row['status']=='running' and row.get('lease_until',0)<=now
            if (row['status']!='queued' and not expired) or row.get('available_at',0)>now or tid not in targets:continue
            ctx=self.context(store,scope,targets[tid]);planned.append((row,targets[tid],ctx))
            if len(planned)>=self.scan_size:break
        chosen=[];contexts={}
        with store._transaction(scope):
            if self.stamp(store,scope)!=stamp:raise RevisionConflict('Audit preparation changed')
            for row,target,pair in planned:
                if row['status']=='running':
                    old=workflow.read(store,scope,row.get('batch_id',''))
                    if old and old['status']=='running':
                        old.update(status='abandoned',calls_complete=False);workflow.write(store,scope,old['id'],self.name+'_batch',old)
                    row.update(status='queued' if row['attempts']<3 else 'error',available_at=now)
                    workflow.write(store,scope,row['id'],self.name,row)
                row,context=self.sync(store,scope,target,now,pair)
                if row['status']!='queued':continue
                amount=len(_dump(context['packet']))
                if amount>self.char_budget:
                    row.update(status='blocked',reason_code='original_context_capacity');workflow.write(store,scope,row['id'],self.name,row);continue
                if len(chosen)>=self.page_size or size+amount>self.char_budget:continue
                row['target_id']=target['id'];chosen.append(row);contexts[target['id']]=context;size+=amount
            if not chosen:return None
            bid=self.prefix+'-batch-'+uuid.uuid4().hex
            for row in chosen:
                row.update(status='running',attempts=row['attempts']+1,lease_until=now+self.lease_seconds,batch_id=bid)
                workflow.write(store,scope,row['id'],self.name,row)
            from .provenance import merge_versions
            versions={}
            for c in contexts.values():merge_versions(versions,c['source_versions'])
            batch=dict(id=bid,kind=self.name+'_batch',status='running',calls=[],calls_complete=False,
                task_ids=[r['id'] for r in chosen],source_versions=versions,
                claim_versions={cid:v for r in chosen for cid,v in r.get('claim_versions',{}).items()})
            workflow.write(store,scope,bid,self.name+'_batch',batch)
            return chosen,contexts,batch

    @read_phase.batch
    def validation(self,store,scope,rows,contexts):
        stamp=self.stamp(store,scope)
        targets=({t['id']:t for r in rows if (t:=self.resolve_target(store,scope,r))} if self.resolve_target
                 else {g['id']:g for g in self.targets(store,scope)})
        for row in rows:
            target=targets.get(row['target_id'])
            context,_=self.context(store,scope,target) if target else (None,None)
            if not context or context!=contexts[row['target_id']]:raise RevisionConflict('Audit original evidence changed')
        if self.stamp(store,scope)!=stamp:raise RevisionConflict('Audit evidence changed while checking')
        return stamp,targets

    def live(self,store,scope,batch,rows,contexts,stamp):
        if self.stamp(store,scope)!=stamp:raise RevisionConflict('Audit preflight snapshot changed')
        current=workflow.read(store,scope,batch['id'])
        if not current or current['status']!='running':raise RevisionConflict('Audit batch changed')
        workflow.live_sources(store,scope,batch['source_versions'])
        for row in rows:
            live=workflow.read(store,scope,row['id'])
            if not live or live['status']!='running' or live.get('batch_id')!=batch['id']:raise RevisionConflict('Audit lease changed')

    def run_once(self,store,scope,model_factory,*,now=None):
        now=time.time() if now is None else now;prepared=self.prepare(store,scope,now)
        if not prepared:return dict(status='idle',calls=[],coverage=self.coverage(store,scope))
        rows,contexts,batch=prepared;batch_id=batch['id']
        from .batching import _reviews
        try:
            from .call_accounting import track
            batch['calls']=track(store,scope,batch_id,batch,batch['calls'])
            model=model_factory()
            stamp,targets=self.validation(store,scope,rows,contexts)
            with store._transaction(scope):self.live(store,scope,batch,rows,contexts,stamp)
            payload=dict(maintenance_kind='qualifier_dependency_audit' if self.name=='qualifier_audit' else self.name,
                targets=[c['packet'] for c in contexts.values()])
            plans=self.plans(workflow.call(model,'batch_plan',self.prompt,payload,batch['calls']),contexts)
            stamp,targets=self.validation(store,scope,rows,contexts)
            with store._transaction(scope):self.live(store,scope,batch,rows,contexts,stamp)
            candidates=[p for p in plans.values() if p['judgment']=='independent'] if self.review_prompt is not None else []
            reviews={}
            if candidates:
                data=workflow.call(model,'batch_review',self.review_prompt,
                    {**payload,'risky':[dict(candidate=p,decision={'relation':'reassess_original_scope'}) for p in candidates]},batch['calls'])
                reviews=_reviews(data,{p['key'] for p in candidates})
            stamp,targets=self.validation(store,scope,rows,contexts)
            with store._transaction(scope):
                self.live(store,scope,batch,rows,contexts,stamp);outcomes=[]
                for row in rows:
                    tid=row['target_id'];plan=plans.get(tid)
                    if plan is None:status='queued' if row['attempts']<3 else 'error'
                    elif plan['judgment']=='uncertain':status='waiting'
                    elif plan['judgment']=='retain':status='kept'
                    else:status=self.apply(store,scope,contexts[tid]['packet'],plan,reviews.get(plan['key'],{}) if self.review_prompt is not None else {},batch['id'])
                    target=targets.get(tid)
                    context,_=self.context(store,scope,target) if target and status=='queued' else (None,None)
                    # A successfully advanced page is progress, not another
                    # failed attempt at the previous page. Other adapters never
                    # return queued after applying an explicit progress step.
                    if status=='queued' and context and context['digest']!=contexts[tid]['digest']:row['attempts']=0
                    row.update(status=status,digest=context['digest'] if context else row['digest'],updated_at=now,available_at=now+10*row['attempts'],
                        reason_code='omitted_assessment' if plan is None else 'needs_evidence' if status=='waiting' else None)
                    workflow.write(store,scope,row['id'],self.name,row);outcomes.append(dict(target_id=tid,status=status))
                batch.update(status='completed',calls_complete=True,outcomes=outcomes);workflow.write(store,scope,batch['id'],self.name+'_batch',batch)
        except Exception as exc:
            with store._transaction(scope):
                current=workflow.read(store,scope,batch_id)
                if current and current['status']=='running':
                    batch.update(status='stale' if isinstance(exc,RevisionConflict) else 'error',calls_complete=True,error_type=type(exc).__name__)
                    workflow.write(store,scope,batch_id,self.name+'_batch',batch)
                else:batch=dict(status=(current or {}).get('status','stale'),calls=batch['calls'])
                for row in rows:
                    live=workflow.read(store,scope,row['id'])
                    if live and live['status']=='running' and live.get('batch_id')==batch_id:
                        live.update(status='queued' if live['attempts']<3 else 'error',available_at=now+10*live['attempts'],error_type=type(exc).__name__)
                        workflow.write(store,scope,row['id'],self.name,live)
        return {**batch,'coverage':self.coverage(store,scope)}

"""Metadata-only receipts at the existing split-workflow provider boundary.

Private turns keep ordinary RAM lists. A durable 'started' receipt means the
attempt was registered, not proof that an HTTP request reached a provider.
"""
from copy import deepcopy
import math
import time
from uuid import uuid4
from . import workflow


def usage(value):
    """Keep numeric provider counters only; absent usage is unknown, never zero."""
    if not isinstance(value,dict):return None
    fields=('input_tokens','output_tokens','total_tokens','prompt_tokens','completion_tokens',
        'cached_tokens','reasoning_tokens','cache_creation_input_tokens','cache_read_input_tokens')
    result={k:v for k,v in value.items() if k in fields and type(v) in (int,float) and math.isfinite(v) and v>=0}
    for k in ('input_tokens_details','output_tokens_details','prompt_tokens_details','completion_tokens_details'):
        nested=usage(value.get(k))
        if nested:result[k]=nested
    return result or None


class TrackedCalls(list):
    def __init__(self,store,scope,owner,context,calls=()):
        super().__init__(calls)
        self.store,self.scope,self.owner,self.context=store,scope,owner,context
        self.bound_source_versions=deepcopy(context.get('source_versions',{}))

    def __deepcopy__(self,memo):
        # Saved answers and receipts contain data, not database handles.
        return deepcopy(list(self),memo)

    def begin(self,metric,model_id,*,after_policy=False):
        key='model-call:'+uuid4().hex
        row=dict(id=key,kind='model_call',owner_id=self.owner,model_id=model_id,
            task=metric['task'],input_chars=metric.get('input_chars'),status='started',
            registered_at=time.time(),recorded_after_policy=after_policy,
            source_versions={**self.bound_source_versions,**deepcopy(self.context.get('source_versions',{}))},
            claim_versions=deepcopy(self.context.get('claim_versions',
                {cid:c['version'] for cid,c in self.context.get('claims',{}).items()})))
        with self.store._transaction(self.scope):
            # A deletion between preparing context and dispatch cannot be undone.
            workflow.live_sources(self.store,self.scope,row['source_versions'])
            workflow.write(self.store,self.scope,key,'model_call',row)
        metric['call_id']=key

    def finish(self,metric):
        with self.store._transaction(self.scope):
            row=workflow.read(self.store,self.scope,metric['call_id'])
            if not row or row['status']=='deleted':return
            for k in ('status','output_chars','elapsed_seconds','error_type','provider_returned','provider_invoked'):
                if k in metric:row[k]=deepcopy(metric[k])
            row.update(usage=usage(metric.get('usage')),finished_at=time.time())
            workflow.write(self.store,self.scope,row['id'],'model_call',row)


def track(store,scope,owner,context,calls=(),*,model_id=None,record_policy=False):
    tracked=TrackedCalls(store,scope,owner,context,calls)
    if record_policy:
        # Storage policy must finish before any durable write. Record its RAM
        # metrics only after persistence is authorized, clearly as late receipts.
        for metric in tracked:
            if metric.get('call_id'):continue
            tracked.begin(metric,model_id,after_policy=True)
            tracked.finish(metric)
    return tracked


def state(store,scope,*,now=None):
    now=time.time() if now is None else now
    rows=workflow.records(store,scope,'model_call');embedding=workflow.records(store,scope,'embedding_call')
    counts={};known={};unknown=0
    for row in rows:
        counts[row['status']]=counts.get(row['status'],0)+1
        counters=usage(row.get('usage'))
        if counters is None:unknown+=1
        for k,v in (counters or {}).items():
            if type(v) in (int,float):known[k]=known.get(k,0)+v
    return dict(coverage='tracked_split_workflow_only',registered_attempts=len(rows),status_counts=counts,
        known_provider_invocations=sum(r.get('provider_invoked') is True for r in rows),
        unfinished_attempts=sum(r['status']=='started' for r in rows),
        inspection_needed=sum(r['status']=='started' and now-r['registered_at']>=600 for r in rows),
        unknown_usage_attempts=unknown,known_token_counters=known or None,total_tokens=None,cost=None,http_requests=None,
        embedding_method_receipts=len(embedding),embedding_token_usage=None,
        exclusions=['ephemeral_turns','pre_persistence_policy_crashes','legacy_direct_provider_paths','query_embeddings'],
        recent=[{k:r.get(k) for k in ('id','owner_id','task','status','model_id','recorded_after_policy','error_type')} for r in rows[-10:]])

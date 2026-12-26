"""Trusted companion adapter. Supplies evidence; never generates reply prose.

Semantic decisions belong to the main chat. Transport confirmations belong to
the host. This is a local Python boundary, not an unauthenticated model tool.
"""

from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from datetime import datetime, timezone
from types import MappingProxyType
import time

from . import delivery, ephemeral, introductions, raw_corrections, recaps, workflow,discovery,recall_view,source_recall
from .delivery_receipts import DeliveryUncertain
from .freshness import assert_material_dependencies,source_policy_digest,source_causal_fingerprints
from .store import ValidationError, RevisionConflict, _dump, _time, _calendar_timezone
from . import read_phase
from collections import OrderedDict
from functools import wraps
import threading


def _turn_inputs(fn=None,*,release=False):
    """同一句各步骤共用一份原始数据池。

    池里只有 stored_inputs 的原始数据（卡片解码、时间边界、来源索引等），
    每次命中照旧核写入代次、data_version、事务模式和解码器；不装许可，不装
    时钟窗口。只在同一 turn、同一线程上接着用；换句、换线程、发送确认结束、
    close 都丢掉。私密窗口照旧不进池（_ordinary_context）。
    """
    if fn is None:return lambda target:_turn_inputs(target,release=release)
    @wraps(fn)
    def wrapped(self,tid,*args,**kwargs):
        from . import stored_inputs
        try:
            with stored_inputs.operation(self._turn_input_pool(tid)):
                return fn(self,tid,*args,**kwargs)
        finally:
            if release:self._release_turn_inputs(tid)
    return wrapped


def source_fingerprint(store,scope,sid,*,legacy=False,_commitment_history=None,version=3):
    source=ephemeral.source_override(store,scope,sid) or ephemeral.current_source(store,scope,sid)
    if not source:
        from .store import _DEFAULT_SOURCE_READER
        from . import assistant_intake, provenance
        if (not legacy and version==3 and isinstance(sid,str)
                and type(store).get_source is _DEFAULT_SOURCE_READER
                and 'get_source' not in store.__dict__
                and not assistant_intake.checking_source_ids(store,scope)):
            source=provenance.selection_source(store,scope,sid,projected=True)
        else:source=store.get_source(scope,sid)
    if not source or source.get('status')!='active':raise RevisionConflict('Host input no longer available')
    from .source_views import for_source
    if legacy:
        view=for_source(source)['sources'] if source.get('ephemeral') else recaps.generation_source(store,scope,sid)
        return sha256(_dump([source,view]).encode()).hexdigest()
    if version==3:
        from .provenance import permission
        content={k:source.get(k) for k in ('id','version','status','text','role','speaker_id','occurred_at','domain')}
        state=permission(store,scope,sid,source=source)
        # A quoted dependency still governs disclosure, while the ordinary
        # current status of a fact extracted from this utterance does not.
        # Reuse the existing reviewed-release rules instead of hashing every
        # old qualifier relationship (including already corrected mistakes).
        state.pop('quotation_controls',None)
        restricted=_input_restrictions(store,scope,(),source_id=sid,quotation_only=True)
        view=for_source(source,restricted_claims=restricted)['sources']
        return 'input-v3:'+sha256(_dump([content,state,view]).encode()).hexdigest()
    restricted=_input_restrictions(store,scope,tuple(sorted((_commitment_history or {}).keys())),source_id=sid)
    view=for_source(source,restricted_claims=restricted)['sources']
    return 'input-v2:'+sha256(_dump([source,view]).encode()).hexdigest()


_INPUT_TIMES=('valid_from','expires_at','valid_until','current_superseded_at','historical_uncertain_after')


def _immutable(value):
    if isinstance(value,dict):return MappingProxyType({k:_immutable(v) for k,v in value.items()})
    if isinstance(value,(list,tuple)):return tuple(_immutable(v) for v in value)
    return value


@read_phase.shared_memo
def _input_restriction_index(store,scope,history_ids,quotation_only=False):
    """Only immutable structural spans, never recursive identity authority."""
    from .store import _instant
    from .selection_inputs import listed_claims
    claims=listed_claims(store,scope)
    now=datetime.now(timezone.utc)
    rows=_structural_input_restrictions(store,scope,history_ids,claims=claims,now=now,quotation_only=quotation_only)
    by_source={}
    for row in rows:
        for sid in {r['source_id'] for r in row.get('source_refs',[])}:
            # These are exactly the fields consumed by source_views._denied.
            item={k:row[k] for k in ('id','basis','_attention_targets_only','attention_policy_ids') if k in row}
            item['source_refs']=[r for r in row.get('source_refs',[]) if r['source_id']==sid]
            by_source.setdefault(sid,[]).append(item)
    future=[_instant(c[k]) for c in claims for k in _INPUT_TIMES if c.get(k) and _instant(c[k])>now]
    return _immutable(by_source),min(future).timestamp() if future else None


def _input_restrictions(store,scope,history_ids,*,source_id=None,quotation_only=False):
    from . import qualifiers,person_links
    # Structural restrictions only originate on claim-bound source spans.
    # Retired source guards still run in for_source; person proofs below stay live.
    if read_phase.active() and source_id is not None and source_id not in store._claim_source_index(scope):
        return person_links.restricted_proofs(store,scope,source_ids={source_id})
    # Reviewed qualifier releases can depend on source-local expiring guards.
    # Keep that existing path live instead of caching its semantic/proof result.
    if not read_phase.active() or qualifiers.guards(store,scope) or any(r.get('status')=='approved' for r in workflow.records(store,scope,'claim_hold_release')):
        with read_phase.suspended():
            rows=_structural_input_restrictions(store,scope,history_ids,quotation_only=quotation_only)
        if source_id is not None:rows=[c for c in rows if any(r['source_id']==source_id for r in c.get('source_refs',[]))]
    else:
        index,deadline=_input_restriction_index(store,scope,history_ids,quotation_only)
        if deadline is not None and time.time()>=deadline:
            read_phase.clear()
            index,_=_input_restriction_index(store,scope,history_ids,quotation_only)
        rows=list(index.get(source_id,())) if source_id is not None else [c for group in index.values() for c in group]
    # This tail depends on recursive identity checks and temporary split grants.
    return rows+person_links.restricted_proofs(store,scope,source_ids={source_id} if source_id is not None else None)


def _structural_input_restrictions(store,scope,history_ids,*,claims=None,now=None,quotation_only=False):
    # The actual host input is not rewritten by a later, unassessed derived
    # stance. Hard changes still revoke it, including changes on other cards.
    from . import causal_links,qualifiers
    claims=store.list_claims(scope) if claims is None else claims
    held=store._held_claim_ids(scope)
    now=now or datetime.now(timezone.utc)
    restricted=[c for c in claims if introductions.restricted_at(c,now) and c['id'] not in history_ids]
    hard={c['id'] for c in restricted}|held
    hard.update(c['id'] for c in claims if c.get('temporal_heads') or causal_links.blocked(store,scope,c))
    # Core attitudes remain independent; their original causal prose does
    # not. Close hard reason/dependency failures without unassessed qualifiers.
    by_id={c['id']:c for c in claims};field_guards=qualifiers.guards(store,scope)
    def unavailable(cid):return cid in hard or cid not in by_id or by_id[cid].get('status')!='published'
    reviews={(r['claim_id'],r['field']):r for r in qualifiers.records(store,scope)}
    def released(g):
        c=by_id.get(g['claim_id']);r=reviews.get((g['claim_id'],g['field']),{})
        return bool(c and r.get('status')=='reviewed_independent' and r.get('claim_version')==c['version']
            and r.get('content_digest')==qualifiers.content(c,g['field'])
            and qualifiers._correction_live(store,scope,c,g['field'],r.get('dependency_correction'),g,
                {cid:c for cid,c in by_id.items() if not unavailable(cid)}))
    quoted={c['id'] for c in claims if causal_links.blocked(store,scope,c)}
    while True:
        added={c['id'] for c in claims if any(unavailable(rid)
            for rid in [*c.get('payload',{}).get('reason_ids',[]),
                        *(d['claim_id'] for d in c.get('dependencies',[])),
                        *(g['reason_id'] for g in c.get('reason_gaps',[]) if g.get('origin')=='canonical')])}
        added.update(c['id'] for c in claims if any(
            not by_id.get(d['claim_id']) or by_id[d['claim_id']]['version']!=d['version'] for d in c.get('dependencies',[])))
        added.update(g['claim_id'] for g in field_guards
                     if any(unavailable(cid) for cid in g.get('evidence_ids',[])) and not released(g))
        quoted.update(added)
        if not added-hard:break
        hard.update(added)
    restricted=[c for c in claims if c['id'] in (quoted if quotation_only else hard)]
    return restricted


def assert_sources(store,scope,fingerprints,*,_commitment_history=None):
    for sid,expected in fingerprints.items():
        if not isinstance(expected,str) or source_fingerprint(store,scope,sid,legacy=not expected.startswith(('input-v2:','input-v3:')),version=3 if expected.startswith('input-v3:') else 2,_commitment_history=_commitment_history)!=expected:
            raise RevisionConflict('Previously exposed host input changed')


class HostMemory:
    def __init__(self, store, scope, *, session_id, user_id, companion_id, calendar_timezone='UTC',embedder=None,reranker=None,on_activity=None,channels=None,surfacing_policy_provider=None,capabilities=None):
        if not isinstance(session_id,str) or not session_id or len(session_id)>128:
            raise ValidationError('Stable host session ID required')
        _calendar_timezone(calendar_timezone)
        store._entity(scope,user_id);store._entity(scope,companion_id)
        self.store,self.scope,self.session_id=store,scope,session_id
        self.user_id,self.companion_id=user_id,companion_id
        self.calendar_timezone=calendar_timezone
        self.embedder,self.reranker=embedder,reranker
        self.on_activity=on_activity or (lambda:None)
        if surfacing_policy_provider is not None and not callable(surfacing_policy_provider):
            raise ValidationError('Surfacing policy provider must be callable')
        self.surfacing_policy_provider=surfacing_policy_provider or (lambda:None)
        from .source_policy import rules
        self.channels=rules(channels)
        self.capabilities=deepcopy(capabilities if capabilities is not None else {
            'conversation':'当前对话中说话、解释、续聊；不包含定时主动提醒或外部任务执行'})
        if not isinstance(self.capabilities,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in self.capabilities.items()):
            raise ValidationError('Host capabilities must be explicit named descriptions')
        self._turns={};self._private={}
        ephemeral.bind(self._private,scope,user_id,companion_id)

    def stage(self, envelope, *, private=False,channel='default',scene='daily'):
        """No DB writes or recall before the host supplies its decision."""
        if type(private) is not bool:raise ValidationError('Explicit private flag required')
        from .source_policy import context
        if channel not in self.channels:raise ValidationError('Host channel not configured')
        policy=deepcopy(self.channels[channel])
        source_context=context(dict(channel=channel,scene=scene,index_allowed=policy['index_allowed'],recap_allowed=policy['recap_allowed']))
        original=deepcopy(envelope)
        mid=original.get('message_id')
        if not isinstance(mid,str) or not mid or len(mid)>256:raise ValidationError('Host message ID required')
        tid='host-'+sha256(_dump([self.session_id,self.user_id,self.companion_id,mid]).encode()).hexdigest()[:32]
        env={**original,'message_id':tid}
        workflow.validate_envelope(env,tid,self.user_id)
        with self.store._lock:
            old=self._turns.get(tid)
            if old:
                self._turn(tid)
                if old['envelope']!=env or old['private']!=private or old['source_context']!=source_context or old['channel_policy']!=policy:
                    raise ValidationError('Turn ID changed input or privacy')
            else:
                self._reserve_turn()
                saved=workflow.read(self.store,self.scope,'host:'+tid)
                if saved and (saved.get('status')=='deleted' or saved.get('envelope')!=env or private):
                    raise RevisionConflict('Host turn changed or was erased')
                self._turns[tid]=dict(envelope=env,private=private,storage='pending',allow_recall=False,
                    expires_at=time.monotonic()+ephemeral.TTL_SECONDS,prepared=None,materials=[],receipt=None,host_sources={},generation=0,exposures=[],
                    source_context=source_context,channel_policy=policy,context_epoch=0,needs_refresh=False,retired_exposures=[])
        with read_phase.suspended():self.on_activity()
        return dict(turn_id=tid,status='pending',durable_input=False,defaults=policy)

    def register_original(self, origin, original_id, *, turn_id, role, original_version, text_sha256):
        """Attach a stable host ID to a persisted utterance or confirmed delivery."""
        from .original_controls import register
        return register(self, origin, original_id, turn_id=turn_id, role=role,
                        original_version=original_version, text_sha256=text_sha256)

    def lookup_original_controls(self, origin, original_ids, purpose, *, scene='daily'):
        """A status page only. Neither text nor a reusable read grant."""
        from .original_controls import lookup
        return lookup(self, origin, original_ids, purpose, scene=scene)

    def assert_original_controls(self, origin, originals, purpose, *, snapshot, scene='daily'):
        """Recheck the selected full-text page before using host originals."""
        from .original_controls import check
        return check(self, origin, originals, purpose, snapshot=snapshot, scene=scene)

    def _reserve_turn(self):
        """Caller holds the store lock; all host event kinds share one limit."""
        if len(self._turns)<32:return
        for key,value in list(self._turns.items()):
            receipt=value.get('receipt') or {}
            if receipt.get('status')=='sent' or time.monotonic()>=value['expires_at']:
                del self._turns[key]
            if len(self._turns)<32:return
        raise ValidationError('Too many unfinished host turns; reconcile pending deliveries')

    def stage_event(self,**event):
        from .host_requests import stage_event
        return stage_event(self,**event)

    @_turn_inputs
    def register_request(self,tid,phase,system,context,*,template_version,provider_context=()):
        from .host_requests import register_request
        return register_request(self,tid,phase,system,context,template_version=template_version,provider_context=provider_context)

    def _turn(self, tid):
        row=self._turns.get(tid)
        if not row or time.monotonic()>=row['expires_at']:
            if row:
                self._turns[tid]={'expires_at':0}
                ephemeral.clear(self._private)
            raise RevisionConflict('Host RAM turn expired; do not replay private content')
        if row['storage']=='persist':
            durable=workflow.read(self.store,self.scope,'host:'+tid)
            if not durable or durable['status']=='deleted':raise RevisionConflict('Host turn was erased')
        if row['storage']=='ephemeral' and (ephemeral.expire(self._private) or
                row.get('private_generation')!=self._private.get('generation',0) or
                self._private.get('channel_scene')!=[row['source_context']['channel'],row['source_context']['scene']] or
                row.get('source_id') is not None and not any(s['id']==row['source_id'] for s in self._private['sources'])):
            raise RevisionConflict('Private host window expired or was cleared')
        return row

    def _view(self,row):
        return ephemeral.claim_view(self.store,self.scope,self._private) if row['storage']!='persist' else nullcontext()

    @_turn_inputs
    def decide(self, tid, *, storage, allow_recall):
        if storage not in {'persist','ephemeral'} or type(allow_recall) is not bool:
            raise ValidationError('Host must decide storage and recall separately')
        with self.store._lock:
            row=self._turn(tid)
            if row['channel_policy']['storage']=='ephemeral' and storage=='persist':raise ValidationError('Channel cannot persist')
            if not row['channel_policy']['allow_recall'] and allow_recall:raise ValidationError('Channel cannot recall')
            if row['private'] and storage!='ephemeral':raise ValidationError('Explicit private input cannot be promoted')
            if row['receipt']:raise ValidationError('Cannot change policy after beginning delivery')
            if row['storage']!='pending':
                if (row['storage'],row['allow_recall'])!=(storage,allow_recall):raise ValidationError('Turn policy is immutable')
                return self._status(tid,row)
            if storage=='persist':
                with self.store._transaction(self.scope):
                    saved=workflow.read(self.store,self.scope,'host:'+tid)
                    if saved and (saved.get('storage'),saved.get('allow_recall'))!=(storage,allow_recall):
                        raise ValidationError('Saved host policy changed')
                    if row.get('event_kind'):
                        sid=None
                    else:
                        job=workflow.receive(self.store,self.scope,row['envelope'],turn_id=tid,
                            expected_revision=self.store.revision(self.scope),user_id=self.user_id,companion_id=self.companion_id,
                            calendar_timezone=self.calendar_timezone,_within_transaction=True,source_context=row['source_context'],session_id=self.session_id)
                        sid=next(iter(job['source_versions']))
                    if not saved:
                        saved=dict(id='host:'+tid,kind='host_turn',status='active',envelope=row['envelope'],
                            session_id=self.session_id,user_id=self.user_id,companion_id=self.companion_id,
                            storage=storage,allow_recall=allow_recall,source_versions={sid:1} if sid else {},claim_versions={},
                            source_context=deepcopy(row['source_context']),event_kind=row.get('event_kind','user'),event=deepcopy(row.get('event')))
                        saved['host_source_fingerprints']={sid:source_fingerprint(self.store,self.scope,sid)} if sid else {}
                        workflow.write(self.store,self.scope,saved['id'],'host_turn',saved)
                # Resuming normal storage does not import the preceding private window.
                ephemeral.clear(self._private,resume=True)
            else:
                if workflow.read(self.store,self.scope,'host:'+tid):raise ValidationError('Persistent turn cannot become private')
                ephemeral.bind(self._private,self.scope,self.user_id,self.companion_id)
                ephemeral.bind_context(self._private,row['source_context'])
                sid=None if row.get('event_kind') else ephemeral.receive(self._private,row['envelope'],calendar_timezone=self.calendar_timezone)['source']['id']
                row['private_generation']=self._private.get('generation',0)
            row.update(storage=storage,allow_recall=allow_recall,source_id=sid)
            with self._view(row):
                row['host_sources']=deepcopy(saved['host_source_fingerprints']) if storage=='persist' else ({sid:source_fingerprint(self.store,self.scope,sid)} if sid else {})
            return self._status(tid,row)

    def _status(self,tid,row):
        return dict(turn_id=tid,status='decided',storage=row['storage'],allow_recall=row['allow_recall'],
                    source_id=row['source_id'],generation_calls=0)

    @_turn_inputs
    @read_phase.batch
    def recent_conversation(self,tid,limit=6,*,baseline_source_ids=None,budget=24000):
        from .recent_context import collect
        with self.store._lock:
            row=self._turn(tid)
            with self._view(row):
                return collect(self,tid,limit=limit,baseline_source_ids=baseline_source_ids,budget=budget)

    def _prepare(self,tid,row,now):
        if row['storage']=='pending' or not row['allow_recall']:raise ValidationError('Recall has not been allowed')
        private=row['storage']=='ephemeral'
        # One host-owned policy snapshot per turn. A new turn reads current
        # settings even when this adapter is reused; continuations stay coherent.
        if 'surfacing_policy' not in row:
            from .surfacing import policy
            with read_phase.suspended():row['surfacing_policy']=policy(self.surfacing_policy_provider())
        p=delivery.prepare(self.store,self.scope,row['envelope']['text'],user_id=self.user_id,companion_id=self.companion_id,
            now=now,calendar_timezone=self.calendar_timezone,surfacing_policy=row['surfacing_policy'],
            temporary_sources=ephemeral.sources(self._private,self.store,self.scope) if private else (),
            temporary_mentions=self._private.get('mentions',[]) if private else (),
            temporary_session=self._private if private else None,host_discovery=True,
            query_embedding=row.get('query_embedding',(None,None,0,None)),current_source_id=row['source_id'])
        p.update(current_source_id=row['source_id'],turn_id=tid,ephemeral=private)
        p['identity_updates']=deepcopy(row.get('identity_updates',[]));p['identity_keys']=deepcopy(row.get('identity_keys',{}))
        if private:p['temporary_mentions']=self._private.setdefault('mentions',[])
        row['prepared']=p
        return p

    def _query(self,tid):
        with self.store._lock:
            row=self._turn(tid)
            if not self.embedder or not row['envelope']['text'] or row['storage']=='pending' or not row['allow_recall'] or 'query_embedding' in row:return
            if row.get('query_in_progress'):raise RevisionConflict('Query embedding is already in flight')
            row['query_in_progress']=True
            query=row['envelope']['text']
        # Provider call is outside the database lock. The query stays in RAM,
        # and neither a second lane nor identity binding calls it again.
        metrics={'embedding_calls':0};vector=None;model_id=None;error=None
        try:
            from .semantic_index import query_vector
            vector,model_id=query_vector(self.store,self.scope,self.embedder,query,metrics=metrics)
        except Exception as exc:error=type(exc).__name__
        with self.store._lock:
            row=self._turn(tid);row['query_embedding']=(vector,model_id,metrics['embedding_calls'],error);row['query_in_progress']=False

    def _retain_offered(self,row,p):
        if 'offered_claim_ids' not in row:return
        p['claims']={cid:c for cid,c in p['claims'].items() if cid in row['offered_claim_ids']}
        p['evidence_packages']={cid:c for cid,c in p['evidence_packages'].items() if cid in p['claims']}
        p['background_ids']=[cid for cid in p['background_ids'] if cid in p['claims']]
        p['quiet_hooks']=[h for h in p['quiet_hooks'] if h['id'] in row['offered_quiet_ids']]
        p['quiet_candidates']={cid:c for cid,c in p['quiet_candidates'].items() if cid in row['offered_quiet_ids']}
        discovery.attach(self.store,self.scope,p,row.get('raw_rows',[]))

    def _remember(self,row,p,packages=(),source_ids=(),navigation_ids=(),navigation_rows=()):
        # Hooks themselves expose labels. Keep their provenance even when the
        # host does not expand them; free prose may copy an unselected label.
        packet=delivery.materials(self.store,self.scope,p,'hooks')
        seen={h['id']:p['evidence_packages'][h['id']] for h in packet['hooks']}
        seen.update({cid:p['evidence_packages'][cid] for cid in packages})
        seen.update({cid:p['evidence_packages'][cid] for cid in navigation_ids})
        view={**p,'seen_evidence':seen}
        material=delivery._material_dependencies(view,{'evidence':seen},packages,source_ids)
        if navigation_ids or navigation_rows:
            from .host_context import exposure_sources
            material['read_only_source_views']=exposure_sources(p,navigation_ids,navigation_rows=navigation_rows)
        current=ephemeral.current_source(self.store,self.scope,p.get('current_source_id')) or self.store.get_source(self.scope,p.get('current_source_id'))
        if current and any(g.get('kind')=='attention_control' for g in current.get('retired_restrictions',[])):
            material['control_proof_sources']={current['id']:current['version']}
        # Full navigation quotations need the same source-projection checks as
        # adopted evidence, without falsely marking them read or used.
        for cid in navigation_ids:
            package=p['evidence_packages'][cid]
            if not package.get('quotation_withheld'):
                material['support_claim_source_fingerprints'][cid]=sha256(_dump(package['sources']).encode()).hexdigest()
        sid=p.get('current_source_id');fingerprint=row['host_sources'].get(sid)
        if sid in material['source_versions'] and isinstance(fingerprint,str) and fingerprint.startswith(('input-v2:','input-v3:')):
            material['host_input_fingerprints']={sid:fingerprint}
            material.get('source_causal_fingerprints',{}).pop(sid,None)
            material.get('support_source_fingerprints',{}).pop(sid,None)
            material['source_policy_digest']=source_policy_digest(self.store,self.scope,set(material['source_versions'])-{sid})
        for previous in row['materials']:
            if previous==material:return previous
        if len(row['materials'])>=16:raise ValidationError('Host material window exhausted')
        row['materials'].append(material)
        return material

    def _expose(self,row,kind,value):
        """Actual returned materials only, for later auditing of the sent body."""
        item=dict(kind=kind,value=deepcopy(value))
        if item in row['exposures']:return
        if len(_dump([*row['exposures'],item]))>96000:
            row['exposure_overflow']=True
        else:row['exposures'].append(item)

    def _write_outcomes(self,row):
        from .write_outcomes import collect
        if row['storage']!='persist' or not row['allow_recall']:
            return dict(items=[],omitted=0,meaning='processing_only_not_fact_evidence')
        if 'write_outcomes' not in row:
            packet,sources=collect(self.store,self.scope,session_id=self.session_id,
                user_id=self.user_id,companion_id=self.companion_id,
                channel=row['source_context']['channel'],scene=row['source_context']['scene'],
                exclude_source=row['source_id'],model_id=getattr(self.embedder,'model_id',None))
            row['write_outcomes']=packet
            row['host_sources'].update({sid:source_fingerprint(self.store,self.scope,sid) for sid in sources})
        return deepcopy(row['write_outcomes'])

    @_turn_inputs
    @read_phase.batch
    def suggest(self,tid,*,now=None,identity_refs=None,recall_mode='proactive',lookup_limit=2,homonyms=()):
        # Host input only. Tool arguments never grant access or select the mode.
        if recall_mode not in ('proactive','lookup') or type(lookup_limit) is not int or not 1<=lookup_limit<=6:
            raise ValidationError('Choose proactive or lookup and a limit from 1 to 6')
        lookup=recall_mode=='lookup'
        if (not isinstance(homonyms,(tuple,list)) or len(homonyms)>8 or (homonyms and not lookup)
                or any(not isinstance(x,str) or not 2<=len(x.strip())<=80 for x in homonyms)):
            raise ValidationError('Use a short list of ambiguous words for directed lookup only')
        homonyms=tuple(homonyms)
        self._query(tid)
        with self.store._lock:
            row=self._turn(tid)
            if row['storage']=='pending' or not row['allow_recall']:
                return dict(status='policy_pending' if row['storage']=='pending' else 'recall_disabled',hooks=[],generation_calls=0)
            if row.get('ranking_in_progress'):raise RevisionConflict('This turn is already ranking')
            with self._view(row):
                p=self._prepare(tid,row,now)
                forms=introductions._name_forms(self.store,self.scope,p['entities'],p['identity_catalog'])
                raw=discovery.sources(self.store,self.scope,p['query'],vector=p['query_vector'],model_id=p['embedding_model_id'],exclude={row['source_id']},literal_terms=forms,lookup=lookup)
                candidates=discovery.candidates(p,raw)
                cache=row.setdefault('rerank_cache',{})
                generation=row['generation']
                if row.get('ranking_in_progress'):raise RevisionConflict('This turn is already ranking')
                row['ranking_in_progress']=True
        try:selected,ranking=discovery.rank(p['query'],candidates,reranker=self.reranker,cache=cache,lookup=lookup,limit=len(candidates) if lookup else 12)
        finally:
            with self.store._lock:row['ranking_in_progress']=False
        with self.store._lock:
            row=self._turn(tid)
            with self._view(row):
                self.store.assert_revision(self.scope,p['revision'])
                if row['generation']!=generation:raise RevisionConflict('Host context changed during ranking')
                from .commitments import quiet_source_ids
                raw_ids={r['item_id'] for r in selected if r['kind']=='source'}
                repeats=[r for r in raw['items'] if r['id'] in raw_ids
                         and source_recall.suppresses(self.store,self.scope,r['id'],p['query'])]
                repeated={r['id'] for r in repeats}
                timed_out=quiet_source_ids(self.store,self.scope)&raw_ids
                occurrences={}
                if lookup:
                    selected,occurrences=discovery.lookup_slots(self.store,self.scope,p,selected,raw['items'],
                        lookup_limit,homonyms,identity_refs,repeated|timed_out,ranking)
                    raw_ids={r['item_id'] for r in selected if r['kind']=='source'}
                    repeated&=raw_ids
                    timed_out&=raw_ids
                row['offered_claim_ids']={r['item_id'] for r in selected if r['kind']=='claim'}
                row['offered_quiet_ids']={r['item_id'] for r in selected if r['kind']=='quiet'}
                row['repeat_lookup_rows']=[r for r in repeats if r['id'] in repeated]
                repeated |= timed_out
                ranking['commitment_timeout_suppressed_count']=len(timed_out)
                raw_ids-=repeated
                selected=[r for r in selected if not (r['kind']=='source' and r['item_id'] in repeated)]
                ranking['repeat_suppressed_count']=len(repeated)
                ranking['proactive_selected_count']=len(selected)
                row['raw_rows']=[r for r in raw['items'] if r['id'] in raw_ids]
                # An explicitly opened source can retain independently valid
                # units after correction even when its old query terms vanish.
                # Reproject now; never carry old text or a quiet-read grant.
                for sid in sorted(set() if lookup else row.get('requested_source_ids',set())-raw_ids):
                    view=recaps.generation_source(self.store,self.scope,sid)
                    if view:row['raw_rows'].append(dict(id=sid,view=view,matched_by=['previous_read'],matched_query_terms=[]))
                for item in row['raw_rows']:
                    if recaps.generation_source(self.store,self.scope,item['id'])!=item['view']:
                        raise RevisionConflict('Source policy changed during ranking')
                self._retain_offered(row,p)
                row['lookup_options']=dict(recall_mode=recall_mode,lookup_limit=lookup_limit,homonyms=homonyms)
                row['literal_offers']={r['id'] for r in row['raw_rows'] if r['id'] in raw_ids}
                from .host_context import collect,navigation,query_sets
                context,core_ids,context_source_ids=collect(self.store,self.scope,p,identity_refs=identity_refs)
                nav,nav_sources,nav_claims=navigation(p)
                context['identity_navigation']=nav
                context['identity_alias_navigation']=deepcopy(p.get('identity_alias_navigation',[]))
                p['query_sets']=query_sets(p,nav_claims)
                context['query_sets']=deepcopy(p['query_sets'])
                context_source_ids=list(set(context_source_ids)|nav_sources)
                row.setdefault('read_ids',set()).update(core_ids)
                row['offered_source_ids']=set(p['source_views'])
                row['offered_clarification_ids']={q['id'] for q in context['clarifications']}
                packet=delivery.materials(self.store,self.scope,p,'hooks')
                self._remember(row,p,core_ids,context_source_ids,nav_claims,navigation_rows=nav)
                result={k:packet[k] for k in ('hooks','identity_catalog','identity_candidates','coverage','quiet_hooks','quiet_coverage')}
                # Diagnostics are not tool handles. Keep detailed IDs in the
                # prepared audit state, never in the model's action directory.
                result['coverage']={(k[:-4]+'_count' if k.endswith('_ids') and isinstance(v,list) else k):(len(v) if k.endswith('_ids') and isinstance(v,list) else v)
                                    for k,v in result['coverage'].items()}
                result.update(context)
                result['write_outcomes']=self._write_outcomes(row)
                from .attention_policy import catalog
                result['attention_policies']=catalog(self.store,self.scope,self._private if row['storage']=='ephemeral' else None)
                result.update(status='ready',background_ids=p['background_ids'],
                    preference_directory={k:v for k,v in p['preference_directory'].items() if k not in {'claims','claim_ids'}},
                    source_handles=[{k:s[k] for k in ('id','role','speaker_id','occurred_at')} for s in p['source_views'].values()],
                    source_hooks=[dict(id=r['id'],role=r['view']['role'],speaker_id=r['view']['speaker_id'],occurred_at=r['view']['occurred_at'],
                        matched_by=r['matched_by'],matched_query_terms=r['matched_query_terms'],meaning='utterance_only_expand_before_use') for r in row['raw_rows']],
                    context_token=row['context_epoch'],needs_refresh=row['needs_refresh'],
                    readable=dict(claim_ids=sorted(row['offered_claim_ids']),source_ids=sorted(row['offered_source_ids'])),
                    search_coverage={'sources':raw['coverage'],'ranking':ranking,'query_embedding_calls':p['diagnostics']['embedding_calls'],
                        'query_embedding_error':p['diagnostics']['embedding_error'],'no_match':not selected},generation_calls=0)
                for hook in result['source_hooks']:
                    if hook['id'] in occurrences:hook['occurrence_count']=occurrences[hook['id']]
                # Eligibility uses sets. Hand back surviving hooks in discovery.rank
                # order (including pinned corrections), before a host applies caps.
                # Do not add any previously removed or suppressed candidate.
                positions={(r['kind'],r['item_id']):i for i,r in enumerate(selected)}
                for kind,field in (('claim','hooks'),('source','source_hooks')):
                    result[field].sort(key=lambda h:positions.get((kind,h['id']),len(selected)))
                self._expose(row,'discovery',result)
                return deepcopy(result)

    @_turn_inputs
    @read_phase.batch
    def bind_people(self,tid,rows,*,now=None,quiet_reads=()):
        with self.store._lock:
            row=self._turn(tid)
            with self._view(row):
                p=self._prepare(tid,row,now)
                self._retain_offered(row,p)
                extra_entities=[];extra_prior=[]
                if quiet_reads:
                    recall_view.request_scope(self.store,self.scope,p,list(quiet_reads))
                    people={eid for r in quiet_reads for eid in delivery._claim_entities(p['quiet_candidates'][r['claim_id']])}
                    extra_entities=[e for e in self.store.list_entities(self.scope,include_quiet=True) if e['id'] in people]
                    extra_prior=[r for r in p['quiet_identity_catalog'] if r['entity_id'] in people]
                source=(next((s for s in self._private['sources'] if s['id']==row['source_id']),None)
                        if row['storage']=='ephemeral' else self.store.get_source(self.scope,row['source_id']))
                from .assistant_intake import _user_view
                updates=introductions.propose(self.store,self.scope,rows,sources={source['id']:_user_view(source)},
                    user_id=self.user_id,known_entities=list({e['id']:e for e in p['entities']+extra_entities}.values()),prior_mentions=list({e['id']:e for e in p['identity_catalog']+extra_prior}.values()),
                    temporary=p.get('temporary_mentions'),previous_user_sources=p['previous_user_sources'],include_quiet=bool(quiet_reads))
                row.setdefault('identity_updates',[]).extend(updates)
                row['generation']+=1
                row.setdefault('identity_keys',{}).update({'@'+r['key']:r['id'] for r in updates if r.get('id')})
                p=self._prepare(tid,row,now)
                self._retain_offered(row,p)
                return deepcopy(updates)

    @_turn_inputs
    @read_phase.batch
    def read(self,tid,*,claim_ids=(),source_ids=(),identity_refs=None,quiet_reads=(),topic_ids=(),query_sets=(),source_neighborhoods=(),repeat_lookup_quote=None):
        if not isinstance(source_neighborhoods,(tuple,list)) or any(not isinstance(s,str) for s in source_neighborhoods):
            raise ValidationError('Use offered source neighborhood handles')
        if len(claim_ids)+len(set(source_ids)|set(source_neighborhoods))+len(quiet_reads)>6:raise ValidationError('Read at most six materials per call')
        with self.store._lock:
            row=self._turn(tid)
            if not row['allow_recall'] or not row['prepared']:raise ValidationError('Suggest and authorize recall first')
            with self._view(row):
                p=row['prepared'];packet=delivery.materials(self.store,self.scope,p,'hooks')
                self.store.assert_revision(self.scope,p['revision'])
                if topic_ids:
                    offered_topics={r['id'] for r in p['preference_directory']['items']}
                    if not isinstance(topic_ids,(tuple,list)) or len(topic_ids)>3 or any(t not in offered_topics for t in topic_ids):
                        raise ValidationError('Read only offered preference categories')
                    opened=delivery._admit_topics(self.store,self.scope,p,list(topic_ids))
                    claim_ids=list(dict.fromkeys([*claim_ids,*opened]))
                    row.setdefault('offered_claim_ids',set()).update(opened)
                    packet=delivery.materials(self.store,self.scope,p,'hooks')
                if repeat_lookup_quote is not None:
                    if (not isinstance(repeat_lookup_quote,str) or not repeat_lookup_quote.strip()
                            or repeat_lookup_quote not in p['query']):
                        raise ValidationError('Repeat lookup must quote the current query')
                    wanted=source_recall.normalized(repeat_lookup_quote)
                    matches=[r for r in row.get('repeat_lookup_rows',[])
                             if source_recall.normalized(r['view']['text'])==wanted]
                    room=max(0,6-len(claim_ids)-len(set(source_ids)|set(source_neighborhoods))-len(quiet_reads))
                    for item in matches[:room]:
                        if recaps.generation_source(self.store,self.scope,item['id'])!=item['view']:
                            raise RevisionConflict('Repeat lookup source changed')
                        discovery.attach(self.store,self.scope,p,[item])
                        row['offered_source_ids'].add(item['id'])
                        source_ids=[*source_ids,item['id']]
                offered={h['id'] for h in packet['hooks']}|set(p['background_ids'])
                if set(claim_ids)-offered or (set(source_ids)|set(source_neighborhoods))-row.get('offered_source_ids',set()):raise ValidationError('Read only offered material IDs')
                refs=dict(identity_refs or {}) if isinstance(identity_refs,(dict,type(None))) else None
                if refs is None or len(refs)>8 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in refs.items()):
                    raise ValidationError('Invalid output identity references')
                if (not isinstance(query_sets,(tuple,list)) or len(query_sets)>8
                    or any(not isinstance(q,str) for q in query_sets)):
                    raise ValidationError('Invalid query-set handles')
                offered_sets={q['id']:q for q in p.get('query_sets',[])}
                if set(query_sets)-offered_sets.keys():raise ValidationError('Query set was not offered in this turn')
                selected_sets=[offered_sets[qid] for qid in dict.fromkeys(query_sets)]
                rejected=[];neighborhoods=[]
                source_ids=list(dict.fromkeys([*source_ids,*source_neighborhoods]))
                for center in dict.fromkeys(source_neighborhoods):
                    items,coverage=discovery.neighbors(self.store,self.scope,center,session_id=self.session_id,
                        user_id=self.user_id,companion_id=self.companion_id,
                        channel=row['source_context']['channel'],scene=row['source_context']['scene'])
                    included=[]
                    for item in items:
                        if item['id'] in source_ids:included.append(item['id']);continue
                        if len(source_ids)+len(claim_ids)+len(quiet_reads)>=6:
                            coverage=dict(coverage,status='budget_truncated');continue
                        discovery.attach(self.store,self.scope,p,[item])
                        source_ids.append(item['id']);included.append(item['id'])
                    neighborhoods.append(dict(center_id=center,neighbor_ids=included,coverage=coverage,
                        meaning='context_only_independent_read_gates_apply'))
                if quiet_reads:
                    if {r['claim_id'] for r in quiet_reads}-row.get('offered_quiet_ids',set()):raise ValidationError('Quiet target was not offered')
                    for request in quiet_reads:
                        for eid,handle in request.get('identity_refs',{}).items():
                            if eid in refs and refs[eid]!=handle:raise ValidationError('Conflicting person references')
                            refs[eid]=handle
                    prior={r['claim_id']:{k:r[k] for k in ('claim_id','request_quote')} for r in p.get('quiet_grant',{}).get('requests',[])}
                    requests=[dict(r,identity_refs={eid:ref for eid,ref in refs.items() if eid in introductions.required_people(p,next((h.get('identity_required',[]) for h in p['quiet_hooks'] if h['id']==r['claim_id']),[]))}) for r in quiet_reads]
                    try:
                        grant=recall_view.grant(self.store,self.scope,p,list((prior|{r['claim_id']:r for r in requests}).values()))
                        admitted=requests
                    except ValidationError:
                        # The group may lack one dependency. Independent requests
                        # still get their own permission check; no partial grant leaks.
                        admitted=[];grant=p.get('quiet_grant')
                        for request in requests:
                            try:
                                candidate=recall_view.grant(self.store,self.scope,p,list((prior|{request['claim_id']:request}).values()))
                            except ValidationError:
                                rejected.append(dict(kind='claim',id=request['claim_id'],reason_code='identity_or_quiet_permission_required'));continue
                            admitted.append(request);grant=candidate
                            prior[request['claim_id']]={k:request[k] for k in ('claim_id','request_quote')}
                    if admitted:
                        expanded=deepcopy(p)
                        expanded['quiet_grant']=grant
                        readable=[]
                        for request in admitted:
                            cid=request['claim_id'];claim=p['quiet_candidates'][cid]
                            try:package=delivery.evidence(self.store,self.scope,claim,p['revision'],quiet_grant=grant)
                            except RevisionConflict:raise
                            except ValidationError:
                                rejected.append(dict(kind='claim',id=cid,reason_code='source_context_unavailable'));continue
                            expanded['claims'][cid]=claim;expanded['evidence_packages'][cid]=package
                            expanded['source_versions'].update(package['source_versions'])
                            readable.append(cid)
                        # Rebuild existing packages too: their causal/qualifier
                        # fingerprints were created under the previous grant.
                        rebuilt={cid:delivery.evidence(self.store,self.scope,c,expanded['revision'],quiet_grant=grant)
                                 for cid,c in expanded['claims'].items()}
                        delivery._merge_context(self.store,self.scope,expanded,expanded['claims'],rebuilt,grant)
                        from . import surfacing
                        surfacing.refresh_after_quiet_read(self.store,self.scope,expanded)
                        row['prepared']=p=expanded
                        claim_ids=list(claim_ids)+readable
                packages={};sources={}
                def authorized(people,kind,identifier):
                    # Collection reads preserve each claim's original roles.
                    # This grant never reaches raw reads, corrections or writes.
                    if kind=='claim' and any(identifier in q['claim_ids'] and
                        set(people)-set(p['participants'].values())<=set(q['entity_ids']) for q in selected_sets):return True
                    required=introductions.required_people(p,people)
                    try:introductions.authorize(self.store,self.scope,p,people,{eid:ref for eid,ref in refs.items() if eid in required})
                    except RevisionConflict:raise
                    except ValidationError:
                        rejected.append(dict(kind=kind,id=identifier,reason_code='current_identity_binding_required'));return False
                    return True
                for cid in dict.fromkeys(claim_ids):
                    if authorized(delivery._package_people(p['evidence_packages'][cid]),'claim',cid):
                        try:packages[cid]=delivery.evidence(self.store,self.scope,p['claims'][cid],p['revision'],quiet_grant=p.get('quiet_grant'))
                        except RevisionConflict:raise
                        except ValidationError:
                            rejected.append(dict(kind='claim',id=cid,reason_code='source_context_unavailable'))
                words=row.get('lookup_options',{}).get('homonyms',())
                offered_raw=set(source_ids)&row.get('literal_offers',set())
                readings=discovery.literal_readings(self.store,self.scope,p,
                    [r for r in row.get('raw_rows',[]) if r['id'] in offered_raw],words)
                for sid in dict.fromkeys(source_ids):
                    people=[] if sid in readings else p.get('source_people',{}).get(sid,[])
                    if not authorized(people,'source',sid):continue
                    old=p['source_views'][sid]
                    current=(next((s for s in ephemeral.sources(self._private,self.store,self.scope) if s['id']==sid),None)
                             if old.get('ephemeral') else recaps.generation_source(self.store,self.scope,sid))
                    if current!=old:raise RevisionConflict('Raw evidence view changed')
                    sources[sid]=workflow.source_payload(current)
                    if sid in readings:
                        sources[sid]['literal_match']=dict(words=readings[sid],identity_confirmed=False,
                            meaning='同一个词可能指不同事物。只按这句原话理解，人物关系另核。')
                    if old.get('ephemeral'):
                        row['host_sources'].update(current.get('host_source_fingerprints',{}))
                        if current['role']=='user':row['host_sources'][sid]=source_fingerprint(self.store,self.scope,sid)
                        row['materials'].extend(deepcopy(current.get('host_material_receipts',[])))
                accepted_packages={};accepted_sources={}
                for kind,items,destination in (('claim',packages,accepted_packages),('source',sources,accepted_sources)):
                    for identifier,value in items.items():
                        destination[identifier]=value
                        if len(_dump([accepted_packages,accepted_sources]))>36000:
                            del destination[identifier]
                            rejected.append(dict(kind=kind,id=identifier,reason_code='material_budget_exceeded'))
                packages,sources=accepted_packages,accepted_sources
                material=self._remember(row,p,packages,sources)
                if selected_sets:
                    material['query_set_receipts']=deepcopy(selected_sets)
                    from .host_context import exposure_sources
                    material['read_only_source_views']=exposure_sources(p,{cid for q in selected_sets for cid in q['claim_ids']} & packages.keys())
                row.setdefault('read_ids',set()).update(packages)
                if row.get('lookup_options',{}).get('recall_mode')!='lookup':
                    row.setdefault('requested_source_ids',set()).update(set(source_ids)&set(sources))
                result=dict(status='partial' if rejected and (packages or sources) else 'denied' if rejected else 'ready',
                    evidence=packages,sources=sources,rejected=rejected,generation_calls=0,
                    query_set_receipts=deepcopy(selected_sets),source_neighborhoods=[dict(n,neighbor_ids=[s for s in n['neighbor_ids'] if s in sources]) for n in neighborhoods])
                self._expose(row,'expanded',result)
                return deepcopy(result)

    @_turn_inputs
    @read_phase.batch
    def read_quiet_raw(self,tid,requests,*,identity_refs=None,refreshed=False):
        from . import attention_policy
        if not isinstance(requests,list) or not 1<=len(requests)<=6:raise ValidationError('Bounded quiet raw reads required')
        with self.store._lock:
            row=self._turn(tid)
            if not row['allow_recall'] or not row['prepared']:raise ValidationError('Suggest before requesting quiet text')
            with self._view(row):
                p=row['prepared'];self.store.assert_revision(self.scope,p['revision'])
                result=[];ids=[]
                for request in requests:
                    view=attention_policy.read_raw(self.store,self.scope,**request,request_source_id=row['source_id'],
                        user_id=self.user_id,temporary=self._private if row['storage']=='ephemeral' else None)
                    people={m['entity_id'] for m in introductions.live(self.store,self.scope,temporary=self._private.get('mentions',[]),include_quiet=True).values()
                        if m['source_id']==view['id'] and any(s['start']<=m['start']<m['end']<=s['end'] for s in view.get('spans',[]))}
                    local=dict(p,identity_mandatory_people=list(people),quiet_identity_read=True)
                    refs=self._current_identity_refs(local,identity_refs,people) if refreshed else identity_refs
                    introductions.authorize(self.store,self.scope,local,people,refs)
                    p['source_versions'][view['id']]=view['version'];p['source_views'][view['id']]=view
                    ids.append(view['id']);result.append(workflow.source_payload(view))
                p['source_policy_digest']=source_policy_digest(self.store,self.scope,p['source_versions'])
                p['source_causal_fingerprints']=source_causal_fingerprints(self.store,self.scope,p['source_versions'])
                material=self._remember(row,p,[],ids)
                material['quiet_source_reads']=[dict(request=deepcopy(request),user_id=self.user_id,request_source_id=row['source_id'],
                    view_digest=sha256(_dump(view).encode()).hexdigest()) for request,view in zip(requests,result)]
                for sid in ids:material.get('support_source_fingerprints',{}).pop(sid,None)
                response=dict(status='ready',sources=result,permission='this_turn_only',generation_calls=0)
                self._expose(row,'quiet_raw',response)
                return response

    @_turn_inputs
    @read_phase.batch
    def read_notes(self,tid,requests,*,refreshed=False):
        from . import note_memory,reflections
        with self.store._lock:
            row=self._turn(tid);p=row['prepared']
            if not row['allow_recall'] or not p:raise ValidationError('Suggest before reading notes')
            self.store.assert_revision(self.scope,p['revision'])
            with self._view(row):
                if not isinstance(requests,list) or not 1<=len(requests)<=6:raise ValidationError('Bounded note requests required')
                combined=deepcopy(p.get('host_note_requests',{}))
                for request in requests:
                    if not isinstance(request,dict) or not isinstance(request.get('note_id'),str):raise ValidationError('Invalid note request')
                    if refreshed and 'identity_refs' in request:
                        from .host_context import note_people
                        note=p.get('quiet_note_candidates',{}).get(request['note_id'])
                        if note:
                            request=dict(request,identity_refs=self._current_identity_refs(p,request['identity_refs'],note_people(self.store,self.scope,p,note)))
                    combined[request['note_id']]=request
                note_memory.admit(self.store,self.scope,p,list(combined.values()))
                p['host_note_requests']=combined
                delivery._remember_exposure(p,{'evidence':{}})
                self._remember(row,p)
                result=dict(ai_notes=[reflections.view(n) for n in p['reflection_rows']],generation_calls=0)
                self._expose(row,'notes',result)
                return deepcopy(result)

    def correct_note(self,tid,*,note_id,correction_quote,identity_refs=None):
        from . import reflections
        with self.store._lock:
            row=self._turn(tid);p=row['prepared']
            if not row['allow_recall'] or not p:raise ValidationError('Locate the note first')
            with self._view(row):
                note=next((n for n in p.get('seen_reflections',[]) if n['id']==note_id),None)
                if not note:raise ValidationError('Only an exposed note can be corrected')
                from .host_context import note_people
                introductions.authorize(self.store,self.scope,p,note_people(self.store,self.scope,p,note),identity_refs)
                result=reflections.correct(self.store,self.scope,p,[dict(note_id=note_id,quote=correction_quote)],
                    temporary=self._private if row['storage']=='ephemeral' else None)
                self._invalidate_context(row)
                return dict(status='held_for_review',items=result,generation_calls=0)

    def answer_clarifications(self,tid,question_ids):
        with self.store._lock:
            row=self._turn(tid)
            if (not isinstance(question_ids,list) or not 1<=len(question_ids)<=8 or
                any(not isinstance(i,str) or i not in row.get('offered_clarification_ids',set()) for i in question_ids)):
                raise ValidationError('Only this turn offered questions may be routed')
            if row['storage']!='persist':return dict(status='temporary_not_queued',generation_calls=0)
            with self.store._transaction(self.scope):
                current,_=workflow.clarification_catalog(self.store,self.scope,self.user_id,self.companion_id,row['envelope']['text'])
                if set(question_ids)-{q['id'] for q in current}:raise RevisionConflict('Question changed')
                workflow.route_clarification_answer(self.store,self.scope,'job:'+tid,question_ids)
            return dict(status='queued_for_review',question_ids=question_ids,generation_calls=0)

    def _authorize_comparison_write(self,row,source_id,start,end,identity_refs=None):
        p=row.get('prepared')
        views=[material['read_only_source_views'][source_id] for material in row['materials'] if source_id in material.get('read_only_source_views',{})]
        if not views:return
        if not p:raise ValidationError('Refresh collection context before a write')
        source=ephemeral.current_source(self.store,self.scope,source_id) or self.store.get_source(self.scope,source_id)
        people=set()
        for view in views:
            if not source or source['version']!=view['version']:raise RevisionConflict('Collection source changed before write')
            if type(start) is not int or type(end) is not int:raise ValidationError('Exact write range required')
            if any(start<s['end'] and s['start']<end for s in view['spans']):people.update(view['people'])
        if people:introductions.authorize(self.store,self.scope,dict(p,identity_mandatory_people=sorted(people)),people,identity_refs)

    def correct_raw(self,tid,*,source_id,source_version,start,end,quote,correction_quote,preserved_units=(),identity_refs=None):
        with self.store._lock:
            row=self._turn(tid)
            if row['storage']=='pending':raise ValidationError('Decide before applying correction')
            with self._view(row):
                self._authorize_comparison_write(row,source_id,start,end,identity_refs)
                result=raw_corrections.correct(self.store,self.scope,source_id=source_id,source_version=source_version,
                    start=start,end=end,quote=quote,correction_source_id=row['source_id'],correction_quote=correction_quote,
                    user_id=self.user_id,companion_id=self.companion_id,expected_revision=self.store.revision(self.scope),
                    temporary=self._private if row['storage']=='ephemeral' else None,preserved_units=preserved_units)
                self._invalidate_context(row)
                return result

    def correct_claim(self,tid,*,claim_id,correction_quote,identity_refs=None):
        """Reuse immediate structured holds; no extra classification call."""
        with self.store._lock:
            row=self._turn(tid)
            if not row['allow_recall'] or not row['prepared']:raise ValidationError('Locate the correction target first')
            with self._view(row):
                p=row['prepared'];package=p['evidence_packages'].get(claim_id)
                if not package:raise ValidationError('Correction target was not offered')
                source=ephemeral.current_source(self.store,self.scope,row['source_id']) or self.store.get_source(self.scope,row['source_id'])
                from .source_views import for_claim
                if not for_claim({'source_refs':[{'source_id':source['id'],'quote':correction_quote}]},{source['id']:source})['complete']:
                    raise ValidationError('Correction must cite the current user input')
                self.store.assert_revision(self.scope,p['revision'])
                introductions.authorize(self.store,self.scope,p,delivery._package_people(package),identity_refs)
                if row['storage']=='persist':
                    with self.store._transaction(self.scope):
                        held=workflow._hold(self.store,self.scope,[claim_id],row['source_id'],quotes={claim_id:correction_quote})
                else:held=ephemeral.suppress_claims(self._private,self.store,self.scope,[claim_id])
                self._invalidate_context(row)
                return dict(status='held_for_review',claim_id=claim_id,receipts=held,generation_calls=0)

    def set_attention(self,tid,*,action,request_quote,targets=(),policy_id=None,target_scope='content',identity_refs=None):
        """Main host enacts an exact owner boundary; no classifier call."""
        from . import attention_policy
        with self.store._lock:
            row=self._turn(tid)
            if row['storage']=='pending':raise ValidationError('Decide storage before changing policy')
            if row['receipt']:raise RevisionConflict('Delivery already started')
            allowed=row.get('offered_source_ids',set())|{row['source_id']}
            if any(t.get('source_id') not in allowed for t in targets):raise ValidationError('Attention target was not offered')
            with self._view(row):
                for target in targets:self._authorize_comparison_write(row,target['source_id'],target['start'],target['end'],identity_refs)
                result=attention_policy.apply(self.store,self.scope,action=action,source_id=row['source_id'],
                    request_quote=request_quote,user_id=self.user_id,targets=targets,policy_id=policy_id,target_scope=target_scope,
                    temporary=self._private if row['storage']=='ephemeral' else None)
                if not result.get('unchanged'):self._invalidate_context(row)
                return result

    @staticmethod
    def _invalidate_context(row):
        row['prepared']=None;row['generation']+=1;row['needs_refresh']=True

    @staticmethod
    def _current_identity_refs(prepared,refs,people=None):
        refs={} if refs is None else refs
        if not isinstance(refs,dict) or len(refs)>8 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in refs.items()):
            raise ValidationError('Invalid output identity references')
        required=introductions.required_people(prepared,list(refs) if people is None else people)
        return {eid:handle for eid,handle in refs.items() if eid in required}

    @_turn_inputs
    @read_phase.batch
    def refreshed_identity_refs(self,tid,identity_refs):
        """Retire redundant read arguments, never change an adopted identity."""
        with self.store._lock:
            row=self._turn(tid)
            if not row['allow_recall'] or not row['prepared']:raise ValidationError('Fresh recall context required')
            self.store.assert_revision(self.scope,row['prepared']['revision'])
            return self._current_identity_refs(row['prepared'],identity_refs)

    @_turn_inputs
    @read_phase.batch
    def refresh_action_context(self,tid,*,identity_refs=None):
        """Recheck later independent actions without ranking or generation.

        Does not retire the old prompt or make it sendable. The host must
        still restart_context before the one permitted continuation.
        """
        from .host_context import collect,navigation,query_sets
        from .attention_policy import catalog
        with self.store._lock:
            row=self._turn(tid)
            if not row['needs_refresh'] or not row['allow_recall']:return
            with self._view(row):
                p=self._prepare(tid,row,None);self._retain_offered(row,p)
                context,_,_=collect(self.store,self.scope,p,identity_refs=self._current_identity_refs(p,identity_refs))
                _,_,nav_claims=navigation(p)
                p['query_sets']=query_sets(p,nav_claims)
                packet=delivery.materials(self.store,self.scope,p,'hooks')
                # This directory only rebases reads selected by the old plan.
                # It neither reranks nor grants new materials to the model.
                return dict(readable=dict(claim_ids=sorted({h['id'] for h in packet['hooks']}|set(p['background_ids'])),
                        source_ids=sorted(p['source_views'])),quiet_hooks=packet['quiet_hooks'],
                    quiet_note_hooks=context.get('quiet_note_hooks',[]),preference_directory=p['preference_directory'],
                    query_sets=p['query_sets'],attention_policies=catalog(self.store,self.scope,self._private if row['storage']=='ephemeral' else None))

    @_turn_inputs
    @read_phase.batch
    def restart_context(self,tid,*,discarded_token,now=None):
        """Trusted host discards the old draft AND prompt before a fresh call.

        This cannot certify what a model remembers: the host must actually
        start a new inference from the returned context, without old material.
        """
        with self.store._lock:
            row=self._turn(tid)
            if row['receipt'] or workflow.read(self.store,self.scope,'host-send:'+tid):
                raise RevisionConflict('A delivery attempt cannot restart its generation')
            if type(discarded_token) is not int or discarded_token!=row['context_epoch']:
                raise RevisionConflict('Discard the exact active context')
            # Revalidate the trusted input itself; a fresh context cannot
            # replace an externally edited/deleted user turn.
            with self._view(row):
                source=ephemeral.current_source(self.store,self.scope,row['source_id']) or self.store.get_source(self.scope,row['source_id'])
                if row.get('event_kind'):
                    current_fingerprint=None
                elif (not source or source.get('status')!='active' or source.get('version')!=1 or
                    any(source.get(k)!=row['envelope'].get(k) for k in ('text','role','speaker_id','domain')) or
                    source.get('occurred_at')!=_time(row['envelope'].get('occurred_at'),'occurred_at')):
                    raise RevisionConflict('Original host input changed')
                if row.get('source_id'):current_fingerprint=source_fingerprint(self.store,self.scope,row['source_id'])
            # The runner bounds model calls per attempt. A later retry must
            # not permanently consume that budget; compact old audit hashes.
            if len(row['retired_exposures'])>=2:
                row['retired_exposure_digest']=sha256(_dump([row.get('retired_exposure_digest'),row['retired_exposures'].pop(0)]).encode()).hexdigest()
            # Keep opaque audit commitments, never a second copy of retired
            # plaintext that could escape source erasure or enter the new call.
            row['retired_exposures'].append(dict(context_token=row['context_epoch'],
                exposure_digest=sha256(_dump(row['exposures']).encode()).hexdigest(),
                source_ids=sorted({sid for m in row['materials'] for sid in m['source_versions']})))
            row.update(context_epoch=row['context_epoch']+1,needs_refresh=False,prepared=None,materials=[],exposures=[],
                       host_sources={row['source_id']:current_fingerprint} if row.get('source_id') else {},read_ids=set())
            row.pop('write_outcomes',None)
            row.pop('recent_source_ids',None)
            row.pop('recent_conversation',None)
            row.pop('recent_coverage',None)
            row['generation']+=1
        return self.suggest(tid,now=now,**row.get('lookup_options',{}))

    @_turn_inputs
    @read_phase.batch
    def answer_materials(self,tid):
        """Project this epoch's actual returns, never promote discovery IDs."""
        from .host_context import answer_materials
        with self.store._lock:
            row=self._turn(tid)
            if row['needs_refresh']:raise RevisionConflict('Fresh generation context required')
            with self._view(row):
                assert_sources(self.store,self.scope,row['host_sources'])
                for material in row['materials']:
                    assert_material_dependencies(self.store,self.scope,{'material_dependencies':material})
                    if row['storage']=='ephemeral':ephemeral.assert_reflections(self._private,{'material_dependencies':material})
                return dict(answer_materials(row),write_outcomes=self._write_outcomes(row))

    def open_stream(self, *, turn, host_msg_id):
        from .host_stream import open_stream
        return open_stream(self, turn=turn, host_msg_id=host_msg_id)

    def prepare_chunk(self, *, stream_id, chunk_id, seq, call_id, text, now=None):
        from .host_stream import prepare_chunk
        return prepare_chunk(self, stream_id=stream_id, chunk_id=chunk_id, seq=seq,
                             call_id=call_id, text=text, now=now)

    def confirm_chunk(self, *, stream_id, chunk_id, status, transport_id=None, now=None):
        from .host_stream import confirm_chunk
        return confirm_chunk(self, stream_id=stream_id, chunk_id=chunk_id, status=status,
                             transport_id=transport_id, now=now)

    def finish_stream(self, *, stream_id, status):
        from .host_stream import finish_stream
        return finish_stream(self, stream_id=stream_id, status=status)

    def stream_status(self, *, stream_id):
        from .host_stream import stream_status
        return stream_status(self, stream_id=stream_id)

    def _send_intent(self,tid,row,body,now,used_claim_ids,context_token):
        """Freeze pre-transport evidence on both delivery paths."""
        persist=row['storage']=='persist'
        key='host-send:'+tid
        if row['needs_refresh'] or (row['context_epoch'] and context_token!=row['context_epoch']):
            raise RevisionConflict('Fresh generation context required before sending')
        if context_token is not None and (type(context_token) is not int or context_token!=row['context_epoch']):
            raise RevisionConflict('Reply belongs to an old generation context')
        if any(i not in row.get('read_ids',set()) for i in used_claim_ids):
            raise ValidationError('Mention receipts must refer to expanded claims')
        with self._view(row):
            assert_sources(self.store,self.scope,row['host_sources'])
            for material in row['materials']:
                assert_material_dependencies(self.store,self.scope,{'material_dependencies':material})
                if row['storage']=='ephemeral':ephemeral.assert_reflections(self._private,{'material_dependencies':material})
        versions={}
        claims={}
        from .provenance import merge_versions,capture
        for material in row['materials']:
            merge_versions(versions,material['source_versions'])
            merge_versions(claims,material.get('seen_claim_versions',{}))
            merge_versions(claims,material['support_claim_versions'])
        for sid in row['host_sources']:
            source=self.store.get_source(self.scope,sid)
            if source and not source.get('ephemeral'):merge_versions(versions,{sid:source['version']})
        if persist and row.get('source_id'):merge_versions(versions,{row['source_id']:1})
        receipt=dict(id=key,kind='host_delivery',status='dispatching',turn_id=tid,body=body,
            session_id=self.session_id,user_id=self.user_id,companion_id=self.companion_id,
            attempt=1,source_versions=versions,claim_versions=claims,
            material_receipts=deepcopy(row['materials']),started_at=_time(now,'now'),calendar_timezone=self.calendar_timezone)
        receipt['host_source_fingerprints']=deepcopy(row['host_sources'])
        receipt['provenance']=capture(self.store,self.scope,versions,materials=row['materials'],exposed_versions={sid:versions[sid] for sid in row['host_sources'] if sid in versions},recent_source_ids=row.get('recent_source_ids',()),current_source_id=row.get('source_id'),expression=body) if persist else None
        receipt['source_context']=deepcopy(row['source_context'])
        receipt['generation_requests']=deepcopy(row.get('generation_requests',[]))
        receipt['event_kind']=row.get('event_kind','user')
        receipt['parent_turn_id']=row.get('event',{}).get('parent_turn_id')
        receipt['body_sha256']=sha256(body.encode()).hexdigest()
        receipt['write_outcome_versions']={r['task_id']:r['version'] for r in row.get('write_outcomes',{}).get('items',[])}
        receipt['used_claim_ids']=list(dict.fromkeys(used_claim_ids))
        receipt['context_token']=row['context_epoch']
        receipt['retired_contexts']=deepcopy(row['retired_exposures'])
        receipt['retired_context_digest']=row.get('retired_exposure_digest')
        receipt['exposure_id']='host-exposure:'+tid
        receipt['audit_context']=dict(input=deepcopy(row['envelope']),materials=deepcopy(row['exposures']),
            complete=not row.get('exposure_overflow',False),allow_recall=row['allow_recall'],
            coverage='memory_materials_and_current_input',external_host_context='not_captured')
        expected_phases=set(row.get('request_bases',{}))
        registered_phases={r['phase'] for r in row.get('generation_requests',[])}
        complete_request=bool(expected_phases) and expected_phases<=registered_phases
        receipt['audit_context']['final_request_complete']=complete_request
        if complete_request:
            receipt['audit_context'].update(coverage='complete_final_request',external_host_context='registered')
        return receipt

    @staticmethod
    def _exposure_input(row):
        return dict(offered=sorted(row.get('offered_claim_ids',set())),
                    read=sorted(row.get('read_ids',set())),
                    surfacing=(row.get('prepared') or {}).get('surfacing',{}))

    def _save_intent(self,receipt,exposure):
        from . import surfacing
        versions,claims=receipt['source_versions'],receipt['claim_versions']
        surfacing.prepare_receipt(self.store,self.scope,receipt['exposure_id'],dict(
            selected_claim_ids=receipt['used_claim_ids'],offered_claim_ids=exposure['offered'],
            expanded_claim_ids=exposure['read'],read_ids=exposure['read'],
            surfacing=exposure['surfacing']),versions,claims)
        workflow.write(self.store,self.scope,receipt['id'],'host_delivery',receipt)

    def _settle_send(self,receipt,delivered,stamp,private):
        """Journal actual delivery without reauthorizing already-sent text."""
        tid=receipt['turn_id']
        durable=private is None
        if delivered:
            if durable:recaps.record_host_sent(self.store,self.scope,receipt,now=stamp)
            elif private['storage']=='ephemeral':
                sid='temporary-ai:'+tid
                self._private['sources'].append(dict(id=sid,source_id=sid,role='assistant',speaker_id=self.companion_id,
                    text=receipt['body'],occurred_at=stamp,domain='reality',origin='message',status='active',version=1,
                    ephemeral=True,calendar_timezone=self.calendar_timezone,host_material_receipts=deepcopy(receipt['material_receipts']),
                    host_source_fingerprints=deepcopy(receipt['host_source_fingerprints']),
                    answer_dependencies={}))
                ephemeral._bound(self._private)
        receipt.update(status='sent' if delivered else 'not_sent',resolved_at=stamp,
            journaled=bool(delivered and durable),evidence='host_transport_confirmation')
        if durable:
            workflow.write(self.store,self.scope,receipt['id'],'host_delivery',receipt)
            if delivered:
                from .post_quality import enqueue
                enqueue(self.store,self.scope,receipt)
                # The sent event is now complete. Settle its existing
                # direct-control notifications before the full source
                # checks below; otherwise one new reply forces every
                # old reply onto the unfinished-state fallback. This
                # remains inside the same rollback boundary, and the
                # normal pre-COMMIT finish still runs afterwards.
                from .provenance import finish as finish_provenance
                finish_provenance(self.store)
                from . import surfacing
                surfacing.mark_sent(self.store,self.scope,dict(exposure_id=receipt.get('exposure_id'),
                    selected_claim_ids=receipt.get('used_claim_ids',[])),now=stamp,_within_transaction=True)

    @_turn_inputs
    @read_phase.batch
    def begin_send(self,tid,body,*,now,used_claim_ids=(),context_token=None):
        """Host supplies its final body verbatim, before the transport attempt."""
        if not isinstance(body,str) or not body.strip() or len(body)>24000:raise ValidationError('Host body required')
        with self.store._lock:
            row=self._turn(tid);persist=row['storage']=='persist';key='host-send:'+tid
            if (not isinstance(used_claim_ids,(tuple,list)) or len(used_claim_ids)>24 or
                any(not isinstance(i,str) for i in used_claim_ids)):
                raise ValidationError('Mention receipts must refer to expanded claims')
            with self.store._transaction(self.scope) if persist else nullcontext():
                old=workflow.read(self.store,self.scope,key) if persist else row['receipt']
                if old:
                    if old['status']=='deleted':raise RevisionConflict('Send intent erased')
                    if 'stream' in old:raise RevisionConflict('Use stream reconciliation')
                    if old['body']!=body:raise ValidationError('Same delivery ID cannot change body')
                    if old.get('used_claim_ids',[])!=list(dict.fromkeys(used_claim_ids)):raise ValidationError('Delivery usage changed')
                    if old['status']=='dispatching':raise DeliveryUncertain('Reconcile with host transport before any resend')
                    if old['status']=='sent':return deepcopy(old)
                    # Retry the saved immutable send intent, including all of
                    # its evidence. An adapter reconstructed after restart has
                    # no authority to replace that snapshot with empty RAM.
                    with self._view(row):
                        assert_sources(self.store,self.scope,old['host_source_fingerprints'])
                        for material in old['material_receipts']:
                            assert_material_dependencies(self.store,self.scope,{'material_dependencies':material})
                    old.update(status='dispatching',attempt=old['attempt']+1,started_at=_time(now,'now'))
                    if persist:workflow.write(self.store,self.scope,key,'host_delivery',old)
                    row['receipt']=deepcopy(old)
                    return deepcopy(old)
                receipt=self._send_intent(tid,row,body,now,used_claim_ids,context_token)
                if persist:
                    from .host_requests import bind_followup
                    bind_followup(self,tid,receipt)
                    self._save_intent(receipt,self._exposure_input(row))
                row['receipt']=receipt
                return deepcopy(receipt)

    @_turn_inputs(release=True)
    @read_phase.batch
    def confirm_send(self,tid,*,attempt,delivered,now):
        """Trusted transport acknowledgment. Never sends or regenerates text."""
        if type(attempt) is not int or type(delivered) is not bool:raise ValidationError('Explicit transport evidence required')
        with self.store._lock:
            durable=workflow.read(self.store,self.scope,'host-send:'+tid)
            private=None if durable else self._turn(tid)
            with self.store._transaction(self.scope) if durable else nullcontext():
                receipt=workflow.read(self.store,self.scope,'host-send:'+tid) if durable else private['receipt']
                if not receipt or receipt['status']=='deleted':raise RevisionConflict('Send intent unavailable')
                if (receipt['session_id'],receipt['user_id'],receipt['companion_id'])!=(self.session_id,self.user_id,self.companion_id):
                    raise ValidationError('Host receipt belongs to another session')
                if 'stream' in receipt:raise RevisionConflict('Use stream reconciliation')
                if receipt['attempt']!=attempt:raise RevisionConflict('Delivery attempt changed')
                if receipt['status']=='sent':
                    if not delivered:raise ValidationError('Confirmed delivery cannot be undone')
                    return deepcopy(receipt)
                if receipt['status']=='not_sent' and not delivered:return deepcopy(receipt)
                if receipt['status']!='dispatching':raise ValidationError('Delivery attempt already resolved')
                stamp=_time(now,'now')
                self._settle_send(receipt,delivered,stamp,private)
                with read_phase.suspended():self.on_activity()
                # The runner checks its RAM receipt before the durable ledger.
                # Keep both projections aligned after transport confirmation.
                if tid in self._turns:
                    self._turns[tid]['receipt'] = deepcopy(receipt)
                return deepcopy(receipt)

    def close(self):
        self._turns.clear();ephemeral.clear(self._private,resume=True)
        self._turn_input_held=None

    def _turn_input_pool(self,tid):

        if type(tid) is not str:return None
        held=self.__dict__.get('_turn_input_held');ident=threading.get_ident()
        if held is None or held[0]!=tid or held[1]!=ident:
            held=(tid,ident,OrderedDict());self._turn_input_held=held
        return held[2]

    def _release_turn_inputs(self,tid):
        held=self.__dict__.get('_turn_input_held')
        if held is not None and held[0]==tid and held[1]==threading.get_ident():self._turn_input_held=None

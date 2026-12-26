"""Soft conversational attention, separate from truth, importance and retention.

Only a host-confirmed successful socket write starts a cooldown. Retrieval,
background work, retries and opening a hook do not count as saying it to the
user. Explicitly requested recall may bypass this soft gate, never evidence or
correction/privacy gates. No additional model call is used for this policy.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re

from . import workflow
from .chat import _unquoted
from .retrieval import _tokens, _claim_entities
from .store import RevisionConflict, ValidationError, _dump, _instant, _time

DEFAULT_POLICY={'cooldown_hours':72,'quiet_after_days':90,'unsolicited_limit':2}


def reconcile_mentions(store,scope,body,reported,memory):
    """Bookkeeping cannot authorize facts or block otherwise valid prose.

    Infer only an exact assertion or a unique specific value from expanded
    evidence. A name/common word alone does not establish use of an event.
    Paraphrases still rely on the answering model's in-call report.
    """
    allowed=set(memory.get('eligible_used_claim_ids',[]));issues=[]
    if not isinstance(reported,list):reported=[];issues.append('invalid_mention_list')
    valid={v for v in reported if isinstance(v,str) and v in allowed}
    if len(valid)!=len(reported):issues.append('unread_or_duplicate_mention_id')
    if not isinstance(body,str):return sorted(valid),issues
    evidence=memory.get('evidence',{})
    # answer_materials exposes core_background and expanded_reads separately.
    evidence={**memory.get('core_background',{}),**evidence}
    for read in memory.get('reads',[]):evidence.update(read.get('evidence',{}))
    values={}
    for cid,package in evidence.items():
        if cid not in allowed:continue
        c=package.get('claim',{});p=c.get('payload',{})
        for v in (c.get('assertion'),p.get('object'),p.get('content')):
            if isinstance(v,str) and len(v.strip())>=4:values.setdefault(v,set()).add(cid)
    for value,ids in values.items():
        if len(ids)==1 and value in body:valid.update(ids)
    if len(valid)>24:issues.append('mention_receipt_limit')
    return sorted(valid)[:24],issues


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def policy(value=None):
    if value is not None and (not isinstance(value,dict) or set(value)-set(DEFAULT_POLICY)):
        raise ValidationError('Unknown surfacing policy')
    p={**DEFAULT_POLICY,**(value or {})}
    for key,maximum in [('cooldown_hours',8760),('quiet_after_days',3650),('unsolicited_limit',8)]:
        if type(p[key]) is not int or not 1<=p[key]<=maximum:raise ValidationError('Invalid surfacing policy')
    return p


def topic_key(claim):
    # Exact structured duplicates share cooldown; different people/aspects and
    # event dates do not. No vector similarity is allowed to merge identities.
    p={k:v for k,v in claim['payload'].items() if k!='reason_ids'}
    event_source_ids=sorted(r['source_id'] for r in claim['source_refs']) if claim['kind']=='event' else []
    return sha256(_dump([claim['kind'],claim['domain'],claim['basis'],p,event_source_ids,claim.get('revises')]).encode()).hexdigest()


def _explicit(message,claim,entities,previous='',*,navigation_match=False):
    text=_unquoted(message)
    # Lexical intent is conservative routing, not a claim of complete language
    # understanding. Subsequent semantic evaluation must measure its misses.
    followup=bool(re.fullmatch(r'\s*(后来呢|然后呢|再后来呢|那后来呢|还有呢)[？?。！! ]*',text))
    if followup:text+=' '+_unquoted(previous)
    asks=followup or bool(re.search(r'[?？]|记得|记忆|之前|以前|当时|那次|旧事|原话|查一下|谁|哪里|为什么|怎么|什么|吗|是不是|更正|记错|纠正',text))
    if not asks:return False
    if navigation_match:return True
    p=claim['payload']
    aspect=p.get('aspect') or p.get('predicate') or p.get('action') or p.get('content','')
    if _tokens(text)&_tokens(aspect):return True
    if claim['kind']=='stance' and re.search('我.*(喜欢|讨厌|反感|态度|立场)',text):
        mentioned={e['id'] for e in entities if e['name'] in text}
        if mentioned:return p['target_id'] in mentioned
        return bool(re.search(r'我.*(喜欢|讨厌|反感).*(谁|什么)|我的(态度|立场|喜好)',text))
    recalled=bool(re.search('记得|旧事|回忆|以前|之前|当时|那次|原话|记忆',text))
    if recalled:
        mentioned={e['id'] for e in entities if e['name'] in text}
        if mentioned:return bool(mentioned&_claim_entities(claim))
        return bool(re.search('回忆|记忆|旧事|记得',text))
    return False


def _delivered(store,scope):
    # Erased sources redact these version-bound workflow receipts too.
    from .workflow_inputs import records
    rows=records(store,scope,'exposure')
    return [r for r in rows if r.get('status')=='sent' and r.get('delivered_at')]


def plan(store,scope,claims,message,*,now=None,previous='',config=None):
    now=_time(now or utc_now(),'now');instant=_instant(now);settings=policy(config)
    entities=store.list_entities(scope)
    from . import retrieval_bridges
    bridge_hits=retrieval_bridges.matches(store,scope,_unquoted(message),claims,proactive=True)
    from .identity import eligible_aliases
    forms={}
    for e in entities:forms.setdefault(e['name'],set()).add(e['id'])
    aliases=eligible_aliases(store,scope)
    for a in aliases:
        if a['confirmed']:forms.setdefault(a['alias'],set()).add(a['entity_id'])
    entities=entities+[{'id':next(iter(ids)),'name':name} for name,ids in forms.items() if len(ids)==1]
    sent=_delivered(store,scope)
    last_by_id,last_by_key={},{}
    for receipt in sent:
        at=_instant(receipt['delivered_at'])
        for cid in receipt['selected_claim_ids']:
            # New corrected versions are never suppressed by their old error's count.
            version=receipt['claim_versions'].get(cid)
            last_by_id[(cid,version)]=max(at,last_by_id.get((cid,version),at))
            key=receipt.get('topic_keys',{}).get(cid)
            if key:last_by_key[key]=max(at,last_by_key.get(key,at))
    rows={}
    for cid,c in claims.items():
        explicit=_explicit(message,c,entities,previous,navigation_match=cid in bridge_hits)
        key=topic_key(c)
        last=max([t for t in (last_by_id.get((cid,c['version'])),last_by_key.get(key)) if t],default=None)
        sources=[store.get_source(scope,r['source_id']) for r in c.get('person_split_original_refs',c['source_refs'])]
        newest=max((_instant(s['occurred_at']) for s in sources if s and s.get('status')=='active'),default=None)
        reasons=[]
        if not explicit:
            if last and instant<last+timedelta(hours=settings['cooldown_hours']):reasons.append('recently_said')
            if newest is None or newest>instant:reasons.append('source_time_unavailable')
            elif instant>=newest+timedelta(days=settings['quiet_after_days']):reasons.append('old_record_on_demand')
        rows[cid]={'explicit_request':explicit,'may_mention':not reasons,'reason_codes':reasons,
                   'topic_key':key,'claim_version':c['version'],'last_sent_at':last.isoformat() if last else None}
    return {'computed_at':now,'policy':settings,'rows':rows,
            'basis':'successful_socket_write_not_read_or_retrieved','truth_or_intensity_changed':False}


def refresh_after_quiet_read(store,scope,prepared):
    """Project successful current grants; requests alone cannot change attention."""
    previous=prepared.get('surfacing',{})
    attention=plan(store,scope,prepared['claims'],prepared['query'],
                   now=previous.get('computed_at'),config=previous.get('policy'))
    for cid,row in previous.get('rows',{}).items():
        current=attention['rows'].get(cid)
        if current and current['claim_version']==row['claim_version'] and (row.get('explicit_request') or row.get('topic_requested')):
            attention['rows'][cid]=dict(row)
    for request in prepared.get('quiet_grant',{}).get('requests',[]):
        cid=request['claim_id']
        if cid in attention['rows'] and cid in prepared['evidence_packages']:
            attention['rows'][cid].update(explicit_request=True,may_mention=True,reason_codes=[])
    prepared['surfacing']=attention


def prepare_receipt(store,scope,key,result,source_versions,claim_versions):
    """Caller owns transaction. A prepared reply is not a delivered reply."""
    if result.get('ephemeral'):return
    if result.get('status') in {'stale','model_error','verification_error'}:return
    existing=workflow.read(store,scope,key)
    if existing and existing.get('status')=='sent':return
    trace=result.get('surfacing',{})
    record={'id':key,'kind':'exposure','status':'prepared','source_versions':source_versions,
            'claim_versions':claim_versions,'prepared_at':trace.get('computed_at',utc_now()),
            'retrieved_claim_ids':list(claim_versions),
            'offered_claim_ids':result.get('offered_claim_ids',[]),
            'expanded_claim_ids':result.get('expanded_claim_ids',[]),'read_claim_ids':result.get('read_ids',[]),
            'selected_claim_ids':result.get('selected_claim_ids',[]),
            'topic_keys':{cid:row['topic_key'] for cid,row in trace.get('rows',{}).items()},
            'unsolicited_claim_ids':[cid for cid in result.get('selected_claim_ids',[]) if not trace.get('rows',{}).get(cid,{}).get('explicit_request',False)],
            'delivered_at':None}
    workflow.write(store,scope,key,'exposure',record)


def assert_current(store,scope,result,*,now=None):
    """Run before socket write. A concurrent delivery may start a new cooldown."""
    key=result.get('exposure_id')
    if not key:return
    record=workflow.read(store,scope,key)
    if not record or record['status']=='deleted':raise RevisionConflict('Surfacing receipt unavailable')
    workflow.live_sources(store,scope,record['source_versions'])
    if record['status']=='sent':return  # Idempotent replay; canonical gates still run separately.
    trace=result.get('surfacing',{})
    selected={cid:store.get_claim(scope,cid) for cid in record['selected_claim_ids']}
    if any(not c or c['version']!=record['claim_versions'].get(cid) for cid,c in selected.items()):
        raise RevisionConflict('Surfacing evidence changed')
    current=plan(store,scope,selected,'',now=now,config=trace.get('policy'))
    if any(not current['rows'][cid]['may_mention'] for cid in record['unsolicited_claim_ids']):
        raise RevisionConflict('Unsolicited memory entered cooldown before send')


def mark_sent(store,scope,result,*,now=None,_within_transaction=False):
    """Trusted host calls only AFTER a successful send; never from a client flag."""
    if result.get('ephemeral'):return
    key=result.get('exposure_id')
    if not key:return
    from contextlib import nullcontext
    if _within_transaction and not store._db.in_transaction:raise ValidationError('Host transaction required')
    with nullcontext() if _within_transaction else store._transaction(scope):
        record=workflow.read(store,scope,key)
        if not record or record['status']=='deleted':raise RevisionConflict('Surfacing receipt unavailable')
        if record['status']=='sent':return record
        if record['selected_claim_ids']!=result.get('selected_claim_ids',[]):raise ValidationError('Delivery receipt mismatch')
        workflow.live_sources(store,scope,record['source_versions'])
        record.update(status='sent',delivered_at=_time(now or utc_now(),'now'))
        workflow.write(store,scope,key,'exposure',record)
        return record


def counts(store,scope):
    rows=workflow.records(store,scope,'exposure')
    return {'prepared_turns':sum(r.get('status')=='prepared' for r in rows),
            'sent_turns':sum(r.get('status')=='sent' for r in rows),
            'selected_mentions':sum(len(r.get('selected_claim_ids',[])) for r in rows if r.get('status')=='sent'),
            'unsolicited_mentions':sum(len(r.get('unsolicited_claim_ids',[])) for r in rows if r.get('status')=='sent')}

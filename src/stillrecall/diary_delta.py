"""Local outbox for an existing diary task; no scheduler, model or external I/O.

A consumer receives typed incremental views plus safe root originals. Only an
explicit adapter acknowledgement advances its cursor. Revocations survive
source erasure as opaque IDs; an acknowledgement is not an external-send proof.
"""
from datetime import date,datetime
from hashlib import sha256
from zoneinfo import ZoneInfo
import re
from . import workflow,recaps,recap_products,reflections
from .store import ValidationError,RevisionConflict,_dump


def _day(stamp,zone):
    return stamp if len(stamp)==10 else datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone(zone).date().isoformat()


def _inventory(store,scope,user_id,companion_id,day,zone):
    result={}
    for kind in ('recap_item','reflection'):
        for row in workflow.records(store,scope,kind):
            if row.get('user_id')!=user_id or row.get('author_id')!=companion_id or not reflections.available(store,scope,row):continue
            parent=workflow.read(store,scope,row.get('recap_id',row.get('turn_id','')))
            roots=parent.get('source_ids',[]) if parent and parent.get('kind')=='recap' else ['intake-source:'+row.get('turn_id','')]
            if not any((s:=store.get_source(scope,sid)) and s.get('status')=='active' and _day(s['occurred_at'],zone)==day for sid in roots):continue
            from .note_importance import project
            projected=project(store,scope,row) if kind=='reflection' else row
            public=recap_products.view(row) if kind=='recap_item' else reflections.view(projected)
            sources={sid:recaps.generation_source(store,scope,sid) for sid in set(row['source_versions'])|set(projected.get('importance_sources',{}))}
            if any(s is None for s in sources.values()):continue
            # The digest includes all actually offered root views, not only IDs.
            result[row['id']]=dict(record=row,view=public,sources=sources,digest=sha256(_dump([public,sources]).encode()).hexdigest())
    return result


def prepare(store,scope,*,consumer_id,user_id,companion_id,day,timezone='Australia/Sydney',limit=12,char_budget=24000):
    if (not isinstance(consumer_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',consumer_id)
            or type(limit) is not int or not 1<=limit<=32 or type(char_budget) is not int or not 1000<=char_budget<=64000):
        raise ValidationError('Invalid diary adapter request')
    try:date.fromisoformat(day);zone=ZoneInfo(timezone)
    except (ValueError,TypeError,KeyError):raise ValidationError('Invalid diary day or timezone') from None
    binding=[scope,consumer_id,user_id,companion_id,day,timezone]
    key='diary-cursor:'+sha256(_dump(binding).encode()).hexdigest()[:32]
    with store._transaction(scope):
        store._entity(scope,user_id);store._entity(scope,companion_id)
        cursor=workflow.read(store,scope,key) or dict(id=key,kind='diary_cursor',status='active',version=0,binding=binding,seen={})
        current=_inventory(store,scope,user_id,companion_id,day,zone)
        revoked=sorted(set(cursor['seen'])-set(current))[:limit]
        upserts=[];blocked=[];size=0;sources={}
        changed=[rid for rid in sorted(current) if cursor['seen'].get(rid)!=current[rid]['digest']]
        for rid in changed:
            item=current[rid]
            new_sources={sid:s for sid,s in item['sources'].items() if sid not in sources}
            amount=len(_dump(item['view']))+len(_dump(new_sources))
            if amount>char_budget:blocked.append(rid);continue
            if len(revoked)+len(upserts)>=limit or size+amount>char_budget:break
            upserts.append(dict(item['view'],record_type=item['record']['kind'],source_ids=list(item['sources']),digest=item['digest']))
            sources.update(new_sources);size+=amount
        if not revoked and not upserts:return dict(status='blocked' if blocked else 'idle',calls=[],blocked_ids=blocked)
        payload=dict(binding=binding,cursor_id=key,cursor_version=cursor['version'],upserts=upserts,revocations=revoked,
            roots=[workflow.source_payload(s) for s in sources.values()],more_pending=len(changed)>len(upserts) or len(set(cursor['seen'])-set(current))>len(revoked),blocked_ids=blocked)
        batch_id='diary-delta:'+sha256(_dump(payload).encode()).hexdigest()[:32]
        old=workflow.read(store,scope,batch_id)
        if old and old.get('status')=='deleted':raise RevisionConflict('Erased diary delta must not be replayed')
        if old:return old
        batch=dict(id=batch_id,kind='diary_delta',status='prepared',**payload,
            source_versions={sid:s['version'] for sid,s in sources.items()},interpretation='ai_views_not_independent_facts')
        workflow.write(store,scope,batch_id,'diary_delta',batch)
        return batch


def acknowledge(store,scope,batch_id,*,consumer_id,receipt_id):
    if not isinstance(receipt_id,str) or not 1<=len(receipt_id)<=128:raise ValidationError('Adapter receipt ID required')
    with store._transaction(scope):
        batch=workflow.read(store,scope,batch_id)
        if not batch or batch.get('kind')!='diary_delta' or batch.get('status')=='deleted':raise RevisionConflict('Diary delta unavailable')
        if batch['binding'][1]!=consumer_id:raise ValidationError('Diary consumer mismatch')
        if batch['status']=='acknowledged':
            if batch['receipt_id']!=receipt_id:raise RevisionConflict('Diary delta already acknowledged with another receipt')
            return batch
        _,_,user_id,companion_id,day,zone=batch['binding']
        cursor=workflow.read(store,scope,batch['cursor_id']) or dict(id=batch['cursor_id'],kind='diary_cursor',status='active',
            binding=batch['binding'],version=0,seen={})
        if cursor['version']!=batch['cursor_version']:raise RevisionConflict('Diary cursor advanced')
        current=_inventory(store,scope,user_id,companion_id,day,ZoneInfo(zone))
        for row in batch['upserts']:
            if row['id'] not in current or current[row['id']]['digest']!=row['digest']:raise RevisionConflict('Diary input changed before acknowledgement')
        if any(rid in current for rid in batch['revocations']):raise RevisionConflict('Diary revocation changed before acknowledgement')
        cursor['seen'].update({r['id']:r['digest'] for r in batch['upserts']})
        for rid in batch['revocations']:cursor['seen'].pop(rid,None)
        cursor['version']+=1
        workflow.write(store,scope,cursor['id'],'diary_cursor',cursor)
        batch.update(status='acknowledged',receipt_id=receipt_id,acknowledged_cursor_version=cursor['version'])
        workflow.write(store,scope,batch_id,'diary_delta',batch)
        store._bump(scope,'diary_adapter_acknowledgement',batch_id,'acknowledged_by_adapter')
        return batch

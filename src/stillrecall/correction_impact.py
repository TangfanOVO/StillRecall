"""Candidate inventory for residual copies; never a similarity-based hold.

Runs through correction_search's existing paged independent review. The
foreground registers provenance only, without scanning the whole library.
"""
from hashlib import sha256
import re
from . import workflow
from .store import _dump


def register(store,scope,source,*,claim_ids=(),raw_target=None):
    key='correction-impact:'+sha256(source['id'].encode()).hexdigest()[:32]
    old=workflow.read(store,scope,key) or {}
    if old.get('status')=='deleted':return
    seeds=sorted(set(old.get('seed_claim_ids',[]))|set(claim_ids))
    raw=list(old.get('raw_targets',[]))
    if raw_target and raw_target not in raw:raw.append(raw_target)
    if seeds==old.get('seed_claim_ids') and raw==old.get('raw_targets'):return
    versions={source['id']:source['version']}
    for cid in seeds:
        c=store.get_claim(scope,cid)
        if c:
            for ref in c.get('source_refs',[]):
                s=store.get_source(scope,ref['source_id'])
                if s:versions[s['id']]=s['version']
    for target in raw:
        s=store.get_source(scope,target['source_id'])
        if s:versions[s['id']]=s['version']
    row=dict(old,id=key,kind='correction_impact',status='offered',
        correction_source_id=source['id'],source_versions=versions,claim_versions={},
        turn_id=source.get('message_id',''),quote=source['text'],seed_claim_ids=seeds,raw_targets=raw)
    row.pop('scan_epoch',None)
    workflow.write(store,scope,key,'correction_impact',row)


def same_proposition(a,b):
    if a.get('kind')!=b.get('kind') or a.get('domain')!=b.get('domain'):return False
    p,q=a.get('payload',{}),b.get('payload',{})
    keys={'fact':('subject_id','predicate','object'),
          'stance':('holder_id','target_id','aspect','polarity'),
          'event':('actor_id','patient_id','action'),
          'commitment':('promiser_id','recipient_id','content')}.get(a.get('kind'))
    if not keys or any(p.get(k)!=q.get(k) for k in keys):return False
    return any(isinstance(p.get(k),str) and len(p[k])>=2 for k in keys if not k.endswith('_id'))


def literal_context(store,scope,row):
    quotes=[];gaps=[]
    for target in row['raw_targets']:
        source=store.get_source(scope,target['source_id'])
        if source:
            q=source['text'][target['start']:target['end']]
            if len(q)<4:
                # Expand the search anchor, never the corrected/hidden span.
                text=source['text'];a,b=target['start'],target['end']
                left=list(re.finditer(r'[，,。.!！?？;；\n]',text[:a]))
                right=re.search(r'[，,。.!！?？;；\n]',text[b:])
                q=text[left[-1].end() if left else 0:b+right.start() if right else len(text)].strip()
            if len(q)>=4:quotes.append(q);continue
        gaps.append(target['source_id'])
    return quotes,gaps


def candidates(store,scope,row,claims):
    seeds=[c for cid in row['seed_claim_ids'] if (c:=store.get_claim(scope,cid))]
    quotes,_=literal_context(store,scope,row)
    reviewed=row.get('reviewed_candidates',{})
    result=[]
    for c in claims:
        if c['id'] in row['seed_claim_ids'] or reviewed.get(c['id'],{}).get('version')==c['version']:continue
        same=any(same_proposition(c,seed) for seed in seeds)
        literal=any(q in c.get('assertion','') or any(q in r['quote'] for r in c.get('source_refs',[])) for q in quotes)
        if same or literal:result.append(c)
    return result

"""Reviewed, source-bound navigation to one event; never identity or evidence."""
from copy import deepcopy
from hashlib import sha256
from . import workflow,source_views,intake
from .store import ValidationError,RevisionConflict,_dump


def _hash(value):return sha256(_dump(value).encode()).hexdigest()
def records(store,scope):return workflow.records(store,scope,'retrieval_bridge')


def _content(claim):
    # Policy-only changes are read live below; a bridge never moves to a new fact.
    return _hash({k:v for k,v in claim.items() if k not in {'version','no_proactive','archived','expires_at'}})


def _restricted(store,scope,proactive):
    eligible={c['id'] for c in store.eligible_claims(scope,proactive=proactive)}
    from . import causal_links
    return [c for c in store.list_claims(scope) if c['id'] not in eligible
        or c.get('temporal_heads') or causal_links.quote_risk(store,scope,c)]


def _proof(store,scope,refs,versions,*,proactive=True,restricted=None):
    sources=workflow.live_sources(store,scope,versions)
    if any(s.get('role')!='user' or s.get('domain')!='reality' for s in sources.values()):
        raise RevisionConflict('Bridge requires live real user sources')
    if restricted is None:restricted=_restricted(store,scope,proactive)
    view=source_views.for_claim({'source_refs':refs},sources,restricted_claims=restricted)
    if not view['complete']:raise RevisionConflict('Bridge proof is currently restricted')
    return view


def active(store,scope,row,claim,*,proactive=True,restricted=None):
    try:
        if (row.get('status')!='reviewed' or not claim or row.get('claim_id')!=claim['id']
            or _content(claim)!=row['target_digest']):return False
        _proof(store,scope,row['source_refs'],row['proof_versions'],proactive=proactive,restricted=restricted)
        workflow.live_sources(store,scope,row['source_versions'])
        return True
    except (ValueError,KeyError,TypeError):return False


def proposals(store,scope,data,sources,existing,candidates,decisions,*,user_id):
    raw=data.get('retrieval_bridges',[]);rows=[];errors=[];seen=set()
    if not isinstance(raw,list) or len(raw)>16:return [],[dict(status='invalid_bridge_envelope')]
    by_key={c['key']:c for c in candidates}
    for item in raw:
        try:
            if (not isinstance(item,dict) or set(item)!={'key','target','anchors','bridge','source_refs'}
                or not isinstance(item['key'],str) or not 1<=len(item['key'])<=80 or item['key'] in seen
                or not isinstance(item['target'],str)):raise ValidationError('Invalid bridge fields')
            seen.add(item['key']);target=item['target'];anchors=item['anchors'];sentence=item['bridge']
            if (not isinstance(anchors,list) or not 1<=len(anchors)<=6
                or any(not isinstance(a,str) or not 2<=len(a.strip())<=80 for a in anchors)
                or len(set(anchors))!=len(anchors) or not isinstance(sentence,str) or not 1<=len(sentence.strip())<=240):
                raise ValidationError('Invalid bridge anchors')
            if target.startswith('@'):
                c=by_key[target[1:]]
                if decisions[c['key']]['relation'] in {'withdraw','defer'}:raise ValidationError('Unpublished bridge target')
                target_stamp={k:c[k] for k in ('kind','basis','domain','payload','source_refs')}
            else:
                c=existing[target]
                if c.get('_correction_review_only') or c['status']!='published':raise ValidationError('Restricted bridge target')
                target_stamp=dict(id=c['id'],content=_content(c))
            if c['domain']!='reality':raise ValidationError('No cross-domain bridge')
            refs=intake._refs(item['source_refs'],sources)
            for ref in refs:
                s=sources[ref['source_id']]
                if s['speaker_id']!=user_id or s['role']!='user' or s['domain']!='reality':raise ValidationError('Not owner proof')
                a,b,_=source_views._locate(ref,s,source_views._parts(s))[0]
                ref.update(start=a,end=b)
            versions={r['source_id']:sources[r['source_id']]['version'] for r in refs}
            _proof(store,scope,refs,versions)
            rid='retrieval-bridge:'+_hash([target_stamp,anchors,sentence,refs,versions])[:32]
            previous=workflow.read(store,scope,rid)
            replay=bool(previous and active(store,scope,previous,store.get_claim(scope,previous.get('claim_id',''))))
            rows.append(dict(id=rid,key='retrieval_bridge:'+item['key'],kind='retrieval_bridge',target=target,
                target_snapshot=deepcopy(target_stamp),anchors=deepcopy(anchors),bridge=sentence,
                source_refs=refs,proof_versions=versions,replay=replay))
        except (ValueError,KeyError,TypeError):
            errors.append(dict(status='invalid_or_unavailable_bridge',key=item.get('key') if isinstance(item,dict) else None))
    return rows,errors


def apply(store,scope,row,admitted,origin):
    cid=admitted.get(row['target'][1:]) if row['target'].startswith('@') else row['target']
    claim=next((c for c in store.eligible_claims(scope,proactive=True) if c['id']==cid),None)
    if claim is None:raise RevisionConflict('Bridge target not admitted')
    if not row['target'].startswith('@') and _content(claim)!=row['target_snapshot']['content']:
        raise RevisionConflict('Bridge target changed')
    _proof(store,scope,row['source_refs'],row['proof_versions'])
    prior=workflow.read(store,scope,row['id'])
    if prior:
        if prior.get('claim_id')==cid and active(store,scope,prior,claim):return prior
        raise RevisionConflict('Bridge receipt cannot be revived')
    sources={r['source_id']:(store.get_source(scope,r['source_id']) or {}).get('version') for r in claim['source_refs']}
    sources.update(row['proof_versions']);workflow.live_sources(store,scope,sources)
    saved=dict(id=row['id'],kind='retrieval_bridge',status='reviewed',claim_id=cid,
        claim_versions={cid:claim['version']},source_versions=sources,proof_versions=deepcopy(row['proof_versions']),
        target_digest=_content(claim),source_refs=deepcopy(row['source_refs']),anchors=deepcopy(row['anchors']),
        bridge=row['bridge'],origin=origin)
    workflow.write(store,scope,saved['id'],'retrieval_bridge',saved)
    return saved


def matches(store,scope,query,claims,*,proactive=True):
    """Return scores only. A bridge is neither a name binding nor a quotation."""
    from .retrieval import _normal,_mention_spans
    result={};text=_normal(query);restricted=None
    # ponytail: scan the local bridge ledger; replace with a term index for scale.
    for row in records(store,scope):
        cid=row.get('claim_id')
        if cid not in claims or row.get('status')!='reviewed':continue
        hits=sum(bool(_mention_spans(text,_normal(a))) for a in row.get('anchors',[]))
        if hits and restricted is None:restricted=_restricted(store,scope,proactive)
        if hits and active(store,scope,row,claims[cid],proactive=proactive,restricted=restricted):
            result[cid]=max(result.get(cid,0),min(1.0,hits/len(row['anchors'])))
    return result

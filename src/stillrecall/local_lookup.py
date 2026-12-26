"""Local navigation IDs only. These rows are NEVER evidence or permission.

Keep the original full control/admission pool. Bound expensive quotation
projection, not conflict checks, identity, or the evidence behind a candidate.
No provider, persistent permission cache, or new embedding is used here.
"""
import json
import math
from . import workflow, read_phase
from .retrieval import _tokens, _vector, _slot, _slot_value, _time

CLAIM_LIMIT = 128
SOURCE_LIMIT = 192
RECENT_SOURCES = 48


def _cosine(vector, other):
    try:
        direction = _vector(other)
        return sum(a*b for a,b in zip(vector,direction)) if len(vector)==len(direction) else 0
    except (ValueError, TypeError):
        return 0


_STORED_COSINE = _cosine


def _interleave(lanes, limit):
    result=[];seen=set()
    for offset in range(max(map(len,lanes),default=0)):
        for lane in lanes:
            if offset<len(lane) and lane[offset] not in seen:
                seen.add(lane[offset]);result.append(lane[offset])
                if len(result)>=limit:return result
    return result


def source_ids(store,scope,query,*,vector=None,model_id=None,exclude=()):
    """Recent originals have their own lane, even after successful no-card intake."""
    terms=_tokens(query);exclude=set(exclude);rows=[]
    from .navigation_inputs import lanes
    prepared=(lanes(store,scope,terms,exclude,recent_limit=RECENT_SOURCES,
                   need_order=vector is not None and bool(model_id))
              if model_id is None or type(model_id) is str else None)
    if prepared is not None:
        latest,lexical,order=prepared
        semantic=_source_semantic(store,scope,vector,model_id,order,limit=SOURCE_LIMIT)
        return _interleave([latest,lexical,semantic],SOURCE_LIMIT),set(latest)
    # Read only navigation fields, not the large delivery/exposure receipts.
    query="""SELECT id,json_extract(data,'$.text') AS text,
            json_extract(data,'$.id') AS canonical_id,json_extract(data,'$.scope_id') AS canonical_scope,
            json_extract(data,'$.occurred_at') AS occurred_at FROM sources
            WHERE scope_id=? ORDER BY rowid DESC"""
    # Exact SQLite expressions, including duplicate-key and NULL semantics.
    # ORDER BY still restores the original rowid order before stable time sort.
    from .store import _indexed_rows
    for row in _indexed_rows(store._db,query,(scope,),'sources','sources_navigation_inputs'):
        if row['id']!=row['canonical_id'] or row['canonical_scope']!=scope:return None,set()
        if row['id'] not in exclude and isinstance(row['text'],str):rows.append(dict(row))
    # A later import must not displace genuinely recent conversation.
    try:rows.sort(key=lambda r:_time(r['occurred_at']),reverse=True)
    except (ValueError,TypeError):return None,set()
    latest=[r['id'] for r in rows[:RECENT_SOURCES]]
    order={r['id']:i for i,r in enumerate(rows)}
    lexical=[(len(terms&_tokens(r['text'])),r['id']) for r in rows]
    lexical=[sid for score,sid in sorted(lexical,key=lambda x:(-x[0],order[x[1]])) if score]
    semantic=_source_semantic(store,scope,vector,model_id,order,limit=SOURCE_LIMIT)
    return _interleave([latest,lexical,semantic],SOURCE_LIMIT),set(latest)


def _source_semantic(store,scope,vector,model_id,order,*,limit=None):
    """Full order unless the caller only consumes the first limit distinct IDs."""
    vectors=[]
    if vector is not None and model_id:
        direction=_vector(vector)
        # Only SOURCE_LIMIT handles can leave this module. The complete scan
        # below stays the reference path for dirty or unusual stored input.
        if limit is not None:
            from .vector_inputs import nearest
            ranked=nearest(store,scope,direction,model_id,order,limit)
            if ranked is not None:return ranked
        for r in workflow.records(store,scope,'source_embedding'):
            sid=r.get('source_id')
            if r.get('model_id')==model_id and sid in order:
                score=_cosine(direction,r.get('vector'))
                if score>0:vectors.append((score,sid))
    return [sid for _,sid in sorted(vectors,key=lambda x:(-x[0],order[x[1]]))]


@read_phase.input_memo
def _claim_catalogue(store,scope):
    from .selection_inputs import listed_claims
    records=listed_claims(store,scope);terms={};counts={}
    for c in records:
        if c.get('status')=='deleted':continue
        words=_tokens(c['assertion']+' '+json.dumps(c['payload'],ensure_ascii=False))
        terms[c['id']]=words
        for word in words:counts[word]=counts.get(word,0)+1
    return records,terms,counts


def claim_ids(store,scope,query,*,vector=None,model_id=None,entity_ids=()):
    # A SQL row with another JSON identity may alias dependency/conflict memo
    # entries. Do not let the navigation dictionary decide that case.
    if not store._claim_source_inputs(scope)[1]:return None
    catalogue_token=_graph_token(store) if read_phase.active() else None
    records,words,counts=_claim_catalogue(store,scope);by_id={c['id']:c for c in records}
    # Small stores keep the old recall coverage, but still use the same checks.
    if len(records)<=CLAIM_LIMIT:return set(by_id)
    terms=_tokens(query);people=set(entity_ids);lexical=[];persons=[];semantic=[]
    from .retrieval import _claim_entities
    for c in records:
        if c.get('status')=='deleted':continue
        score=sum(math.log1p(len(records)/counts[t]) for t in terms&words[c['id']])
        if score:lexical.append((score,c['id']))
        if people&_claim_entities(c):persons.append(c['id'])
    if vector is not None and model_id:
        direction=_vector(vector)
        for row in store._db.execute('SELECT claim_id,vector FROM embeddings WHERE scope_id=? AND model_id=?',(scope,model_id)):
            score=_cosine(direction,json.loads(row['vector']))
            if score>0 and row['claim_id'] in by_id:semantic.append((score,row['claim_id']))
    chosen=_interleave([[cid for _,cid in sorted(lexical,key=lambda x:(-x[0],x[1]))],
        sorted(persons),[cid for _,cid in sorted(semantic,key=lambda x:(-x[0],x[1]))]],CLAIM_LIMIT)
    return closure(store,scope,records,chosen,_catalogue_token=catalogue_token)


def _graph_token(store):
    from .eligibility_cache import _version
    return id(read_phase._phase.get()),_version(store),read_phase.epoch()


@read_phase.input_memo
def _catalogue_graph(store,scope,expected_record_id):
    records=_claim_catalogue(store,scope)[0]
    if id(records)!=expected_record_id:return None
    return _build_graph(store,scope,records)


def _build_graph(store,scope,records):
    by_id={c['id']:c for c in records};sources={};slots={};edges={cid:set() for cid in by_id}
    def ids(value):
        if isinstance(value,str):return {value} if value in by_id else set()
        if isinstance(value,dict):return set(value)&by_id.keys() | (set().union(*(ids(v) for v in value.values())) if value else set())
        if isinstance(value,(list,tuple)):return set().union(*(ids(v) for v in value)) if value else set()
        return set()
    for c in records:
        cid=c['id'];edges[cid].update(ids(c))
        for ref in c.get('source_refs',[]):sources.setdefault(ref['source_id'],set()).add(cid)
        slot=_slot(c) if c.get('status')!='deleted' else None
        if slot:
            key=(slot[0],slot[-2],slot[-1])
            slots.setdefault(key,set()).add(cid)
    proof_groups=[]
    for kind in ('reason_link','qualifier_review','qualifier_guard'):
        for row in workflow.records(store,scope,kind):
            linked=ids(row)
            proof_sources=set(row.get('source_versions',{}))
            proof_sources.update(r['source_id'] for r in row.get('source_refs',[]))
            for sid in proof_sources:linked.update(sources.get(sid,()))
            proof_groups.append(linked)
    # Fully reviewed set-valued relations cannot conflict. Their unrelated
    # members need not all become quotation candidates just because of a slot.
    conflict_slots=[group for key,group in slots.items()
        if len({_slot_value(by_id[cid]) for cid in group})>1 and not
        (key[0]=='fact' and all(by_id[cid]['payload'].get('cardinality')=='multiple' for cid in group))]
    groups=[*sources.values(),*conflict_slots,*proof_groups];membership={cid:[] for cid in by_id}
    for index,group in enumerate(groups):
        for cid in group:membership[cid].append(index)
    return by_id,edges,groups,membership


def closure(store,scope,records,chosen,*,_catalogue_token=None):
    """Unbounded evidence closure; the navigation cap never truncates proof.

    Full eligibility and control tables remain authoritative. Broad slot keys
    deliberately include other identities so person equivalence cannot hide a
    contrary peer. Shared-source and linked proofs are expanded to a fixed point.
    """
    graph=None
    from .stored_inputs import native_decoders
    if (_catalogue_token is not None and read_phase.active() and native_decoders()
            and workflow.records is workflow._STORED_RECORDS and _catalogue_token==_graph_token(store)):
        graph=_catalogue_graph(store,scope,id(records))
        if _catalogue_token!=_graph_token(store):graph=None
    by_id,edges,groups,membership=graph if graph is not None else _build_graph(store,scope,records)
    expanded=set()
    reached=set(chosen)&by_id.keys();todo=list(reached)
    while todo:
        cid=todo.pop();added=set(edges[cid])
        for index in membership[cid]:
            if index not in expanded:expanded.add(index);added.update(groups[index])
        added-=reached
        reached.update(added);todo.extend(added)
    return reached

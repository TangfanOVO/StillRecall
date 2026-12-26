"""Revision-bound person pages, projected from the canonical evidence pool.

This is a local management view, not a second biography or generation evidence.
Concrete statements still require read(), then the ordinary delivery checks.
"""
from copy import deepcopy
from hashlib import sha256
import json

from .store import ScopeError, ValidationError, RevisionConflict, _dump
from .retrieval import _claim_entities, build_conflict_groups

SECTIONS = ('user_attitudes', 'ai_expressed_attitudes', 'other_attitudes',
            'facts', 'commitments', 'events')


def _aliases(store, scope, entity_id):
    from .identity import eligible_aliases
    from . import introductions, source_views
    rows = [a for a in eligible_aliases(store, scope) if a['entity_id'] == entity_id and a['confirmed']]
    visible, pending = [], 0
    restricted = introductions._restricted(store, scope)
    for row in rows:
        if not row.get('mention_id') and not row.get('identity_revision_id'):
            # A legacy mapping has no reviewed source range. Do not invent one
            # from its alias string; require its full source to remain readable.
            source = store.get_source(scope, row['source_id'])
            if not source_views.for_source(source, restricted_claims=restricted)['complete']:
                pending += 1
                continue
        visible.append(row)
    return visible, pending


def _section(store, scope, claim, user_id, companion_id):
    if claim['kind'] == 'stance':
        holder = claim['payload']['holder_id']
        role = 'user' if holder == user_id else 'assistant' if holder == companion_id else None
        direct = role and claim['basis'] == 'direct' and all(
            (s := store.get_source(scope, r['source_id']))['role'] == role
            and s['speaker_id'] == holder for r in claim['source_refs'])
        if direct:
            return 'user_attitudes' if role == 'user' else 'ai_expressed_attitudes'
        return 'other_attitudes'
    return {'fact': 'facts', 'commitment': 'commitments', 'event': 'events'}[claim['kind']]


def _digest(value):return sha256(_dump(value).encode()).hexdigest()


def _pool(store, scope, entity_id):
    from . import person_links,person_splits,identity_lifecycle
    entities={e['id']:e for e in store.list_entities(scope)}
    person=entities.get(entity_id);partition=None
    if person is None:
        if entity_id not in person_splits.heads(store,scope):
            raise ScopeError('Person unavailable in the current identity view')
        progress=person_splits.progress(store,scope,entity_id)
        # A retired mixed ID is a management status, never a resurrected person.
        person=dict(id=entity_id,name=None,kind='person',origin='retired_identity')
        partition={k:deepcopy(v) for k,v in progress.items() if not isinstance(v,list)}
        partition['counts']={k:len(v) for k,v in progress.items() if isinstance(v,list)}
    graph,bad=person_links.graph(store,scope)
    graph={rid:r for rid,r in graph.items() if {r['left_id'],r['right_id']}<=entities.keys()}
    members=person_links.expand(graph,{entity_id}) & entities.keys() if partition is None else set()
    links={rid:r for rid,r in graph.items() if r['left_id'] in members and r['right_id'] in members}
    _,blocked=person_links.view(store,scope,{entity_id})
    aliases=[];pending=0
    for eid in sorted(members):
        rows,count=_aliases(store,scope,eid);pending+=count
        for row in rows:
            item=deepcopy(row);item['id']='profile-alias:'+_digest(row)
            item.update(original_entity_id=eid,person_link_versions=person_links.receipts({rid:links[rid] for rid in person_links.path(links,entity_id,eid)}))
            aliases.append(item)
    aliases.sort(key=lambda r:(r['original_entity_id'],r['alias'],r['id']))
    current=store.eligible_claims(scope,proactive=True)
    quiet=store.eligible_claims(scope,proactive=False)
    pool={c['id']:c for c in current if members & _claim_entities(c)}
    conflicts=build_conflict_groups(quiet,set(pool),person_equivalence=person_links.representatives(graph))
    names=identity_lifecycle.view_bindings(store,scope,[entities[eid] for eid in sorted(members)])
    view=dict(members=sorted(members),entities={eid:entities[eid] for eid in members},links=links,
        name_bindings=names,aliases=aliases,pending_aliases=pending,partition=partition,
        blocked_people=sorted(set(blocked)|({entity_id}&bad)))
    # Qualification can change by time without a write/revision increment.
    stamp=_digest([person,current,quiet,view,person_links.receipts(graph)])
    return person,pool,{cid for g in conflicts for cid in g['peer_claim_ids']},stamp,view


def _projection(view,entity_id,original_ids):
    from . import person_links
    matched=sorted(set(original_ids)&set(view['members']));routes={}
    for eid in matched:
        route=person_links.path(view['links'],entity_id,eid)
        if route is None:raise RevisionConflict('Person view no longer connects this record')
        routes[eid]=person_links.receipts({rid:view['links'][rid] for rid in route})
    return dict(requested_entity_id=entity_id,original_entity_ids=matched,paths=routes,
        interpretation='management_projection_not_role_rewrite')


def _notes(store,scope,view,user_id,companion_id):
    from . import workflow,reflections,note_importance,note_memory
    rows=[]
    for row in workflow.records(store,scope,'reflection'):
        if (row.get('user_id')==user_id and row.get('author_id')==companion_id and row.get('about_id') in view['members']
                and reflections.available(store,scope,row)):
            rows.append(note_importance.project(store,scope,row))
    rows.sort(key=lambda r:(note_memory.level(r)=='L3' or r.get('protection_pending',False),r['written_at'],r['id']),reverse=True)
    return [reflections.view(r) for r in rows]


def _validate(entity_id,user_id,companion_id,limit,char_budget):
    if (not isinstance(entity_id,str) or not entity_id or not isinstance(user_id,str) or not user_id
            or not isinstance(companion_id,str) or not companion_id or user_id==companion_id
            or type(limit) is not int or not 1<=limit<=64
            or type(char_budget) is not int or not 1000<=char_budget<=36000):
        raise ValidationError('Invalid person page request')


def _offset(store,scope,cursor,key,stamp):
    if cursor is None:return 0
    try:value=json.loads(cursor)
    except (TypeError,ValueError):raise ValidationError('Invalid person page cursor') from None
    if (not isinstance(value,dict) or set(value)!={'key','revision','offset','eligibility'} or value['key']!=key
            or type(value['offset']) is not int or value['offset']<0):raise ValidationError('Person page cursor belongs to another view')
    store.assert_revision(scope,value['revision'])
    if value['eligibility']!=stamp:raise RevisionConflict('Person page eligibility changed')
    return value['offset']


def _slice(rows,offset,limit,budget,*,key,revision,stamp):
    if offset>len(rows):raise ValidationError('Person page cursor exceeds its view')
    items=[];used=0;index=offset
    while index<len(rows) and len(items)<limit:
        row=deepcopy(rows[index]);amount=len(_dump(row))
        if amount>budget:
            row={k:row[k] for k in ('id','section','kind') if k in row}
            row['status']='budget_not_expanded';amount=len(_dump(row))
        if used+amount>budget:break
        items.append(row);used+=amount;index+=1
    return dict(items=items,used_chars=used,next_cursor=_dump(dict(key=key,revision=revision,offset=index,eligibility=stamp)) if index<len(rows) else None,
        coverage=dict(available_count=len(rows),returned_count=len(items),provided_count=sum(r.get('status')!='budget_not_expanded' for r in items),
            later_pages_unread=index<len(rows),unexpanded_ids=[r['id'] for r in items if r.get('status')=='budget_not_expanded']))


def _detail_rows(view,entity_id,kind,notes):
    if kind=='aliases':return deepcopy(view['aliases'])
    if kind=='ai_understanding':
        return [dict(row,person_view=_projection(view,entity_id,[row['about_id']])) for row in notes]
    return [dict(identity={k:view['entities'][eid][k] for k in ('id','name','kind','origin')},id=eid,
        name_view_binding=deepcopy(view['name_bindings'].get(eid)),person_view=_projection(view,entity_id,[eid])) for eid in view['members']]


def details(store,scope,entity_id,*,user_id,companion_id,kind,cursor=None,limit=20,char_budget=24000):
    """Independent pagination for every eligible note, alias or identity member."""
    if kind not in ('ai_understanding','aliases','identities'):raise ValidationError('Unknown profile detail kind')
    _validate(entity_id,user_id,companion_id,limit,char_budget)
    with store._lock:
        revision=store.revision(scope);_,_,_,base,view=_pool(store,scope,entity_id)
        notes=_notes(store,scope,view,user_id,companion_id) if kind=='ai_understanding' else []
        rows=_detail_rows(view,entity_id,kind,notes);stamp=_digest([base,rows]);key=[scope,entity_id,kind,user_id,companion_id]
        offset=_offset(store,scope,cursor,key,stamp)
        result=_slice(rows,offset,limit,char_budget,key=key,revision=revision,stamp=stamp)
        result.update(scope_id=scope,entity_id=entity_id,revision=revision,kind=kind,view_token=base,
            interpretation='management_not_generation_permission')
        store.assert_revision(scope,revision)
        _,_,_,after,new_view=_pool(store,scope,entity_id)
        new_notes=_notes(store,scope,new_view,user_id,companion_id) if kind=='ai_understanding' else []
        if _digest([after,_detail_rows(new_view,entity_id,kind,new_notes)])!=stamp:raise RevisionConflict('Person detail eligibility changed while reading')
        return result


def page(store, scope, entity_id, *, user_id, companion_id, section=None,
         cursor=None, limit=20, char_budget=24000):
    """Current admitted management view; a joined ID never changes an old role."""
    _validate(entity_id,user_id,companion_id,limit,char_budget)
    if section is not None and section not in SECTIONS:raise ValidationError('Invalid person page section')
    from . import delivery
    with store._lock:
        revision=store.revision(scope)
        person,pool,conflicts,base,view=_pool(store,scope,entity_id)
        notes=_notes(store,scope,view,user_id,companion_id)
        stamp=_digest([base,notes]);key=[scope,entity_id,section,user_id,companion_id]
        offset=_offset(store,scope,cursor,key,stamp)
        sections={cid:_section(store,scope,c,user_id,companion_id) for cid,c in pool.items()}
        ids=sorted((cid for cid in pool if section is None or sections[cid]==section),key=lambda cid:(SECTIONS.index(sections[cid]),cid))
        # Expand only this page's candidate rows; no whole-library source dump.
        rows=[]
        if offset>len(ids):raise ValidationError('Person page cursor exceeds its view')
        for cid in ids[offset:offset+limit]:
            row=dict(id=cid,section=sections[cid],kind=pool[cid]['kind'],person_view=_projection(view,entity_id,_claim_entities(pool[cid])))
            if cid in conflicts:row['status']='evidence_pending'
            else:
                try:package=delivery.evidence(store,scope,pool[cid],revision,blocked_reason_ids=conflicts)
                except RevisionConflict:raise
                except ValidationError:row['status']='evidence_unavailable'
                else:
                    safe=package['claim']
                    row.update(status='index_only' if safe['kind']=='event' else 'provided',fields=deepcopy(safe['payload']),basis=safe['basis'],domain=safe['domain'],
                        expression_only=package['expression_only'],aspect_withheld=bool(safe.get('aspect_withheld')),
                        quotation_withheld=package['quotation_withheld'],source_versions=deepcopy(package['source_versions']))
                    if safe['kind']!='event':row['source_context']=deepcopy(package['sources'])
                    row.update({k:safe[k] for k in ('valid_from','valid_until','observed_at','onset_known') if k in safe})
            rows.append(row)
        aliases=view['aliases'];reserved=min(char_budget//4,5000) if notes else 0
        reserved+=min(char_budget//8,2000) if aliases else 0
        chunk=_slice(rows,0,limit,char_budget-reserved,key=key,revision=revision,stamp=stamp)
        end=offset+len(chunk['items']);remaining=char_budget-chunk['used_chars']
        alias_rows=_detail_rows(view,entity_id,'aliases',notes);note_rows=_detail_rows(view,entity_id,'ai_understanding',notes)
        alias_preview=_slice(alias_rows,0,32,remaining//2 if notes else remaining,key=[scope,entity_id,'aliases',user_id,companion_id],revision=revision,stamp=_digest([base,alias_rows]))
        remaining-=alias_preview['used_chars']
        note_preview=_slice(note_rows,0,6,remaining,key=[scope,entity_id,'ai_understanding',user_id,companion_id],revision=revision,stamp=_digest([base,note_rows]))
        result=dict(scope_id=scope,entity_id=entity_id,revision=revision,view_token=base,
            identity={k:person[k] for k in ('id','name','kind','origin')},
            identity_view=dict(status='partition_status_only' if view['partition'] else 'linked' if len(view['members'])>1 else 'single',
                member_count=len(view['members']),member_ids=view['members'][:16],members_complete=len(view['members'])<=16,
                details_kind='identities',blocked_person_ids=view['blocked_people'][:16],blocked_people_complete=len(view['blocked_people'])<=16,partition=deepcopy(view['partition'])),
            name_view_bindings={entity_id:view['name_bindings'][entity_id]} if entity_id in view['name_bindings'] else {},
            aliases=alias_preview['items'],alias_next_cursor=alias_preview['next_cursor'],items=chunk['items'],
            section_counts={s:sum(v==s for v in sections.values()) for s in SECTIONS},
            ai_understanding=dict(status='available',items=note_preview['items'],next_cursor=note_preview['next_cursor'],
                coverage=dict(note_preview['coverage'],limited=bool(note_preview['next_cursor']) or bool(note_preview['coverage']['unexpanded_ids'])),interpretation='ai_view_not_user_fact'),
            coverage=dict(available_count=len(ids),returned_count=len(chunk['items']),later_pages_unread=end<len(ids),
                unexpanded_ids=[r['id'] for r in chunk['items'] if r['status'] not in ('provided','index_only')],
                alias_window_complete=alias_preview['next_cursor'] is None and not alias_preview['coverage']['unexpanded_ids'],
                aliases_pending_scope_review=view['pending_aliases'],eligible_pool_only=True,
                material_chars=char_budget-remaining+note_preview['used_chars'],material_char_budget=char_budget,
                detail_unexpanded_ids=alias_preview['coverage']['unexpanded_ids']+note_preview['coverage']['unexpanded_ids']),
            interpretation='management_not_generation_permission',
            next_cursor=_dump(dict(key=key,revision=revision,offset=end,eligibility=stamp)) if end<len(ids) else None)
        store.assert_revision(scope,revision)
        _,_,_,after,new_view=_pool(store,scope,entity_id)
        if _digest([after,_notes(store,scope,new_view,user_id,companion_id)])!=stamp:raise RevisionConflict('Person page eligibility changed while reading')
        return result


def read(store, scope, entity_id, claim_id, *, expected_revision, view_token=None):
    """Recheck one exact claim and its current identity path; never rename roles."""
    from .delivery import evidence
    with store._lock:
        store.assert_revision(scope,expected_revision)
        _,pool,conflicts,stamp,view=_pool(store,scope,entity_id)
        if view_token is not None and view_token!=stamp:raise RevisionConflict('Person page eligibility changed')
        if claim_id not in pool or claim_id in conflicts:raise ValidationError('Person evidence unavailable')
        if entity_id not in _claim_entities(pool[claim_id]) and view_token is None:raise ValidationError('Cross-ID evidence needs the current person view token')
        result=evidence(store,scope,pool[claim_id],expected_revision,blocked_reason_ids=conflicts)
        result['person_view']=_projection(view,entity_id,_claim_entities(pool[claim_id]))
        if _pool(store,scope,entity_id)[3]!=stamp:raise RevisionConflict('Person read eligibility changed')
        return result

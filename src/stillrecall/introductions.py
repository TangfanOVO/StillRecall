"""Source-bound names and local mentions, not a name-equality person merger.

The foreground proposes meaning in its existing call. Host checks bind literal
spans and provenance; these checks cannot certify arbitrary language semantics.
Raw learned entities keep only opaque IDs, so erasing a name source removes the
name itself, rather than merely hiding a copied canonical name.
"""
from .read_phase import memo as _phase_memo

import json
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from datetime import datetime,timezone
import re
import unicodedata

from . import workflow,source_views
from .recall_intent import _unquoted
from .store import ValidationError,RevisionConflict,_dump,_instant
from .identity import _normal

_PRONOUNS={'她','他','它','那位','那个人','这个人','she','he','they','it'}
_ENTITY_FIELDS={'subject_id','actor_id','patient_id','reporter_id','holder_id','target_id','promiser_id','recipient_id'}


def view_name_spans(source,forms):
    """Names in safe excerpts retain offsets in the immutable original."""
    from .source_views import _parts
    return [(offset+a,offset+b,name) for offset,_,text in _parts(source)
            for a,b,name in _name_spans(text,forms)]


def _name_spans(text,forms,*,include_quoted=False):
    """Full names win, using retrieval's word boundaries and original offsets."""
    from .retrieval import _mention_spans
    normalized=[];positions=[];clusters=[]
    for i,char in enumerate(text if include_quoted else _unquoted(text)):
        if clusters and unicodedata.combining(char):
            a,_,value=clusters[-1];clusters[-1]=(a,i+1,value+char)
        else:clusters.append((i,i+1,char))
    for a,b,value in clusters:
        part=unicodedata.normalize('NFKC',value).casefold()
        normalized.append(part);positions.extend([(a,b)]*len(part))
    plain=''.join(normalized);occurrences=[]
    for form in forms:
        for a,b in _mention_spans(plain,form):
            start,end=positions[a][0],positions[b-1][1]
            if _normal(text[start:end])==form:occurrences.append((start,end,form))
    return sorted(set((a,b,f) for a,b,f in occurrences if not any(
        x<=a and b<=y and y-x>b-a for x,y,_ in occurrences)))


def _name_forms(store,scope,known,prior,*,as_of=None):
    from .identity import eligible_aliases
    from .identity_lifecycle import alias_allowed
    forms={}
    # Hidden names only veto ambiguity here; this does not grant their content.
    for e in known+store.list_entities(scope,include_quiet=True):
        if not e.get('name_withheld'):forms.setdefault(_normal(e['name']),set()).add(e['id'])
    from .person_splits import blocked
    ambiguous=blocked(store,scope)
    for e in store.list_entities(scope,raw=True):
        if e['id'] not in ambiguous and e['origin']=='curated' and alias_allowed(store,scope,e['name'],e['id'],at=as_of):
            forms.setdefault(_normal(e['name']),set()).add(e['id'])
    for r in prior:
        if r.get('mode') in {'new','existing'} and alias_allowed(store,scope,r['name'],r['entity_id'],at=as_of):
            forms.setdefault(_normal(r['name']),set()).add(r['entity_id'])
    for alias in eligible_aliases(store,scope,include_quiet=True,as_of=as_of):
        forms.setdefault(_normal(alias['alias']),set()).add(alias['entity_id'])
    return forms


def alias_revision_ids(store,scope,record):
    """Dependencies follow already-bound antecedents, including local pronouns."""
    result=set();seen=set();row=record
    while row:
        if row['id'] in seen:raise ValidationError('Cyclic identity dependency')
        seen.add(row['id'])
        result.update(r['identity_revision_id'] for r in row.get('alias_bindings',[]) if r.get('identity_revision_id'))
        parent=row.get('antecedent')
        if not parent:break
        row=workflow.read(store,scope,parent['id'])
        if not row or row.get('status')!='bound' or row['version']!=parent['version']:
            raise RevisionConflict('Alias ancestor changed')
    return result


def _same_binding(previous,record):
    stable=('scope_id','status','mode','entity_id','name','source_id','source_version','start','end','antecedent','alias_bindings','reference_kind')
    return all(previous.get(k)==record.get(k) for k in stable) and previous.get('entity_kind','person')==record.get('entity_kind','person')


def records(store,scope):return workflow.records(store,scope,'identity_mention')


@_phase_memo
def _restricted(store,scope,*,include_quiet=False):
    # Do not call eligible_claims here: it checks these identity bindings too.
    now=datetime.now(timezone.utc)
    return [c for c in store.list_claims(scope) if restricted_at(c,now,include_quiet=include_quiet)]


def restricted_at(c,now,*,include_quiet=False):
    """The shared structural rule; callers supply the current time boundary."""
    return bool((c.get('no_proactive') and not include_quiet) or c.get('archived')
            or (c.get('domain') and c['domain']!='reality') or c.get('status') in {'retracted','superseded','needs_review'}
            or (c.get('valid_from') and _instant(c['valid_from'])>now)
            or any(c.get(k) and _instant(c[k])<=now for k in ('expires_at','valid_until','current_superseded_at','historical_uncertain_after')))


def identity_restricted(store,scope,*,include_quiet=False,source_ids=None):
    """Keep a separate reviewed name proof when its event leaves current state.

    Only identity inspection uses this projection. The retired fact's original
    sources remain restricted; ordinary recall still sees the full restriction.
    """
    from . import claim_lineage
    result=[]
    rows=(_restricted(store,scope,include_quiet=include_quiet) if source_ids is None else
          [c for c in store._claims_for_sources(scope,source_ids) if restricted_at(c,datetime.now(timezone.utc),include_quiet=include_quiet)])
    for c in rows:
        a=workflow.read(store,scope,c['person_assignment_id']) if c.get('person_assignment_id') else None
        if (a and a.get('status')=='reviewed' and a.get('replacement_id')==c['id']
            and (c.get('status')=='retracted' or c.get('status')=='superseded' and claim_lineage.true_change_parent(store,scope,c['id']))
            and not c.get('retraction') and not c.get('archived') and not c.get('no_proactive') and not c.get('expires_at')
            and c.get('domain')=='reality' and c.get('person_split_original_refs')):
            c={**c,'source_refs':deepcopy(c['person_split_original_refs'])}
        result.append(c)
    return result


def _fact_only_restriction(claim,*,include_quiet=False):
    """Retiring a proposition does not retract an established name registration.

    Privacy and non-reality remain identity barriers. This predicate is used
    only for existing registrations, never admission or quotation permission.
    """
    now=datetime.now(timezone.utc)
    policy_only=(claim.get('historical_default_quiet') is True or
        bool(claim.get('attention_policy_ids')) and not claim.get('attention_base_no_proactive',False)) and not claim.get('attention_identity_policy_ids')
    if (claim.get('domain')!='reality' or claim.get('archived') or claim.get('no_proactive') and not include_quiet and not policy_only
        or claim.get('valid_from') and _instant(claim['valid_from'])>now):return False
    return policy_only or claim.get('status') in {'retracted','superseded','needs_review'} or any(
        claim.get(k) and _instant(claim[k])<=now for k in
        ('expires_at','valid_until','current_superseded_at','historical_uncertain_after'))


def _attention_only(claim,held=()):
    return bool(claim.get('no_proactive') and (claim.get('historical_default_quiet') is True or
        claim.get('attention_policy_ids') and not claim.get('attention_base_no_proactive')) and not claim.get('attention_identity_policy_ids')
        and claim.get('status')=='published' and claim.get('domain')=='reality'
        and claim.get('id') not in held and not claim.get('temporal_heads') and not claim.get('reason_gaps')
        and not claim.get('archived') and not any(claim.get(k) for k in
            ('valid_from','expires_at','valid_until','current_superseded_at','historical_uncertain_after')))


def _identity_attention_source(source):
    result=deepcopy(source)
    for guard in result.get('retired_restrictions',[]):
        if guard.get('kind')=='attention_policy' and not guard.get('identity_hidden'):
            guard['no_proactive']=False
    return result


from .eligibility_cache import control_memo as _control_memo


@_control_memo(guard_fallback=True)
def _ordinary_live(store,scope,include_quiet,only_ids,int_limit):
    return _live_uncached(store,scope,include_quiet=include_quiet,only_ids=only_ids)


def live(store,scope,*,temporary=(),include_quiet=False,only_ids=None):
    from . import assistant_intake,provenance,selection_inputs,read_phase
    from .store import MemoryStore,_DEFAULT_CAUSAL_QUERY_READERS,_DEFAULT_PURE_INPUT_READERS
    from .stored_inputs import native_decoders,native_json_methods
    state=assistant_intake._checking.get()
    # The original call sites still check current version, time and context.
    # An empty shared selection is ordinary; traversing a source is not.
    if (type(store) is MemoryStore and read_phase.active() and selection_inputs._enabled.get()
            and type(temporary) in (tuple,list) and not temporary
            and type(include_quiet) is bool and type(scope) is str and not store._db.in_transaction
            and (state is None or state.get('shared') is True and not state.get('visiting'))
            and not provenance._projecting_state.get() and assistant_intake._ordinary_context(store,scope)
            and workflow.read is workflow._STORED_READ and workflow.records is workflow._STORED_RECORDS
            and native_decoders() and native_json_methods()
            and all(getattr(type(store),name) is fn and name not in store.__dict__
                    for defaults in (_DEFAULT_CAUSAL_QUERY_READERS,_DEFAULT_PURE_INPUT_READERS)
                    for name,fn in defaults.items())
            and (only_ids is None or (type(only_ids) in (tuple,list)
                or type(only_ids) in (set,frozenset) and len(only_ids)<=1)
                and all(type(mid) is str for mid in only_ids))):
        import sys
        return _ordinary_live(store,scope,include_quiet,tuple(only_ids) if only_ids is not None else None,
                              sys.get_int_max_str_digits())
    return _live_uncached(store,scope,temporary=temporary,include_quiet=include_quiet,only_ids=only_ids)


def _live_uncached(store,scope,*,temporary=(),include_quiet=False,only_ids=None):
    """Current name/mention view; reads never mutate or revive a withdrawn row."""
    if only_ids is None:
        rows=records(store,scope)+list(temporary)
    else:
        # Proof checks need their own antecedent closure, not a recursive walk
        # through every unrelated derived assignment in the library.
        local={r['id']:r for r in temporary};by_id={};selected=set(only_ids);todo=list(selected)
        while todo:
            mid=todo.pop();row=local.get(mid)
            if row is None:
                stored=store._db.execute("SELECT data FROM workflow_records WHERE scope_id=? AND id=? AND kind='identity_mention'",(scope,mid)).fetchone()
                row=json.loads(stored[0]) if stored else None
            if not row or row.get("kind")!="identity_mention":continue
            by_id[mid]=row
            try:
                parent=row.get('antecedent',{}).get('id')
                if parent is not None and type(parent) is not str:raise TypeError('noncanonical identity parent')
            except (AttributeError,TypeError):
                # The full reader can exclude an inactive row before touching
                # its malformed parent. Preserve that original check order.
                return live(store,scope,temporary=temporary,include_quiet=include_quiet)
            if parent and parent not in selected:selected.add(parent);todo.append(parent)
        rows=list(by_id.values())
    if not rows:return {}
    from . import person_splits
    ambiguous=person_splits.blocked(store,scope)
    result={};pending=[];restricted=identity_restricted(store,scope,include_quiet=include_quiet,source_ids={r['source_id'] for r in rows if r.get('source_id')})
    held=store._expand_held_claim_ids(scope,{cid for cid,_ in workflow.holds(store,scope)})
    source_inputs_ready=False;source_inputs=None
    for r in rows:
        if r.get('status')!='bound' or r.get('scope_id')!=scope:continue
        if r['entity_id'] in ambiguous:continue
        if r.get('person_assignment_id') and not person_splits.assignment_live(store,scope,r['person_assignment_id'],include_quiet=include_quiet):continue
        if r.get('ephemeral'):source=r.get('_source')
        else:
            from .selection_inputs import reader_inputs,read_source
            if not source_inputs_ready:
                source_inputs=reader_inputs(store,scope,source_ids=(row.get('source_id') for row in rows));source_inputs_ready=True
            source=read_source(store,scope,r['source_id'],source_inputs,_borrow=True)
        if r.get('ephemeral'):
            from .ephemeral import source_override, current_source
            source=source_override(store,scope,r['source_id']) or current_source(store,scope,r['source_id']) or source
        if (not source or source.get('status')!='active' or source.get('version')!=r['source_version']
                or source.get('domain')!='reality'):continue
        if source.get('role')!='user':
            from .assistant_intake import reference_supported,checking
            if (source.get('role')!='assistant' or r.get('binding_origin')!='assistant_reference'
                    or r.get('mode')!='reference' or source.get('speaker_id')!=r.get('companion_id')
                    or checking(store,scope,[source['id']]) or not reference_supported(store,scope,source)):continue
        from .raw_corrections import overlaps
        if overlaps(source, {'start':r['start'],'end':r['end']}):continue
        if source['text'][r['start']:r['end']]!=r['name']:continue
        if not aliases_live(store,scope,r.get('alias_bindings',[])):continue
        row_restricted=restricted
        if r.get('person_assignment_id'):
            # assignment_live has already required a host-proved true change
            # for a superseded replacement. Its old role can remain an identity
            # antecedent; this does not publish that past fact as current.
            row_restricted=[c for c in restricted if not (c.get('person_assignment_id')==r['person_assignment_id']
                and c.get('status')=='superseded' and not c.get('archived') and not c.get('no_proactive')
                and not c.get('expires_at') and c.get('domain')=='reality')]
        projected=source_views.for_claim({'identity_reassignment_ancestors':r.get('identity_reassignment_ancestors',[]),
            'source_refs':[{'source_id':r['source_id'],'quote':r['quote'],
            'start':r['quote_start'],'end':r['quote_start']+len(r['quote'])}]},
            {source['id']:source},restricted_claims=row_restricted)
        registration_only=False
        if not projected['complete'] and r['mode'] in {'new','existing'} and not r.get('antecedent'):
            from .source_retention import registration_source
            registration=source_views.for_claim({'source_refs':[{'source_id':r['source_id'],'quote':r['quote'],
                'start':r['quote_start'],'end':r['quote_start']+len(r['quote'])}]},
                {source['id']:registration_source(source,include_quiet=include_quiet)},
                restricted_claims=[c for c in row_restricted if not _fact_only_restriction(c,include_quiet=include_quiet)])
            registration_only=registration['complete']
        if not projected['complete'] and not registration_only and r['mode']=='reference' and r.get('antecedent'):
            identity_view=source_views.for_claim({'source_refs':[dict(source_id=r['source_id'],quote=r['quote'],
                start=r['quote_start'],end=r['quote_start']+len(r['quote']))]},
                {source['id']:_identity_attention_source(source)},
                restricted_claims=[c for c in row_restricted if not _attention_only(c,held)])
            registration_only=identity_view['complete']
        from .identity_scope import receipt
        scope_receipt=receipt(store,scope,r,row_restricted,require_approval=not (projected['complete'] or registration_only))
        if not projected['complete'] and not registration_only and not scope_receipt:continue
        if registration_only:r={**r,'_registration_only':True}
        if scope_receipt:r={**r,'_scope_receipt':scope_receipt}
        if r.get('antecedent'):pending.append(r)
        else:result[r['id']]=r
    # References may point to a prior reference, but do not grant a new name.
    while pending:
        ready=[r for r in pending if r['antecedent']['id'] in result
               and result[r['antecedent']['id']]['version']==r['antecedent']['version']
               and result[r['antecedent']['id']]['entity_id']==r['entity_id']]
        if not ready:break
        result.update({r['id']:r for r in ready});pending=[r for r in pending if r not in ready]
    return result


from .read_phase import input_memo as _input_memo


@_input_memo
def _entity_mention_candidates(store,scope,*,registrations_only=False,ordered=False):
    """Only stored IDs; unclassifiable rows force the original complete walk."""
    from types import MappingProxyType
    with store._lock:
        store._scope(scope)
        index={};order=[]
        for key,raw in store._db.execute("SELECT id,data FROM workflow_records WHERE scope_id=? AND kind='identity_mention' ORDER BY rowid",(scope,)):
            row=json.loads(raw)
            if (not isinstance(row,dict) or row.get('id')!=key or row.get('kind')!='identity_mention'
                    or row.get('mode') not in ('new','existing','reference','unresolved')):return None
            if row.get('status')=='unresolved' and row.get('mode')=='unresolved' and row.get('entity_id') is None:continue
            if not isinstance(row.get('entity_id'),str):return None
            if not registrations_only or row['mode'] in ('new','existing'):
                # Alias output preserves live's original pending order. A
                # registration with an antecedent needs that complete walk.
                if ordered and row.get('antecedent'):return None
                index.setdefault(row['entity_id'],[]).append(key)
                order.append(key)
    if ordered:return tuple(order)
    return MappingProxyType({eid:tuple(ids) for eid,ids in index.items()})


_registered_name_inputs=ContextVar('registered_name_inputs',default=True)


def names(store,scope,*,include_quiet=False,_entity_ids=None):
    result={};only_ids=None
    if _entity_ids is not None:
        candidates=_entity_mention_candidates(store,scope)
        if candidates is not None:
            # All modes for the requested entity enter the original checker.
            # Do not turn a malformed target registration into an empty result.
            only_ids=tuple(mid for eid in _entity_ids for mid in candidates.get(eid,()))
    elif _registered_name_inputs.get():
        from .read_phase import active
        if active():
            candidates=_entity_mention_candidates(store,scope,registrations_only=True)
            if candidates is not None:only_ids=tuple(mid for mids in candidates.values() for mid in mids)
    rows=live(store,scope,include_quiet=include_quiet,only_ids=only_ids).values()
    for r in sorted(rows,key=lambda r:(r.get('mode')!='new',r['source_id'],r['start'],r['id'])):
        if r['mode'] in {'new','existing'}:result.setdefault(r['entity_id'],r['name'])
    return result


def alias_rows(store,scope,*,include_quiet=False):
    from .read_phase import active
    from .stored_inputs import native_decoders
    roots=None
    if (_registered_name_inputs.get() and active() and native_decoders()
            and workflow.records is workflow._STORED_RECORDS):
        roots=_entity_mention_candidates(store,scope,registrations_only=True,ordered=True)
    current=live(store,scope,include_quiet=include_quiet,only_ids=roots)
    rows=current.values() if roots is None else (current[mid] for mid in roots if mid in current)
    return [{'scope_id':scope,'alias':r['name'],'entity_id':r['entity_id'],'source_id':r['source_id'],
             'confirmed':True,'mention_id':r['id'],'mention_version':r['version'],
             'identity_binding_versions':_receipt_closure(current,[r['id']])}
            for r in rows if r['mode'] in {'new','existing'}]


def catalog(store,scope,source_ids,*,temporary=(),query='',include_quiet=False):
    """Only the supplied original-context window, not a global person dossier."""
    order={sid:i for i,sid in enumerate(source_ids)}
    current=live(store,scope,temporary=temporary,include_quiet=include_quiet)
    rows=[r for r in current.values() if r['source_id'] in order]
    rows.sort(key=lambda r:(order[r['source_id']],r['start'],r['id']))
    # A unique already-known name can be referenced after its introduction has
    # left recent context. Only matching name metadata is added, never its story.
    entities=store.list_entities(scope,include_quiet=include_quiet)
    names={e['id']:e['name'] for e in entities if not e.get('name_withheld')}
    forms=_name_forms(store,scope,entities,list(current.values()))
    matched={f for _,_,f in _name_spans(query,forms,include_quoted=True)}
    # A confirmed alias is a navigation relation, not a current mention binding.
    # Keep all matching entities separate when the form itself is ambiguous.
    alias_proofs={}
    for form in matched:
        for eid in forms.get(form,()):
            proofs=_confirmed_alias_proofs(store,scope,eid,form,None,include_quiet)
            if proofs:alias_proofs.setdefault(eid,[]).extend(proofs)
    rows += [r for r in current.values() if r['source_id'] not in order
             and r['mode'] in {'new','existing'} and (_normal(r['name']) in matched or r['entity_id'] in alias_proofs)][:8]
    return [{**{k:deepcopy(r[k]) for k in ('id','entity_id','name','source_id','start','end','mode','version')},'entity_kind':r.get('entity_kind','person'),
        **({'display_name':names[r['entity_id']]} if r['entity_id'] in names else {}),
        **({'confirmed_aliases':deepcopy(alias_proofs[r['entity_id']])} if r['entity_id'] in alias_proofs else {}),
        **({'registration_only':True,'provenance':'user_introduced' if r['mode']=='new' else 'user_named'} if r.get('_registration_only') else {})} for r in rows]


def binding_receipt(row):
    value={k:row[k] for k in ('version','entity_id')}
    if row.get('_registration_only'):value['registration_only']=True
    if row.get('_scope_receipt'):value['scope_review']=deepcopy(row['_scope_receipt'])
    return value


def _receipt_closure(current,ids):
    todo=list(ids);result={}
    while todo:
        mid=todo.pop()
        if mid in result:continue
        row=current.get(mid)
        if row is None:raise RevisionConflict('Identity ancestor unavailable')
        result[mid]=binding_receipt(row)
        if row.get('antecedent'):todo.append(row['antecedent']['id'])
    return result


def material_bindings(store,scope,rows,*,temporary=(),include_quiet=False,alias_bindings=None,extra_aliases=()):
    from .identity_lifecycle import pointed_inputs
    # Follow this material's existing evidence worklist, including roots added
    # by retain() below. Do not mistake the initial roots for the full closure.
    # RAM collisions and special proof contexts keep their original full view.
    targeted=not temporary and pointed_inputs(store,scope)
    current=None if targeted else live(store,scope,temporary=temporary,include_quiet=include_quiet)
    todo=[r['id'] for r in rows];seen=set();bindings={};versions={}
    navigation_aliases={r['id']:r.get('confirmed_aliases',[]) for r in rows}
    def retain(proofs):
        if not aliases_live(store,scope,proofs):raise RevisionConflict('Identity alias context changed')
        for proof in proofs:
            if alias_bindings is not None and proof not in alias_bindings:alias_bindings.append(deepcopy(proof))
            versions[proof['source_id']]=proof['source_version']
            if proof.get('identity_revision_id'):
                revision=workflow.read(store,scope,proof['identity_revision_id']) or {}
                todo.extend(d['mention_id'] for d in revision.get('identity_dependencies',[]))
    retain(extra_aliases)
    while todo:
        mid=todo.pop()
        if mid in seen:continue
        seen.add(mid)
        r=(live(store,scope,include_quiet=include_quiet,only_ids=(mid,) if type(mid) is str else None).get(mid)
           if current is None else current.get(mid))
        if r is None:raise RevisionConflict('Identity context changed')
        proofs=r.get('alias_bindings',[])+navigation_aliases.get(mid,[])
        retain(proofs)
        if not r.get('ephemeral'):
            bindings[mid]=binding_receipt(r)
            versions.update(r['source_versions'])
        else:
            # Private span IDs stay in RAM; persistent alias/ancestor proofs
            # still govern whether this private reply may be reused.
            versions.update({sid:v for sid,v in r['source_versions'].items() if store.get_source(scope,sid)})
        if r.get('antecedent'):todo.append(r['antecedent']['id'])
    return bindings,versions


def aliases_live(store,scope,proofs):
    if not proofs:return True
    from . import identity_lifecycle
    aliases=store.list_aliases(scope)
    for proof in proofs:
        from . import person_splits
        if proof.get('entity_id') in person_splits.blocked(store,scope):return False
        origin=store.get_source(scope,proof['source_id'])
        if not origin or origin.get('status')!='active' or origin.get('version')!=proof['source_version'] or origin.get('domain')!='reality':return False
        # Legacy aliases carry no exact proof span. Any partial source closure
        # therefore needs renewed proof; a surviving unrelated clause is not it.
        from .source_views import for_source
        if not proof.get('identity_revision_id'):
            view=for_source(origin)
            if not view['complete'] or ''.join(v['text'] for v in view['sources'])!=origin['text']:return False
        if proof.get('identity_revision_id'):
            if not identity_lifecycle.revision_proof_live(store,scope,proof):return False
        elif (not any(all(a.get(k)==v for k,v in proof.items() if k not in {'source_version','as_of'}) for a in aliases)
              or not identity_lifecycle.prior_proof_allowed(store,scope,identity_lifecycle._slot('alias',proof['entity_id'],proof['alias']),at=proof.get('as_of'))):return False
    return True


def _dependency(r,field):return {'mention_id':r['id'],'version':r['version'],'entity_id':r['entity_id'],'field':field}


def _entity_ids(claim):
    p=claim['payload'];return {v for k,v in p.items() if k in _ENTITY_FIELDS} | set(p.get('mentioned_ids',[]))


def _roles(claim):
    p=claim['payload'];return {k:v for k,v in p.items() if k in _ENTITY_FIELDS} | {
        f'mentioned_ids:{i}':v for i,v in enumerate(p.get('mentioned_ids',[]))}


def _local(row,refs,store,scope):
    source=store.get_source(scope,row['source_id'])
    if not source:return False
    for ref in refs:
        if ref['source_id']!=row['source_id']:continue
        if 'start' in ref or 'end' in ref:
            a,b=ref.get('start'),ref.get('end')
            if (type(a) is int and type(b) is int and 0<=a<b<=len(source['text'])
                    and source['text'][a:b]==ref['quote'] and a<=row['start']<row['end']<=b):return True
        else:
            positions=list(re.finditer(re.escape(ref['quote']),source['text']))
            if len(positions)==1 and positions[0].start()<=row['start']<row['end']<=positions[0].end():return True
    return False


def bind_claim(store,scope,claim):
    """Bind learned identities once; never refresh an old assertion's roots."""
    managed={r['id'] for r in store.list_entities(scope,raw=True) if r['origin']=='source_backed'} & _entity_ids(claim)
    if not managed and 'identity_dependencies' not in claim:return
    current=live(store,scope);deps=claim.get('identity_dependencies')
    if deps is None:
        deps=[]
        for field,eid in _roles(claim).items():
            if eid not in managed:continue
            options=[r for r in current.values() if r['entity_id']==eid and _local(r,claim['source_refs'],store,scope)]
            if len(options)!=1:raise ValidationError('Learned identity requires one selected source-local mention binding')
            deps.extend(_dependency(r,field) for r in options)
        claim['identity_dependencies']=deps
    if (not isinstance(deps,list) or not deps or len(deps)>32 or any(not isinstance(d,dict)
            or set(d)!={'mention_id','version','entity_id','field'} or not isinstance(d['mention_id'],str)
            or type(d['version']) is not int or not isinstance(d['field'],str)
            or _roles(claim).get(d['field'])!=d['entity_id'] for d in deps)
            or not {f for f,e in _roles(claim).items() if e in managed}<={d['field'] for d in deps}):
        raise ValidationError('Invalid identity dependency contract')
    if not claim_live(store,scope,claim,current=current):raise RevisionConflict('Claim identity binding changed')
    if any(not _local(current[d['mention_id']],claim['source_refs'],store,scope) for d in deps):
        raise ValidationError('Identity dependency lacks a source-local role mention')


def claim_live(store,scope,claim,*,current=None,include_quiet=False):
    from . import person_splits
    if claim.get('id') in person_splits.held_claims(store,scope):return False
    if _entity_ids(claim)&person_splits.blocked(store,scope):return False
    if claim.get('person_assignment_id') and not person_splits.assignment_live(store,scope,claim['person_assignment_id'],include_quiet=include_quiet):return False
    deps=claim.get('identity_dependencies',[])
    if not deps:return True
    current=live(store,scope,include_quiet=include_quiet,only_ids={d['mention_id'] for d in deps}) if current is None else current
    return all(d.get('mention_id') in current and _dependency(current[d['mention_id']],d.get('field'))==d
               and _roles(claim).get(d.get('field'))==d['entity_id'] for d in deps)


def bind_candidate(store,scope,candidate,*,bindings=None,participants=()):
    """Model chooses a source-local mention handle; host substitutes its ID."""
    c=deepcopy(candidate);current=live(store,scope)
    cited={r['source_id'] for r in c.get('source_refs',[])};explicit=set()
    # Automatic intake requires source-local identity for curated people too.
    # Host participants are already bound by the conversation envelope.
    chosen=[];managed={r['id'] for r in store.list_entities(scope,raw=True)}-set(participants)
    for field in sorted(_ENTITY_FIELDS|{'mentioned_ids'}):
        if field not in c.get('payload',{}):continue
        vals=c['payload'][field] if field=='mentioned_ids' else [c['payload'][field]]
        resolved=[]
        for index,val in enumerate(vals):
            role=f'mentioned_ids:{index}' if field=='mentioned_ids' else field
            if isinstance(val,str) and val.startswith('@'):
                raise ValidationError('Unresolved model-local mention key is a protocol error')
            if isinstance(val,str) and val.startswith('mention:'):
                r=current.get(val)
                if not r or not _local(r,c.get('source_refs',[]),store,scope):raise ValidationError('Mention handle not bound to candidate source')
                val=r['entity_id']
                explicit.add(val)
                chosen.append(_dependency(r,role))
            elif isinstance(val,str) and val in managed:
                options=[r for r in current.values() if r['entity_id']==val and _local(r,c.get('source_refs',[]),store,scope)]
                if len(options)!=1:raise ValidationError('Choose the source-local identity handle for this role')
                chosen.append(_dependency(options[0],role))
            resolved.append(val)
        c['payload'][field]=resolved if field=='mentioned_ids' else resolved[0]
    # A same-name existing ID cannot steal a new person's source-local handle.
    cited_rows=[r for r in current.values() if r['source_id'] in cited]
    all_entities=store.list_entities(scope)
    for eid in _entity_ids(c):
        entity=next((e for e in all_entities if e['id']==eid),None)
        if eid not in explicit and entity and any(r['mode']=='new' and r['name']==entity['name'] and r['entity_id']!=eid for r in cited_rows):
            raise ValidationError('Source introduction names a different person with the same name')
    if bindings is not None and chosen:bindings[c['key']]=chosen
    return c


@contextmanager
def _mutation(store,scope):
    # Reuse the caller's locked batch transaction; never commit part of it.
    with store._lock:
        if store._db.in_transaction:yield
        else:
            with store._transaction(scope):yield


def observe_names(store,scope,source,*,user_id,temporary=None,prior=()):
    """Literal candidates for the proposal directory."""
    return observe_references(store,scope,source,user_id=user_id,temporary=temporary,prior=prior)[0]


def observe_references(store,scope,source,*,user_id,temporary=None,prior=()):
    """Keep the binding requirement independent of a bounded proposal list."""
    current=live(store,scope,temporary=temporary or ())
    known=store.list_entities(scope)
    forms=_name_forms(store,scope,known,list(current.values()),as_of=source.get('occurred_at'))
    proposed=[]
    for a,b,name in _name_spans(source['text'],forms,include_quoted=True):
        ids=sorted(forms[name]-{user_id})
        if not ids:continue
        proposed.append(dict(name=source['text'][a:b],source_id=source['id'],start=a,end=b,
            quote=source['text'],entity_ids=ids,
            antecedent_ids=[r['id'] for r in current.values() if r['entity_id'] in ids and r['mode'] in {'new','existing'}]))
    roots=[r for r in prior if r['source_id']!=source['id']]
    person_reference=False
    for a,b,form in _name_spans(source['text'],{_normal(p) for p in _PRONOUNS}):
        if any(x['start']<=a<b<=x['end'] for x in proposed):continue
        if form=='他' and a and source['text'][a-1] in '其吉':continue
        candidates=roots
        if form not in {'它','it'}:
            person_reference=True
            candidates=[r for r in roots if r.get('entity_kind','person')=='person']
        ids=sorted({r['entity_id'] for r in candidates}-{user_id})
        if ids:proposed.append(dict(name=source['text'][a:b],source_id=source['id'],start=a,end=b,
            quote=source['text'],entity_ids=ids,antecedent_ids=[r['id'] for r in candidates]))
    return proposed,person_reference


def required_people(prepared,entity_ids):
    participants=set(prepared['participants'].values())
    pending={eid for row in prepared.get('identity_candidates',[]) for eid in row['entity_ids']}
    from .person_links import expand
    pending.update(prepared.get('person_link_blocked_people',[]))
    pending.update(prepared.get('identity_mandatory_people',[]))
    # Uncertainty belongs to its selected object, never every role in an old
    # event. Literal same-name candidates and explicit write scopes stay gated.
    pending.update(r['requested_entity_id'] for r in prepared.get('identity_updates',[])
                   if r.get('status')=='unresolved' and r.get('requested_entity_id'))
    pending=expand(prepared.get('person_links',{}),pending)
    return (set(entity_ids)-participants)&pending


def authorize(store,scope,prepared,entity_ids,refs=None):
    """Bind adopted roles to a current source span, not a turn-wide ID union.

    This proves a selected identity contract. It cannot prove that the model
    chose the right person for the user's natural-language question.
    """
    required=required_people(prepared,entity_ids)
    if refs is None:refs={}
    if not isinstance(refs,dict) or len(refs)>8 or any(not isinstance(k,str) or not isinstance(v,str) for k,v in refs.items()):
        raise ValidationError('Invalid output identity references')
    current=live(store,scope,temporary=prepared.get('temporary_mentions',()),include_quiet=bool(prepared.get('quiet_grant') or prepared.get('quiet_identity_read')))
    offered={r['id'] for r in prepared.get('identity_catalog',[])}|{r.get('id') for r in prepared.get('identity_updates',[])}
    local={mid:r for mid,r in current.items() if mid in offered and r['source_id']==prepared.get('current_source_id')}
    receipts={}
    from . import person_links
    edges=prepared.get('person_links',{})
    person_links.assert_receipts(store,scope,person_links.receipts(edges))
    for eid in required:
        handle=prepared.get('identity_keys',{}).get(refs.get(eid),refs.get(eid))
        if handle is None:
            equivalents=person_links.expand(edges,{eid})
            spans={(r['start'],r['end']) for r in prepared.get('identity_candidates',[]) if equivalents & set(r['entity_ids'])}
            options=[r for r in local.values() if r['entity_id'] in equivalents and (r['start'],r['end']) in spans]
            if len(spans)!=1 or len(options)!=1:raise ValidationError('Current person reference requires a selected mention')
            handle=options[0]['id']
        row=local.get(handle)
        route=person_links.path(edges,row['entity_id'],eid) if row else None
        if route is None:raise ValidationError('Current person reference does not match adopted role')
        receipts[eid]={k:row[k] for k in ('id','version','source_id','start','end','entity_id')}
        if route:receipts[eid]['person_link_versions']=person_links.receipts({rid:edges[rid] for rid in route})
    if set(refs)-required:raise ValidationError('Output identity reference outside adopted roles')
    return receipts


def propose(store,scope,rows,*,sources,user_id,known_entities,prior_mentions=(),temporary=None,previous_user_sources=None,include_quiet=False,approved_alias_ids=(),companion_id=None,max_mentions=8):
    """Apply validated independent mentions; malformed rows cannot invent people."""
    # A contradictory later row cannot strand an earlier identity on a span.
    # Private proposals use a working copy with the same all-or-error behavior.
    working=deepcopy(temporary) if temporary is not None else None
    with _mutation(store,scope):
        result=_propose(store,scope,rows,sources=sources,user_id=user_id,known_entities=known_entities,
            prior_mentions=prior_mentions,temporary=working,previous_user_sources=previous_user_sources,include_quiet=include_quiet,approved_alias_ids=approved_alias_ids,companion_id=companion_id,max_mentions=max_mentions)
    if temporary is not None:temporary[:]=working
    return result


def _propose(store,scope,rows,*,sources,user_id,known_entities,prior_mentions=(),temporary=None,previous_user_sources=None,include_quiet=False,approved_alias_ids=(),companion_id=None,max_mentions=8):
    if type(max_mentions) is not int or not 1<=max_mentions<=128 or not isinstance(rows,list) or len(rows)>max_mentions:raise ValidationError('Introduction budget exceeded')
    keys=[r.get('key') for r in rows if isinstance(r,dict) and isinstance(r.get('key'),str)]
    if len(keys)!=len(set(keys)):
        return [{'status':'unbound','reason':'duplicate_identity_key'} for _ in rows]
    spans=[]
    for row in rows:
        if not isinstance(row,dict):continue
        source=sources.get(row.get('source_id')) if isinstance(row.get('source_id'),str) else None
        if not source:continue
        a,b=row.get('start'),row.get('end')
        if 'start' not in row and 'end' not in row:
            name,quote=row.get('name'),row.get('quote')
            if isinstance(name,str) and name and isinstance(quote,str) and quote:
                matches=[(q.start()+n.start(),q.start()+n.end()) for q in re.finditer(re.escape(quote),source['text'])
                         for n in re.finditer(re.escape(name),quote)]
                if len(matches)==1:a,b=matches[0]
        if type(a) is int and type(b) is int:spans.append((source['id'],a,b))
    if len(spans)!=len(set(spans)):
        return [{'status':'unbound','reason':'duplicate_identity_span'} for _ in rows]
    outcomes=[];prior=list(prior_mentions);local={}
    for row in rows:
        row=deepcopy(row)
        if isinstance(row,dict) and row.get('mode')=='reference':
            def local_ref(value):
                if not isinstance(value,str):return None
                if value.startswith('@'):return local.get(value)
                # A real ID wins its own namespace; never reinterpret it.
                if value in {e['id'] for e in known_entities}|{p['id'] for p in prior}:return None
                return local.get('@'+value)
            parent=local_ref(row.get('antecedent_id'))
            entity=local_ref(row.get('entity_id'))
            if entity:row['entity_id']=entity['entity_id']
            if parent:row['antecedent_id']=parent['id']
        try:record=_validate(store,scope,row,sources,user_id,known_entities,prior,previous_user_sources or {},include_quiet=include_quiet,companion_id=companion_id,proof_records=temporary or ())
        except ValidationError:
            outcomes.append({'status':'unbound','reason':'invalid_identity_proposal'});continue
        # Replaying an old source reuses its still-live binding. A later name
        # change need not make that exact earlier reference a new candidate.
        # Recheck the original proof; never revive an expired/corrected binding.
        if row.get('mode')=='reference':
            current=live(store,scope,temporary=temporary or (),include_quiet=include_quiet)
            previous=next((r for r in temporary or () if r['id']==record['id']),None) if temporary is not None else workflow.read(store,scope,record['id'])
            if (previous and previous.get('mode')=='reference' and previous.get('entity_id')==row.get('entity_id')
                and all(previous.get(k)==record.get(k) for k in ('source_id','source_version','name','start','end'))
                and previous.get('antecedent',{}).get('id')==row.get('antecedent_id')):
                if previous['id'] not in current:
                    outcomes.append({'id':previous['id'],'key':row['key'],'status':'unbound','reason':'identity_proof_no_longer_live'})
                    continue
                record=deepcopy(previous)
        if temporary is not None:
            record.update(ephemeral=True,_source=deepcopy(sources[record['source_id']]))
            previous=next((r for r in temporary if r['id']==record['id']),None)
            if previous:
                if not _same_binding(previous,record):raise ValidationError('Temporary mention identity changed')
                record=previous
            else:temporary.append(record)
        else:
            with _mutation(store,scope):
                workflow.live_sources(store,scope,record['source_versions'])
                if record['status']=='bound' and record['mode']=='existing':
                    old=next((e for e in known_entities if e['id']==record['entity_id']),None)
                    if not old or not any(e['id']==old['id'] and e['name']==old['name'] for e in store.list_entities(scope)):
                        raise RevisionConflict('Existing identity changed before binding')
                if record.get('antecedent'):
                    parent=live(store,scope,include_quiet=include_quiet).get(record['antecedent']['id'])
                    if not parent or parent['version']!=record['antecedent']['version']:
                        raise RevisionConflict('Antecedent changed before binding')
                previous=workflow.read(store,scope,record['id'])
                if previous:
                    if previous.get('status')=='deleted':raise RevisionConflict('Introduction source was deleted')
                    if not _same_binding(previous,record):
                        aliases=alias_revision_ids(store,scope,record)
                        stable=all(previous.get(k)==record.get(k) for k in ('source_id','source_version','name','start','end'))
                        forms=_name_forms(store,scope,known_entities,prior,as_of=sources[record['source_id']]['occurred_at'])
                        if (previous.get('status')!='unresolved' or previous.get('entity_id') is not None
                                or record['status']!='bound' or record['mode']!='reference' or not stable
                                or not aliases or not aliases<=set(approved_alias_ids)
                                or record['name'].lower() not in _PRONOUNS and record['entity_id'] not in forms.get(_normal(record['name']),set())
                                or not record.get('antecedent')):
                            raise ValidationError('Mention cannot be silently rebound')
                        record.update(version=previous['version']+1,resolved_from_unbound=True)
                        workflow.write(store,scope,record['id'],'identity_mention',record)
                        store._bump(scope,'resolve_reviewed_alias_mention',record['id'],'bound')
                    else:
                        # Replays preserve the original identity receipt.
                        record=previous
                else:
                    if record['mode']=='new' and record['status']=='bound':
                        store._db.execute('INSERT INTO entities (scope_id,id,name,kind,origin) VALUES (?,?,?,?,?)',
                            (scope,record['entity_id'],record['entity_id'],record.get('entity_kind','person'),'source_backed'))
                    workflow.write(store,scope,record['id'],'identity_mention',record)
                    store._bump(scope,'record_identity_mention',record['id'],record['status'])
        outcome={k:record[k] for k in ('id','status','entity_id','mode')}|{'key':row['key']}
        if record['status']=='unresolved' and row.get('mode')=='reference' and row.get('entity_id'):
            outcome['requested_entity_id']=row['entity_id']
        outcomes.append(outcome)
        if record['status']=='bound':
            prior.append({k:record[k] for k in ('id','entity_id','name','source_id','start','end','mode','version')}|{'entity_kind':record.get('entity_kind','person')})
            local['@'+row['key']]=record
    return outcomes


def _confirmed_alias_proofs(store,scope,eid,form,as_of,include_quiet=False):
    from .identity import eligible_aliases
    proofs=[]
    for alias in eligible_aliases(store,scope,as_of=as_of,include_quiet=include_quiet):
        if not alias['confirmed'] or alias['entity_id']!=eid or _normal(alias['alias'])!=form:continue
        origin=store.get_source(scope,alias['source_id'])
        if not origin or origin['status']!='active' or origin['domain']!='reality':continue
        proof={k:alias[k] for k in ('alias','entity_id','source_id','confirmed')}|{'source_version':origin['version'],'as_of':as_of}
        proof.update({k:alias[k] for k in ('identity_revision_id','identity_revision_version') if k in alias})
        if aliases_live(store,scope,[proof]):proofs.append(proof)
    return proofs


def alias_navigation(store,scope,query,*,include_quiet=False):
    """Confirmed mappings also cover curated entities with no introduction row."""
    from .identity import eligible_aliases
    entities={e['id']:e for e in store.list_entities(scope,include_quiet=include_quiet) if not e.get('name_withheld')}
    aliases=eligible_aliases(store,scope,include_quiet=include_quiet)
    matched={form for _,_,form in _name_spans(query,{_normal(a['alias']) for a in aliases})}
    rows=[]
    candidates={a['entity_id'] for a in aliases if a['confirmed'] and _normal(a['alias']) in matched}
    for eid in sorted(candidates & entities.keys()):
        e=entities[eid]
        proofs=[p for form in matched for p in _confirmed_alias_proofs(store,scope,eid,form,None,include_quiet)]
        if not proofs:continue
        time_views=[{k:a[k] for k in ('alias','valid_from','valid_to','observed_at','onset_known','temporal_basis') if k in a}
                    for a in aliases if a['confirmed'] and a['entity_id']==eid and any(p['alias']==a['alias'] and p['source_id']==a['source_id'] for p in proofs)]
        rows.append(dict(entity_id=eid,display_name=e['name'],confirmed_aliases=proofs,
            valid_time=time_views,visibility='quiet_authorized' if include_quiet else 'ordinary',purpose='identity_mapping_not_current_role'))
    return rows[:8]


def _known_or_retired_name(store,scope,text,forms=()):
    from . import identity_lifecycle
    names={_normal(r.get('alias') or '') for r in store.list_aliases(scope)}
    names.update(_normal(r.get('name') or '') for r in identity_lifecycle.records(store,scope))
    names.update(_normal(r.get('name') or '') for r in records(store,scope) if r.get('mode') in {'new','existing'})
    names.update(forms);names.discard('')
    # Inspect the bound span, not its surrounding quote. Wrapping a known
    # name in a descriptive phrase does not change its existing identity.
    return bool(_name_spans(text,names,include_quoted=True))


def _proof_record(store,scope,mid,prior,temporary):
    return workflow.read(store,scope,mid) or next((r for r in temporary if r['id']==mid),None) or next((r for r in prior if r['id']==mid),None)


def _canonical_root(store,scope,previous,eid,form,prior,temporary):
    seen=set();row=previous
    while row and row['id'] not in seen:
        seen.add(row['id']);row=_proof_record(store,scope,row['id'],prior,temporary)
        if not row or row.get('status')!='bound' or row['entity_id']!=eid:return False
        if row['mode'] in {'new','existing'}:return _normal(row['name'])==form
        parent=row.get('antecedent')
        if not parent:return False
        row=_proof_record(store,scope,parent['id'],prior,temporary)
        if not row or row.get('version')!=parent['version']:return False
    return False


# Negative evidence only. Inspect the *located* mention in its approved
# context, even when a planner quotes just the name. These patterns never
# supply positive evidence for a person or change a proposal into a new one.
_FOOD_OBJECT = re.compile(r'(?:[吃喝煎烤煮蒸尝]|点了)(?:了|过|一点|一[份杯碗个块片口]|一些|点|[个块杯份])?$')
_PERSON_ACTION = re.compile(r'(?:的|[做买带送给挑选煮烤点切拿]|亲手|自己|帮|推荐|准备)')
_WHICH_PERSON = re.compile(r'(?:哪[个位]|分不清(?:是)?|认不出(?:是)?)$')
_OTHER_PERSON = re.compile(r'(?:另(?:一)?[个位]|同名的|(?:新认识|刚认识)(?:了)?(?:一[个位])?(?:新?(?:同事|朋友|同学|邻居))?(?:[，, ]*(?:名字)?也?叫)?|也叫|也叫做|同名叫)$')


def _person_conflict(view, start, end, new):
    for span in view['spans']:
        if span['start'] <= start < end <= span['end']:
            text = span['text']
            a, b = start - span['start'], end - span['start']
            left = text[max(0, a-32):a].rstrip(' “「『‘"')
            right = text[b:b+16].lstrip(' ”」』’"')
            if _FOOD_OBJECT.search(left) and not _PERSON_ACTION.match(right):
                return True
            return bool(_WHICH_PERSON.search(left) or (not new and _OTHER_PERSON.search(left)))
    return True


def _validate(store,scope,row,sources,user_id,known,prior,previous_user_sources,*,include_quiet=False,companion_id=None,proof_records=()):
    if isinstance(row,dict):
        row=deepcopy(row)
        if row.get('mode') in ('new','unresolved'):row.setdefault('entity_id',None)
        if 'start' not in row and 'end' not in row:
            source=sources.get(row.get('source_id')) if isinstance(row.get('source_id'),str) else None
            name,quote=row.get('name'),row.get('quote')
            if source and isinstance(name,str) and name and isinstance(quote,str) and quote:
                spans=[(q.start()+n.start(),q.start()+n.end()) for q in re.finditer(re.escape(quote),source['text'])
                       for n in re.finditer(re.escape(name),quote)]
                if len(spans)==1:row['start'],row['end']=spans[0]
    fields={'key','name','source_id','start','end','quote','mode','entity_id'}
    if (not isinstance(row,dict) or not fields<=set(row) or set(row)-fields-{'antecedent_id','entity_kind','reference_kind'}
            or row.get('entity_kind','person') not in {'person','place','object'}
            or row.get('reference_kind') not in {None,'contextual','alias'}
            or row.get('reference_kind') is not None and row.get('mode')!='reference'
            or not isinstance(row['key'],str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,15}',row['key'])
            or not isinstance(row['name'],str) or not 1<=len(row['name'])<=80
            or row['name'].strip()!=row['name'] or '\0' in row['name']
            or not isinstance(row['mode'],str) or row['mode'] not in {'new','existing','reference','unresolved'}
            or not isinstance(row['source_id'],str) or row['source_id'] not in sources
            or not isinstance(row['quote'],str) or not row['quote'] or len(row['quote'])>2000
            or type(row['start']) is not int or type(row['end']) is not int):
        raise ValidationError('Invalid mention proposal')
    s=sources[row['source_id']];a,b=row['start'],row['end'];quote=row['quote']
    assistant_reference=(s['role']=='assistant' and companion_id is not None and s['speaker_id']==companion_id
                         and row['mode']=='reference')
    if assistant_reference:
        from .assistant_intake import reference_supported
        original=store.get_source(scope,s['id']) or s
        if not reference_supported(store,scope,original):
            raise ValidationError('Assistant reference source unavailable')
    if (not (s['role']=='user' and s['speaker_id']==user_id or assistant_reference) or s['domain']!='reality'
            or s.get('status','active')!='active' or not 0<=a<b<=len(s['text'])
            or s['text'][a:b]!=row['name']):raise ValidationError('Unbound name span')
    matches=[m.start() for m in re.finditer(re.escape(quote),s['text']) if m.start()<=a<b<=m.end()]
    if len(matches)!=1:raise ValidationError('Ambiguous introduction quote')
    pos=matches[0]
    from .raw_corrections import introduction_view,guards
    raw=store.get_source(scope,s['id']) or s
    from .attention_policy import extraction_source
    identity_source=introduction_view(raw,dict(quote=quote,start=pos,end=pos+len(quote))) if guards(raw) else s
    identity_source=extraction_source(identity_source,identity=True)
    projected=source_views.for_claim({'source_refs':[{'source_id':s['id'],'quote':quote,'start':pos,'end':pos+len(quote)}]},
        {s['id']:identity_source},restricted_claims=_restricted(store,scope,include_quiet=include_quiet))
    if not projected['complete']:raise ValidationError('Introduction context unavailable')
    context='\n'.join(v['text'] for v in projected['sources'])
    mode=row['mode'];eid=row['entity_id'];status='bound';antecedent=None;alias_bindings=[]
    if mode in {'new','existing','reference'} and row['name'].lower() not in _PRONOUNS:
        # Use the stored kind for an existing target, never the requested hint.
        kind = (row.get('entity_kind', 'person') if mode == 'new' else
                next((e.get('kind', 'person') for e in known if e['id'] == eid),
                     next((m.get('entity_kind', 'person') for m in prior if m.get('entity_id') == eid), 'person')))
        if kind == 'person' and _person_conflict(projected['sources'][0], a, b, mode == 'new'):
            # A declined guess leaves the span free for a corrected proposal.
            raise ValidationError('Mention context conflicts with proposed person')
    # Newness, non-reality, negation and identity are semantic decisions from
    # the existing joint model call. Literal context/role checks are not a
    # keyword classifier and do not certify that decision's meaning.
    if mode=='new':
        if eid is not None or row['name'].lower() in _PRONOUNS:
            mode='unresolved'
        else:eid='person-'+sha256(_dump([scope,s['id'],a,b]).encode()).hexdigest()[:24]
    elif mode=='existing':
        target=next((e for e in known if e['id']==eid),None)
        canonical=bool(target and _normal(row['name'])==_normal(target['name']) and target['name'] in context
            and len({e['id'] for e in known if e['name']==target['name']})==1
            and row['name'].lower() not in _PRONOUNS)
        if not canonical:
            form=_normal(row['name']);forms=_name_forms(store,scope,known,prior,as_of=s['occurred_at'])
            alias_bindings=_confirmed_alias_proofs(store,scope,eid,form,s['occurred_at'],include_quiet) if target and forms.get(form)=={eid} else []
            if alias_bindings:
                mode='reference'
                previous=next((p for p in prior if p['entity_id']==eid and p['mode'] in {'new','existing'}),None)
                if previous:antecedent={'id':previous['id'],'version':previous['version']}
            else:mode='unresolved'
    elif mode=='reference':
        previous=next((p for p in prior if p['id']==row.get('antecedent_id')),None)
        # Semantic selection may distinguish multiple people. The host binds
        # that choice to an offered antecedent, not an entity-count heuristic.
        latest=previous_user_sources.get(s['id'])
        if row['name'].lower() in _PRONOUNS and row.get('reference_kind')!='alias':
            valid=(previous and previous['source_id']==latest and previous['entity_id']==eid)
            valid=valid or (previous and previous['source_id']==s['id'] and previous['end']<=a
                            and previous['entity_id']==eid)
        else:
            forms=_name_forms(store,scope,known,prior,as_of=s['occurred_at']);form=_normal(row['name'])
            target=next((e for e in known if e['id']==eid),None)
            root_ok=(previous and previous['entity_id']==eid and previous['mode'] in {'new','existing','reference'})
            valid=(eid in forms.get(form,set()) and (a,b,form) in _name_spans(s['text'],forms,include_quoted=True)
                   and (root_ok or (target and target.get('origin')!='source_backed' and not row.get('antecedent_id'))))
            original=next((e for e in store.list_entities(scope,raw=True) if e['id']==eid),None)
            canonical=bool((original and original.get('origin')!='source_backed' and _normal(original['name'])==form)
                or _canonical_root(store,scope,previous,eid,form,prior,proof_records))
            earlier=False
            if previous:
                parent=_proof_record(store,scope,previous['id'],prior,proof_records) or previous
                origin=sources.get(previous['source_id']) or parent.get('_source') or store.get_source(scope,previous['source_id'])
                earlier=(previous['end']<=a if previous['source_id']==s['id'] else
                         bool(origin and _instant(origin['occurred_at'])<=_instant(s['occurred_at'])))
            contextual=bool(row.get('reference_kind')=='contextual' and not forms.get(form)
                and not _known_or_retired_name(store,scope,row['name'],forms) and root_ok and earlier)
            if contextual:valid=True
            elif valid and not canonical:
                alias_bindings=_confirmed_alias_proofs(store,scope,eid,form,s['occurred_at'],include_quiet)
                valid=bool(alias_bindings)
        if not valid:mode='unresolved'
        elif previous:antecedent={'id':previous['id'],'version':previous['version']}
    if mode=='unresolved':status='unresolved';eid=None
    mid='mention:'+sha256(_dump([scope,s['id'],a,b]).encode()).hexdigest()[:24]
    result=dict(id=mid,kind='identity_mention',scope_id=scope,status=status,version=1,mode=mode,
        entity_id=eid,entity_kind=(row.get('entity_kind','person') if mode in {'new','unresolved'} else next((e.get('kind','person') for e in known if e['id']==eid),next((r.get('entity_kind','person') for r in prior if r.get('entity_id')==eid),'person'))),name=row['name'],source_id=s['id'],source_version=s['version'],start=a,end=b,
        quote=quote,quote_start=pos,source_versions={s['id']:s['version']})
    if row.get('reference_kind'):result['reference_kind']=row['reference_kind']
    if assistant_reference:result.update(binding_origin='assistant_reference',companion_id=companion_id)
    if status=='bound' and alias_bindings:
        result['alias_bindings']=alias_bindings
        result['source_versions'].update({r['source_id']:r['source_version'] for r in alias_bindings})
    if antecedent:
        result['antecedent']=antecedent
        parent=next(p for p in prior if p['id']==antecedent['id'])
        if not s.get('ephemeral'):
            current=live(store,scope,include_quiet=include_quiet).get(parent['id'])
            if not current or current['version']!=parent['version']:raise RevisionConflict('Antecedent changed')
            result['source_versions'].update(current['source_versions'])
    return result


def revoke(store,scope,mention_id,expected_revision):
    with store._transaction(scope,expected_revision):
        r=workflow.read(store,scope,mention_id)
        if not r or r.get('kind')!='identity_mention' or r.get('status')=='deleted':
            raise ValidationError('Unknown identity mention')
        if r['status']!='withdrawn':
            r.update(status='withdrawn',version=r['version']+1)
            workflow.write(store,scope,mention_id,'identity_mention',r)
            store._bump(scope,'withdraw_identity_mention',mention_id,'withdrawn')
        return r

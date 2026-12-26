"""Bounded, host-created quiet read grants; never a blanket proactive=False view.

The model selects the question's proposition. Quote/ID/version checks bind that
selection but do not prove its semantic relevance. Ranking is not authorization
or truth. Grants authorize a current read and cannot authorize the next turn.
"""
from copy import deepcopy
from hashlib import sha256
import re

from .recall_intent import _unquoted
from .retrieval import retrieve, _tokens
from .store import ValidationError, RevisionConflict

_REQUEST=re.compile(r'[?？吗呢]|回忆|想起|记得|当时|之前|以前|上次|那次|谁|什么|哪|为何|为什么|告诉|说说|复述|再讲|念给|核对|查|找|\b(?:recall|remember|who|what|where|when|tell|show|repeat|read)\b',re.I)
_FOLLOWUP=re.compile(r'^(?:后来|后续|那件|那条|那个|那次|接着|然后|结果|它|他|她)')
_FILLER=re.compile(r'我|你|他|她|它|我们|你们|他们|她们|的|之前|以前|当时|上次|那次|这次|记得|回忆|什么|怎么|哪个|哪些|哪里|时候|告诉|说说|请|吗|呢|呀|啊')


class QuietDependencyNotGranted(RevisionConflict):
    """An incomplete read request, or a grant whose dependencies later changed."""


def requested(text):return bool(_REQUEST.search(_unquoted(text)))


def bound_request(query,quote):
    if not isinstance(quote,str) or len(quote.strip())<3 or '\0' in quote:return False
    masked=_unquoted(query)
    return any(_REQUEST.search(masked[m.start():m.end()]) for m in re.finditer(re.escape(quote),query))


def _versions(grant,scope):
    if (not isinstance(grant,dict) or set(grant)!={'schema_version','scope_id','turn_id','query_sha256','requests'}
            or type(grant['schema_version']) is not int or grant['schema_version']!=1 or grant['scope_id']!=scope
            or not isinstance(grant['turn_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',grant['turn_id'])
            or not isinstance(grant['query_sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',grant['query_sha256'])
            or not isinstance(grant['requests'],list) or not 1<=len(grant['requests'])<=6):
        raise RevisionConflict('Invalid host quiet read grant')
    versions={}
    for r in grant['requests']:
        if (not isinstance(r,dict) or set(r)!={'claim_id','version','request_quote'}
                or not isinstance(r['claim_id'],str) or not r['claim_id'] or r['claim_id'] in versions
                or type(r['version']) is not int or r['version']<1
                or not isinstance(r['request_quote'],str) or not 3<=len(r['request_quote'])<=2000):
            raise RevisionConflict('Invalid quiet read binding')
        versions[r['claim_id']]=r['version']
    return versions


def pool(store,scope,grant=None,*,_readonly=False):
    # Private validators do not publish or mutate these cards. Public/default
    # consumers retain independent mutable values, including nested payloads.
    from .eligibility_cache import readonly
    def selected(proactive):
        return (readonly(store,scope,proactive=proactive) if _readonly else
                store.eligible_claims(scope,proactive=proactive))
    normal={c['id']:c for c in selected(True)}
    if grant is None:return normal
    versions=_versions(grant,scope)
    all_live={c['id']:c for c in selected(False)}
    for cid,version in versions.items():
        if cid not in all_live or all_live[cid]['version']!=version:
            raise RevisionConflict('Quiet evidence changed or is outside current reality')
    admitted={**normal,**{cid:all_live[cid] for cid in versions}}
    while True:
        denied={cid for cid,c in admitted.items() if any(d['claim_id'] not in admitted
            or admitted[d['claim_id']]['version']!=d['version'] for d in c.get('dependencies',[]))}
        if not denied:break
        admitted={cid:c for cid,c in admitted.items() if cid not in denied}
    if set(versions)-admitted.keys():raise QuietDependencyNotGranted('Quiet hard dependency needs its own current read grant')
    return admitted


def candidates(store,scope,query,*,normal,vector=None,model_id=None,previous_question=None,domains=('reality',),include_archived=False,semantic_request=False):
    empty={'claims':{},'hooks':[],'identity_evidence':[],
           'coverage':{'status':'not_requested','offered':0,'complete':False}}
    if not semantic_request and not requested(query):return empty
    from .eligibility_cache import readonly,native_readonly
    borrowed=native_readonly(store,scope)

    # 只在 admission.maybe_quiet 那几样上跟普通不同，所以 quiet 只会落在这些卡里；有没有、
    # 全不全都在里面按池顺序现判，结论精确。只在语义候选读取、两池同参数时这样做。
    from . import admission
    quiet_pool=(admission.view(store,scope,proactive=False,domains=domains,include_archived=include_archived)
                if semantic_request and isinstance(normal,admission.View) and normal.plain()
                and normal.params==(tuple(sorted(set(domains))),bool(include_archived),True) else None)
    if quiet_pool is not None:
        maybe=quiet_pool.ids_where(admission.maybe_quiet)
        def is_quiet(cid):return cid in quiet_pool and cid not in normal
        quiet_order=admission.quiet_ids(quiet_pool,normal,maybe)
        if next(quiet_order,None) is None:
            return {**empty,'coverage':{'status':'no_quiet_candidates','offered':0,'complete':True}}
        quiet=None
    else:
        quiet={c['id']:deepcopy(c) if borrowed else c for c in readonly(store,scope,
            proactive=False,domains=domains,include_archived=include_archived) if c['id'] not in normal}
        if not quiet:return {**empty,'coverage':{'status':'no_quiet_candidates','offered':0,'complete':True}}
    # An explicit new elliptical question may use a still-readable user
    # question for navigation, never a previous AI answer or its quiet grant.
    lookup=(previous_question+'\n'+query if previous_question and _FOLLOWUP.search(query.strip()) else query)
    packet=retrieve(store,scope,lookup,proactive=False,claim_ids=set(quiet) if quiet is not None else None,limit=12,domains=domains,include_archived=include_archived,
        query_vector=vector,model_id=model_id,defer_identity=True,local_candidates=semantic_request,
        _claim_filter=is_quiet if quiet is None else None)
    status=packet['status']
    if status=='backend_error' or status=='ambiguous' and not packet['items']:
        return {**empty,'coverage':{'status':status,'offered':0,'complete':False,
            'unresolved_mentions':packet.get('unresolved_mentions',[])}}
    topic=lookup
    for e in store.list_entities(scope):topic=topic.replace(e['name'],' ')
    from .identity import eligible_aliases
    for a in eligible_aliases(store,scope):topic=topic.replace(a['alias'],' ')
    terms=_tokens(_FILLER.sub(' ',topic))
    # Reviewed re-extractions can still have a quiet original-span guard. A
    # name/term hook may navigate to them without pre-authorizing that quote.
    offered={item['claim']['id'] for item in packet['items']}
    if quiet is None:

        retained=[cid for cid in quiet_pool.ids_where(lambda c:c.get('reextraction_id')) if cid not in offered]
        quiet_pool.prefetch(retained);normal.prefetch(retained)
        retained=[deepcopy(quiet_pool[cid]) if borrowed else quiet_pool[cid] for cid in retained if is_quiet(cid)]
    else:retained=quiet.values()
    for c in retained:
        if c['id'] in offered or not c.get('reextraction_id'):continue
        from .workflow import read
        row=read(store,scope,c['reextraction_id']) or {}
        if row.get('status')!='consumed' or row.get('replacement_id')!=c['id']:continue
        packet['items'].append(dict(claim=c,matched_by=['retained_navigation'],retained_navigation=True))
    # Navigation may echo a queried name without revealing a quiet fact. Keep
    # it separate from topical overlap: the same person is not the same event,
    # and a name collision is not a resolved current identity.
    from .introductions import _name_spans
    from .retrieval import _claim_entities
    mention_forms={}
    for mention in packet.get('resolved_mentions',[]):
        mention_forms.setdefault(mention['text'],set()).add(mention['entity_id'])
    for mention in packet.get('unresolved_mentions',[]):
        mention_forms.setdefault(mention['text'],set()).update(mention.get('candidate_entity_ids',[]))
    mention_spans=_name_spans(lookup,mention_forms)
    found={};hooks=[]
    for item in packet['items']:
        c=item['claim'];p=c['payload']
        # Source assertions include names and adjacent events: they cannot
        # establish an independent topical match for a quiet hook.
        label=' '.join(str(p.get(k,'')) for k in ('action','aspect','predicate','object','content'))
        overlap=terms&_tokens(label)
        if not semantic_request and not overlap and 'vector' not in item['matched_by']:continue
        if len(hooks)>=6:break
        found[c['id']]=c
        # Only words already in this question, never event action, value,
        # polarity, role binding or a quote masquerading as a harmless label.
        hooks.append({'id':c['id'],'kind':c['kind'],'matched_query_terms':sorted(overlap)[:8],
            'requires_explicit_read':True,**({'retrieval_score':item.get('score',0),'matched_by':item['matched_by']} if semantic_request else {})})
        if semantic_request:
            hooks[-1]['matched_query_mentions']=sorted({lookup[a:b] for a,b,form in mention_spans
                if mention_forms[form]&_claim_entities(c)})[:8]
        if packet['diagnostics'].get('identity_deferred'):
            from .retrieval import _claim_entities
            hooks[-1]['identity_required']=sorted(_claim_entities(c)&set(packet['entity_candidates']))
        if item.get('retained_navigation'):
            from .retrieval import _claim_entities
            hooks[-1]['identity_required']=sorted(_claim_entities(c))
    return {'claims':found,'hooks':hooks,'identity_evidence':packet.get('identity_evidence',[]),
            'coverage':{'status':'ok' if hooks and status=='no_match' else status,'offered':len(hooks),
                'complete':len(found)==len(quiet) if quiet is not None else admission.count_upto(
                    admission.quiet_ids(quiet_pool,normal,maybe),len(found)+1)==len(found),
                'ranking_is_not_truth':True,'previous_user_question_used':lookup!=query}}


def request_scope(store,scope,prepared,requests):
    """Validate requested records before resolving their conditional names.

    This is a name-resolution scope, not permission to supply factual evidence;
    grant() still requires the model's current source-local identity binding.
    """
    if not isinstance(requests,list) or not 1<=len(requests)<=6:raise ValidationError('Quiet read budget exceeded')
    rows=[];seen=set()
    for r in requests:
        if (not isinstance(r,dict) or not {'claim_id','request_quote'}<=set(r) or set(r)-{'claim_id','request_quote','identity_refs'}
                or not isinstance(r['claim_id'],str) or r['claim_id'] in seen
                or r['claim_id'] not in prepared.get('quiet_candidates',{})
                or not (isinstance(r['request_quote'],str) and bool(r['request_quote'].strip()) and
                        prepared['query'].count(r['request_quote'])==1 if prepared.get('host_discovery') else bound_request(prepared['query'],r['request_quote']))):
            raise ValidationError('Quiet read is not bound to an offered candidate and a current request')
        c=prepared['quiet_candidates'][r['claim_id']]
        rows.append(dict(claim_id=c['id'],version=c['version'],request_quote=r['request_quote']));seen.add(c['id'])
    result={'schema_version':1,'scope_id':scope,'turn_id':prepared.get('turn_id'),
            'query_sha256':sha256(prepared['query'].encode()).hexdigest(),'requests':rows}
    try:pool(store,scope,result)
    except QuietDependencyNotGranted as exc:
        # Before granting, this is an incomplete request, not a claim that the
        # database changed. A previously accepted grant still fails freshness.
        raise ValidationError(str(exc)) from exc
    return result


def grant(store,scope,prepared,requests):
    result=request_scope(store,scope,prepared,requests)
    from . import introductions
    for r in requests:
        hook=next((h for h in prepared.get('quiet_hooks',[]) if h['id']==r['claim_id']),{})
        if hook.get('identity_required') or 'identity_refs' in r:
            bindings=introductions.authorize(store,scope,{**prepared,'quiet_grant':result},hook.get('identity_required',()),r.get('identity_refs'))
            required=set(hook.get('identity_required',()))-set(prepared['participants'].values())
            if not required<=set(bindings):raise ValidationError('Quiet conditional identity is not currently bound')
    return result

"""Bounded query hints. Neither an AI utterance nor a query is evidence."""
from copy import deepcopy
from hashlib import sha256
from . import workflow,source_views
from .store import ValidationError,_dump


def head_key(user,companion):return 'assistant-query-head:'+sha256(_dump([user,companion]).encode()).hexdigest()[:24]


def record_sent(store,scope,user,companion,source):
    key=head_key(user,companion)
    workflow.write(store,scope,key,'assistant_query_head',dict(id=key,status='sent',
        source_id=source['id'],source_versions={source['id']:source['version']}))


def previous(store,scope,*,user,companion,current_sources,temporary=None,continuity=None):
    """Choose the last actual send first, then validate; never fall back."""
    from . import recaps,ephemeral
    if temporary is not None:
        if 'last_assistant_source' in temporary:sid=temporary['last_assistant_source']
        else:sid=next((s['id'] for s in reversed(temporary.get('sources',[])) if s['role']=='assistant'),None)
        safe=next((s for s in ephemeral.sources(temporary,store,scope) if s['id']==sid),None)
    else:
        head=workflow.read(store,scope,head_key(user,companion))
        if head is None:
            # Legacy receipts have no pair ownership after redaction. Stop at
            # that barrier rather than guessing which conversation lost a turn.
            for entry in reversed(workflow.records(store,scope,'assistant_entry')):
                if entry.get('status')=='deleted':break
                if entry.get('user_id')==user and entry.get('companion_id')==companion:
                    head=dict(source_id=entry.get('source_id'),status=entry.get('status'));break
        sid=head.get('source_id') if head and head.get('status')=='sent' else None
        if continuity is not None and continuity.get('query_context_broken'):
            if 'query_resume_head' not in continuity:continuity['query_resume_head']=sid
            if continuity['query_resume_head']==sid:return None
            continuity.pop('query_context_broken',None);continuity.pop('query_resume_head',None)
        safe=recaps.generation_source(store,scope,sid) if sid else None
    if (not safe or safe.get('role')!='assistant' or safe.get('speaker_id')!=companion
        or not 1<=len(safe.get('text',''))<=8000):return None
    # Bounded context is authoritative; do not go fetch an older or larger
    # hidden message merely because its ID remains in the journal.
    offered=next((s for s in current_sources if s['id']==sid),None)
    if offered is None or offered['text']!=safe['text'] or offered['version']!=safe['version']:return None
    return dict(source_id=sid,version=safe['version'],text=safe['text'],ephemeral=bool(safe.get('ephemeral')))


def parts(message,quotes):
    if not isinstance(quotes,list) or len(quotes)>2:raise ValidationError('At most two question parts')
    source=dict(id='query',source_id='query',role='user',domain='reality',status='active',text=message)
    result=[]
    for quote in quotes:
        if not isinstance(quote,str) or not 1<=len(quote)<=2000:raise ValidationError('Invalid query quote')
        try:a,b,part=source_views._locate({'quote':quote},source,source_views._parts(source))[0]
        except source_views._Blocked as exc:raise ValidationError('Unbound question part') from exc
        start,end=source_views._context(part,a,b)
        text=message[start:end]
        if len(text)>2000:raise ValidationError('Query context is too large; keep whole-question lane')
        if text!=message and text not in result:result.append(text)
    return result


def search(store,scope,prepared,request):
    routes=[dict(kind='current',text=prepared['query'])]
    routes.extend(dict(kind='part',text=text) for text in parts(prepared['query'],request.get('query_parts',[])))
    if request.get('use_previous_ai'):
        latest=previous(store,scope,user=prepared['participants']['user_id'],companion=prepared['participants']['companion_id'],
            current_sources=prepared['recent_sources'],temporary=prepared.get('temporary_session'),continuity=prepared.get('query_continuity'))
        if latest and latest==prepared.get('previous_ai_query'):
            routes.append(dict(kind='previous_ai',text=latest['text'],source_id=latest['source_id']))
    return routes

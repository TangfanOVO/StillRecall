"""Correct an already recorded old interval without reverting later changes.

Recent targets are metadata from actual sent statements, not another recall
channel. The existing batch review decides the correction's semantic scope.
Bounded sub-interval repairs leave opaque exclusions on the original record.
Erasing a replacement never resurrects the excluded old assertion.
"""
from copy import deepcopy
from hashlib import sha256
from . import workflow
from .store import ValidationError,RevisionConflict,_instant,_time,_dump

BOUNDARIES=('valid_from','valid_until','current_superseded_at','historical_uncertain_after')


def is_target(store,scope,claim):
    if not claim:return False
    if claim['status'] in {'published','needs_review'} and claim.get('historical_only'):return True
    from .claim_lineage import true_change_parent
    return claim['status']=='superseded' and true_change_parent(store,scope,claim['id'])


def inherit(store,scope,old,new):
    if not isinstance(new,dict):raise ValidationError('Historical replacement must be a claim')
    result=deepcopy(new)
    from .temporal_revisions import inherit as inherit_time
    inherit_time(old,result)
    for key in BOUNDARIES:
        if key in result and result[key]!=old.get(key):
            raise ValidationError('Historical correction cannot alter interval boundaries')
        if key in old:result[key]=deepcopy(old[key])
    result['historical_only']=True
    result['historical_repair_of']={'claim_id':old['id'],'version':old['version']}
    # A later whole-record correction may not reopen previously repaired holes.
    result['historical_exclusions']=deepcopy(old.get('historical_exclusions',[]))
    result['historical_boundary_contexts']=deepcopy(old.get('historical_boundary_contexts',[]))
    for key in ('valid_from_calendar','valid_until_calendar'):
        if key in old:result[key]=deepcopy(old[key])
    proofs=dict(old.get('historical_boundary_sources',{}))
    for ref in old['source_refs']:
        source=store.get_source(scope,ref['source_id'])
        if not source or source.get('status')!='active':raise RevisionConflict('Historical boundary source unavailable')
        proofs[source['id']]=source['version']
    # A later real expression supplied the old interval's right boundary.
    # Its host edge survives old.superseded_by being repointed by corrections.
    from . import claim_lineage
    for edge in claim_lineage.records(store,scope):
        if edge.get('mode')!='change' or old['id'] not in edge.get('parent_versions',{}) or not claim_lineage._trusted(store,scope,edge):continue
        successor=store.get_claim(scope,edge['child_id'])
        if not successor or successor['status']=='deleted' or not successor.get('source_refs'):
            raise RevisionConflict('Historical turning-point source unavailable')
        for ref in successor['source_refs']:
            source=store.get_source(scope,ref['source_id'])
            if not source or source.get('status')!='active':raise RevisionConflict('Historical turning-point source unavailable')
            proofs[source['id']]=source['version']
    workflow.live_sources(store,scope,proofs)
    result['historical_boundary_sources']=proofs
    return result


def excluded(claim,moment):
    return moment is not None and any(_instant(r['start'])<=moment<_instant(r['end'])
        for r in claim.get('historical_exclusions',[]))


def sample_points(claim,start,end,by_id=None,seen=frozenset()):
    """Navigation only: every returned point still needs the live eligibility gate."""
    points={start}
    if claim['id'] in seen:return points
    if claim.get('valid_from') and start<_instant(claim['valid_from'])<end:
        points.add(_instant(claim['valid_from']))
    points.update(_instant(r['end']) for r in claim.get('historical_exclusions',[])
        if start<_instant(r['end'])<end)
    for dep in claim.get('dependencies',[]):
        parent=(by_id or {}).get(dep['claim_id'])
        if parent:points.update(sample_points(parent,start,end,by_id,seen|{claim['id']}))
    return sorted(points)


def validate_range(old,interval,refs,sources,*,contexts=()):
    """The model proposes meaning; the host binds exact, explicit date boundaries."""
    if not isinstance(interval,dict) or set(interval) not in ({'start','end'},{'period_quote'},{'period_quote','context_id'}):
        raise ValidationError('Historical correction requires a bounded interval')
    if 'period_quote' in interval:
        boundaries=(_context_month(old,interval,refs,sources,contexts) if 'context_id' in interval
                    else workflow.month_boundaries(interval['period_quote'],refs,sources))
    else:
        for value in interval.values():
            if not isinstance(value,str) or len(value)!=10 or _time(value,'correction_range')!=value:
                raise ValidationError('Historical correction dates must be explicitly quoted')
        boundaries={key:workflow.date_boundary(interval[key],refs,sources) for key in ('start','end')}
    start,end=(_instant(boundaries[k]['instant']) for k in ('start','end'))
    if not old.get('valid_from') or not _instant(old['valid_from'])<=start<end:
        raise ValidationError('Historical correction exceeds the known start')
    upper=[_instant(old[k]) for k in ('valid_until','current_superseded_at','historical_uncertain_after') if old.get(k)]
    if not upper or end>min(upper):raise ValidationError('Historical correction exceeds the known end')
    if any(start<_instant(r['end']) and _instant(r['start'])<end for r in old.get('historical_exclusions',[])):
        raise RevisionConflict('Correct the existing replacement, not an already excluded interval')
    return boundaries


def revise_range(store,scope,old_id,new,interval):
    """Internal reviewed writer; caller's transaction includes hold settlement."""
    from . import qualifiers,claim_lineage
    if not store._db.in_transaction:raise ValidationError('Historical correction requires a transaction')
    old=store._required_claim(scope,old_id)
    if not is_target(store,scope,old):raise ValidationError('Range correction requires a historical target')
    refs=new.get('source_refs',[])
    sources={r['source_id']:store.get_source(scope,r['source_id']) for r in refs}
    if any(not s or s.get('status')!='active' for s in sources.values()):raise RevisionConflict('Correction source unavailable')
    contexts=context_catalog(store,scope,sources)
    boundaries=validate_range(old,interval,refs,sources,contexts=contexts['items'])
    normalized={k:r['instant'] for k,r in boundaries.items()}
    original=deepcopy(old)
    replacement=inherit(store,scope,old,new)
    replacement.update(valid_from=normalized['start'],valid_until=normalized['end'],historical_exclusions=[],
        valid_from_calendar=deepcopy(boundaries['start']),valid_until_calendar=deepcopy(boundaries['end']))
    for boundary in boundaries.values():replacement['historical_boundary_sources'].update(boundary['source_versions'])
    if 'context_id' in interval:
        replacement['historical_boundary_contexts']=sorted(set(replacement['historical_boundary_contexts'])|{interval['context_id']})
    for field in ('archived','no_proactive','expires_at','dependencies'):
        replacement.setdefault(field,deepcopy(old.get(field)))
    if any(old.get(f) and not replacement.get(f) for f in ('archived','no_proactive')):
        raise ValidationError('Range correction cannot relax visibility')
    if old.get('expires_at') and (not replacement.get('expires_at') or _instant(replacement['expires_at'])>_instant(old['expires_at'])):
        raise ValidationError('Range correction cannot extend expiry')
    replacement=store._validate_claim(replacement)
    if (replacement['scope_id']!=scope or replacement['status']!='candidate' or replacement['version']!=1
            or store.get_claim(scope,replacement['id'])):raise ValidationError('Range replacement requires a new candidate')
    family=[c for c in store._corroboration_family(scope,old)
        if c['id']==old_id or c['status'] in {'published','superseded'}]
    ids={c['id'] for c in family}
    if any(d['claim_id'] in store._dependent_ids(scope,ids) for d in replacement['dependencies']):
        raise RevisionConflict('Range replacement cannot depend on the corrected branch')
    for prior in family:
        before=deepcopy(prior)
        prior['historical_exclusions']=prior.get('historical_exclusions',[])+[
            dict(start=normalized['start'],end=normalized['end'],replacement_id=replacement['id'])]
        prior['version']+=1
        qualifiers.restrict_history(store,scope,before,prior)
        store._write_claim(prior)
        store._db.execute('DELETE FROM embeddings WHERE scope_id=? AND claim_id=?',(scope,prior['id']))
        row=store._db.execute('SELECT data FROM memory_levels WHERE scope_id=? AND claim_id=?',(scope,prior['id'])).fetchone()
        if row:
            import json
            level=json.loads(row[0])
            if level.get('claim_version')==before['version']:
                level['claim_version']=prior['version']
                store._db.execute('UPDATE memory_levels SET data=? WHERE scope_id=? AND claim_id=?',(_dump(level),scope,prior['id']))
    store._invalidate(scope,ids)
    replacement.update(status='published',revises=dict(claim_id=old_id,mode='correction'),
        historical_correction_range={**deepcopy(interval),'boundaries':boundaries})
    store._db.execute('INSERT INTO claims VALUES (?,?,?)',(scope,replacement['id'],_dump(replacement)))
    revision=store._bump(scope,'revise_claim',old_id,original['status'])
    claim_lineage.record(store,scope,[store.get_claim(scope,cid) for cid in sorted(ids)],replacement,'correction',revision)
    return replacement


def recent(store,scope,prepared):
    """Only metadata; no old facts are exposed in an unrelated conversation."""
    from . import claim_corrections
    if not claim_corrections.anchor(prepared,prepared['query']):return []
    rows=[]
    if prepared.get('ephemeral'):
        rows=[(tid,row['result']) for tid,row in prepared['temporary_session'].get('turns',{}).items()
              if row.get('status')=='sent' and row.get('result')][-4:]
    else:
        entries=[r for r in workflow.records(store,scope,'assistant_entry') if r.get('status')=='sent'
                 and r.get('user_id')==prepared['participants']['user_id']
                 and r.get('companion_id')==prepared['participants']['companion_id']]
        for entry in sorted(entries,key=lambda r:(r['delivered_at'],r['id']))[-4:]:
            reply=workflow.read(store,scope,'reply:'+entry['turn_id'])
            source=store.get_source(scope,entry['source_id'])
            if reply and reply.get('status')=='completed' and source and source.get('status')=='active':
                rows.append((entry['id'],reply['result']))
    targets=[];snapshots={}
    for sent_id,result in rows:
        adopted=set(result.get('selected_historical_view_ids',[]))
        for statement in result.get('statement_receipts',[]):
            if statement.get('history_view_id') not in adopted:continue
            if statement.get('time_view',{}).get('mode')!='valid_at':continue
            claim=store.get_claim(scope,statement['claim_id'])
            if (not claim or claim['version']!=statement['version'] or claim['status'] not in {'published','superseded'}
                    or claim.get('archived') or claim['status']=='superseded' and not is_target(store,scope,claim)):continue
            try:
                workflow.live_sources(store,scope,{r['source_id']:r['version'] for r in statement['source_ranges']})
            except RevisionConflict:continue
            target=dict(claim_id=claim['id'],version=claim['version'],kind=claim['kind'],
                time_ref=statement['time_view']['time_ref'],sent_receipt_id=sent_id,
                history_view_id=statement['history_view_id'],time_view=deepcopy(statement['time_view']),correction_only=True)
            if not prepared.get('ephemeral'):
                try:snapshots[target['history_view_id']]=_sent_context(store,scope,target,prepared['participants'])
                except (ValidationError,RevisionConflict):continue
            targets.append(target)
    offered=targets[-6:]
    for target in offered:
        target['views_complete']=all(t in offered for t in targets if t['claim_id']==target['claim_id'])
    prepared['historical_context_snapshots']={t['history_view_id']:snapshots[t['history_view_id']]
        for t in offered if t['history_view_id'] in snapshots}
    return offered


def validate(store,scope,prepared,rows):
    from . import claim_corrections,introductions
    from .retrieval import _claim_entities
    targets={}
    for target in prepared.get('historical_correction_targets',[]):targets.setdefault(target['claim_id'],[]).append(target)
    if not isinstance(rows,list) or not 1<=len(rows)<=6:raise ValidationError('Invalid historical correction list')
    seen=set()
    for row in rows:
        if (not isinstance(row,dict) or not {'claim_id','quote'}<=set(row)
                or set(row)-{'claim_id','quote','identity_refs','history_view_id'} or row['claim_id'] not in targets
                or row['claim_id'] in seen or not claim_corrections.anchor(prepared,row['quote'])):
            raise ValidationError('Historical correction needs its exact sent target and current user correction')
        claim=store.get_claim(scope,row['claim_id'])
        if not claim or any(claim['version']!=t['version'] for t in targets[claim['id']]):
            raise RevisionConflict('Historical correction target changed')
        if 'history_view_id' in row and row['history_view_id'] not in {t['history_view_id'] for t in targets[claim['id']]}:
            raise ValidationError('Historical correction view was not offered for this target')
        introductions.authorize(store,scope,prepared,_claim_entities(claim),row.get('identity_refs'))
        seen.add(claim['id'])
    return seen


def correct(store,scope,prepared,rows):
    from . import claim_corrections,ephemeral
    with store._transaction(scope) if not prepared.get('ephemeral') else store._lock:
        seen=validate(store,scope,prepared,rows)
        if prepared.get('ephemeral'):
            ephemeral.suppress_claims(prepared['temporary_session'],store,scope,seen)
            holds=[]
        else:
            holds=workflow._hold(store,scope,sorted(seen),prepared['current_source_id'],
                quotes={r['claim_id']:r['quote'] for r in rows},allow_historical=True)
            capture_contexts(store,scope,prepared,rows,holds)
        result=claim_corrections.acknowledgement(store,scope,prepared)
        result['material_dependencies']['claim_hold_ids']=holds
        result['historical_correction_ids']=sorted(seen)
        return result


def _sent_context(store,scope,target,participants):
    """Prove a sent time question, never re-certify the disputed old assertion."""
    from .freshness import source_policy_digest,assert_identity_bindings
    entry=workflow.read(store,scope,target['sent_receipt_id'])
    if (not entry or entry.get('status')!='sent' or
            any(entry.get(k)!=participants[k] for k in ('user_id','companion_id'))):
        raise RevisionConflict('Historical sent receipt unavailable')
    reply=workflow.read(store,scope,'reply:'+entry['turn_id'])
    job=workflow.read(store,scope,'job:'+entry['turn_id'])
    if not reply or reply.get('status')!='completed' or not job or job.get('status')=='deleted':
        raise RevisionConflict('Historical question receipt unavailable')
    result=reply['result'];handle=target['history_view_id']
    matches=[r for r in result.get('statement_receipts',[]) if r.get('history_view_id')==handle
             and r['claim_id']==target['claim_id'] and r['version']==target['version']]
    if (handle not in result.get('selected_historical_view_ids',[]) or len(matches)!=1
            or matches[0]['time_view']!=target['time_view'] or len(job['source_versions'])!=1):
        raise RevisionConflict('Historical sent time view changed')
    proofs={**entry['source_versions'],**job['source_versions']}
    sources=workflow.live_sources(store,scope,proofs)
    query_id=next(iter(job['source_versions']));query=sources[query_id]
    view=target['time_view']
    if query['role']!='user' or query['speaker_id']!=participants['user_id']:
        raise RevisionConflict('Historical question is no longer readable')
    _assert_question(store,scope,query,view['request_quote'])
    material=result.get('material_dependencies',{})
    if material.get('source_policy_digest')!=source_policy_digest(store,scope,material.get('source_versions',{})):
        raise RevisionConflict('Sent historical source policy changed')
    # The journal's own source did not exist in the pre-send material digest.
    # Check its actual emitted statement span as well, without treating the
    # disputed old assertion as a currently supported AI generation source.
    _assert_question(store,scope,sources[entry['source_id']],matches[0]['text'],sent_event=True)
    identity={k:deepcopy(material[k]) for k in ('person_link_versions','person_hold_versions','person_split_hold_versions',
        'name_view_bindings','identity_alias_bindings','identity_binding_versions') if k in material}
    assert_identity_bindings(store,scope,identity)
    return dict(sent_receipt_id=entry['id'],history_view_id=handle,time_view=deepcopy(view),query_source_id=query_id,
        source_versions=proofs,identity_material=identity,source_policy_digest=source_policy_digest(store,scope,proofs))


def capture_contexts(store,scope,prepared,rows,holds):
    """Freeze at the foreground hold, not when a later worker happens to run."""
    if prepared.get('ephemeral'):return
    if not store._db.in_transaction:raise ValidationError('Historical context requires its hold transaction')
    from .freshness import source_policy_digest
    sid=prepared['current_source_id'];source=store.get_source(scope,sid)
    for correction in rows:
        targets=[r for r in prepared['historical_correction_targets'] if r['claim_id']==correction['claim_id']]
        views=[]
        for target in targets:
            captured=prepared['historical_context_snapshots'].get(target['history_view_id'])
            if not captured or captured!=_sent_context(store,scope,target,prepared['participants']):
                raise RevisionConflict('Historical correction context changed during reply')
            views.append(deepcopy(captured))
        hold=next(workflow.read(store,scope,h) for h in holds
                  if workflow.read(store,scope,h)['claim_id']==correction['claim_id'])
        key='history-context:'+hold['id'].split(':',1)[1]
        proofs={sid:source['version']}
        for view in views:proofs.update(view['source_versions'])
        row=dict(id=key,status='captured',claim_id=hold['claim_id'],claim_version=hold['claim_version'],
            claim_versions=deepcopy(hold['claim_versions']),correction_source_id=sid,hold_id=hold['id'],
            participants=deepcopy(prepared['participants']),source_versions=proofs,views=views,
            selected_history_view_id=correction.get('history_view_id'),views_complete=all(t['views_complete'] for t in targets),
            # The replacement inherits its own privacy policy. Including this
            # new source here would invalidate a quiet repair as soon as it
            # is published. Its version/erasure dependency is still retained.
            source_policy_digest=source_policy_digest(store,scope,set(proofs)-{sid}))
        prior=workflow.read(store,scope,key)
        if prior and prior!=row:raise RevisionConflict('Captured historical context is immutable')
        workflow.write(store,scope,key,'historical_correction_context',row)


def assert_context(store,scope,row):
    from .freshness import source_policy_digest,assert_identity_bindings
    if not row or row.get('status')!='captured':raise RevisionConflict('Historical context unavailable')
    sources=workflow.live_sources(store,scope,row['source_versions'])
    if source_policy_digest(store,scope,set(sources)-{row['correction_source_id']})!=row['source_policy_digest']:
        raise RevisionConflict('Historical context policy changed')
    for view in row['views']:
        assert_identity_bindings(store,scope,view['identity_material'])
        _assert_question(store,scope,sources[view['query_source_id']],view['time_view']['request_quote'])


def _assert_question(store,scope,source,quote,*,sent_event=False):
    # Avoid general generation/eligible-claim recursion when a repaired claim
    # itself uses this receipt as a boundary dependency. No AI text is opened.
    from . import introductions,source_views,person_links
    if sent_event and source.get('provenance'):
        # This checks the already-bound sent statement as an event. It does
        # not return its prose or grant permission to extract a special reply.
        from .provenance import event,assert_direct
        if not event(store,scope,source):raise RevisionConflict('Sent event unavailable')
        assert_direct(store,scope,source['provenance'])
        source=deepcopy(source);source.pop('_disclosure_state',None)
    restricted=introductions._restricted(store,scope)+person_links.restricted_proofs(store,scope)
    held=store._held_claim_ids(scope)
    restricted.extend(c for c in store.list_claims(scope) if c['id'] in held)
    if not source_views.for_claim({'source_refs':[dict(source_id=source['id'],quote=quote)]},
            {source['id']:source},restricted_claims=restricted)['complete']:
        raise RevisionConflict('Historical question span is no longer readable')


def context_catalog(store,scope,source_ids):
    items=[];proofs={}
    for row in workflow.records(store,scope,'historical_correction_context'):
        if row.get('status')!='captured' or row['correction_source_id'] not in source_ids:continue
        claim=store.get_claim(scope,row['claim_id'])
        if not claim or claim['version']!=row['claim_version']:continue
        try:assert_context(store,scope,row)
        except (RevisionConflict,ValidationError):continue
        item={k:deepcopy(row[k]) for k in ('id','claim_id','claim_version','correction_source_id','selected_history_view_id',
            'views_complete','source_versions')}
        item['views']=[{k:deepcopy(v[k]) for k in ('sent_receipt_id','history_view_id','time_view','query_source_id')} for v in row['views']]
        items.append(item);proofs.update(row['source_versions'])
    return dict(items=items,source_versions=proofs)


def assert_catalog(store,scope,source_ids,catalog):
    if context_catalog(store,scope,source_ids)!=catalog:raise RevisionConflict('Captured historical contexts changed')


def _context_month(old,interval,refs,sources,contexts):
    from .retrieval import _CALENDAR,_calendar_fields
    from .store import _calendar_date,_calendar_timezone
    from datetime import date
    quote=interval['period_quote'];match=_CALENDAR.fullmatch(quote) if isinstance(quote,str) else None
    if not match:raise ValidationError('Contextual correction requires a whole month token')
    year,month,day=_calendar_fields(match)
    if year is not None or month is None or not 1<=month<=12 or day is not None:
        raise ValidationError('Only a yearless month may use a sent context')
    proofs=workflow._calendar_proofs(quote,refs,sources,'month')
    context=next((r for r in contexts if r['id']==interval['context_id']),None)
    if (not proofs or not context or context['claim_id']!=old['id'] or context['claim_version']!=old['version']
            or context['correction_source_id'] not in proofs):
        raise ValidationError('Month needs this correction source and captured target')
    chosen=context['selected_history_view_id']
    if not chosen and not context['views_complete']:raise ValidationError('Historical context directory was partial')
    choices={}
    for row in context['views']:
        if chosen and row['history_view_id']!=chosen:continue
        view=row['time_view'];zone=view['calendar_timezone']
        if not view.get('query_start') or not view.get('query_end'):continue
        local=_instant(view['query_start']).astimezone(_calendar_timezone(zone))
        first=date(local.year,month,1).isoformat();last=date(local.year+(month==12),month%12+1,1).isoformat()
        start,end=_calendar_date(first,zone),_calendar_date(last,zone)
        if _instant(start)!=_instant(view['query_start']) or _instant(end)!=_instant(view['query_end']):continue
        choices.setdefault((first,last,zone),[]).append(row['history_view_id'])
    if len(choices)!=1:raise ValidationError('Historical month context is ambiguous or incomplete')
    (first,last,zone),handles=next(iter(choices.items()))
    versions={**context['source_versions'],**{sid:s['version'] for sid,s in proofs.items()}}
    return {key:dict(date=value,precision='month',period_quote=quote,calendar_timezone=zone,
        instant=_calendar_date(value,zone),source_versions=versions,context_id=context['id'],history_view_ids=handles)
        for key,value in (('start',first),('end',last))}

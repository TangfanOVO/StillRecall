"""Trusted, per-turn external generation. No provider, launcher or transport.

A protocol adapter renders a verified template. It never grants access to
memory. The host must serialize permission changes with the actual handoff.
"""
from contextlib import nullcontext
from copy import deepcopy
from functools import wraps
from hashlib import sha256
import json
import time
from secrets import token_hex
from datetime import datetime
from zoneinfo import ZoneInfo

from . import host_requests, host_stream, workflow
from .provenance import merge_versions
from .store import ValidationError, RevisionConflict


def _json(obj):
    try:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
    except (ValueError, TypeError) as exc:
        raise ValidationError('Expected finite JSON data') from exc


def _hash(obj):
    return sha256(_json(obj).encode()).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValidationError(message)


def _id(value):
    _require(type(value) is str and value.strip() and len(value) <= 256, 'Invalid event ID')
    return value


def _locked(fn):
    @wraps(fn)
    def invoke(self, *args, **kwargs):
        with self.host.store._lock:
            if self.closed:
                raise RevisionConflict('External turn closed')
            return fn(self, *args, **kwargs)
    return invoke



# 本地说话日期、带偏移的本地时刻、按本轮时区日历日算的距今天数。不推算引文里所讲事件的日期；
# 缺时间、无时区不猜；同一来源的版本或时间对不上就拒绝继续；表不参与选材、shown_ids 和工具授权。
def _aware(value):
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None and moment.utcoffset() is not None else None


def _source_calendar(memory, recent, meta):
    now = _aware(meta.get('time'))
    try:
        zone = ZoneInfo(meta.get('zone'))
    except (TypeError, ValueError, KeyError, OSError):
        return None
    if now is None:
        return None
    shown = list(recent or ())
    for read in (memory or {}).get('reads', ()):

        # （permission=this_turn_only）是已展示来源的列表，只在这种许可下按列表遍历；别的形状拒绝。
        sources = read.get('sources')
        if isinstance(sources, dict):
            shown.extend(sources.values())
        elif isinstance(sources, list):
            _require(read.get('permission') == 'this_turn_only', 'Unknown source read shape')
            shown.extend(sources)
        else:
            _require(sources is None, 'Unknown source read shape')
        evidence = read.get('evidence')
        evidence = {} if evidence is None else evidence
        _require(isinstance(evidence, dict), 'Unknown evidence shape')
        for package in evidence.values():
            shown.extend(package.get('sources', ()))
    for package in ((memory or {}).get('core_background') or {}).values():
        shown.extend(package.get('sources', ()))
    today, table = now.astimezone(zone).date(), {}
    for source in shown:
        if not isinstance(source, dict) or source.get('quotation_withheld') or source.get('status', 'active') != 'active':
            continue
        sid, moment = source.get('source_id') or source.get('id'), _aware(source.get('occurred_at'))
        if not isinstance(sid, str) or moment is None:
            continue
        stamp = (source.get('version'), source.get('occurred_at'))
        if sid in table:
            _require(table[sid][0] == stamp, 'Source calendar conflict')
            continue
        local = moment.astimezone(zone)
        table[sid] = (stamp, dict(local_date=local.date().isoformat(),
                                  local_time=local.isoformat(timespec='minutes')[11:],
                                  days_before_now=(today - local.date()).days))
    return {sid: entry for sid, (_, entry) in sorted(table.items())}


def _segment(kind, text):
    return dict(kind=kind, ref=kind+':'+_hash(text), text=text)


def _usage(value):
    # Never persist arbitrary provider metadata or text as accounting data.
    if not isinstance(value, dict):
        return 'unknown'
    result = {}
    for key in ('input','output','input_tokens','output_tokens','cache_creation_input_tokens',
                'cache_read_input_tokens','total_tokens'):
        v = value.get(key)
        if type(v) is int and v >= 0:
            result[key] = v
        elif key in ('input','output') and isinstance(v,dict):
            child = _usage({k:n for k,n in v.items() if type(n) is int})
            if child != 'unknown':
                result[key] = child
    return result or 'unknown'


class ExternalGeneration:
    """One trusted host turn. Tool modes are read, quiet or non-memory external.

    allow(name, args) is checked at each use. External tools additionally need
    an independent check_result(name, args, content, is_error) attestation.
    Both are local, side-effect-free host policies. No model-provided policy.
    """

    def __init__(self, host, turn, *, protocol, persona, tools, allow, check_result=None,
                 baseline_source_ids=None):
        self.host, self.turn = host, turn
        self.protocol = protocol
        self.provider, self.template = _id(protocol.provider), _id(protocol.template)
        _require(isinstance(persona, str) and persona.strip() and callable(allow), 'Missing host configuration')
        self.modes = dict(tools)
        _require(sorted(self.modes)==sorted(protocol.tools) and
                 all(v in ('read','quiet','external') for v in self.modes.values()), 'Tool manifest mismatch')
        _require('external' not in self.modes.values() or callable(check_result), 'No external result verifier')
        self.allow, self.check_result = allow, check_result
        self.closed = False
        self._origin = host.store
        self._run_usage = 'unknown'
        self.calls, self.tools, self.events = {}, {}, {}
        self.latest = self.active = self.stream_id = None
        with host.store._lock:
            row = host._turn(turn)
            _require(row['storage'] in ('persist','ephemeral'), 'Decide storage first')
            _require(not getattr(host,'fixed_host_instruction',''), 'Put fixed instructions in the verified persona')
            self.child = row.get('event_kind') == 'followup'
            self.root = row['event']['parent_turn_id'] if self.child else turn
            self.key = 'host-generation-budget:'+self.root
            self.epoch = row['context_epoch']
            self.identity = (host.scope,host.session_id,host.user_id,host.companion_id)
            if self.child:
                _require(not self.modes and not row['allow_recall'] and not row['materials']
                         and not row['host_sources'] and not row['exposures'], 'Followup needs a fresh isolated turn')
                clean = host_requests.clean_context(host,turn)
                self.initial = [_segment('persona',persona), _segment('her',_json(clean))]
            else:
                recent = host.recent_conversation(turn,baseline_source_ids=baseline_source_ids) if row['allow_recall'] else []
                memory = host.answer_materials(turn)
                env = row['envelope']
                meta = dict(time=env['occurred_at'],zone=host.calendar_timezone,
                            channel=row['source_context']['channel'],scene=row['source_context']['scene'])
                if row.get('event_kind'):
                    meta['event_kind'] = row['event_kind']
                calendar = _source_calendar(memory, recent, meta) if row['allow_recall'] else None
                if calendar:
                    meta['source_calendar'] = calendar
                self.initial = [_segment('persona',persona), _segment('material',_json(memory)),
                                _segment('recent',_json(recent)), _segment('host_context',_json(meta)),
                                _segment('her',env['text'])]
            self.bound = host_stream.binding(row)

    def _live(self):
        h = self.host
        row = h._turn(self.turn)
        if ((h.scope,h.session_id,h.user_id,h.companion_id)!=self.identity or
                row['context_epoch']!=self.epoch or host_stream.binding(row)!=self.bound or
                row.get('exposure_overflow') or row['needs_refresh']):
            raise RevisionConflict('Stale or incomplete external context')
        h.answer_materials(self.turn)
        for tool in self.tools.values():
            self._allowed(tool['name'],tool['args'])
        return row

    def _allowed(self,name,args):
        if name not in self.modes or self.allow(name,deepcopy(args)) is not True:
            raise RevisionConflict('Tool not allowed')

    def _prior(self,kind,key,payload):
        fp = _hash(payload)
        old = self.events.get((kind,key))
        if old and old != fp:
            raise RevisionConflict('Changed external event')
        return fp, bool(old)

    def _record(self,call_id,event,entry):
        # Append only bounded, non-prose audit data to the original attempt.
        h = self.host
        row = h._turn(self.turn)
        durable = row['storage']=='persist'
        with h.store._transaction(h.scope) if durable else nullcontext():
            ledger = workflow.read(h.store,h.scope,self.key) if durable else deepcopy(row.get('generation_budget'))
            if not ledger or ledger['status']=='deleted':
                raise RevisionConflict('Erased or missing generation')
            attempt = next((a for a in ledger['attempts'] if a['turn_id']==self.turn
                            and a.get('stream_call_id')==call_id),None)
            if not attempt or attempt['status']=='dispatching':
                raise RevisionConflict('Expected a settled generation')
            audit = attempt['external']
            if event=='usage':
                _require(event not in audit,'Run already accounted')
                audit[event]=entry
            else:
                audit.setdefault('tools',[]).append(dict(event=event,**entry))
                if event=='result':
                    for material in row['materials']:
                        merge_versions(ledger['source_versions'],material['source_versions'])
            if durable:
                workflow.write(h.store,h.scope,self.key,'host_generation_budget',ledger)
            else:
                row['generation_budget']=ledger

    @_locked
    def segments(self):
        self._live()
        return deepcopy(self.initial)

    def _continuable(self,cid):
        parent = self.calls.get(cid)
        _require(cid==self.latest and parent and parent['state']=='verified' and
                 parent['uses'] and not self.child and not self.active,'No verified tool parent')
        return parent

    @_locked
    def prepare_external_generation(self,*,turn,call_id,kind,parent=None,context_refs=()):
        _id(call_id)
        refs = list(context_refs)
        fp,old = self._prior('prepare',call_id,[turn,kind,parent,refs])
        if old:
            return self.calls[call_id]['basis']
        self._live()
        _require(turn==self.turn and refs==[s['ref'] for s in self.initial if s['kind']=='material'],
                 'Unbound material or turn')
        if kind=='continuation':
            self._continuable(parent)
        else:
            _require(parent is None and self.latest is None and
                     (kind=='answer' or (self.child and kind=='followup')), 'Invalid first request')
        basis = token_hex(24)
        self.calls[call_id] = dict(basis=basis,phase='followup' if self.child else kind,
                                   parent=parent,state='prepared')
        self.events['prepare',call_id] = fp
        return basis

    def _compose(self,c,segments):
        if c['parent'] is None:
            _require(not self.latest and len(segments)==len(self.initial)+1
                     and _json(segments[:-1])==_json(self.initial),'Unexpected initial input')
            template = segments[-1]
            history = []
        else:
            p = self._continuable(c['parent'])
            expected = p['segments']+[dict(kind='model_output',ref='call:'+c['parent'])]
            results = []
            for tid in p['uses']:
                t = self.tools.get(tid)
                _require(t and t['call']==c['parent'] and 'result' in t,'Missing tool result')
                expected.append(dict(kind='tool_result',ref='tool_result:'+tid,privileged=t['privileged']))
                results.append(t['result'])
            _require(_json(segments)==_json(expected),'Changed parent, tool order or result')
            template = p['segments'][len(self.initial)]
            history = p['history']+[(p['output'],results)]
        body = self.protocol.render(deepcopy(template),deepcopy(self.initial),deepcopy(history))
        _require(isinstance(body,dict) and body.get('system') and body.get('messages'),'Incomplete request')
        return body,history

    @_locked
    def register_external_request(self,*,basis_id,call_id,segments,tools,template,provider):
        _id(call_id)
        segments = deepcopy(segments)
        fp,old = self._prior('register',call_id,[basis_id,segments,tools,template,provider])
        c = self.calls.get(call_id)
        if old:
            return dict(replay=True,dispatch_token=None,digest=c['digest'])
        _require(c and c['state']=='prepared' and basis_id==c['basis'] and isinstance(segments,list)
                 and not self.active and template==self.template and provider==self.provider
                 and sorted(tools)==sorted(self.modes),'Unregistered basis or provider')
        row = self._live()
        body,history = self._compose(c,segments)
        system = _json(body['system'])
        context = {k:v for k,v in body.items() if k!='system'}
        digest = _hash(body)
        info = dict(request=digest,template=_hash(template),provider=_hash(provider),
                    parent=c['parent'],context_token=self.epoch)
        lease,_ = host_requests._reserve(self.host,self.turn,c['phase'],system,context,call_id,external=info)
        try:
            receipt = self.host.register_request(self.turn,c['phase'],system,context,template_version=template)
            _require(receipt['call_id']==call_id and receipt['context_token']==self.epoch,'Request binding failed')
        except Exception:
            lease[2].update(status='failed',error_type='registration')
            host_requests._settle(self.host,lease)
            raise
        finally:
            # Only phase membership is needed for the send receipt. Do not
            # leave a second copy of the provider history on the host turn.
            row['request_bases'][c['phase']]=None
        row['stream_invocation']['check_external']=self._live
        c.update(state='registered',lease=lease,segments=segments,history=history,digest=digest,body=body)
        self.active = self.latest = call_id
        self.events['register',call_id] = fp
        row['provider_dispatches']=row.get('provider_dispatches',0)+1
        return dict(replay=False,dispatch_token=token_hex(24),digest=digest)

    @_locked
    def expand_request(self,call_id):
        self._live()
        c=self.calls.get(call_id)
        _require(c and 'body' in c,'Request not registered')
        return deepcopy(c['body'])

    @_locked
    def finish_external_generation(self,*,call_id,status,output=None,usage=None,http_attempts='unknown',
                                   output_check='unverified',notes=()):
        output=deepcopy(output)
        fp,old=self._prior('finish',call_id,[status,output,usage,http_attempts,output_check,list(notes)])
        if old:
            return dict(call_id=call_id,status=status,replay=True)
        _require(self.active==call_id and call_id is not None and
                 status in ('succeeded','failed','unknown','not_dispatched') and
                 (http_attempts=='unknown' or type(http_attempts) is int and http_attempts>=0),
                 'Unexpected generation outcome')
        c=self.calls[call_id]
        lease=c['lease']
        verified=(status=='succeeded' and output_check=='verified' and not notes and http_attempts in (1,'unknown') and
                  isinstance(output,list) and all(isinstance(b,dict) and b.get('type') in
                  ('text','tool_use','thinking','redacted_thinking') for b in output))
        uses={}
        if verified:
            for block in output:
                if block['type']=='tool_use':
                    tid=block.get('id')
                    if (not isinstance(tid,str) or not tid.strip() or len(tid)>256 or tid in uses
                            or tid in self.tools or not isinstance(block.get('name'),str) or block['name'] not in self.modes
                            or not isinstance(block.get('input'),dict)):
                        verified=False
                        break
                    uses[tid]=block
        attempt=lease[2]
        attempt.update(status='completed' if verified else 'failed')
        attempt['external'].update(outcome=status,http_attempts=http_attempts,verified=verified,
                                   call_usage=_usage(usage),output=_hash(output),result_event=fp)
        host_requests._settle(self.host,lease)
        self.active=None
        c.update(state='verified' if verified else 'stopped',output=output,uses=uses)
        self.events['finish',call_id]=fp
        return dict(call_id=call_id,status=status,replay=False,verified=verified)

    @_locked
    def register_tool_call(self,*,call_id,tool_use_id,name,args):
        tid=_id(tool_use_id)
        args=deepcopy(args)
        fp,old=self._prior('call',tid,[call_id,name,args])
        if old:
            return dict(ok=True,execute=False,replay=True)
        c=self._continuable(call_id)
        use=c['uses'].get(tid)
        _require(use and name==use['name'] and _json(args)==_json(use['input']),'Wrong tool invocation')
        self._live()
        self._allowed(name,args)
        self._record(call_id,'call',dict(key=_hash(tid),name=_hash(name),args=_hash(args),
                                        position=list(c['uses']).index(tid)))
        self.tools[tid]=dict(call=call_id,name=name,args=args)
        self.events['call',tid]=fp
        return dict(ok=True,execute=True,replay=False)

    def _pending_tool(self,tid):
        t=self.tools.get(tid)
        _require(t and 'result' not in t and not t.get('withheld'),'Tool not awaiting a result')
        self._continuable(t['call'])
        return t

    @_locked
    def read_tool(self,*,tool_use_id):
        """Trusted tool implementation. Arguments come only from the verified call."""
        t=self._pending_tool(tool_use_id)
        mode=self.modes[t['name']]
        _require(mode in ('read','quiet') and 'proof' not in t,'No new read permit')
        row=self._live()
        args=deepcopy(t['args'])
        if mode=='quiet':
            _require(set(args)=={'requests'},'Expected bounded quiet requests')
            result=self.host.read_quiet_raw(self.turn,args['requests'])
        else:
            _require(args and set(args)<={'source_ids','claim_ids'},'Expected bounded ordinary handles')
            result=self.host.read(self.turn,**args)
        _require(result['status']=='ready' and not row.get('exposure_overflow'),'Incomplete tool read')
        self.bound=host_stream.binding(row)
        self._live()
        content=[dict(type='text',text=_json(result))]
        proof=dict(content=content,grant='grant:'+token_hex(24),privileged=mode=='quiet',is_error=False)
        t['proof']=_hash(proof)
        t['read_binding']=self.bound
        return proof

    @_locked
    def register_tool_result(self,*,tool_use_id,content,is_error=False,privileged=False,grant=None):
        tid=_id(tool_use_id)
        payload=dict(content=deepcopy(content),is_error=is_error,privileged=privileged,grant=grant)
        fp,old=self._prior('result',tid,payload)
        if old:
            return dict(ok=True,replay=True)
        t=self._pending_tool(tid)
        try:
            _require(type(privileged) is bool and type(is_error) is bool,'Boolean result flags required')
            self._live()
            if self.modes[t['name']]=='external':
                _require(not privileged and grant is None and
                         self.check_result(t['name'],deepcopy(t['args']),deepcopy(content),is_error) is True,
                         'External tool result not covered')
            else:
                _require(t.get('proof')==fp,'Result does not match the authorized read')
            block=dict(type='tool_result',tool_use_id=tid,content=payload['content'])
            if is_error:
                block['is_error']=True
            self._record(t['call'],'result',dict(key=_hash(tid),result=fp,privileged=privileged,
                                                 read_binding=t.get('read_binding')))
        except Exception:
            t['withheld']=True
            raise
        t.update(result=block,privileged=privileged)
        self.events['result',tid]=fp
        return dict(ok=True,replay=False)

    def _owner_row(self):
        # A tombstone alone cannot authenticate its reader. Use the original
        # still-live reservation. This cannot be reconstructed from an ID.
        h = self.host
        row = h._turns.get(self.turn)
        if (h.store is not self._origin or
                (h.scope,h.session_id,h.user_id,h.companion_id)!=self.identity or
                not row or time.monotonic()>=row['expires_at'] or
                not self.latest or self.calls[self.latest]['lease'][0] is not row):
            raise RevisionConflict('No current owner of this reservation')
        return row

    def _erased(self,key,kind):
        if self._owner_row()['storage']!='persist':
            return False
        item = workflow.read(self.host.store,self.host.scope,key)
        return bool(item and item.get('kind')==kind and item.get('id')==key
                    and item.get('status')=='deleted')

    @_locked
    def usage_summary(self):
        """A snapshot, never an increment. Use total OR known individual counts."""
        self._owner_row()
        rows=[]
        for c in self.calls.values():
            if 'lease' not in c:
                continue
            info=c['lease'][2]['external']
            rows.append(dict(outcome=info.get('outcome','unknown'),
                             http_attempts=info.get('http_attempts','unknown'),
                             usage=deepcopy(info.get('call_usage','unknown'))))
        return dict(reserved=len(rows),calls=rows,total=deepcopy(self._run_usage))

    @_locked
    def record_run_usage(self,*,run_id,usage,call_ids):
        ids=list(call_ids)
        fp,old=self._prior('usage',run_id,[usage,ids])
        _require(run_id==self.turn and ids and not self.active and
                 ids==[cid for cid,c in self.calls.items() if 'lease' in c],
                 'Process usage does not cover registered requests')
        self._owner_row()
        erased=False
        if not old:
            total=_usage(usage)
            try:
                self._record(ids[-1],'usage',dict(run=_hash(run_id),calls=ids,total=total,event=fp))
            except RevisionConflict:
                if not self._erased(self.key,'host_generation_budget'):
                    raise
                erased=True
            self._run_usage=total
            self.events['usage',run_id]=fp
        elif self._erased(self.key,'host_generation_budget'):
            erased=True
        if erased:
            return dict(status='erased',ok=False,replay=old)
        return dict(ok=True,replay=old)

    @_locked
    def open_stream(self,*,turn,host_msg_id):
        _require(turn==self.turn and self.latest,'Stream must match registered turn')
        self.stream_id=self.host.open_stream(turn=turn,host_msg_id=host_msg_id)
        return self.stream_id

    def _stream(self,stream_id):
        _require(stream_id and stream_id==self.stream_id,'Wrong stream')

    @_locked
    def prepare_chunk(self,*,stream_id,call_id,**chunk):
        self._stream(stream_id)
        _require(self.active and self.active==call_id,'No active external generation')
        return self.host.prepare_chunk(stream_id=stream_id,call_id=call_id,**chunk)

    @_locked
    def confirm_chunk(self,*,stream_id,**chunk):
        self._stream(stream_id)
        return self.host.confirm_chunk(stream_id=stream_id,**chunk)

    @_locked
    def finish_stream(self,*,stream_id,status):
        self._stream(stream_id)
        _require(self.active is None,'Settle or mark the pending generation unknown first')
        _require(status in ('complete','partial'),'Invalid stream termination')
        return self._terminal(self.host.finish_stream,stream_id,status=status)

    def _terminal(self,operation,stream_id,**kw):
        self._owner_row()
        try:
            return operation(stream_id=stream_id,**kw)
        except RevisionConflict:
            if not self._erased('host-send:'+self.turn,'host_delivery'):
                raise
            return dict(status='erased')

    @_locked
    def stream_status(self,*,stream_id):
        self._stream(stream_id)
        return self._terminal(self.host.stream_status,stream_id)

    def close(self):
        with self.host.store._lock:
            try:
                if self.active:
                    self.finish_external_generation(call_id=self.active,status='unknown')
            finally:
                self.closed=True
                self.calls.clear()
                self.tools.clear()
                self.events.clear()
                self._run_usage='unknown'
                self.initial.clear()

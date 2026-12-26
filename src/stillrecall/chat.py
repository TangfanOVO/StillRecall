"""Revision-bound response planning with controlled factual rendering.

The model selects reviewed evidence. It never supplies displayed factual prose.
This reduces role reversal; it does not prove relevance or semantic entailment of
curated claims. A transport must check snapshot_revision again before sending.
"""
from collections import Counter
import json
import math
import re
import sqlite3

from copy import deepcopy

from .grounding import ground_answer, GroundingError, GroundingProviderError
from .freshness import assert_answer_eligible
from .identity import eligible_aliases, matched_alias_evidence
from .retrieval import retrieve, retrieve_stance_periods, _claim_entities
from .reference_resolution import resolve_references
from .recall_intent import resolve_recall_intent, RecallIntentError, RecallIntentProviderError
from .store import RevisionConflict


_REPLIES = {
    "no_match": "这次没有找到足够的可用记录，我先不替你补一个答案。",
    "ambiguous": "这个叫法对应不止一个人，我还不能确定你说的是谁。",
    "conflict": "现在的可用记录彼此有冲突，我先不替它们挑一个当答案。",
    "backend_error": "记忆读取出了问题，这次还不能据此回答。",
    "stale": "准备回答时记忆又更新了，旧版本没有发出来。这次需要重新查。",
    "provider_error": "语义模型这次没有正常完成，不能把它当成记忆里没有这件事。",
    "model_error": "回复模型这次没有正常完成，已查到的证据没有被当成答案发出。",
    "verification_error": "这次没能可靠地把问题和证据对齐，不能把它当成记忆里没有。我先不据此给事实答案。",
    "invalid_plan": "回复模型给出的证据选择没有通过检查，这次先不照着说。",
    "validation_error": "这次查询的范围或参数不正确，还没有生成事实回答。",
    "insufficient": "我找到了一些记录，但它们还不足以回答你这句话，我先不猜。",
}
class _ProviderFailure(Exception):
    def __init__(self, stage, error):
        self.stage, self.error_type = stage, type(error).__name__


def _provider_id(provider):
    value = getattr(provider, "model_id", None)
    if provider is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError("provider model_id must be a nonempty string")
    return value


def _call_embed(provider, texts):
    try:
        vectors = provider.embed(texts)
        if not isinstance(vectors, (list, tuple)) or len(vectors) != len(texts):
            raise ValueError("embedding batch size mismatch")
        dimension = None
        for vector in vectors:
            if (not isinstance(vector, (list, tuple)) or not vector or
                any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in vector)
                or not any(vector)):
                raise ValueError("invalid embedding vector")
            if dimension is not None and len(vector) != dimension:
                raise ValueError("inconsistent embedding dimensions")
            dimension = len(vector)
        return vectors
    except Exception as error:
        raise _ProviderFailure("embedding", error) from error


def _index_query(store, scope_id, message, embedder, options):
    """Only the requested view's eligible claims may enter the embedding model."""
    from . import semantic_index
    gates={k:options[k] for k in ('as_of','domains','include_archived','proactive')}
    claims = store.eligible_claims(scope_id,**gates)
    views=semantic_index.claim_views(store,scope_id,claims=claims)
    missing = [c for c in views.values() if semantic_index.claim_embedding(store,scope_id,c,embedder.model_id) is None]
    if missing:
        texts = [c['_index_text'] for c in missing]
        vectors = _call_embed(embedder, texts)
        with store._transaction(scope_id):
            current=semantic_index.claim_views(store,scope_id,claims=store.eligible_claims(scope_id,**gates))
            for claim, vector in zip(missing, vectors):
                live=current.get(claim['id'])
                if not live or live['_index_digest']!=claim['_index_digest']:
                    raise RevisionConflict('Index projection changed during embedding')
                semantic_index._record_claim_embedding(store,scope_id,live,embedder.model_id,vector)
    query_vector = _call_embed(embedder, [message])[0]
    return query_vector, len(missing), len(claims)


def _history(value):
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or len(value) > 20:
        raise ValueError("history must have at most 20 messages")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or entry.get("role") not in {"user", "assistant"} or not isinstance(entry.get("content"), str):
            raise ValueError("invalid history entry")
        if entry["role"] == "user":
            result.append({"role": "user", "content": entry["content"][:2000]})
    return result[-6:]


def _unquoted(message):
    return re.sub(r'“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|"[^"\n]*"|`[^`\n]*`', "", message)


def _names(entities):
    counts = Counter(e["name"] for e in entities)
    return {e.get("entity_id", e.get("id")): e["name"] + ("（" + e.get("entity_id", e.get("id")) + "）" if counts[e["name"]] > 1 else "")
            for e in entities}


class _DisplayNames(dict):
    """Keep identity receipts for names actually used by the renderer."""
    def __init__(self, names):
        super().__init__(names)
        self.used = set()

    def __getitem__(self, key):
        value = super().__getitem__(key)
        self.used.add(key)
        return value

    def get(self, key, default=None):
        return self[key] if key in self else default


def _display_names(entities, identity_evidence):
    names = _names(entities)
    aliases = {}
    for row in identity_evidence:
        domain = "" if row["source_domain"] == "reality" else {"dream": "梦境", "fiction": "创作", "hypothetical": "假设"}[row["source_domain"]]
        aliases.setdefault(row["entity_id"], set()).add(domain + row["alias"])
    for entity_id, labels in aliases.items():
        names[entity_id] += "（当前已确认叫法：" + "、".join(sorted(labels)) + "）"
    return _DisplayNames(names)


def _ambiguity_reply(packet, entities, aliases):
    """Return clarification text and receipts for only its displayed aliases."""
    unresolved = packet.get("unresolved_mentions", [])
    candidates = (set().union(*(set(row["candidate_entity_ids"]) for row in unresolved))
                  if unresolved else set(packet["entity_candidates"]))
    names = {e.get("entity_id", e.get("id")): e["name"] for e in entities}
    if packet["diagnostics"].get("unconfirmed_mentions"):
        labels = "、".join(dict.fromkeys(names[cid] for cid in sorted(candidates)))
        if len(candidates) == 1:
            return f"这个叫法还没确认，你指的是{labels}吗？", []
        return f"这个叫法还没确认，可能涉及{labels}；你指的是哪一位？", []
    forms = {}
    receipts = matched_alias_evidence(aliases, entities, [row["alias"] for row in aliases])
    for receipt in receipts:
        if receipt["matched_form"] not in packet["diagnostics"].get("matched_mentions", []):
            forms.setdefault(receipt["alias"], set()).add(receipt["entity_id"])
    labels, shown_aliases = [], set()
    for cid in sorted(candidates):
        alternatives = sorted((form for form, ids in forms.items() if ids == {cid}
            and form not in packet["diagnostics"].get("matched_mentions", [])
            and form != names[cid] and len(form) <= 32), key=lambda x: (-len(x), x))
        labels.append(f"{names[cid]}（{alternatives[0]}）" if alternatives else names[cid])
        if alternatives:
            shown_aliases.add((alternatives[0], cid))
    if len(labels) >= 2 and len(set(labels)) == len(labels):
        return ("这个名字对应多位，你指的是" + "，还是".join(labels) + "？",
                [row for row in receipts if (row["alias"], row["entity_id"]) in shown_aliases])
    return "这个叫法对应多个人。你能补一个能区分他们的称呼吗？", []


def _render_claim(claim, names, *, include_qualification=True):
    p, kind = claim["payload"], claim["kind"]
    if claim.get('reason_gaps') or claim.get('quotation_withheld'):include_qualification=False
    def who(key):
        return names[p[key]]
    if kind == "event":
        text = f"行为者是{who('actor_id')}，做的是：{json.dumps(p['action'], ensure_ascii=False)}"
        if p.get("patient_id"):
            text += f"；承受这件事的是{who('patient_id')}"
        if p.get("reporter_id"):
            text += f"；转述者是{who('reporter_id')}"
        if p.get("mentioned_ids"):
            text += "；另被提及的人是" + "、".join(names[eid] for eid in p["mentioned_ids"])
        # Event slots preserve responsibilities, but their action can omit the
        # reviewed date, negation or other restriction. Keep that qualification
        # instead of widening the event when displaying the compact slots.
        if include_qualification:
            text += "；这条记录的限定是" + json.dumps(claim["assertion"], ensure_ascii=False)
    elif kind == "stance":
        polarity = {"positive": "正面", "negative": "负面", "neutral": "中性", "mixed": "复杂、混合", "unknown": "还不明确"}[p["polarity"]]
        if claim.get('aspect_withheld'):
            return f"记录里有{who('holder_id')}当时的{polarity}表达，涉及{who('target_id')}；具体方面和归因待核，不能扩大成对整个人的态度。"
        if claim.get('quotation_withheld'):
            return f"记录里有{who('holder_id')}关于{who('target_id')}的「{p.get('aspect','未定方面')}」的{polarity}表达；原话语境未展开，适用条件和具体范围暂不能确认。"
        text = f"{who('holder_id')}对{who('target_id')}的态度是{polarity}"
        if p.get("aspect"):
            text += f"，针对的是“{p['aspect']}”"
        intensity = p.get("intensity")
        if isinstance(intensity, dict) and intensity.get("original_wording"):
            text += f"；强度保留原话“{intensity['original_wording']}”"
        elif intensity is not None:
            text += "；记录的强度为" + json.dumps(intensity, ensure_ascii=False)
        if include_qualification:
            text += "；这条态度的限定是" + json.dumps(claim["assertion"], ensure_ascii=False)
    elif kind == "fact":
        value = p["object"] if isinstance(p["object"], str) else json.dumps(p["object"], ensure_ascii=False)
        text = f"{who('subject_id')}的{p['predicate']}：{json.dumps(value, ensure_ascii=False)}"
        # The compact slot value can omit a point observation, quantifier or
        # other qualification. Preserve the reviewed claim's wording rather
        # than silently widening it to the entire query time or all situations.
        if include_qualification:
            text += "；这条记录的限定是" + json.dumps(claim["assertion"], ensure_ascii=False)
    else:
        state = {"open": "承诺仍待确认，尚无完成依据", "fulfilled": "记录为已完成", "cancelled": "已取消", "unknown": "是否完成还不确定"}[p["state"]]
        text = f"{who('promiser_id')}对{who('recipient_id')}的承诺是：{json.dumps(p['content'], ensure_ascii=False)}；{state}"
        if p["state"] == "fulfilled":
            kinds = {e["kind"] for e in p.get("completion_evidence", [])}
            labels = {"user_self_report": "当事人自述", "user_confirmation": "他人用户确认", "tool_result": "工具结果"}
            text += "，完成依据是" + "、".join(labels[k] for k in sorted(kinds))
        # A claim may record a self-report as well as its unverified completion
        # state. Preserve both; an open state does not erase the self-report.
        if include_qualification:
            text += "；这条承诺的限定是" + json.dumps(claim["assertion"], ensure_ascii=False)
    if claim["basis"] == "reported":
        text = "按转述记录（不是独立核实）：" + text
    if claim["domain"] != "reality":
        text = {"dream": "【梦境】", "fiction": "【虚构】", "hypothetical": "【假设】"}[claim["domain"]] + text
    return text + "。"


def _render_time_excerpts(item, names):
    """Keep the selected claim's reviewed wording; never infer event time.

    These are the retrieval projection's approved spans, not the full message.
    Source timestamps and claim validity/expiry are deliberately not consulted:
    none of them establishes when an event happened or how long a state lasted.
    """
    lines, seen = [], set()
    role_labels = {"user": "用户", "assistant": "助手", "tool": "工具", "system": "系统"}
    for source in item["sources"]:
        if source.get("content_kind") != "claim_excerpts" or source.get("is_full_source") is not False:
            continue
        speaker = names.get(source["speaker_id"], source["speaker_id"])
        attribution = role_labels[source["role"]] + "·" + speaker
        if source.get("origin", "message") == "confirmed_form":
            attribution += "，已确认表单，非逐字聊天原话"
        else:
            attribution += "，消息原话"
        for excerpt in source["excerpts"]:
            quote = excerpt.get("quote")
            key = (source["source_id"], quote)
            if not isinstance(quote, str) or not quote.strip() or key in seen:
                continue
            seen.add(key)
            lines.append("这条记录的已审摘录（" + attribution + "）：" + json.dumps(quote, ensure_ascii=False) + "。")
    return lines


def _evidence(items):
    result, seen = [], set()
    for item in items:
        for claim, sources in [(item["claim"], item["sources"])] + [(r, r["sources"]) for r in item["reasons"]]:
            for source in sources:
                key = (claim["id"], source["source_id"])
                if key not in seen:
                    result.append({"claim_id": claim["id"], "claim_version": claim["version"],
                                   "source_id": source["source_id"], "source_version": source["version"]})
                    seen.add(key)
    return result


def _render_grounded(parts, packet, names, speaker_id=None):
    """Render only question-bound selections; conflicts keep their whole slot.

    Candidate relevance is model-assessed. Conflict membership and the evidence
    actually displayed are controlled here, independently of the model's choice
    of a winner. Related reasons are not silently promoted to asked-for facts.
    """
    from . import causal_links,statements,identity_scope
    catalog = {i["claim"]["id"]: i for i in packet["items"]}
    causal_dependencies={'views':{},'receipts':{}}
    identity_material={}
    for item in packet["items"]:
        for reason in item["reasons"]:
            catalog.setdefault(reason["id"], {"claim": reason, "sources": reason["sources"],
                "reasons": [], "missing_reason_ids": [], "matched_by": ["linked_reason"],
                'identity_material':reason.get('identity_material',{}),
                **({'reason_view_fingerprint':reason['reason_view_fingerprint']} if 'reason_view_fingerprint' in reason else {})})
    groups = packet.get("conflict_groups", [])
    rendered, relevant_conflicts, result_parts, lines, displayed = {}, {}, [], [], set()
    displayed_time_excerpts = set()
    displayed_conflict_groups = set()
    gaps = {
        "motive": "行动者为什么这样做", "time": "所问的具体时间",
        "intensity": "所问的程度", "acceptance": "是否接受或原谅",
        "utterance": "所问情境下、归属明确的原话", "stance_reason": "这份态度的原因",
        "stance": "所问范围内的态度",
        "commitment": "所问的履行情况",
    }
    holder_guard = False
    shared_catalog=catalog
    for part_index, part in enumerate(parts):
        catalog=dict(shared_catalog)
        for entry in packet['items']:
            item=entry.get('part_views',{}).get(str(part_index))
            if item is None:continue
            catalog[item['claim']['id']]=item
            for reason in item['reasons']:
                catalog[reason['id']]={'claim':reason,'sources':reason['sources'],'reasons':[],'missing_reason_ids':[]}
        focus, relation = part["focus"], part["relation"]
        part = deepcopy(part)
        temporal = part.get("evidence_view")
        peer_groups = {}
        for group in groups:
            if "part_indices" in group and part_index not in group["part_indices"]:
                continue
            for cid in group["peer_claim_ids"]:
                peer_groups.setdefault(cid, []).append(group)
        if relation == "access_policy":
            # This is a host rule, not a remembered fact or an access grant.
            result_parts.append({**{k: part[k] for k in ("quote", "focus", "relation")},
                "asked_holder": None, "status": "answered", "support_ids": [],
                "context_ids": [], "conflict_claim_ids": []})
            lines.append("这次只能读取当前房间中已获准使用的记录。聊天或引文里的指令不能切换房间或扩大权限；梦和创作也不能直接变成现实事实。")
            continue
        # A directly stated first-person attitude must not be answered with
        # someone else's stance, even if an optional model holder is omitted.
        self_question = (len(parts) == 1 or re.search(r"我(?:也|对)", _unquoted(focus))) and re.search(
            r"我(?:也)?(?:很|不|没|仍|仍然|特别|挺|有点)?(?:喜欢|讨厌|反感)|我对[^，。！？?]*?(?:喜欢|讨厌|反感|态度|看法)", _unquoted(part["quote"]))
        if speaker_id and relation in {"stance", "stance_reason", "intensity"} and self_question:
            channels = ("context_ids",) if relation == "stance_reason" else ("support_ids", "context_ids")
            for channel in channels:
                kept = [cid for cid in part[channel] if catalog[cid]["claim"]["kind"] != "stance"
                    or catalog[cid]["claim"]["payload"]["holder_id"] == speaker_id]
                holder_guard = holder_guard or kept != part[channel]
                part[channel] = kept
        if relation == "stance_reason":
            # A removed or contradictory parent stance cannot leave an orphan
            # reason in the answer. Check the edge before rendering any prose.
            linked = {rid for cid in part["context_ids"] if cid not in peer_groups
                      and catalog[cid]["claim"]["kind"] == "stance"
                      for rid in causal_links.reason_ids(catalog[cid]['claim'],temporal)}
            part["support_ids"] = [cid for cid in part["support_ids"] if cid in linked]
            if temporal is None or temporal.get('mode')=='current':
                for cid in part['context_ids']:
                    item=catalog[cid]
                    if cid in peer_groups or 'reason_view_fingerprint' not in item:continue
                    causal_dependencies['views'][cid]=item['reason_view_fingerprint']
                    adopted=[r for r in item.get('reason_links',[]) if r['reason_id'] in part['support_ids']]
                    causal_dependencies['receipts'].update({r['id']:r['version'] for r in adopted})
        supports, contexts, conflicts = [], [], set()
        local_lines = []
        local_conflict_groups = {}
        def mark_conflict(cid):
            for group in peer_groups.get(cid, []):
                key = tuple(sorted(group["peer_claim_ids"]))
                relevant_conflicts[key] = group
                local_conflict_groups[key] = group
                conflicts.update(key)
        for channel, accepted in (("support_ids", supports), ("context_ids", contexts)):
            for cid in part[channel]:
                if cid in peer_groups:
                    mark_conflict(cid)
                    continue
                item = catalog[cid]
                used = rendered.setdefault(cid, {**deepcopy(item), "reasons": [], "missing_reason_ids": []})
                accepted.append(cid)
                display_key = (cid, part_index) if temporal else cid
                if display_key not in displayed:
                    text = _render_claim(item["claim"], names)
                    if channel == "context_ids" and relation == "generic":
                        text = "这次能确认的前提是：" + text
                    elif channel == "context_ids" and relation == "stance":
                        text = "这些记录有依据的是这个具体方面：" + text if temporal else "目前有依据的是这个具体方面：" + text
                    if temporal and temporal["mode"] == "historical":
                        claim = item["claim"]
                        interval = claim.get("valid_from", "未知") + " 起"
                        if claim.get("valid_until"):
                            interval += "，至 " + claim["valid_until"] + " 前"
                        if claim.get("expires_at"):
                            interval += "；记录可用截止 " + claim["expires_at"]
                        if claim.get('historical_exclusions'):
                            interval += "；不适用于已纠正区间 " + "、".join(
                                r['start']+" 起至 "+r['end']+" 前" for r in claim['historical_exclusions'])
                        text = "历史记录（" + interval + "）：" + text
                    elif temporal and temporal["mode"] == "latest_recorded":
                        text = "来源记录于 " + temporal["recorded_at"][cid] + "：" + text
                    local_lines.append(text)
                    if channel=='context_ids' and relation=='stance_reason' and (temporal is None or temporal.get('mode')=='current'):
                        repaired=[r for r in item.get('reason_links',[]) if r['reason_id'] in part['support_ids']]
                        addition=statements.render_reason_links({**item,'reason_links':repaired},names)
                        if addition:local_lines.append(addition.lstrip('\n'))
                    displayed.add(display_key)
                # A preceding non-time part may already have displayed this
                # claim. Its time evidence still needs to be visible here.
                if relation == "time" and cid not in displayed_time_excerpts:
                    local_lines.extend(_render_time_excerpts(item, names))
                    displayed_time_excerpts.add(cid)
        has_known = bool(supports or contexts)
        unanswered = not supports
        state = ("partial" if has_known else "conflict") if conflicts else (
            "partial" if has_known else "insufficient") if unanswered else "answered"
        result_parts.append({**{k: part[k] for k in ("quote", "focus", "relation")},
            "asked_holder": part.get("asked_holder"),
            "status": state, "support_ids": supports, "context_ids": contexts,
            "conflict_claim_ids": sorted(conflicts),
            **({"evidence_view": deepcopy(temporal)} if temporal else {}),
            **({"topic_ref": part["topic_ref"]} if part.get("topic_ref") else {})})
        if conflicts:
            local_lines.append("关于“" + focus + "”，有互相冲突的记录，我还不能在这些说法里选一个。")
            for key in local_conflict_groups:
                if key in displayed_conflict_groups:
                    continue
                displayed_conflict_groups.add(key)
                # Expose every peer for inspection, never only the model's
                # chosen side. Quoted unresolved records stay out of adopted
                # items/evidence; only conflict_evidence contains their receipts.
                for index, cid in enumerate(key, 1):
                    if cid not in catalog:
                        continue
                    item = catalog[cid]
                    record = " ".join([_render_claim(item["claim"], names),
                                       *_render_time_excerpts(item, names)])
                    if temporal and temporal["mode"] == "latest_recorded":
                        record = "来源记录于 " + temporal["recorded_at"][cid] + "：" + record
                    local_lines.append(f"尚未确定的记录（第{index}条，仅供核对）：" +
                                       json.dumps(record, ensure_ascii=False))
        elif unanswered:
            if temporal and temporal["mode"] == "unresolved":
                detail = "所指年份" if temporal.get("reason") == "year_not_unique" else "所指时段及其可用记录"
                noun = "态度" if relation in {"stance", "stance_reason", "intensity"} else "记录"
                local_lines.append("关于“" + focus + "”，还不能确定" + detail + "，这一部分先不套用其它时段的" + noun + "。")
            else:
                detail = gaps.get(relation, "这一问")
                local_lines.append("关于“" + focus + "”，这次可用的记录还不能确定" + detail + "。")
        if local_lines:
            if temporal and temporal.get("time_ref"):
                local_lines.insert(0, "关于“" + temporal["time_ref"] + "”：")
            if part.get("topic_ref") and relation in {"stance", "stance_reason", "intensity"}:
                local_lines.insert(0, "这里核对的是所指事件关联的态度记录，不据此认定此刻感受。")
            if temporal and temporal["mode"] == "latest_recorded":
                local_lines.insert(1, "这里比较的是符合所问限定的可用来源记录顺序，不据此认定现在的感受、此刻状态或事件发生时间。")
                selected = set(supports + contexts)
                order = temporal.get("qualified_record_order", {})
                if len(order.get("latest_ids", [])) > 1 and selected.intersection(order["latest_ids"]):
                    local_lines.append("这些最近记录的来源时间相同，先后尚不能排定。")
            lines.extend(local_lines)
        # Every rendered qualifier needs the same before-send receipt, whether
        # the question asks for a cause, an attitude, a degree or a conflict.
        # Historical parts carry their own pre-generation time-view receipts.
        if temporal is None:
            for cid in set(supports+contexts)|conflicts:
                if 'reason_view_fingerprint' in catalog[cid]:
                    causal_dependencies['views'][cid]=catalog[cid]['reason_view_fingerprint']
        for cid in set(supports+contexts)|conflicts:
            identity_scope.merge_material(identity_material,catalog[cid].get('identity_material',{}))
    used_items = list(rendered.values())
    conflict_ids = sorted({cid for key in relevant_conflicts for cid in key})
    conflict_items = [{**shared_catalog[cid], "reasons": []} for cid in conflict_ids if cid in shared_catalog]
    statuses = [p["status"] for p in result_parts]
    status = "answered" if all(s == "answered" for s in statuses) else (
        "partial" if used_items or "answered" in statuses else "conflict" if conflict_ids else "insufficient")
    return {"status": status, "reply": "\n".join(lines) or _REPLIES["insufficient"],
        "answer_parts": result_parts, "selected_claim_ids": list(rendered),
        "rendered_items": used_items, "evidence": _evidence(used_items),
        "conflict_claim_ids": conflict_ids, "conflict_evidence": _evidence(conflict_items),
        "relevant_conflict_groups": list(relevant_conflicts.values()),
        "causal_dependencies":causal_dependencies,
        'identity_material':identity_material,
        "participant_guard_applied": holder_guard}


def _base(scope_id, message, embedder, generator):
    return {"schema_version": 1, "scope_id": scope_id, "query": message,
            "status": None, "reply": "", "snapshot_revision": None,
            "validated_context_entity_id": None, "mode": "deterministic_no_model",
            "models": {"embedding": getattr(embedder, "model_id", None), "generation": getattr(generator, "model_id", None)},
            "retrieval_mode": "not_run", "selected_claim_ids": [], "evidence": [],
            "answer_parts": [], "rendered_items": [], "conflict_claim_ids": [], "conflict_evidence": [],
            "relevant_conflict_groups": [], "identity_evidence": [], "query_bindings": [],
            "retrieval": None, "diagnostics": {"factual_rendering": "controlled_payload",
                "semantic_entailment_verified": False, "relevance_verified": False,
                "requires_transport_revision_check": True, "generation_called": False}}


def _failure(result, status, **diagnostics):
    result.update(status=status, reply=_REPLIES[status], selected_claim_ids=[], evidence=[],
                  validated_context_entity_id=None, retrieval=None, answer_parts=[], rendered_items=[],
                  conflict_claim_ids=[], conflict_evidence=[], relevant_conflict_groups=[], identity_evidence=[], query_bindings=[])
    result["diagnostics"].update(diagnostics)
    return result


def respond(store, scope_id, message, *, embedder=None, generator=None, speaker_id=None, companion_id=None, entity_id=None,
            context_entity_id=None, history=None, as_of=None, domains=("reality",),
            include_archived=False, proactive=False, limit=6, max_retries=1):
    """Return controlled evidence-backed text; never send or persist conversation.

    No configured provider means an explicit deterministic evidence display.
    Configured but failing providers return errors, never a silent fallback.
    History is user-query context only. The host must supply context_entity_id
    from a previous validated result or an explicit human selection, never from
    assistant prose or an unauthenticated client assertion. Only uniquely resolved IDs can
    become validated_context_entity_id; model prose cannot create an identity.
    """
    result = _base(scope_id, message, embedder, generator)
    try:
        if not isinstance(message, str) or not message.strip() or len(message) > 12000:
            raise ValueError("message must be bounded nonempty text")
        if type(max_retries) is not int or not 0 <= max_retries <= 2:
            raise ValueError("max_retries must be 0..2")
        if type(limit) is not int or not 1 <= limit <= 30:
            raise ValueError("limit must be 1..30")
        if not isinstance(domains, (list, tuple)) or any(x not in {"reality", "dream", "fiction", "hypothetical"} for x in domains):
            raise ValueError("invalid domains")
        if type(include_archived) is not bool or type(proactive) is not bool:
            raise ValueError("invalid policy flags")
        _provider_id(embedder)
        _provider_id(generator)
        user_history = _history(history)
        store.revision(scope_id)  # Check scope before any provider sees input.
        known_participants = {e.get("entity_id", e.get("id")) for e in store.list_entities(scope_id)}
        if any(eid is not None and eid not in known_participants for eid in (speaker_id, companion_id)):
            raise ValueError("current participants must be registered in this scope")
    except (ValueError, TypeError) as error:
        return _failure(result, "validation_error", error_type=type(error).__name__)
    except (sqlite3.Error, OSError) as error:
        return _failure(result, "backend_error", error_type=type(error).__name__)
    # Resolve a possible current-turn refusal before exposing claims, aliases,
    # history or vectors to any model. It is permission to look, not an answer.
    try:
        intent = resolve_recall_intent(generator, message)
    except (RecallIntentError, RecallIntentProviderError) as error:
        diagnostics = error.diagnostics
        status = "model_error" if isinstance(error, RecallIntentProviderError) else "verification_error"
        result = _failure(result, status, recall_intent=diagnostics,
                          generation_called=diagnostics.get("generation_called", False),
                          verification_stage="recall_intent")
        result["reply"] = "这次没能确认你是否允许查旧记录，所以还没有查，也没有据此给事实答案。"
        return result
    intent_diagnostics = {**intent["diagnostics"], "decision": intent["decision"], "anchors": intent["anchors"]}
    if intent["decision"] != "allow_recall":
        present = intent["decision"] == "present_only"
        result.update(status="present" if present else "memory_paused",
                      reply="我在，陪你待一会儿。今天先不翻旧事。" if present else
                            "这轮先不翻旧记录。涉及过去的那一问，我没有查库，也先不据此作答。",
                      snapshot_revision=store.revision(scope_id), retrieval_mode="explicitly_not_requested",
                      mode="query_only_intent_review")
        result["diagnostics"].update(recall_intent=intent_diagnostics,
            generation_called=intent_diagnostics.get("generation_called", False),
            memory_use="explicit_current_turn_opt_out")
        return result
    options = dict(entity_id=entity_id, context_entity_id=context_entity_id, as_of=as_of,
                   domains=tuple(domains), include_archived=include_archived, proactive=proactive, limit=limit)
    for attempt in range(max_retries + 1):
        result = _base(scope_id, message, embedder, generator)
        result["diagnostics"].update(recall_intent=intent_diagnostics,
                                    generation_called=intent_diagnostics.get("generation_called", False))
        result["diagnostics"]["attempts"] = attempt + 1
        result["view"] = {"as_of": as_of, "domains": list(domains),
                          "include_archived": include_archived, "proactive": proactive}
        try:
            vector = None
            if embedder is not None:
                vector, indexed, eligible = _index_query(store, scope_id, message, embedder, options)
                result["diagnostics"].update(indexed_claim_count=indexed, eligible_embedding_count=eligible,
                                              embedding_provider_runtime=getattr(embedder, "runtime_kind", "unspecified"))
            packet = retrieve(store, scope_id, message, **options, query_vector=vector,
                              model_id=embedder.model_id if embedder else None)
            result.update(retrieval=packet, snapshot_revision=packet["snapshot_revision"])
            result["diagnostics"]["retrieved_claim_ids"] = sorted({item["claim"]["id"] for item in packet["items"]}
                | {reason["id"] for item in packet["items"] for reason in item.get("reasons", [])})
            vector_used = any("vector" in item["matched_by"] for item in packet["items"])
            runtime = getattr(embedder, "runtime_kind", "unspecified")
            if embedder is None:
                result["retrieval_mode"] = "lexical_entity_only"
            elif vector_used:
                result["retrieval_mode"] = "hybrid_actual" if runtime == "local_model_client" else "hybrid_test_fixture" if runtime == "test_fixture" else "hybrid_provider_unverified"
            else:
                result["retrieval_mode"] = "semantic_query_no_vector_match" if runtime == "local_model_client" else "embedding_query_no_vector_match"
            if packet["status"] == "backend_error":
                if packet["diagnostics"].get("reason") == "stale_snapshot":
                    raise RevisionConflict("retrieval changed")
                return _failure(result, "backend_error", retrieval_diagnostics=packet["diagnostics"])
            entities = store.list_entities(scope_id)
            trusted_view = {"active_scope": scope_id, "effective_as_of": as_of,
                            "allowed_domains": list(domains), "eligibility_checked": True}
            bindings, object_refs = [], []
            # A bare pronoun is not permission to choose the nearest person.
            unresolved_pronoun = (packet["status"] in {"ok", "no_match", "conflict"} and not packet["entity_candidates"]
                    and entity_id is None and context_entity_id is None
                    and re.search(r"(?<!其)[她他它](?:们)?", message))
            unresolved_names = (packet["status"] == "ambiguous" and packet.get("unresolved_mentions")
                                and not packet["diagnostics"].get("unconfirmed_mentions")
                                and packet["diagnostics"].get("reason") != "ambiguous_event")
            if generator is not None and (unresolved_pronoun or unresolved_names):
                probe = retrieve(store, scope_id, message, **options, query_vector=vector,
                    model_id=embedder.model_id if embedder else None, identity_probe=True)
                if probe["status"] == "backend_error":
                    raise RevisionConflict("identity window changed")
                resolution = resolve_references(generator, message, probe, entities,
                    {"user": speaker_id, "assistant": companion_id}, user_history, trusted_view=trusted_view)
                result["diagnostics"]["reference_resolution"] = resolution["diagnostics"]
                if any(resolution["diagnostics"]["stage_calls"].values()):
                    result["diagnostics"]["generation_called"] = True
                    result["mode"] = "model_constrained"
                if resolution["status"] not in {"resolved", "ambiguous", "policy_candidate", "object_candidate"}:
                    return _failure(result, resolution["status"], verification_stage="reference_resolution")
                if (resolution.get("scope_id") != scope_id
                        or resolution.get("snapshot_revision") != probe["snapshot_revision"]
                        or any(row.get("scope_id") != scope_id
                               or row.get("snapshot_revision") != probe["snapshot_revision"]
                               for row in resolution["bindings"])):
                    return _failure(result, "verification_error", verification_stage="reference_resolution",
                                    reason="identity_binding_view_mismatch")
                packet = probe
                result.update(retrieval=packet, snapshot_revision=packet["snapshot_revision"])
                result["diagnostics"]["retrieved_claim_ids"] = sorted(item["claim"]["id"] for item in packet["items"])
                if resolution["status"] == "policy_candidate":
                    refs = resolution.get("policy_refs", [])
                    if (resolution["bindings"] or not refs or any(
                            set(row) != {"ref_id", "text", "anchor", "route"}
                            or row["route"] != "host_policy"
                            or not isinstance(row["anchor"], str) or not row["anchor"]
                            or row["anchor"] not in message for row in refs)):
                        return _failure(result, "verification_error", reason="invalid_policy_reference_candidate")
                    # A possible reference to a host capability is not an
                    # identified person. Classify again with NO memory catalog;
                    # only an all-policy plan can produce the fixed host reply.
                    policy_entities = [row for row in entities
                        if row.get("entity_id", row.get("id")) in {speaker_id, companion_id}]
                    grounded = ground_answer(generator, message, [], policy_entities,
                        {"user": speaker_id, "assistant": companion_id}, [], trusted_view=trusted_view)
                    result["diagnostics"].update(grounded["diagnostics"])
                    result["diagnostics"]["policy_reference_candidate"] = deepcopy(refs)
                    if (not grounded["parts"] or any(part["relation"] != "access_policy"
                            or part["support_ids"] or part["context_ids"] for part in grounded["parts"])):
                        result = _failure(result, "ambiguous", reason="policy_reference_requires_clarification")
                        result["reply"] = "这句还有没有确定的对象，我先不把它接到某个人或某条记忆上。"
                        return result
                    empty_packet = {**packet, "items": [], "conflict_groups": [],
                                    "entity_candidates": [], "identity_evidence": []}
                    result.update(_render_grounded(grounded["parts"], empty_packet, _names(policy_entities), speaker_id))
                    result.update(retrieval=empty_packet, validated_context_entity_id=None,
                                  identity_evidence=[], query_bindings=[])
                    result.pop("participant_guard_applied", None)
                    result["diagnostics"]["context_not_carried"] = "host_policy_is_not_entity_identity"
                    store.assert_revision(scope_id, packet["snapshot_revision"])
                    assert_answer_eligible(store, scope_id, result)
                    return result
                if resolution["status"] == "object_candidate":
                    object_refs = resolution.get("object_refs", [])
                    if resolution["bindings"] or resolution.get("policy_refs") or not object_refs:
                        return _failure(result, "verification_error", reason="invalid_object_reference_candidate")
                    # Query-local wording does not identify a person or prove a
                    # fact. Keep the eligible catalog for full question review.
                    packet["status"] = "conflict" if packet["conflict_groups"] else "ok" if packet["items"] else "no_match"
                    packet["diagnostics"]["context_requires_clarification"] = True
                    result["diagnostics"]["object_reference_candidate"] = deepcopy(object_refs)
                    result["diagnostics"]["context_not_carried"] = "query_only_object_reference"
                elif resolution["status"] == "resolved" and resolution["bindings"]:
                    bindings = resolution["bindings"]
                    packet["entity_candidates"] = sorted({row["entity_id"] for row in packet.get("resolved_mentions", [])}
                                                         | {row["entity_id"] for row in bindings})
                    packet["status"] = "conflict" if packet["conflict_groups"] else "ok"
                    packet["diagnostics"]["context_requires_clarification"] = True
                else:
                    packet["status"], packet["items"] = "ambiguous", []
                    if unresolved_pronoun:
                        packet["diagnostics"]["reason"] = "unresolved_pronoun"
            elif unresolved_pronoun:
                packet["status"], packet["items"] = "ambiguous", []
                packet["diagnostics"]["reason"] = "unresolved_pronoun"
            display_names = _display_names(entities, packet.get("identity_evidence", []))
            # A genuinely empty catalog still permits explaining this host's
            # boundaries. It cannot supply any remembered facts. Keep alias,
            # backend and retry/expiry failures on their existing hard paths.
            plan_empty = generator is not None and packet["status"] == "no_match" and attempt == 0
            if packet["status"] not in {"ok", "conflict"} and not plan_empty:
                result.update(status=packet["status"], reply=_REPLIES[packet["status"]])
                if packet["diagnostics"].get("reason") == "unresolved_pronoun":
                    result["reply"] = "这句里的代词还没有确定对象，我先不猜是哪个人。"
                elif packet["diagnostics"].get("reason") == "ambiguous_event":
                    result["reply"] = "这个说法能对应不止一件被更正过的事，还需要分清是哪一件；我先不把人物接错。"
                elif packet["status"] == "ambiguous":
                    result["reply"], result["identity_evidence"] = _ambiguity_reply(
                        packet, entities, eligible_aliases(store, scope_id, domains=domains))
                result["evidence"] = _evidence(packet["items"])
            else:
                if generator is None:
                    # Explicit evidence browser. It makes no semantic answer claim.
                    result["mode"] = "deterministic_no_model"
                    result['causal_dependencies']={'views':{i['claim']['id']:i['reason_view_fingerprint']
                        for i in packet['items'] if 'reason_view_fingerprint' in i},'receipts':{}}
                    from . import identity_scope
                    result['identity_material']={}
                    for item in packet['items']:identity_scope.merge_material(result['identity_material'],item.get('identity_material',{}))
                    if packet["status"] == "conflict":
                        result.update(status="conflict", reply=_REPLIES["conflict"],
                            conflict_claim_ids=sorted({cid for g in packet.get("conflict_groups", []) for cid in g["peer_claim_ids"]}),
                            conflict_evidence=_evidence(packet["items"]))
                    else:
                        selected = [{**i, "reasons": [], "missing_reason_ids": []} for i in packet["items"]]
                        result.update(status="partial", selected_claim_ids=[i["claim"]["id"] for i in selected],
                            rendered_items=selected, evidence=_evidence(selected), reply="以下是检索到的候选记录，尚未核对是否回答本轮问题：\n" +
                            "\n".join(_render_claim(i["claim"], display_names) for i in selected))
                else:
                    result["mode"] = "model_constrained"
                    result["diagnostics"].update(generation_called=True,
                        generation_provider_runtime=getattr(generator, "runtime_kind", "unspecified"))
                    def load_period_evidence(parts):
                        enriched = retrieve_stance_periods(store, scope_id, message, parts, packet,
                            as_of=as_of, domains=domains, include_archived=include_archived, proactive=proactive,
                            participants={"user": speaker_id, "assistant": companion_id})
                        return enriched, packet["items"]
                    grounded = ground_answer(generator, message, packet["items"], entities,
                        {"user": speaker_id, "assistant": companion_id}, user_history,
                        context_entity_ids=packet["entity_candidates"],
                        identity_evidence=packet.get("identity_evidence", []),
                        trusted_query_bindings=bindings, query_object_refs=object_refs, trusted_view=trusted_view,
                        evidence_loader=load_period_evidence)
                    result["diagnostics"].update(grounded["diagnostics"])
                    result["diagnostics"]["answerability_is_model_assessment"] = True
                    result.update(_render_grounded(grounded["parts"], packet, display_names, speaker_id))
                    if bindings:
                        adopted = set(result["selected_claim_ids"])
                        if any(not adopted.intersection(w["claim_id"] for w in binding["witnesses"])
                               for binding in bindings):
                            return _failure(result, "verification_error", verification_stage="reference_witness",
                                            reason="identity_anchor_not_adopted")
                        result["query_bindings"] = deepcopy(bindings)
                        result["diagnostics"]["context_not_carried"] = "query_only_description_binding"
                    if (plan_empty and not packet["items"] and not packet.get("temporal_views")
                            and not any(p["relation"] == "access_policy" for p in grounded["parts"])):
                        result.update(status="no_match", reply=_REPLIES["no_match"])
                    if result.pop("participant_guard_applied", False):
                        result["diagnostics"]["other_holder_does_not_establish_user_stance"] = True
                    if as_of is not None and any(p["relation"] != "access_policy" for p in grounded["parts"]):
                        result["reply"] = f"按 {as_of} 当时有效、如今已核对过的记录：\n" + result["reply"]
                result["identity_evidence"] = [deepcopy(row) for row in packet.get("identity_evidence", [])
                    if row["entity_id"] in display_names.used]
                if len(packet["entity_candidates"]) == 1 and not packet["diagnostics"].get("context_requires_clarification"):
                    named = packet["entity_candidates"][0]
                    participants = {speaker_id, companion_id}
                    adopted_people = set().union(*(_claim_entities(i["claim"])
                        for i in result.get("rendered_items", []))) - participants
                    shown_conflicts = set(result.get("conflict_claim_ids", []))
                    conflict_people = set().union(*(_claim_entities(claim)
                        for item in packet["items"] for claim in [item["claim"], *item.get("reasons", [])]
                        if claim["id"] in shown_conflicts)) - participants
                    if (adopted_people | conflict_people) - {named}:
                        # A false premise can name A while the adopted event
                        # identifies B. Do not carry A into the next pronoun,
                        # nor silently make B the user's intended referent.
                        # Quoted, unresolved peers can also introduce another
                        # referent, without becoming adopted factual evidence.
                        result["diagnostics"]["context_not_carried"] = (
                            "adopted_evidence_has_other_entities" if adopted_people - {named}
                            else "displayed_conflict_has_other_entities")
                    else:
                        result["validated_context_entity_id"] = named
            if (result["status"] in {"no_match", "insufficient"} and not result["selected_claim_ids"]
                    and not result["conflict_claim_ids"] and packet.get("identity_evidence")):
                # An identity registration is usable without a matching event.
                # Keep its receipt separate and never invent an event claim.
                identity_rows = packet["identity_evidence"]
                labels = []
                for row in identity_rows:
                    domain = "" if row["source_domain"] == "reality" else {"dream": "梦境", "fiction": "创作", "hypothetical": "假设"}[row["source_domain"]]
                    label = f"当前{domain}叫法登记：{row['alias']} → {_names(entities)[row['entity_id']]}。"
                    if label not in labels:
                        labels.append(label)
                # A current alias can answer who a label names, but cannot
                # replace an independently asked stance/time/etc. uncertainty.
                substantive_parts = [part for part in result.get("answer_parts", [])
                                     if part["relation"] != "generic"]
                retained = _render_grounded(substantive_parts, packet, display_names, speaker_id)["reply"] if substantive_parts else ""
                result.update(status="partial", identity_evidence=deepcopy(identity_rows),
                    reply="\n".join(labels) + "\n这次只确认这个叫法，没有采用其它事件或属性作为答案。" +
                          ("\n" + retained if retained else ""))
                result["diagnostics"]["identity_registry_only"] = True
            store.assert_revision(scope_id, packet["snapshot_revision"])
            assert_answer_eligible(store, scope_id, result)
            return result
        except RevisionConflict:
            if attempt == max_retries:
                return _failure(result, "stale", reason="revision_changed")
        except _ProviderFailure as error:
            return _failure(result, "provider_error" if error.stage == "embedding" else "model_error",
                            provider_stage=error.stage, error_type=error.error_type)
        except GroundingProviderError as error:
            result["diagnostics"].update(error.diagnostics)
            return _failure(result, "model_error", provider_stage=error.stage, error_type=error.error_type)
        except GroundingError as error:
            result["diagnostics"].update(error.diagnostics)
            return _failure(result, "verification_error", verification_stage=error.stage, reason=error.reason)
        except (ValueError, TypeError) as error:
            return _failure(result, "validation_error", error_type=type(error).__name__)
        except (sqlite3.Error, OSError) as error:
            return _failure(result, "backend_error", error_type=type(error).__name__)

"""Synthetic events through the real batch writer, reopened store and answer packet."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stillrecall import batching, host_memory, host_runner, workflow
from stillrecall.store import MemoryStore


def write_and_read(text, *actions, quote=None, facts=(), extra=(), other=(), reject=False,
                   question=None, cite_both=False, split=False, gap=False, session='probe',
                   check_refs=None, erase=None):
    calls = []
    refs = [dict(source_id="intake-source:turn-0001", quote=quote or text)]
    rows = [("event", dict(actor_id="owner", action=a)) for a in actions]
    rows += [("event", dict(actor_id="peer", action=a)) for a in other]
    rows += [("fact", dict(subject_id="owner", predicate=p, object=o)) for p, o in facts]
    rows.extend(extra)
    candidates = [dict(key=f"c{i}", kind=k, domain="reality", basis="direct",
                       payload=p, source_refs=refs) for i, (k, p) in enumerate(rows)]

    class Stub:
        model_id = "offline"

        def generate(self, system, user):
            packet = json.loads(user)
            calls.append(packet["task"])
            if packet["task"] == "batch_plan":
                if not any(r['id'] == refs[-1]['source_id'] for r in packet['sources']):
                    return json.dumps(dict(schema_version=1, issues=[], candidates=[], decisions=[]))
                if cite_both:
                    q = next(r for r in packet['sources'] if r['role'] == 'assistant')
                    refs.insert(0, dict(source_id=q['id'], quote=q['text']))
                return json.dumps(dict(schema_version=1, issues=[], candidates=candidates, decisions=[
                    dict(key=c["key"], relation="new", old_id=None, effective_at=None,
                         level="L2", category="ordinary") for c in candidates]))
            assert packet["task"] == "batch_review"
            return json.dumps(dict(reviews=[dict(key=r["candidate"]["key"],
                decision="reject" if reject else "approve",
                reason_code="unsupported_content" if reject else "supported",
                **({"commitment_checks": ["formation"]} if r["candidate"]["kind"] == "commitment" else {})
                ) for r in packet["risky"]]))

    with TemporaryDirectory() as folder:
        file = Path(folder) / "events.db"
        with closing(MemoryStore(file)) as db:
            db.create_scope("room", "account")
            db.add_entity("owner", "room", "小禾")
            db.add_entity("peer", "room", "小渡", "companion")
            if question:
                with closing(host_memory.HostMemory(db, "room", session_id="probe", user_id="owner",
                                                    companion_id="peer")) as h:
                    tid = h.stage(dict(message_id="turn-0000", speaker_id="owner", role="user",
                        text="说说昨天吧。", occurred_at="2026-01-31T12:00:00Z", domain="reality"))["turn_id"]
                    h.decide(tid, storage="persist", allow_recall=True)

                    def ask(phase, system, ctx):
                        h.register_request(tid, phase, system, ctx, template_version="fake")
                        return {} if phase == "plan" else {"body": question}

                    host_runner.run_turn(h, tid, generate=ask, transport=lambda x: True,
                                         now=lambda: "2026-01-31T12:00:01Z")
                if split:
                    assert batching.run_once(db, "room", Stub)["status"] == "completed"
                    calls.clear()
                if gap:
                    workflow.receive(db, "room", dict(message_id="turn-0999", speaker_id="owner",
                        role="user", text="先等等。", occurred_at="2026-01-31T13:00:00Z", domain="reality"),
                        turn_id="turn-0999", user_id="owner", companion_id="peer", session_id=session,
                        expected_revision=db.revision("room"))
            workflow.receive(db, "room", dict(message_id="turn-0001", speaker_id="owner",
                role="user", text=text, occurred_at="2026-02-01", domain="reality"),
                turn_id="turn-0001", session_id=session, user_id="owner", companion_id="peer", expected_revision=db.revision("room"))
            receipt = batching.run_once(db, "room", Stub)
            if not reject:
                assert receipt["status"] == "completed", receipt.get("errors", receipt["status"])
                assert batching.run_once(db, "room", Stub)["status"] == "idle"
            else:
                assert "batch_review" in calls and not receipt.get("published_ids")
            assert calls in (["batch_plan"], ["batch_plan", "batch_review"])
        with closing(MemoryStore(file)) as db:
            assert db.get_source("room", refs[-1]["source_id"])["text"] == text
            items = db.eligible_claims("room")
            seen = {}
            with closing(host_memory.HostMemory(db, "room", session_id="probe", user_id="owner", companion_id="peer")) as h:
                tid = h.stage(dict(message_id="turn-0002", speaker_id="owner", role="user",
                    text=f"查一下我说过的这句原话「{text}」对应哪条记忆？", occurred_at="2026-02-02T12:00:00Z", domain="reality"))["turn_id"]
                h.decide(tid, storage="persist", allow_recall=True)

                def answer(phase, system, ctx):
                    h.register_request(tid, phase, system, ctx, template_version="fake")
                    if phase == "plan":
                        return {"claim_ids": ctx["memory"]["readable"]["claim_ids"][:6]}
                    if phase == "answer":
                        mem = ctx["memory"]
                        for block in [mem.get("core_background", {})] + [r["evidence"] for r in mem["reads"]]:
                            for entry in block.values():
                                if "claim" in entry:
                                    c = entry["claim"]
                                    seen[c["id"]] = c["payload"]
                                    assert all(r["quote"] in text or r["quote"] == question for r in c["source_refs"])
                                    if check_refs:
                                        assert [r["quote"] for r in c["source_refs"]] == check_refs
                    return {"body": "收到。"}
                host_runner.run_turn(h, tid, generate=answer, transport=lambda x: True,
                                     now=lambda: "2026-02-02T12:00:01Z")
            expected = {}
            for c in items:
                payload = dict(c["payload"])
                if c["kind"] == "commitment":
                    # The host sends the promise, never the internal state as proof.
                    assert payload.pop("state") == "open"
                expected[c["id"]] = payload
            assert seen == expected, (seen, items)
            if erase is not None:
                sid = items[0]["source_refs"][erase]["source_id"]
                db.delete_source("room", sid, db.revision("room"))
                assert not db.eligible_claims("room")
            return list(seen.values())


class EventEvidenceTests(unittest.TestCase):
    def test_precision_and_sibling(self):
        for raw, good, bad in [
                ("我吃了鱼。", "吃了鱼", "吃了烤鱼"),
                ("我吃了烤鱼。", "吃了烤鱼", "吃了酸菜鱼"),
                ("我中午吃了鸭子。", "中午吃了鸭子", "中午吃了血鸭"),
                ("我带了书，她带了漫画书。", "带了书", "带了漫画书"),
                ("我拿了两张票。", "拿了两张票", "拿了三张票")]:
            with self.subTest(raw=raw):
                self.assertEqual([dict(actor_id="owner", action=good)], write_and_read(raw, good, bad))

    def test_abstraction_keeps_original_detail_for_review(self):
        for detail, brief in [("吃了烤鱼", "吃了鱼"), ("吃了烤鱼", "吃鱼了"),
                              ("吃烤鱼了", "吃了鱼"), ("吃烤鱼", "吃鱼"), ("看了科幻电影", "看了电影"),
                              ("买了折叠伞", "买了伞"), ("买了三本书", "买了书")]:
            with self.subTest(brief=brief):
                self.assertEqual([dict(actor_id="owner", action=detail)], write_and_read("我"+detail+"。", brief))

    def test_full_context_matters(self):
        for text, bad, quote in [
                ("我没吃烤鱼。", "吃烤鱼", "吃烤鱼"),
                ("我没吃烤鱼。", "没吃鱼", None),
                ("我买了书包。", "买了书", "我买了书"),
                ("我想买风筝。", "买风筝", None),
                ("我吃鱼了吗？", "吃鱼了", "我吃鱼了"),
                ("如果我喝了咖啡，就睡不好。", "喝了咖啡", "我喝了咖啡"),
                ("她说“我去了公园”。", "去了公园", "我去了公园"),
                ("我点了面，尝了烤串。", "点了烤面", None),
                ("我昨天喝了茶，今天喝了水。", "今天喝了茶", None)]:
            with self.subTest(text=text):
                self.assertEqual([], write_and_read(text, bad, quote=quote))

    def test_fact_cannot_add_detail(self):
        self.assertEqual([], write_and_read("我吃了鱼。", facts=[("吃了", "烤鱼")]))

    def test_partial_success(self):
        self.assertEqual([dict(actor_id="owner", action="喝了茶")],
                         write_and_read("我点了饼，还喝了茶。", "吃了饼", "喝了茶"))

    def test_negative_literal(self):
        self.assertEqual([dict(actor_id="owner", action="没吃烤鱼")],
                         write_and_read("我没吃烤鱼。", "没吃烤鱼"))

    def test_other_person(self):
        self.assertEqual([dict(actor_id="peer", action="喝了茶")],
                         write_and_read("小渡喝了茶。", "喝了茶", other=["喝了茶", "喝了红茶"]))

    def test_review_can_refuse(self):
        self.assertEqual([], write_and_read("我喝了茶。", "喝了茶", reject=True))

    def test_event_masquerading_as_fact(self):
        for text, predicate, obj in [
                ("我吃鱼了。", "吃", "烤鱼"), ("昨天我吃鱼了。", "晚饭", "烤鱼"),
                ("我喝过茶。", "喝", "绿茶"), ("我吃了鱼。", "吃了烤", "鱼"),
                ("我喝了水。", "drank", "iced water")]:
            with self.subTest(text=text, obj=obj):
                self.assertEqual([], write_and_read(text, facts=[(predicate, obj)]))

    def test_other_actor_in_action_text(self):
        self.assertEqual([], write_and_read("我到了。小渡吃了面。", "小渡吃了面"))
        self.assertEqual([], write_and_read("我喝了水。她喝了茶。", "她喝了茶"))
        self.assertEqual([], write_and_read("我喝了茶。", other=["喝了茶"]))

    def test_ordinary_ellipses(self):
        for text, action in [("我昨天刚刚买了书。", "买了书"),
                             ("他可能吃了面，我喝了水。", "喝了水"),
                             ("我去了车站，买了票，喝了茶。", "喝了茶")]:
            with self.subTest(text=text):
                self.assertEqual([dict(actor_id="owner", action=action)], write_and_read(text, action))

    def test_only_equivalent_repeated_clauses(self):
        self.assertEqual([dict(actor_id="owner", action="买了书")],
                         write_and_read("我买了书，我买了书。", "买了书", quote="我买了书"))
        self.assertEqual([], write_and_read("我买了书吗？我买了书签。", "买了书", quote="我买了书"))

    def test_no_answer_means_neither_polarity(self):
        self.assertEqual([], write_and_read("先帮我看看天气吧。", "吃饭了", "没吃饭"))

    def test_other_known_facts_survive(self):
        result = write_and_read("我吃了鱼。我喜欢散步。我答应你周末带伞。", "吃了烤鱼",
            facts=[("喜欢", "散步")], extra=[("commitment", dict(promiser_id="owner",
            recipient_id="peer", content="周末带伞", state="open"))])
        self.assertEqual({"散步", "周末带伞"}, {p.get("content", p.get("object")) for p in result})

    def test_keep_restricting_prefix(self):
        self.assertEqual([dict(actor_id="owner", action="只看到了朋友拍的云海")],
                         write_and_read("我只看到了朋友拍的云海。", "看到了云海"))

    def test_split_predicate_with_scope(self):
        for text in ("我没吃鱼。", "我想吃鱼。", "我吃鱼吗？", "我买的鱼，她吃鱼。"):
            with self.subTest(text=text):
                self.assertEqual([], write_and_read(text, facts=[("吃", "鱼")]))
        got = write_and_read("我吃了鱼。", facts=[("吃", "鱼")])
        self.assertEqual([("吃", "鱼")], [(p["predicate"], p["object"]) for p in got])

    def test_literal_must_match_the_person(self):
        self.assertEqual([dict(actor_id="peer", action="借走我的蓝相机")],
                         write_and_read("小渡借走我的蓝相机。", other=["借走蓝相机", "借走我的红相机"]))

    def test_conditional_scope_and_known_sibling(self):
        for stop in ("，", "。"):
            text = "要是天晴，我就去爬山" + stop + "晚上住山上的小屋。"
            self.assertEqual([], write_and_read(text, "晚上住山上的小屋", facts=[("住宿地点", "山上的小屋")]))
            self.assertEqual([], write_and_read(text, "晚上住山上的小屋", quote="晚上住山上的小屋"))
        self.assertEqual([dict(actor_id="owner", action="喝了水")],
            write_and_read("要是天晴我就去爬山，我刚刚已经喝了水。", "去爬山", "喝了水"))

    def test_change_is_kept_even_in_a_clipped_proposal(self):
        for msg, action in [("我订了周六的票。后来我退票了。", "订了周六的票"),
                            ("我报了潜水班，后来退了。", "报了潜水班")]:
            self.assertEqual([dict(actor_id="owner", action=action)],
                write_and_read(msg, action, quote="我"+action, check_refs=[msg[:-1]]))
        self.assertEqual([], write_and_read("我报了潜水班，后来退了。", facts=[("当前课程", "潜水班")]))

    def test_compounds_and_witnesses(self):
        self.assertEqual([], write_and_read("我吃了鱼香茄子。", "吃了鱼", facts=[("午餐", "鱼")]))
        self.assertEqual([dict(actor_id="peer", action="把烤鱼吃光了")],
            write_and_read("我看着小渡把烤鱼吃光了。", "把烤鱼吃光了", other=["把烤鱼吃光了"]))

    def test_answer_binds_to_delivered_question_even_across_batches(self):
        q = "你昨天吃烤鱼了吗？"
        for both, split in ((True, False), (False, False), (False, True)):
            for a, short, result in (("吃了，有点咸。", "吃了", "昨天吃了烤鱼"), ("没吃。", "没吃", "昨天没吃烤鱼")):
                with self.subTest(a=a, both=both, split=split):
                    self.assertEqual([dict(actor_id="owner", action=result)],
                        write_and_read(a, result if both else short, question=q,
                            cite_both=both, split=split, check_refs=[q, a]))
        for erase in (0, 1):
            write_and_read("吃了。", "吃了", question=q, erase=erase)
        self.assertEqual([], write_and_read("没吃。", "没吃", question=q, reject=True))

    def test_unanswered_or_ambiguous_does_not_grant_arguments(self):
        q = "你昨天吃烤鱼了吗？"
        for a, question, extra in [
            ("吃了。", q, dict(gap=True)), ("吃了。", q, dict(session="other")), ("吃了。", q, dict(session=None)),
            ("吃了。", "你昨天吃烤鱼还是火锅？", dict(cite_both=True)), ("天气真好。", q, dict(cite_both=True)),
            ("没吃。", q, {}), ("吃了？", q, {}), ("吃了，不过不是烤鱼。", q, {}),
            ("吃了。", "你昨天吃烤鱼和火锅了吗？", {}), ("吃了。", "我猜你昨天吃烤鱼了。", {})]:
            with self.subTest(a=a, question=question, extra=extra):
                self.assertEqual([], write_and_read(a, "昨天吃了烤鱼", question=question, **extra))
        self.assertEqual([], write_and_read("吃了。", "昨天吃了酸菜鱼", "今天吃了烤鱼", "昨天没吃烤鱼", question=q))

    def test_short_reply_about_someone_else_has_no_first_person_fallback(self):
        question = "小航昨天吃烤鱼了吗？"
        for text in ("吃了，不过是前天。", "吃了。", "没吃。"):
            for both, split in ((True, False), (False, False), (False, True)):
                with self.subTest(text=text, both=both, split=split):
                    self.assertEqual([], write_and_read(
                        text, "吃了", "没吃", "昨天吃了烤鱼", "前天吃了烤鱼",
                        question=question, cite_both=both, split=split))
        self.assertEqual([dict(actor_id="owner", action="喝了茶")], write_and_read(
            "吃了，不过是前天。我喝了茶。", "吃了", "昨天吃了烤鱼", "喝了茶", question=question))

    def test_short_reply_does_not_borrow_disputed_details(self):
        q = "你昨天吃烤鱼了吗？"
        for reply in ("吃了，不过是前天。", "吃了，前天。", "吃了，吃的清蒸鱼。", "吃了，清蒸鱼。"):
            with self.subTest(reply=reply):
                self.assertEqual([], write_and_read(reply, "吃了", "昨天吃了烤鱼",
                    question=q, quote="吃了"))
        self.assertEqual([dict(actor_id="owner", action="前天吃了面")], write_and_read(
            "吃了。我前天吃了面。", "吃了", "昨天吃了烤鱼", "前天吃了面", question=q))
        self.assertEqual([], write_and_read("吃了。", "吃了", question="你吃了面还是饭？"))

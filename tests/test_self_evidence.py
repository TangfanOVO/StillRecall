"""Fictional replies. Even a reviewer that approves everything must respect authorship."""
import json
import unittest

from stillrecall import batching, intake, workflow
from stillrecall.store import MemoryStore


def preference(key, value, quote, predicate="喜欢", basis="direct"):
    return dict(key=key, kind="fact", domain="reality", basis=basis,
                payload=dict(subject_id="owner", predicate=predicate, object=value, cardinality="multiple"),
                source_refs=[dict(source_id="intake-source:turn-0001", quote=quote)])


class Agree:
    model_id = "offline"

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def generate(self, system, user):
        packet = json.loads(user)
        task = packet["task"]
        self.calls.append(task)
        if task == "batch_plan":
            return json.dumps(dict(schema_version=1, issues=[], candidates=self.rows, decisions=[
                dict(key=r["key"], relation="new", old_id=None, effective_at=None,
                     level="L2", category="stable_preference") for r in self.rows]))
        assert task == "batch_review"
        return json.dumps(dict(reviews=[dict(key=r["candidate"]["key"], decision="approve",
                                             reason_code="supported") for r in packet["risky"]]))


class SelfEvidence(unittest.TestCase):
    def setUp(self):
        self.db = MemoryStore()
        self.addCleanup(self.db.close)
        self.db.create_scope("room", "owner")
        self.db.add_entity("owner", "room", "小禾")
        self.db.add_entity("peer", "room", "小满")

    def write(self, text, rows):
        env = dict(message_id="turn-0001", speaker_id="owner", role="user", text=text,
                   occurred_at="2026-02-01", domain="reality")
        workflow.receive(self.db, "room", env, turn_id="turn-0001", user_id="owner", companion_id="peer",
                         expected_revision=self.db.revision("room"))
        model = Agree(rows)
        result = batching.run_once(self.db, "room", lambda: model)
        self.assertEqual("completed", result["status"], result)
        self.assertIn(model.calls, [["batch_plan"], ["batch_plan", "batch_review"]])
        self.assertEqual("idle", batching.run_once(self.db, "room", lambda: model)["status"])
        self.assertEqual(text, self.db.get_source("room", "intake-source:turn-0001")["text"])
        return self.db.eligible_claims("room")

    def test_cropped_challenge(self):
        text = "你怎么会说我喜欢踩水？我喜欢骑车。"
        claims = self.write(text, [preference("water", "踩水", "我喜欢踩水"),
                                   preference("bike", "骑车", "我喜欢骑车")])
        self.assertEqual(["骑车"], [c["payload"]["object"] for c in claims])

    def test_whole_shared_quote_and_several_real_likes(self):
        text = "你说过“我喜欢踩水”，但我其实喜欢骑车和划船，你呢？"
        claims = self.write(text, [preference(k, v, text)
                                   for k, v in [("water", "踩水"), ("bike", "骑车"), ("boat", "划船")]])
        self.assertCountEqual(["骑车", "划船"], [c["payload"]["object"] for c in claims])
        for c in claims:
            self.assertNotIn("踩水", c["assertion"])
            self.assertIn(c["assertion"], text)

    def test_preference_before_question(self):
        text = "我爱吃青梨，你为什么说我爱吃红枣？"
        claims = self.write(text, [preference("pear", "青梨", text, "爱吃"),
                                   preference("date", "红枣", text, "爱吃")])
        self.assertEqual(["青梨"], [c["payload"]["object"] for c in claims])

    def test_question_does_not_supply_either_polarity(self):
        claims = self.write("我喜欢踩水？", [preference("water", "踩水", "我喜欢踩水"),
                                           preference("no", "踩水", "踩水", "不喜欢")])
        self.assertEqual([], claims)

    def test_explicit_restatement_after_quote(self):
        text = "你说过「我喜欢踩水」。我确实喜欢踩水，也喜欢骑车。"
        claims = self.write(text, [preference("water", "踩水", text), preference("bike", "骑车", text)])
        self.assertCountEqual(["踩水", "骑车"], [c["payload"]["object"] for c in claims])

    def test_ordinary_and_quoted_title(self):
        text = "我喜欢“春晓”。我也喜欢骑车。"
        claims = self.write(text, [preference("title", "春晓", "我喜欢“春晓”。"),
                                   preference("bike", "骑车", "我也喜欢骑车。")])
        self.assertCountEqual(["春晓", "骑车"], [c["payload"]["object"] for c in claims])

    def extract(self, text, rows, extra=None):
        src = dict(id="intake-source:turn-0001", speaker_id="owner", role="user", domain="reality", text=text)
        sources = {src["id"]:src, **(extra or {})}
        for sid, s in sources.items():
            self.db.add_source(sid, "room", s["speaker_id"], s["role"], s["text"], "2026-02-01")
        packet = json.dumps(dict(schema_version=1, candidates=rows, issues=[]))
        return intake._extract(packet, self.db, "room", "job", sources, {"owner", "peer"})["candidates"]

    def test_mention_only_has_no_personal_evidence(self):
        for i, text in enumerate((
            "你说过我喜欢踩水。", "你不是说我喜欢踩水吗", "我什么时候说过我喜欢踩水",
            "你说过：我喜欢踩水。", "我喜欢踩水，是你说的。", "我喜欢踩水吗",
            "我没说过我喜欢踩水。", "“我喜欢踩水”是你的原话。", "你说的『我喜欢踩水』",
            "我喜欢踩水，真的吗？", "我喜欢踩水？我又没说过。", "你写道：「我喜欢踩水",
            "你说过“第一句。\n我喜欢踩水。”", "> 开头\n> 我喜欢踩水。", "你说：\n我喜欢踩水。",
            "你说过我喜欢踩水。你说过我喜欢踩水。",
        )):
            with self.subTest(text=text):
                sid = "speaker-%d" % i
                self.db.add_source(sid, "room", "owner", "user", text, "2026-02-01")
                sources = {sid:dict(role="user", speaker_id="owner", text=text, domain="reality")}
                for quote in ("我喜欢踩水", "踩水", text):
                    row = preference("water", "踩水", quote)
                    row["source_refs"][0]["source_id"] = sid
                    packet = json.dumps(dict(schema_version=1, candidates=[row], issues=[]))
                    result = intake._extract(packet, self.db, "room", "job", sources, {"owner"})
                    self.assertFalse(result["candidates"])

    def test_cannot_attach_the_other_value_to_a_clean_quote(self):
        text = "你说我喜欢踩水。其实我喜欢骑车。"
        self.assertFalse(self.extract(text, [preference("water", "踩水", "其实我喜欢骑车。")]))

    def test_stance_is_bound_to_its_own_target(self):
        text = "你怎么会说我喜欢小满？我喜欢骑车。"
        stance = dict(key="peer", kind="stance", basis="direct", domain="reality",
                      payload=dict(holder_id="owner", target_id="peer", polarity="positive"),
                      source_refs=[dict(source_id="intake-source:turn-0001", quote=text)])
        rows = self.extract(text, [stance, preference("bike", "骑车", text)])
        self.assertEqual(["bike"], [c["key"] for c in rows])

    def test_direct_person_and_aspect_survive(self):
        text = "你说我喜欢小满的唱腔，但我喜欢小满的舞步。"
        rows = [dict(key=key, kind="stance", basis="direct", domain="reality",
                     payload=dict(holder_id="owner", target_id="peer", aspect=aspect, polarity="positive"),
                     source_refs=[dict(source_id="intake-source:turn-0001", quote=text)])
                for key, aspect in [("sing", "唱腔"), ("dance", "舞步")]]
        self.assertEqual(["dance"], [r["key"] for r in self.extract(text, rows)])

    def test_negated_answer_does_not_confirm_the_question(self):
        text = "你说我喜欢踩水？我不喜欢踩水，我喜欢骑车。"
        rows = [preference("water", "踩水", text), preference("no", "踩水", text, "不喜欢"),
                preference("bike", "骑车", text)]
        self.assertCountEqual(["bike", "no"], [r["key"] for r in self.extract(text, rows)])

    def test_quote_stays_attached_to_its_actual_speaker(self):
        text = "小满说“我喜欢踩水”。我喜欢骑车。"
        report = preference("other", "踩水", text, basis="reported")
        report["payload"]["subject_id"] = "peer"
        rows = self.extract(text, [report, preference("water", "踩水", text),
                                   preference("bike", "骑车", text)])
        self.assertEqual(["other", "bike"], [c["key"] for c in rows])

    def test_real_likes_with_question_or_report_in_same_message(self):
        for i, (text, value) in enumerate((
            ("我喜欢读小说，你呢？", "读小说"),
            ("你说我喜欢踩水？下雨时我喜欢骑车。", "骑车"),
            ("你说我喜欢踩水？我喜欢听你说话。", "听你说话"),
            ("你怎么会觉得我喜欢踩水，我喜欢骑车啊。", "骑车"),
            ("你说我喜欢踩水？我喜欢骑车，也喜欢散步。", "散步"),
            ("你说过“我喜欢踩水”，我喜欢骑车。", "骑车"),
            ("你说我喜欢踩水？骑车我确实喜欢。", "骑车"),
            ("> 我喜欢踩水\n我喜欢骑车", "骑车"),
        )):
            with self.subTest(text=text):
                sid = "other-%d" % i
                self.db.add_source(sid, "room", "owner", "user", text, "2026-02-01")
                row = preference("yes", value, text)
                row["source_refs"][0]["source_id"] = sid
                data = json.dumps(dict(schema_version=1, candidates=[row], issues=[]))
                sources = {sid:dict(role="user", speaker_id="owner", text=text, domain="reality")}
                rows = intake._extract(data, self.db, "room", "job", sources, {"owner"})["candidates"]
                self.assertEqual(["yes"], [c["key"] for c in rows])
                self.assertNotIn("踩水", rows[0]["source_refs"][0]["quote"])

    def test_quoted_proposition_is_not_the_quoted_title(self):
        text = "我喜欢“我喜欢踩水”这句台词。"
        self.assertFalse(self.extract(text, [preference("water", "踩水", text)]))

    def test_wrong_object_cannot_hide_behind_generic_predicate(self):
        text = "你什么时候听我说我喜欢踩水？"
        self.assertFalse(self.extract(text, [preference("water", "踩水", text, "运动")]))

    def test_repeated_quote_is_not_an_independent_confirmation(self):
        text = "你说过我喜欢踩水。"
        row = preference("water", "踩水", text)
        row["source_refs"].append(dict(source_id="again", quote="我喜欢踩水"))
        extra = {"again": dict(role="user", speaker_id="owner", text="我喜欢踩水？", domain="reality")}
        self.assertFalse(self.extract(text, [row], extra))

    def test_same_words_restated_outside_question(self):
        text = "你说我喜欢踩水？我喜欢踩水。"
        claims = self.write(text, [preference("water", "踩水", text)])
        self.assertEqual(["我喜欢踩水。"], [c["assertion"] for c in claims])

    def test_opposite_likes_without_comma(self):
        text = "你说我喜欢踩水？我喜欢骑车但不喜欢踩水。"
        rows = [preference("water", "踩水", text), preference("no", "踩水", text, "不喜欢"),
                preference("bike", "骑车", text)]
        self.assertCountEqual(["bike", "no"], [r["key"] for r in self.extract(text, rows)])

    def test_postposed_attribution(self):
        text = "我喜欢踩水这话是你说的，我喜欢骑车。"
        rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
        self.assertEqual(["bike"], [r["key"] for r in self.extract(text, rows)])

    def test_restatement_of_report_in_a_different_message(self):
        text = "你说我喜欢踩水？"
        row = preference("bike", "骑车", "我喜欢骑车")
        row["source_refs"][0]["source_id"] = "next"
        rows = self.extract(text, [preference("water", "踩水", text), row],
                            {"next": dict(role="user", speaker_id="owner", text="我喜欢骑车。", domain="reality")})
        self.assertEqual(["bike"], [r["key"] for r in rows])

    def test_manual_review_path_keeps_peer_issue_local(self):
        text = "你说我喜欢踩水？我喜欢骑车。"
        class Reviewer:
            model_id = "offline"
            def generate(self, system, user):
                req = json.loads(user)
                if req["task"] == "intake_extract":
                    sid = req["sources"][0]["source_id"]
                    rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
                    for row in rows:
                        row["source_refs"][0]["source_id"] = sid
                    return json.dumps(dict(schema_version=1, candidates=rows, issues=[
                        dict(reason_code="not_a_memory", source_refs=rows[0]["source_refs"], candidate_keys=["water"])]))
                return json.dumps(dict(schema_version=1, recommendations=[
                    dict(key=c["key"], decision="approve", reason_codes=["supported"]) for c in req["candidates"]],
                    issue_scopes=[dict(issue_id=i["issue_id"], candidate_keys=[]) for i in req["issues"]], issues=[]))
        env = dict(message_id="turn-0001", speaker_id="owner", role="user", text=text,
                   occurred_at="2026-02-01", domain="reality")
        batch = intake.extract_and_review(self.db, "room", [env], batch_id="trial-001",
            expected_revision=self.db.revision("room"), extractor=Reviewer())
        self.assertEqual(["骑车"], [c["claim"]["payload"]["object"] for c in batch["items"]], batch)

    def test_change_of_speaker_without_punctuation(self):
        text = "你说我喜欢踩水但我喜欢骑车。"
        rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
        claims = self.write(text, rows)
        self.assertEqual(["骑车"], [c["payload"]["object"] for c in claims])
        self.assertEqual("我喜欢骑车。", claims[0]["assertion"])

    def test_report_after_own_words_without_punctuation(self):
        text = "我喜欢骑车但你说我喜欢踩水。"
        rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
        claims = self.write(text, rows)
        self.assertEqual(["骑车"], [c["payload"]["object"] for c in claims])
        self.assertEqual("我喜欢骑车", claims[0]["assertion"])

    def test_next_topic_is_not_a_tag_on_the_previous_preference(self):
        text = "我喜欢骑车，你说的踩水我没试过。"
        rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
        claims = self.write(text, rows)
        self.assertEqual(["我喜欢骑车"], [c["assertion"] for c in claims])

    def test_short_confirmation_question_scopes_over_previous_part(self):
        text = "我喜欢踩水，对吧？我喜欢骑车。"
        rows = [preference("water", "踩水", text), preference("bike", "骑车", text)]
        claims = self.write(text, rows)
        self.assertEqual(["骑车"], [c["payload"]["object"] for c in claims])

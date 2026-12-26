"""Attribution-planning contracts using invented people/events and fixed stubs.

These test accepted schemas, prompt examples and unchanged holder checks. They
do not establish that a real model now classifies unseen questions correctly.
"""
import json
import unittest

from stillrecall.grounding import GroundingError, ground_answer, _QUESTION_SYSTEM, _EVIDENCE_SYSTEM
from tests.test_grounding import Stub, envelope


def fixtures(names=("澄芷", "秋雾", "舟眠"), aspect="私自挪花架"):
    user, holder, target = names
    entities = [{"id": eid, "name": name} for eid, name in
                (("u", user), ("a", holder), ("b", target), ("ai", "松灯"))]
    source_quote = f"我{user}转述的是{holder}的意思：她不赞成{target}{aspect}。"
    reported = {
        "claim": {"id": "reported-view", "version": 2, "kind": "stance",
                  "assertion": source_quote, "domain": "reality", "basis": "reported",
                  "payload": {"holder_id": "a", "target_id": "b", "aspect": aspect,
                              "polarity": "negative", "reason_ids": []}},
        "sources": [{"source_id": "report", "speaker_id": "u", "role": "user",
                     "origin": "message", "excerpts": [{"quote": source_quote}]}], "reasons": [],
    }
    return entities, reported


def plan(question, relation="stance", holder=None):
    return {"focus": question, "relation": relation, "asked_holder": holder}


class AttributionPlanningTests(unittest.TestCase):
    def run_ground(self, question, stub, entities, items):
        return ground_answer(stub, question, items, entities, {"user": "u", "assistant": "ai"}, [])

    def test_specific_evaluation_ownership_can_be_checked_without_assuming_user_holder(self):
        for names, aspect in ((("澄芷", "秋雾", "舟眠"), "私自挪花架"),
                              (("山宁", "霁川", "栀落"), "提前收走餐盘")):
            with self.subTest(names=names, aspect=aspect):
                entities, reported = fixtures(names, aspect)
                question = f"那条不赞成{aspect}的评价是我的吗？是谁对谁的什么做法不满？"
                stub = Stub([envelope([plan(question)]), envelope([[0, ["reported-view"], []]])])
                result = self.run_ground(question, stub, entities, [reported])
                part = result["parts"][0]
                self.assertEqual(question, part["quote"])
                self.assertIsNone(part["asked_holder"])
                self.assertEqual(["reported-view"], part["support_ids"])
                reviewed = stub.calls[1][1]["candidates"][0]
                self.assertEqual("a", reviewed["payload"]["holder_id"])
                self.assertEqual("b", reviewed["payload"]["target_id"])
                self.assertEqual(aspect, reviewed["payload"]["aspect"])
                self.assertEqual("u", reviewed["sources"][0]["speaker_id"])
                self.assertEqual("reported", reviewed["basis"])
                self.assertFalse(result["diagnostics"]["semantic_entailment_verified"])

    def test_quoted_speech_attribution_keeps_reporter_and_view_holder_separate(self):
        entities, reported = fixtures()
        quote = "澄芷转述秋雾当时的原话：‘不要把花架挪走。’"
        reported["claim"]["assertion"] = quote
        reported["sources"][0]["excerpts"] = [{"quote": quote}]
        question = "‘不要把花架挪走’是我说的还是转述来的？"
        stub = Stub([envelope([plan(question, "utterance")]), envelope([[0, ["reported-view"], []]])])
        result = self.run_ground(question, stub, entities, [reported])
        self.assertEqual("utterance", result["parts"][0]["relation"])
        self.assertIsNone(result["parts"][0]["asked_holder"])
        candidate = stub.calls[1][1]["candidates"][0]
        self.assertEqual("a", candidate["payload"]["holder_id"])
        self.assertEqual("u", candidate["sources"][0]["speaker_id"])
        self.assertEqual("reported", candidate["basis"])

    def test_actual_user_or_assistant_attitude_still_rejects_another_holder(self):
        entities, reported = fixtures(("山宁", "霁川", "栀落"), "提前收走餐盘")
        cases = (("我对栀落收餐盘是什么态度？", "stance", "user"),
                 ("我有多反感栀落提前收走餐盘？", "intensity", "user"),
                 ("你对栀落收餐盘是什么态度？", "stance", "assistant"))
        for question, relation, holder in cases:
            with self.subTest(question=question):
                bad_review = envelope([[0, ["reported-view"], []]])
                stub = Stub([envelope([plan(question, relation, holder)]), bad_review, bad_review])
                with self.assertRaises(GroundingError) as caught:
                    self.run_ground(question, stub, entities, [reported])
                self.assertEqual("stance_holder_does_not_match_question", caught.exception.reason)
                self.assertEqual(3, len(stub.calls))

    def test_user_reason_question_cannot_use_another_holders_parent_stance(self):
        entities, reported = fixtures()
        event = {"claim": {"id": "event", "version": 1, "kind": "event", "assertion": "舟眠挪动了花架。",
                           "domain": "reality", "basis": "direct",
                           "payload": {"actor_id": "b", "action": "挪动花架"}},
                 "sources": [{"source_id": "event-source", "speaker_id": "u", "role": "user",
                              "excerpts": [{"quote": "舟眠挪动了花架。"}]}], "reasons": []}
        reported["claim"]["payload"]["reason_ids"] = ["event"]
        question = "我为什么反感舟眠挪花架？"
        bad_review = envelope([[0, ["event"], ["reported-view"]]])
        stub = Stub([envelope([plan(question, "stance_reason", "user")]), bad_review, bad_review])
        with self.assertRaises(GroundingError) as caught:
            self.run_ground(question, stub, entities, [reported, event])
        self.assertEqual("stance_holder_does_not_match_question", caught.exception.reason)

    def test_review_does_not_unlock_a_mistaken_user_binding_to_force_an_answer(self):
        entities, reported = fixtures()
        question = "不赞成挪花架那条评价，是我的评价吗？"
        stub = Stub([envelope([plan(question, holder="user")]), {"schema_version": 3, "error": "cannot_verify"}])
        with self.assertRaises(GroundingError) as caught:
            self.run_ground(question, stub, entities, [reported])
        self.assertEqual("cannot_verify", caught.exception.reason)
        self.assertEqual("evidence_review", caught.exception.stage)
        self.assertEqual(2, len(stub.calls))

    def test_true_user_attitude_and_attribution_question_keep_separate_holder_bindings(self):
        entities, reported = fixtures()
        mine = json.loads(json.dumps(reported))
        mine["claim"]["id"] = "my-view"
        mine["claim"]["basis"] = "direct"
        mine["claim"]["payload"].update(holder_id="u", polarity="positive")
        mine["claim"]["assertion"] = "我澄芷赞成舟眠挪花架，这是我自己的态度。"
        mine["sources"][0]["source_id"] = "my-source"
        mine["sources"][0]["excerpts"] = [{"quote": mine["claim"]["assertion"]}]
        question = "我对挪花架是什么态度，那条不赞成的评价又是谁的？"
        parts = [plan("我对挪花架是什么态度", holder="user"), plan("那条不赞成的评价又是谁的")]
        stub = Stub([envelope(parts), envelope([[0, ["my-view"], []], [1, ["reported-view"], []]])])
        result = self.run_ground(question, stub, entities, [mine, reported])
        self.assertEqual(["user", None], [part["asked_holder"] for part in result["parts"]])
        self.assertEqual([["my-view"], ["reported-view"]], [part["support_ids"] for part in result["parts"]])

    def test_prompt_examples_distinguish_ownership_checks_from_actual_self_attitude(self):
        lines = _QUESTION_SYSTEM.splitlines()
        examples = {line[2:]: json.loads(lines[index + 1])["parts"]
                    for index, line in enumerate(lines[:-1]) if line.startswith("问：")}
        ownership = examples["那条不赞成私自挪花盆的评价是我的吗？是谁对谁的什么做法不满？"]
        self.assertEqual(1, len(ownership))
        self.assertEqual("stance", ownership[0]["relation"])
        self.assertIsNone(ownership[0]["asked_holder"])
        self.assertEqual("user", examples["我对木槿换桌布是什么态度？"][0]["asked_holder"])
        self.assertEqual("user", examples["我为什么不喜欢槿岚擅自关掉灯？"][0]["asked_holder"])
        self.assertEqual("utterance", examples["“别把布景移走”到底是谁说的？"][0]["relation"])
        self.assertIn("不能推出用户也持有或不持有相同态度", _EVIDENCE_SYSTEM)
        self.assertIn("不在review中自行解除绑定", _EVIDENCE_SYSTEM)


if __name__ == "__main__":
    unittest.main()

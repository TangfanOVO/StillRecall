"""Synthetic protocol controls, not a claim of model semantic accuracy.

Fixed extractor/reviewer outputs contrast known statement attribution with an
unknown measurement, and exercise review omissions without inventing candidates.
"""
import json
import unittest

from stillrecall.intake import decide_batch, extract_and_review
from stillrecall.store import MemoryStore, ValidationError


class ScriptedProvider:
    model_id = "test/intake-partial-evidence"

    def __init__(self, extraction, review):
        self.extraction = extraction
        self.review = review
        self.calls = []

    def generate(self, system, user):
        request = json.loads(user)
        self.calls.append(request)
        reply = self.extraction(request) if request["task"] == "intake_extract" else self.review(request)
        return json.dumps(reply, ensure_ascii=False)


class IntakePartialEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.store.create_scope("studio", "synthetic-owner")
        self.store.add_entity("narrator", "studio", "岑雁")
        self.store.add_entity("speaker", "studio", "澄砚")
        self.store.add_entity("parcel", "studio", "绿纸包", "object")

    def tearDown(self):
        self.store.close()

    @staticmethod
    def refs(request, quote):
        return [{"source_id": request["sources"][0]["source_id"], "quote": quote}]

    def fact(self, request, quote, subject, predicate, value):
        return {"key": "c1", "kind": "fact", "basis": "reported", "domain": "reality",
                "payload": {"subject_id": subject, "predicate": predicate, "object": value},
                "source_refs": self.refs(request, quote)}

    def issue(self, request, code, quote):
        return {"reason_code": code, "source_refs": self.refs(request, quote)}

    @staticmethod
    def approved(request):
        return {"schema_version": 1, "recommendations": [
            {"key": c["key"], "decision": "approve", "reason_codes": ["supported"]}
            for c in request["candidates"]], "issues": []}

    def run_batch(self, text, extraction, review=None):
        provider = ScriptedProvider(extraction, review or self.approved)
        batch = extract_and_review(self.store, "studio", [{
            "message_id": "partial_message", "speaker_id": "narrator", "role": "user",
            "text": text, "occurred_at": "2026-08-01", "domain": "reality"}],
            batch_id="partial_batch", expected_revision=self.store.revision("studio"), extractor=provider)
        self.assertEqual(["intake_extract", "intake_review"], [call["task"] for call in provider.calls])
        return batch, provider

    def publish(self, batch):
        claim = batch["items"][0]["claim"]
        return decide_batch(self.store, "studio", batch["batch_id"],
            expected_revision=self.store.revision("studio"), review_note="Synthetic explicit review",
            decisions=[{"claim_id": claim["id"], "action": "publish",
                        "expected_claim_version": claim["version"]}])

    def test_known_speaker_and_utterance_survive_unknown_actual_duration(self):
        statement = "澄砚说过“还要再晾一会儿”"
        missing = "我没记下实际晾了多久"
        def extraction(request):
            return {"schema_version": 1, "candidates": [
                self.fact(request, statement, "speaker", "说过", "还要再晾一会儿")],
                "issues": [self.issue(request, "missing_context", missing)]}
        batch, _ = self.run_batch(statement + "；" + missing + "。", extraction)
        self.assertEqual("ready", batch["status"])
        claim = batch["items"][0]["claim"]
        self.assertEqual("speaker", claim["payload"]["subject_id"])
        self.assertEqual("reported", claim["basis"])
        self.assertEqual("narrator", claim["source_refs"][0]["speaker_id"])
        self.assertEqual(statement, claim["assertion"])
        self.assertIsNone(claim["valid_from"])
        self.assertEqual([], self.store.eligible_claims("studio"))
        published = self.publish(batch)
        self.assertEqual("published", published["items"][0]["claim"]["status"])
        self.assertEqual({"subject_id": "speaker", "predicate": "说过", "object": "还要再晾一会儿"},
                         self.store.eligible_claims("studio")[0]["payload"])
        self.assertEqual(missing, batch["issues"][0]["source_refs"][0]["quote"])

    def test_known_property_survives_a_different_missing_quantity(self):
        known, missing = "绿纸包的封口带是橙色", "具体重量没有称"
        def extraction(request):
            return {"schema_version": 1, "candidates": [
                self.fact(request, known, "parcel", "封口带颜色", "橙色")],
                "issues": [self.issue(request, "missing_context", missing)]}
        batch, _ = self.run_batch(known + "，" + missing + "。", extraction)
        self.assertEqual("approve", batch["items"][0]["recommendation"]["decision"])
        self.assertEqual({"subject_id": "parcel", "predicate": "封口带颜色", "object": "橙色"},
                         batch["items"][0]["claim"]["payload"])
        self.assertEqual(1, len(batch["items"]))

    def test_review_exposes_omitted_known_statement_without_inventing_a_candidate(self):
        statement = "澄砚说“这件事由我来问”"
        text = statement + "，后来是否问了我不知道。"
        def extraction(request):
            return {"schema_version": 1, "candidates": [],
                    "issues": [self.issue(request, "missing_context", text)]}
        def review(request):
            self.assertEqual(text, request["sources"][0]["text"])
            self.assertEqual([], request["candidates"])
            return {"schema_version": 1, "recommendations": [],
                    "issues": [self.issue(request, "unextracted_content", statement)]}
        batch, _ = self.run_batch(text, extraction, review)
        self.assertEqual("ready", batch["status"])
        self.assertEqual([], batch["items"])
        self.assertEqual([], self.store.list_claims("studio"))
        self.assertEqual([statement], [ref["quote"] for issue in batch["issues"]
            if issue["reason_code"] == "unextracted_content" for ref in issue["source_refs"]])

    def test_unknown_quote_speaker_is_not_replaced_by_the_message_author(self):
        text = "不知姓名的人说“请晚点来”，岑雁只是转述。"
        def extraction(request):
            return {"schema_version": 1, "candidates": [
                self.fact(request, text, "unregistered_speaker", "说过", "请晚点来")], "issues": []}
        batch, provider = self.run_batch(text, extraction)
        self.assertEqual([], provider.calls[1]["candidates"])
        self.assertEqual([], batch["items"])
        self.assertTrue(any(issue["reason_code"] == "unknown_entity" for issue in batch["issues"]))
        self.assertEqual([], self.store.list_claims("studio"))

    def test_nonempty_correct_candidates_do_not_hide_a_reviewed_omission(self):
        known = "绿纸包的封口带是橙色"
        statement = "澄砚说“由我联系店主”"
        missing = statement + "，是否联系上我不知道"
        def extraction(request):
            return {"schema_version": 1, "candidates": [
                self.fact(request, known, "parcel", "封口带颜色", "橙色")],
                "issues": [self.issue(request, "missing_context", missing)]}
        def review(request):
            result = self.approved(request)
            result["issues"] = [self.issue(request, "unextracted_content", statement)]
            return result
        batch, _ = self.run_batch(known + "。" + missing + "。", extraction, review)
        self.assertEqual(1, len(batch["items"]))
        self.assertEqual("approve", batch["items"][0]["recommendation"]["decision"])
        self.assertTrue(any(issue["reason_code"] == "unextracted_content" and
            issue["source_refs"][0]["quote"] == statement for issue in batch["issues"]))
        self.assertEqual([], self.store.eligible_claims("studio"))

    def test_known_utterance_does_not_publish_an_invented_actual_measurement(self):
        text = "澄砚说“再晾一下”，我没记下实际晾了多久。"
        def extraction(request):
            return {"schema_version": 1, "candidates": [
                self.fact(request, text, "speaker", "实际晾晒分钟数", 12)], "issues": []}
        def review(request):
            return {"schema_version": 1, "recommendations": [{"key": "c1", "decision": "reject",
                "reason_codes": ["quantity_unsupported"]}], "issues": []}
        batch, _ = self.run_batch(text, extraction, review)
        self.assertEqual("reject", batch["items"][0]["recommendation"]["decision"])
        with self.assertRaises(ValidationError):
            self.publish(batch)
        self.assertEqual([], self.store.eligible_claims("studio"))


if __name__ == "__main__":
    unittest.main()

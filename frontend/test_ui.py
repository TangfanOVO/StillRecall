import unittest
from contextlib import closing

from stillrecall.host_memory import HostMemory
from stillrecall.store import MemoryStore
from stillrecall_ui import project, render


def sample():
    with closing(MemoryStore()) as db:
        db.create_scope("fiction", "owner")
        db.add_entity("user", "fiction", "小舟", "person")
        db.add_entity("ai", "fiction", "小满", "companion")
        text = "木印放在青色木匣里。"
        db.add_source("original", "fiction", "user", "user", text, "2026-01-01")
        db.add_claim(dict(
            id="fact", scope_id="fiction", kind="fact", assertion="小舟把木印放在青色木匣里。",
            payload=dict(subject_id="user", predicate="木印收纳", object="青色木匣"),
            source_refs=[dict(source_id="original", quote=text)],
        ))
        db.publish_claim("fiction", "fact", db.revision("fiction"), "fictional fixture")
        host = HostMemory(db, "fiction", session_id="local", user_id="user", companion_id="ai")
        with closing(host):
            tid = host.stage(dict(
                message_id="q", speaker_id="user", role="user", domain="reality",
                text="还记得木印收纳在哪吗？", occurred_at="2026-01-02T00:00:00Z",
            ))["turn_id"]
            host.decide(tid, storage="ephemeral", allow_recall=True)
            host.suggest(tid, recall_mode="lookup")
            return host.read(tid, claim_ids=["fact"], source_ids=["original"])


class BridgeTests(unittest.TestCase):
    def test_permitted_source_link(self):
        data = project(sample(), claim_ids=["fact"], source_ids=["original"], names={"user": "小舟"})
        self.assertEqual(data["links"], [["L2:0", "L1:0", "evidence"]])
        self.assertEqual(data["ppl"][0][1], "小舟")
        self.assertIn("木印", data["L2"][0]["full"])

    def test_only_selected_materials(self):
        data = project(sample(), claim_ids=["fact"], source_ids=[], core_ids=["fact"])
        self.assertEqual(len(data["L3"]), 1)
        self.assertEqual(data["links"], [])
        self.assertEqual(data["L1"], [])

    def test_denied_and_partial(self):
        result = sample()
        result["status"] = "denied"
        page = render(result, claim_ids=["fact"], source_ids=["original"])
        self.assertNotIn("木印", page)
        self.assertNotIn("sample.js", page)
        result["status"] = "partial"
        result["evidence"] = {}
        self.assertFalse(project(result, claim_ids=["fact"], source_ids=[])["L2"])

    def test_hidden_source_never_returns_via_claim_refs(self):
        result = sample()
        result["sources"]["original"]["quotation_withheld"] = True
        data = project(result, claim_ids=["fact"], source_ids=["original"])
        self.assertEqual(data["L1"], [])
        self.assertEqual(data["links"], [])
        self.assertEqual(len(data["L2"]), 1)

    def test_text_only(self):
        result = sample()
        result["sources"]["original"]["text"] = "</script><script>unexpected()</script>"
        html = render(result, claim_ids=[], source_ids=["original"], names={"user": "<img onerror=x>"})
        self.assertNotIn("<script>unexpected", html)
        self.assertNotIn("<img onerror", html)
        self.assertNotIn("示例全部为虚构", html)
        self.assertIn("仅本次可见记录", html)


if __name__ == "__main__":
    unittest.main()

"""Fictional restart and material-level attribution regressions."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stillrecall import checkpoints as cp, introductions
from stillrecall.host_memory import HostMemory
from stillrecall.store import MemoryStore, ValidationError, RevisionConflict


S = "fictional"
NOW = "2026-02-02T10:00:00Z"


def fixture(store):
    store.create_scope(S, "u")
    for key, name in (("u", "小禾"), ("ai", "纸舟"), ("guest", "小满")):
        store.add_entity(key, S, name)
    for key, who, text, obj in (
        ("camera", "guest", "小满借走了木印相机。", "木印相机"),
        ("seal", "u", "我的木印在红纸盒里。", "红纸盒"),
    ):
        store.add_source(key, S, "u", "user", text, "2025-01-01")
        store.add_claim(dict(id=key, scope_id=S, kind="fact", assertion=text,
                             payload=dict(subject_id=who, predicate="借走" if who == "guest" else "木印位置", object=obj),
                             source_refs=[dict(source_id=key, quote=text)]))
        store.publish_claim(S, key, store.revision(S), "fictional fixture")


def reseal(snapshot):
    return cp._seal({k: v for k, v in snapshot.items() if k != "digest"})


class Recovery(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "restored.sqlite"
        with closing(MemoryStore()) as store:
            fixture(store)
            self.snapshot = cp.capture(store, S)
            self.head = cp.head(self.snapshot)

    def test_close_reopen_read_and_recover_again(self):
        for path in (self.file, self.file.with_name("second.sqlite")):
            with closing(MemoryStore(path)) as target:
                self.assertEqual(cp.restore(target, self.snapshot, expected_head=self.head)["model_calls"], 0)
            with closing(MemoryStore(path)) as reopened:
                self.assertFalse(reopened._db.execute(
                    "SELECT 1 FROM sqlite_master WHERE lower(name)='migration_archive'").fetchone())
                facts = {r["id"]: r for r in reopened.eligible_claims(S)}
                self.assertEqual(facts["camera"]["payload"]["subject_id"], "guest")
                self.assertEqual(facts["camera"]["source_refs"][0]["speaker_id"], "u")
                self.assertEqual(reopened.get_source(S, "seal")["text"], "我的木印在红纸盒里。")
                saved = cp.capture(reopened, S)
                self.assertEqual(saved, self.snapshot)
                self.snapshot = saved

    def test_older_snapshot_without_archive_slot(self):
        del self.snapshot["tables"]["migration_archive"]
        old = reseal(self.snapshot)
        with closing(MemoryStore(self.file)) as db:
            cp.restore(db, old, expected_head=cp.head(old))
        with closing(MemoryStore(self.file)) as db:
            self.assertEqual(cp.head(cp.capture(db, S)), self.head)

    def test_external_input_rejected_without_mutation(self):
        for marker in ("archive", "columns", "install", "source"):
            snap = deepcopy(self.snapshot)
            tables = snap["tables"]
            if marker == "archive":
                tables["migration_archive"]["rows"].append(dict(rowid=1, table_name="x", id="one", data="{}"))
            elif marker == "columns":
                tables["migration_archive"]["columns"].reverse()
            elif marker == "install":
                rows = tables["workflow_records"]["rows"]
                rows.append(dict(rowid=max((r["rowid"] for r in rows), default=0)+1, scope_id=S,
                                 id="migration-install", kind="install", data="{}"))
            else:
                row = tables["sources"]["rows"][0]
                row["data"] = json.dumps(dict(json.loads(row["data"]), migration_original=True))
            snap = reseal(snap)
            with self.subTest(marker=marker), closing(MemoryStore(self.file)) as target:
                before = target._db.total_changes
                with self.assertRaises(ValidationError):
                    cp.restore(target, snap, expected_head=cp.head(snap))
                self.assertEqual(target._db.total_changes, before)
                self.assertFalse(target._db.in_transaction)
        with closing(MemoryStore(self.file)) as db:
            cp.restore(db, self.snapshot, expected_head=self.head)

    def test_existing_archive_and_stale_head_stay_blocked(self):
        with closing(MemoryStore(self.file)) as target:
            with self.assertRaises(RevisionConflict):
                cp.restore(target, self.snapshot, expected_head={})
            target._db.execute("CREATE TABLE Migration_Archive(id TEXT)")
            with self.assertRaises(ValidationError):
                cp.restore(target, self.snapshot, expected_head=self.head)
            self.assertFalse(target._db.execute("SELECT 1 FROM scopes").fetchone())
        before = self.file.read_bytes()
        with self.assertRaises(ValidationError):
            MemoryStore(self.file)
        self.assertEqual(before, self.file.read_bytes())


class References(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.close)
        fixture(self.store)
        self.host = HostMemory(self.store, S, session_id="demo", user_id="u", companion_id="ai")

    def test_without_any_recent_mention_only_person_dependent_evidence_waits(self):
        tid = self.host.stage(dict(message_id="ask", speaker_id="u", role="user", domain="reality",
                                  text="她借走了木印相机吗？我的木印放在哪儿？", occurred_at=NOW))["turn_id"]
        self.host.decide(tid, storage="persist", allow_recall=True)
        packet = self.host.suggest(tid)
        self.assertEqual(packet["identity_catalog"], [])
        self.assertEqual(packet["identity_candidates"], [])
        items = ["camera", "seal"]
        result = self.host.read(tid, claim_ids=items, source_ids=items)
        self.assertEqual(result["status"], "partial")
        for field in ("evidence", "sources"):
            self.assertEqual(set(result[field]), {"seal"})
        self.assertEqual({(r["kind"], r["id"], r["reason_code"]) for r in result["rejected"]},
                         {(kind, "camera", "current_identity_binding_required") for kind in ("claim", "source")})

    def test_person_reference_does_not_require_a_longer_directory(self):
        for text, expected in (("她呢？", True), ("我安排他去了。", True), ("He left.", True),
                               ("那个人呢？", True), ("其他吉他手", False), ("the shelf", False),
                               ("它呢？", False), ("“她”是原文。", False)):
            with self.subTest(text=text):
                candidates, requires = introductions.observe_references(
                    self.store, S, dict(id="question", text=text), user_id="u")
                self.assertEqual(candidates, [])
                self.assertIs(requires, expected)

"""Packaging and native-data invariants. All names and data are fictional."""
from contextlib import closing
from importlib import import_module
import pkgutil
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stillrecall
from stillrecall import legacy_intake, archive_boundary
from stillrecall.store import MemoryStore, RevisionConflict, ValidationError


class Packaging(unittest.TestCase):
    def test_import_all_modules_offline(self):
        modules = {m.name for m in pkgutil.iter_modules(stillrecall.__path__)}
        self.assertTrue({"store", "host_memory", "semantic_index", "batching"} <= modules)
        self.assertFalse(modules & {"migration_runtime", "migration_prepare", "server",
                                    "codex_provider", "voyage_provider", "real_preview"})
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network call")):
            for name in sorted(modules):
                import_module("stillrecall." + name)

    def test_external_archive_refused_before_schema_writes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "other.sqlite3"
            with closing(sqlite3.connect(path)) as conn:
                conn.execute("create table migration_archive(id text)")
            before = path.read_bytes()
            with self.assertRaises(ValidationError):
                MemoryStore(path)
            self.assertEqual(path.read_bytes(), before)

    def test_unverifiable_external_source_is_never_accepted(self):
        source = {"migration_original": True}
        with self.assertRaises(RevisionConflict):
            archive_boundary.original_view(None, "x", source)
        with self.assertRaises(RevisionConflict):
            archive_boundary.erase_archived_sources(None, "x", [source])


class NativeMemory(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "demo.db"
        self.store = MemoryStore(self.path)
        self.addCleanup(self.store.close)
        for scope in ("a", "b"):
            self.store.create_scope(scope, "owner")
            self.store.add_entity("owner", scope, "小禾")
            self.store.add_entity("guest", scope, "小满")
        self.store.add_source("q", "a", "owner", "user", "小满说想去看海。", "2026-01-05")

    def claim(self, **values):
        source = dict(source_id="q", quote="小满说想去看海。")
        source.update(values)
        return dict(id="sea", scope_id="a", kind="fact", basis="reported",
                    assertion="小满说想去看海。",
                    payload=dict(subject_id="guest", predicate="想去", object="看海"),
                    source_refs=[source])

    def publish(self):
        self.store.add_claim(self.claim())
        self.store.publish_claim("a", "sea", self.store.revision("a"), "reviewed test")

    def test_reference_speaker_cannot_be_replaced(self):
        for update in (dict(speaker_id="guest"), dict(role="assistant"), dict(quote="小满去了海边。")):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                self.store.add_claim(self.claim(**update))
        self.assertFalse(self.store.list_claims("a"))

    def test_restart_scope_and_attribution(self):
        self.publish()
        with closing(MemoryStore(self.path)) as read:
            fact, = read.eligible_claims("a")
            self.assertEqual(fact["source_refs"][0]["speaker_id"], "owner")
            self.assertEqual(fact["payload"]["subject_id"], "guest")
            self.assertEqual(fact["basis"], "reported")
            self.assertFalse(read.eligible_claims("b"))
            self.assertIsNone(read.get_source("b", "q"))

    def test_archive_and_erase_have_different_outcomes(self):
        self.publish()
        self.store.set_policy("a", "sea", archived=True, expected_revision=self.store.revision("a"))
        self.assertFalse(self.store.eligible_claims("a", proactive=True))
        self.assertTrue(self.store.eligible_claims("a", include_archived=True))
        self.store.delete_source("a", "q", self.store.revision("a"))
        self.assertFalse(self.store.eligible_claims("a", include_archived=True))
        self.assertNotIn("text", self.store.get_source("a", "q"))

    def test_summary_only_is_not_original_evidence(self):
        legacy_intake.stage(self.store, "a", "other-app",
                            [dict(id="old", text="纸风车是黄色的。", kind="memory")],
                            expected_revision=self.store.revision("a"))
        self.assertFalse(self.store.list_claims("a"))
        self.assertFalse(self.store.eligible_claims("a"))

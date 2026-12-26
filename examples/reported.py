"""A small offline fixture showing what to send to the extraction/review API."""
from contextlib import closing
import json

from stillrecall.intake import extract_and_review, decide_batch
from stillrecall.store import MemoryStore

SCOPE = "fiction"
KNOWN = "小满说她想去看海"
OPEN = "她后来有没有去，我还没问"


class Scripted:
    """Prewritten provider responses for this fixture only."""
    model_id = "fixture/reported"

    def generate(self, system, user):
        request = json.loads(user)
        if request["task"] == "intake_extract":
            sid = request["sources"][0]["source_id"]
            response = {
                "schema_version": 1,
                "candidates": [{
                    "key": "wish", "kind": "fact", "basis": "reported", "domain": "reality",
                    "payload": {"subject_id": "friend", "predicate": "想去", "object": "看海"},
                    "source_refs": [{"source_id": sid, "quote": KNOWN}],
                }],
                "issues": [{"reason_code": "missing_context",
                            "source_refs": [{"source_id": sid, "quote": OPEN}]}],
            }
        elif request["task"] == "intake_review":
            candidate, = request["candidates"]
            assert candidate["key"] == "wish"
            response = {"schema_version": 1, "issues": [], "recommendations": [
                {"key": "wish", "decision": "approve", "reason_codes": ["supported"]}]}
        else:
            raise ValueError("Unexpected request")
        return json.dumps(response, ensure_ascii=False)


def run():
    with closing(MemoryStore()) as store:
        store.create_scope(SCOPE, "author")
        store.add_entity("author", SCOPE, "小禾")
        store.add_entity("friend", SCOPE, "小满")
        source = dict(message_id="fiction_01", speaker_id="author", role="user",
                      text=f"{KNOWN}。{OPEN}。", occurred_at="2026-01-04", domain="reality")
        batch = extract_and_review(store, SCOPE, [source], batch_id="example_01",
                                      expected_revision=store.revision(SCOPE), extractor=Scripted())
        item, = batch["items"]
        fact = item["claim"]
        assert fact["source_refs"][0]["speaker_id"] == "author"
        assert fact["payload"]["subject_id"] == "friend"
        assert fact["basis"] == "reported" and fact["assertion"] == KNOWN
        assert batch["issues"] and not store.eligible_claims(SCOPE)
        # The application commits only what it has reviewed.
        decide_batch(store, SCOPE, batch["batch_id"], expected_revision=store.revision(SCOPE),
                     review_note="已核对示例中的原句与发言人", decisions=[{
                         "claim_id": fact["id"], "expected_claim_version": fact["version"],
                         "action": "publish"}])
        kept, = store.eligible_claims(SCOPE)
        print("小禾转述  ", kept["assertion"])
        print("另存的疑问  ", batch["issues"][0]["source_refs"][0]["quote"])


if __name__ == "__main__":
    run()

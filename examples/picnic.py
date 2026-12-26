"""Stage a fictional statement, retrieve its evidence, then archive it."""
from contextlib import closing

from stillrecall.host_memory import HostMemory
from stillrecall.store import MemoryStore

SCOPE = "picnic"


def run():
    with closing(MemoryStore()) as store:
        store.create_scope(SCOPE, "owner")
        store.add_entity("owner", SCOPE, "小禾")
        store.add_entity("friend", SCOPE, "小满")
        store.add_entity("bot", SCOPE, "聊友", "companion")
        statement = "周六我和小满见面了。烤栗子刚上桌时她还在路上。"
        store.add_source("m1", SCOPE, "owner", "user", statement, "2026-01-03")

        # A human-reviewed example. An extractor would submit candidates for review.
        store.add_claim({
            "id": "met",
            "scope_id": SCOPE,
            "kind": "fact",
            "assertion": "小禾周六见到了小满。",
            "payload": {"subject_id": "owner", "predicate": "周六见面", "object": "小满"},
            "source_refs": [{"source_id": "m1", "quote": "周六我和小满见面了。"}],
        })
        store.publish_claim(SCOPE, "met", store.revision(SCOPE), "人工核对过的虚构示例")
        with closing(HostMemory(store, SCOPE, session_id="test", user_id="owner",
                                companion_id="bot")) as host:
            tid = host.stage({
                "message_id": "q1", "speaker_id": "owner", "role": "user",
                "text": "周六见面时有小满吗？", "occurred_at": "2026-01-04T08:00:00Z",
                "domain": "reality",
            })["turn_id"]
            host.decide(tid, storage="persist", allow_recall=True)
            offered = host.suggest(tid)
            if "met" not in {row["id"] for row in offered["hooks"]}:
                raise RuntimeError("Expected a meeting in the offered evidence")
            record = host.read(tid, claim_ids=["met"])["evidence"]["met"]["claim"]
            ref = record["source_refs"][0]
            names = {item["id"]: item["name"] for item in store.list_entities(SCOPE)}
            fact = record["payload"]
            print("能确定的事  ", names[fact["subject_id"]], fact["predicate"], fact["object"])
            print("原话来自    ", names[ref["speaker_id"]])
            print("依据        ", ref["quote"])
        store.set_policy(SCOPE, "met", expected_revision=store.revision(SCOPE), archived=True)
        print("归档后，日常可用的事实数  ", len(store.eligible_claims(SCOPE, proactive=True)))
        print("包含归档时的事实数        ", len(store.eligible_claims(SCOPE, include_archived=True)))


if __name__ == "__main__":
    run()

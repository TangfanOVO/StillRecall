"""Small, read-only bridge between a host-approved StillRecall read and the visual UI."""
from pathlib import Path
import json

DOCS = Path(__file__).resolve().parents[1] / "docs"
STONES = ("you", "zhou", "dou", "qing", "mom", "lin")


def project(read, *, claim_ids, source_ids, names=None, core_ids=()):
    """Project a single HostMemory.read receipt using the application's display allowlists.

    Only explicit, currently returned evidence and source texts are admitted.
    Display membership is never inferred from mentions or a name match.
    """
    names = names or {}
    core = set(core_ids)
    groups = {k: [] for k in ("L1", "L2", "L3")}
    people, edges, sources = {}, [], {}

    def person(entity):
        if entity not in people:
            i = len(people)
            name = names.get(entity) if entity else None
            people[entity] = [f"p{i}", name or "未标注", "normal", STONES[i % len(STONES)], 1]
        return people[entity][0]

    def add(level, text, entity, date=None):
        records = groups[level]
        key = f"{level}:{len(records)}"
        row = dict(id=key, L=level, pid=person(entity), text=text[:26], full=text)
        if level == "L1":
            row["age"] = 0
            if date:
                row["date"] = date[:10]
        records.append(row)
        return key

    if read.get("status") in ("ready", "partial"):
        for sid in dict.fromkeys(source_ids):
            src = read.get("sources", {}).get(sid, {})
            if (src.get("status") == "active" and src.get("domain") == "reality"
                    and src.get("text") and not src.get("quotation_withheld")):
                sources[sid] = add("L1", src["text"], src.get("speaker_id"), src.get("occurred_at"))
        for cid in dict.fromkeys(claim_ids):
            claim = read.get("evidence", {}).get(cid, {}).get("claim", {})
            if (claim.get("status") != "published" or claim.get("domain") != "reality"
                    or not claim.get("assertion")):
                continue
            payload = claim.get("payload", {})
            entity = payload.get("holder_id") if claim.get("kind") == "stance" else payload.get("subject_id")
            mid = add("L3" if cid in core else "L2", claim["assertion"], entity)
            for sid in dict.fromkeys(ref.get("source_id") for ref in claim.get("source_refs", [])):
                if sid in sources:
                    edges.append([mid, sources[sid], "evidence"])

    return dict(groups, ppl=list(people.values()), links=edges, alias={},
                S={key: [] for key in ("dream", "old", "veto", "arch", "fold")})


def render(read, *, claim_ids, source_ids, names=None, core_ids=()):
    """Return HTML for the authenticated host. Serve docs/ui/ as adjacent static files."""
    data = project(read, claim_ids=claim_ids, source_ids=source_ids, names=names, core_ids=core_ids)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    tag = '<script src="ui/sample.js"></script>'
    if html.count(tag) != 1:
        raise ValueError("Expected one sample script")
    html = html.replace('<span>示例全部为虚构</span>', '<span>仅本次可见记录</span>')
    return html.replace(tag, f'<script type="application/json" id="stillrecall-data">{payload}</script>')

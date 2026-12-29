"""F3 dashboard (docs/DESIGN_F2_F3_ko.md, section 8): counts computed from what is already stored.

Nothing new is stored. The AI result is read as the gateway gave it and the TTO's input as the TTO saved it;
the two are kept in separate fields so the screen can show them apart. build() takes the cases the user may
see (main.py applies can_view), so the permission rule stays in one place.
"""
from __future__ import annotations

from . import reports

# cases.status -> the dashboard's group
GROUPS = {"submitting": "in_progress", "queued": "in_progress", "running": "in_progress",
          "completed": "completed", "abstained": "abstained",
          "failed": "failed", "error": "failed", "not_sent": "failed"}
GROUP_ORDER = ("in_progress", "completed", "abstained", "failed")
ACTIVITY = 20
# below this many finished reviews the comparison is shown as counts only (a share of 3 says little)
SHARE_FROM = 5


def _result(case: dict) -> dict:
    job = case.get("job") or {}
    return (job.get("result") or {}) if job.get("status") == "finished" else {}


def ai_trl(case: dict) -> int | None:
    """The AI's TRL: only a completed assessment has one."""
    r = _result(case)
    return r.get("predicted_trl") if r.get("assessment_status") == "completed" else None


def tto_trl(case: dict) -> int | None:
    """The TTO's TRL: agree takes the AI's, different the TTO's own, withhold none."""
    rv = case.get("review") or {}
    d = rv.get("decision")
    return rv.get("trl") if d == "different" else ai_trl(case) if d == "agree" else None


def row(case: dict) -> dict:
    rv = case.get("review") or {}
    return {"id": case["id"], "title": case["title"], "created_at": case["created_at"], "status": case["status"],
            "group": GROUPS.get(case["status"], "failed"), "uploaded_by": case["uploaded_by"],
            "owner_name": case.get("owner_name"), "ai_trl": ai_trl(case), "tto_decision": rv.get("decision"),
            "tto_trl": tto_trl(case), "review_state": case["review_state"], "reviewed_at": case["reviewed_at"]}


def summary(cases: list[dict]) -> dict:
    groups = {g: 0 for g in GROUP_ORDER}
    for c in cases:
        groups[GROUPS.get(c["status"], "failed")] += 1
    return {"total": len(cases), "groups": groups,
            "reviewed": sum(1 for c in cases if c["review_state"] == "done")}


def missing_evidence(cases: list[dict]) -> list[dict]:
    """The criteria the AI found short of evidence, across cases: a criterion counts once per case, when it
    is in missing_evidence or its status is "insufficient evidence". Most often missing first."""
    out: dict[str, dict] = {}
    for c in cases:
        r = _result(c)
        if r.get("assessment_status") not in ("completed", "abstained"):
            continue
        need = r.get("missing_evidence") or {}
        status = r.get("criterion_status") or {}
        ids = list(need) + [k for k, v in status.items() if v == "insufficient evidence" and k not in need]
        for cid in ids:
            e = out.setdefault(cid, {"criterion_id": cid, "count": 0, "cases": [], "needs": []})
            e["count"] += 1
            e["cases"].append({"id": c["id"], "title": c["title"]})
            text = need.get(cid)
            if isinstance(text, str) and text and text not in e["needs"]:
                e["needs"].append(text)
    return sorted(out.values(), key=lambda e: (-e["count"], e["criterion_id"]))


def comparison(done: list[dict]) -> dict:
    """The TTO's finished reviews against the AI: same TRL, AI higher, AI lower, withheld (or no AI TRL to
    compare), and how far apart (tto - ai) the TRLs were."""
    counts = {"same": 0, "ai_higher": 0, "ai_lower": 0, "withheld": 0}
    diffs: dict[int, int] = {}
    for c in done:
        cmp = reports.comparison(c)
        if cmp is None:
            continue
        a, h = cmp["ai_trl"], cmp["tto_trl"]
        if a is None or h is None:
            counts["withheld"] += 1
            continue
        counts["same" if a == h else "ai_higher" if a > h else "ai_lower"] += 1
        diffs[h - a] = diffs.get(h - a, 0) + 1
    n = sum(counts.values())
    return {"total": n, "counts": counts, "shares": n >= SHARE_FROM,
            "differences": [{"difference": d, "count": diffs[d]} for d in sorted(diffs)]}


def reviewer(user, cases: list[dict], my_notes: int) -> dict:
    """The TTO part (design 8.3). Accounts off: every review is the one person's (reviewer_id is not set)."""
    mine = (lambda c: c["review_state"] != "none") if user.local else (lambda c: c["reviewer_id"] == user.id)
    assessed = [c for c in cases if c["status"] in ("completed", "abstained") and _result(c)]
    to_review = [row(c) for c in assessed if c["review_state"] in ("none", "in_progress")]
    to_review.sort(key=lambda x: (x["review_state"] != "in_progress", x["created_at"]))
    my = [c for c in cases if mine(c)]
    return {"to_review": to_review, "reviewed": [row(c) for c in my], "feedback_count": my_notes,
            "comparison": comparison([c for c in my if c["review_state"] == "done"])}


def build(user, cases: list[dict], activity: list[dict], my_notes: int) -> dict:
    """cases: the ones this user may see, oldest first (db order). activity: the user's audit entries,
    newest first. my_notes: how many TTO notes the user wrote."""
    titles = {c["id"]: c["title"] for c in cases}
    # "my cases": the ones the account uploaded (accounts off: all); the TTO part reads every visible case
    own = cases if user.local else [c for c in cases if c["owner_id"] == user.id]
    out = {"summary": summary(own), "cases": [row(c) for c in reversed(own)],
           "missing_evidence": missing_evidence(own),
           "activity": [dict(a, case_title=titles.get(a["case_ref"])) for a in activity],
           "reviewer": reviewer(user, cases, my_notes) if user.is_tto else None}
    return out

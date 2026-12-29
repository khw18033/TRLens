"""F3 dashboard counts (docs/DESIGN_F2_F3_ko.md, section 8), from the sample results in samples/*.json.

    web/.venv/Scripts/python -m pytest web/tests/test_dashboard.py -q     (Windows)
    web/.venv/bin/python -m pytest web/tests/test_dashboard.py -q         (macOS, Linux)

The routes, with accounts on, are tested in test_permissions.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
FIX = WEB.parent / "samples"
sys.path.insert(0, str(WEB))
from app import dashboard, db  # noqa: E402
from app.accounts import LOCAL, User  # noqa: E402


def case(name: str, n: int, review: dict | None = None, state: str = "none", owner: str | None = None,
         reviewer: str | None = None) -> dict:
    job = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    return {"id": f"C{n}", "title": name, "created_at": f"2026-12-{n:02d}T00:00:00Z", "status": db.status_of(job),
            "uploaded_by": "developer", "sample": name, "owner_id": owner, "owner_name": None, "reviewer_id": reviewer,
            "job": job, "review": review, "review_state": state, "reviewed_at": None}


def agree():
    return {"decision": "agree", "trl": None, "rationale": "Fine."}


def different(trl: int):
    return {"decision": "different", "trl": trl, "rationale": "No."}


ALL = ["leak-sensor", "solar-pump", "abstained", "failed", "error"]


def test_summary_counts_cases_by_group():
    cases = [case(n, i + 1) for i, n in enumerate(ALL)] + [dict(case("leak-sensor", 9), status="queued")]
    cases[0].update(review=agree(), review_state="done")
    s = dashboard.build(LOCAL, cases, [], 0)["summary"]
    assert s == {"total": 6, "reviewed": 1,
                 "groups": {"in_progress": 1, "completed": 2, "abstained": 1, "failed": 2}}


def test_case_rows_keep_the_ai_and_the_tto_apart_newest_first():
    cases = [case("leak-sensor", 1, different(3), "done"), case("solar-pump", 2, agree(), "done"),
             case("abstained", 3, {"decision": "withhold", "trl": None, "rationale": "Wait."}, "in_progress")]
    rows = dashboard.build(LOCAL, cases, [], 0)["cases"]
    assert [r["id"] for r in rows] == ["C3", "C2", "C1"]
    assert [(r["ai_trl"], r["tto_decision"], r["tto_trl"]) for r in rows] == \
        [(None, "withhold", None), (6, "agree", 6), (4, "different", 3)]
    # the stored AI result is not changed by the TTO's decision
    assert cases[0]["job"]["result"]["predicted_trl"] == 4


def test_missing_evidence_is_grouped_by_criterion():
    cases = [case("leak-sensor", 1), case("leak-sensor", 2), case("solar-pump", 3), case("failed", 4)]
    me = dashboard.build(LOCAL, cases, [], 0)["missing_evidence"]
    assert [(e["criterion_id"], e["count"]) for e in me] == \
        [("SITE", 2), ("APCTT-C07", 1), ("APCTT-C08", 1), ("APCTT-C09", 1)]
    site = me[0]
    assert [c["id"] for c in site["cases"]] == ["C1", "C2"]
    assert site["needs"] == ["Detection results from sensors installed on a real water network."]


def test_an_insufficient_criterion_counts_without_a_missing_evidence_entry():
    c = case("leak-sensor", 1)
    c["job"]["result"]["missing_evidence"] = {}
    assert [(e["criterion_id"], e["needs"]) for e in dashboard.build(LOCAL, [c], [], 0)["missing_evidence"]] == [("SITE", [])]


def test_the_tto_part_lists_what_to_review_and_compares_finished_reviews():
    cases = [case("leak-sensor", 1, different(3), "done"), case("solar-pump", 2, agree(), "done"),
             case("leak-sensor", 3, different(6), "done"), case("solar-pump", 4, None, "none"),
             case("leak-sensor", 5, agree(), "in_progress"), case("failed", 6), case("error", 7)]
    rv = dashboard.build(LOCAL, cases, [], 4)["reviewer"]
    assert [r["id"] for r in rv["to_review"]] == ["C5", "C4"]      # started reviews first
    assert [r["id"] for r in rv["reviewed"]] == ["C1", "C2", "C3", "C5"]
    assert rv["feedback_count"] == 4
    cmp = rv["comparison"]
    assert cmp["counts"] == {"same": 1, "ai_higher": 1, "ai_lower": 1, "withheld": 0}
    assert cmp["total"] == 3 and cmp["shares"] is False     # under 5: counts only
    assert cmp["differences"] == [{"difference": -1, "count": 1}, {"difference": 0, "count": 1},
                                  {"difference": 2, "count": 1}]


def test_the_comparison_gives_shares_from_five_reviews():
    cases = [case("leak-sensor", i, agree(), "done") for i in range(1, 6)]
    assert dashboard.build(LOCAL, cases, [], 0)["reviewer"]["comparison"]["shares"] is True


def test_accounts_see_their_own_cases_and_reviews():
    dev = User(id="u1", role="developer")
    tto = User(id="u2", role="tto")
    cases = [case("leak-sensor", 1, owner="u1"), case("solar-pump", 2, different(5), "done", owner="u3", reviewer="u2"),
             case("leak-sensor", 3, agree(), "done", owner="u3", reviewer="u9")]
    d = dashboard.build(dev, cases, [], 0)
    assert [r["id"] for r in d["cases"]] == ["C1"] and d["reviewer"] is None
    t = dashboard.build(tto, cases, [], 0)
    assert t["cases"] == [] and t["summary"]["total"] == 0
    assert [r["id"] for r in t["reviewer"]["reviewed"]] == ["C2"]
    assert [r["id"] for r in t["reviewer"]["to_review"]] == ["C1"]


def test_activity_carries_the_case_title():
    act = [{"at": "2026-12-29T00:00:00Z", "action": "case.create", "case_ref": "C1", "detail": None},
           {"at": "2026-12-29T00:00:00Z", "action": "case.delete", "case_ref": "C8", "detail": None}]
    out = dashboard.build(User(id="u1", role="developer"), [case("leak-sensor", 1, owner="u1")], act, 0)["activity"]
    assert [a["case_title"] for a in out] == ["leak-sensor", None]

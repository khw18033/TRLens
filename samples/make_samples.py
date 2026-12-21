"""Make the sample data of TRLens: fictional technologies, their PDF reports and example assessments.

    python samples/make_samples.py

Everything here is invented for this project (MIT). The JSON files have the shape of a job that an
assessment gateway answers. They are hand-written examples of what the screen can show: no model made
them, and they are not reference answers. Every quotation is checked against the page it cites.
Standard library only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "web" / "tests"))
from make_test_pdfs import Pdf, text_page  # noqa: E402

FOOTER = "Fictional sample document made for TRLens. Not a real technology or test report."

# document id -> (title, [(heading, [paragraphs]) for each page])
DOCS: dict[str, tuple[str, list[tuple[str, list[str]]]]] = {
    "solar-pump-report": ("SolarFlow irrigation pump controller", [
        ("1. Background and principle", [
            "SolarFlow is a controller that drives a small irrigation pump directly from solar panels, "
            "without a battery. It is intended for vegetable farms of up to two hectares.",
            "The power a solar panel delivers depends on its operating voltage and has a single maximum "
            "under uniform sunlight. SolarFlow searches for this maximum continuously and sets the pump "
            "speed to match the power available at each moment.",
            "Because the flow of a centrifugal pump rises with its speed, matching speed to sunlight "
            "stores energy as water in a raised tank instead of in a battery.",
        ]),
        ("2. Concept and intended use", [
            "The controller is placed between the panels and the pump motor. A farmer sets the tank level "
            "at which pumping stops, and the controller manages the rest of the day without supervision.",
            "The design requirements are a tracking efficiency of at least 95 percent, a daily water volume "
            "of at least 18 cubic metres in clear weather, and a safe stop within 2 seconds when the well "
            "runs dry.",
        ]),
        ("3. Simulation and laboratory tests", [
            "A numerical model of the panel, controller and pump was run with one year of hourly sunlight "
            "data. The simulated controller captured 97 percent of the available energy.",
            "A breadboard controller was then tested in the laboratory with a programmable power supply and "
            "a 750 watt pump in a closed water loop. The measured tracking efficiency was 96.4 percent over "
            "40 test runs.",
            "The dry-run stop was triggered 25 times by closing the inlet valve. The longest stop time was "
            "1.6 seconds.",
        ]),
        ("4. Test in a relevant environment", [
            "The breadboard was replaced by a prototype with a weatherproof housing and the final circuit "
            "board. The prototype ran for 60 days at an outdoor test field with real panels, a 12 metre "
            "well and a raised tank.",
            "On clear days the prototype delivered 19.2 cubic metres of water per day on average, above the "
            "requirement of 18 cubic metres. Tracking efficiency outdoors was 95.3 percent.",
            "Air temperature during the test ranged from 9 to 38 degrees Celsius. Two unplanned stops were "
            "caused by a loose sensor connector, which was changed on day 21.",
        ]),
        ("5. Remaining work", [
            "The test field was operated by the development team. The controller has not yet been used by "
            "farmers during a growing season.",
            "A pilot on three working farms is planned for the next season. Electrical safety certification "
            "will start after the pilot.",
        ]),
    ]),
    "leak-sensor-bench-test": ("Clip-on pipe leak sensor: bench test", [
        ("Bench test of the clip-on leak sensor", [
            "The sensor clips onto a water pipe and listens for the sound of escaping water. This report "
            "covers the first integrated unit: microphone, amplifier and signal processor.",
            "The unit detected 46 of 50 artificial leaks on a laboratory pipe loop, with 2 false alarms in "
            "100 hours of normal flow.",
            "All tests used one steel pipe of 50 millimetre diameter in a quiet room.",
        ]),
    ]),
    "leak-sensor-site-plan": ("Clip-on pipe leak sensor: site trial plan", [
        ("Plan for a trial on a town water network", [
            "The trial will place 20 sensors on buried pipes in one district for three months. Street noise "
            "and plastic pipes are the main open questions.",
            "No sensor has been installed on the network so far, and no site results are available.",
        ]),
    ]),
    "coating-note": ("Self-cleaning lens coating: idea note", [
        ("Idea note", [
            "A coating that sheds dust could keep outdoor camera lenses clean for longer.",
            "This note collects first ideas. Materials, a working principle and tests are still to be chosen.",
        ]),
    ]),
}

MET, NOT_MET, INSUFF = "met", "not met", "insufficient evidence"
PUMP = "solar-pump-report"


def ev(doc: str, page: int, span: str) -> dict:
    return {"document_id": doc, "page": page, "supporting_span": span}


# criterion -> (status, rationale, missing evidence, quotations)
SOLAR = {
    "APCTT-C01": (MET, "The report explains the power curve of a solar panel and how the controller uses it.", None, [
        ev(PUMP, 1, "The power a solar panel delivers depends on its operating voltage and has a single maximum under uniform sunlight.")]),
    "APCTT-C02": (MET, "The intended use, the place of the controller in the system and its requirements are described.", None, [
        ev(PUMP, 2, "The controller is placed between the panels and the pump motor.")]),
    "APCTT-C03": (MET, "A simulation over one year shows that the key function, tracking the power maximum, works.", None, [
        ev(PUMP, 3, "The simulated controller captured 97 percent of the available energy.")]),
    "APCTT-C04": (MET, "A breadboard was tested in the laboratory and its measured results are given.", None, [
        ev(PUMP, 3, "A breadboard controller was then tested in the laboratory with a programmable power supply and a 750 watt pump in a closed water loop."),
        ev(PUMP, 3, "The measured tracking efficiency was 96.4 percent over 40 test runs.")]),
    "APCTT-C05": (MET, "Performance was measured outdoors with real panels, a well and a tank.", None, [
        ev(PUMP, 4, "Tracking efficiency outdoors was 95.3 percent.")]),
    "APCTT-C06": (MET, "A prototype with the final circuit board ran for 60 days in conditions like those of the intended use.", None, [
        ev(PUMP, 4, "The prototype ran for 60 days at an outdoor test field with real panels, a 12 metre well and a raised tank.")]),
    "APCTT-C07": (NOT_MET, "The report says that no farmer has used the controller yet, so there is no demonstration in actual operation.",
                  "Results of a pilot on working farms, run by their own staff.", [
        ev(PUMP, 5, "The controller has not yet been used by farmers during a growing season.")]),
    "APCTT-C08": (INSUFF, "Certification is planned but has not started.",
                  "Electrical safety certificate and acceptance test records of the final product.", [
        ev(PUMP, 5, "Electrical safety certification will start after the pilot.")]),
    "APCTT-C09": (INSUFF, "The report contains no record of regular use.", "Operating records from customers over a stated period.", []),
    "APCTT-C10": (MET, "Measured daily volume is compared with the stated requirement.", None, [
        ev(PUMP, 4, "On clear days the prototype delivered 19.2 cubic metres of water per day on average, above the requirement of 18 cubic metres.")]),
    "APCTT-C11": (MET, "The tested article and the range of test conditions are described.", None, [
        ev(PUMP, 4, "Air temperature during the test ranged from 9 to 38 degrees Celsius.")]),
    "APCTT-C12": (MET, "All quoted results concern the SolarFlow controller itself.", None, [
        ev(PUMP, 1, "SolarFlow is a controller that drives a small irrigation pump directly from solar panels, without a battery.")]),
}

# A checklist of our own with two criteria: the screen also has to show criteria it does not know.
LEAK = {
    "BENCH": (MET, None, None, [
        ev("leak-sensor-bench-test", 1, "The unit detected 46 of 50 artificial leaks on a laboratory pipe loop, with 2 false alarms in 100 hours of normal flow.")]),
    "SITE": (INSUFF, None, "Detection results from sensors installed on a real water network.", [
        ev("leak-sensor-site-plan", 1, "No sensor has been installed on the network so far, and no site results are available.")]),
}


def result(case_id: str, target: tuple[str, str, str], status: str, **more) -> dict:
    kind, target_id, description = target
    out = {"schema_version": "trlens-sample-v1", "checklist_version": "trlens-sample-checklist", "case_id": case_id,
           "assessment_target": {"type": kind, "target_id": target_id, "description": description},
           "assessment_status": status, "predicted_trl": None, "criterion_status": {}, "evidence_reference": {},
           "missing_evidence": {}, "abstention_reason": None, "error_code": None}
    out.update(more)
    return out


def criteria(table: dict) -> dict:
    out = {"criterion_status": {k: v[0] for k, v in table.items()},
           "evidence_reference": {k: v[3] for k, v in table.items()},
           "missing_evidence": {k: v[2] for k, v in table.items() if v[2]}}
    if any(v[1] for v in table.values()):
        out["criterion_rationale"] = {k: v[1] for k, v in table.items() if v[1]}
    return out


def job(n: int, docs: list[str], res: dict | None, error: dict | None = None) -> dict:
    jid = f"{n:032x}"
    return {"job_id": jid, "status": "error" if error else "finished",
            "documents": [{"document_id": d, "title": DOCS[d][0], "url": f"/stage2/v1/jobs/{jid}/documents/{d}"} for d in docs],
            "result": res, "error": error, "service_version": "sample"}


COATING = ("component", "lens-coating", "Self-cleaning coating for outdoor camera lenses (fictional)")
JOBS = {
    "solar-pump": job(0xa1, [PUMP], result(
        "sample-solar-pump", ("system", "solarflow", "SolarFlow battery-free irrigation pump controller (fictional)"), "completed",
        checklist_version="APCTT-2026-CHECKLIST-v1", predicted_trl=6, **criteria(SOLAR),
        trl_rationale="A prototype close to the final design met its requirements during 60 days outdoors. Use on working farms has not been shown.")),
    "leak-sensor": job(0xa2, ["leak-sensor-bench-test", "leak-sensor-site-plan"], result(
        "sample-leak-sensor", ("system", "leak-sensor", "Clip-on acoustic leak sensor for water pipes (fictional)"), "completed",
        predicted_trl=4, **criteria(LEAK),
        trl_rationale="An integrated unit worked on a laboratory pipe loop. The site trial is only planned.")),
    "abstained": job(0xa3, ["coating-note"], result(
        "sample-coating", COATING, "abstained", abstention_reason="insufficient evidence")),
    "failed": job(0xa4, ["coating-note"], result("sample-coating", COATING, "failed", error_code="ASSESSMENT_FAILED")),
    "error": job(0xa5, ["coating-note"], None,
                 {"code": "SERVICE_INTERRUPTED", "message": "The assessment service stopped before it finished.", "retryable": True}),
}


def check() -> None:
    """Every quotation stands on the page it cites, inside one paragraph."""
    for name, j in JOBS.items():
        ids = {d["document_id"] for d in j["documents"]}
        for cid, items in ((j["result"] or {}).get("evidence_reference") or {}).items():
            for e in items:
                pages = DOCS[e["document_id"]][1]
                assert e["document_id"] in ids, f"{name} {cid}: document not in the job"
                assert any(e["supporting_span"] in p for p in pages[e["page"] - 1][1]), f"{name} {cid}: {e['supporting_span']}"


def main() -> int:
    check()
    for doc, (title, pages) in DOCS.items():
        pdf = Pdf()
        for i, (heading, paras) in enumerate(pages, start=1):
            text_page(pdf, heading, paras, f"{FOOTER}  Page {i}" if i == 1 else f"Page {i}")
        (HERE / f"{doc}.pdf").write_bytes(pdf.bytes(title))
    for name, j in JOBS.items():
        (HERE / f"{name}.json").write_text(json.dumps(j, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(DOCS)} PDFs and {len(JOBS)} example jobs written to {HERE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

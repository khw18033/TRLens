"""Criteria from the checklist: TRL level, retrieval query and reading hint.

Nothing here depends on criterion IDs. The TRL level of a criterion is read from its description
("... (TRL 6): ..."); quality criteria are recognised by words in their description. Unknown
criteria still work: they use their own description as query and hint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TRL = re.compile(r"\(TRL\s*([1-9])\)", re.IGNORECASE)

# Reading by analogy for models, software and data products (decision D81), and typical wording
# of such reports, per TRL level. Used both in the retrieval query and in the judge prompt.
_LEVEL_HINTS: dict[int, tuple[str, str]] = {
    1: (
        "scientific principles, physical processes, theory and previous studies the method is based on",
        "The report explains the scientific or engineering basis (processes, equations, prior "
        "studies or observations) underlying the assessed target.",
    ),
    2: (
        "purpose of the model or tool, intended application, how the method is designed to work",
        "The report describes what the assessed target is for and how it is designed to work in "
        "that application (concept, design, workflow).",
    ),
    3: (
        "analytical results, initial test, proof of concept, sensitivity analysis, prototype code results",
        "The report shows analytical, computational or experimental results that demonstrate the "
        "key function of the assessed target works (for example first model runs or test results).",
    ),
    4: (
        "tested with sample or synthetic data, verification of model code, comparison with benchmark",
        "An early version of the assessed target (for software or models: the code or method) was "
        "tested in a controlled setting, such as test data, benchmark problems or verification "
        "runs, and the results are reported.",
    ),
    5: (
        "calibrated and validated with field observations at a study site, comparison with measured data",
        "The assessed target (or an early version) was tested with real data or conditions "
        "representative of its intended use, such as calibration or validation against field "
        "observations at a study site, and the results are reported.",
    ),
    6: (
        "model applied and demonstrated for a real watershed, river or region, calibration and validation statistics",
        "A representative working version of the assessed target was demonstrated in a realistic "
        "setting, for example a model applied to a real basin or site with calibration or "
        "validation results.",
    ),
    # v3: 7 recognises delivery into operational use; 8 and 9 no longer accept "made available".
    # v4 (kept in v5 and v6): 7 no longer accepts a report, a data release or products made only for planning.
    7: (
        "products delivered for operational use through an operational website or web application, "
        "used with real-time streamgage data or forecasts, used by agencies or the public, "
        "field system operated in the actual environment",
        "A near-final version of the assessed target was put into, or demonstrated in, its actual "
        "operational environment: for example its maps, data or results are delivered through an "
        "operational website, web application or data service and used with real-time "
        "observations or forecasts, it is used by the intended users or agencies, or a field "
        "system or survey was carried out in the actual environment. A statement that the product "
        "itself is delivered through such an operational service counts. Publishing the report, "
        "releasing data files (a data release), or producing maps, models or data to help "
        "planners or decision makers does not, and neither does a statement that it could be "
        "used later.",
    ),
    8: (
        "final released software version, tested against stated requirements or compatibility, "
        "quality assurance review, qualification testing of the final version",
        "The final version of the assessed target was completed and qualified: for example a "
        "numbered release of the software or product was tested against stated requirements, "
        "compatibility or quality-assurance criteria. Publishing results, making maps or data "
        "available, or calibrating a model is not qualification.",
    ),
    9: (
        "used successfully in actual operations over a stated period, deployed during actual "
        "floods or storms, operated routinely for years",
        "The final assessed target was used successfully in actual operations or deployment over a "
        "stated period, for example deployed and operated during real events or run routinely for "
        "years, and the results of that use are reported. Being available, published or ready for "
        "use is not enough.",
    ),
}

_QUALITY_HINTS: list[tuple[tuple[str, ...], str, str]] = [
    (
        ("requirement", "acceptance"),
        "model performance statistics compared with acceptance criteria or targets, Nash-Sutcliffe efficiency, percent bias, error within",
        "Measured or computed performance (errors, efficiencies, accuracies) is compared with stated "
        "targets, requirements or acceptance criteria, and the report says whether they were met.",
    ),
    (
        ("test conditions", "fidelity", "test article"),
        "study area, data and period used for testing, model configuration and version tested",
        "The report describes the conditions of the tests (site, period, data, settings) and which "
        "version or configuration of the assessed target was tested.",
    ),
    (
        ("assessment target", "assessed target itself"),
        "this report describes the model, software or product developed and its documentation",
        "The evidence is about the assessed target itself (this model, software, method or "
        "system), not only about a different element or the parent project as a whole.",
    ),
]


# v7: the kind of each quality criterion, in the order of _QUALITY_HINTS. It is read from the
# description words (never from the ID), so a renamed checklist keeps working.
_QUALITY_KINDS = ("requirements", "conditions", "target")


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    description: str
    trl: int | None
    query_hint: str
    reading_hint: str
    kind: str = "level"  # v7: "level" (TRL criteria), a _QUALITY_KINDS name, or "other"


def build_criteria(checklist: dict) -> list[Criterion]:
    criteria: list[Criterion] = []
    for item in checklist["criteria"]:
        description = str(item.get("description", "")).strip()
        match = _TRL.search(description)
        level = int(match.group(1)) if match else None
        query_hint, reading_hint = "", ""
        kind = "level" if level is not None else "other"
        if level is not None and level in _LEVEL_HINTS:
            query_hint, reading_hint = _LEVEL_HINTS[level]
        elif level is None:
            lowered = description.lower()
            for kind_name, (words, query, reading) in zip(_QUALITY_KINDS, _QUALITY_HINTS):
                if any(word in lowered for word in words):
                    query_hint, reading_hint, kind = query, reading, kind_name
                    break
        criteria.append(
            Criterion(item["criterion_id"], description, level, query_hint, reading_hint, kind)
        )
    return criteria


def retrieval_query(criterion: Criterion, target_description: str) -> str:
    text = re.sub(r"^[^:]*\(TRL\s*\d\)\s*:\s*", "", criterion.description)
    parts = [text, criterion.query_hint, f"Assessed: {target_description}"]
    return " ".join(part for part in parts if part)

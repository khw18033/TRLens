"""participant_module/adapter.py — LINK TRL assessment pipeline v1.

pypdfium2 text → page passages → per-criterion dense retrieval + reranking → small LLM judges
YES/NO and picks supporting passages → TRL chosen to maximise the expected score.

Safety: every stage is guarded. If a model cannot be loaded, the time budget runs low or any
stage raises, the module still returns a valid result (abstained, with what it has), never an
exception, so a case never fails with MODULE_ERROR or TIMEOUT.
"""

from __future__ import annotations

import os
import re
import sys
import time
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from . import aggregate  # noqa: E402
from .criteria import Criterion, build_criteria, retrieval_query  # noqa: E402
from .pdftext import (  # noqa: E402
    Passage,
    extract_pages,
    is_back_cover,
    is_back_matter,
    is_reference_passage,
    sentence_bounds,
    split_passages,
)

DEFAULTS: dict[str, Any] = {
    "embedder": "BAAI/bge-base-en-v1.5/a5beb1e3e68b9ab74eb54cfd186867f64f240e1a",
    "reranker": "cross-encoder/ms-marco-MiniLM-L6-v2/233902d25c440f23af6f7d6e94d2946bac0bee0a",
    "judge": "Qwen/Qwen3-4B-Instruct-2507/cdbee75f17c01a7cc42f958dc650907174af0554",
    "judge_quant": "nf4",
    # used when the main judge cannot be loaded (no GPU memory, model missing from the store)
    "judge_fallback": "Qwen/Qwen3-1.7B/70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
    "judge_fallback_quant": "none",
    # compute dtype of the judge on CUDA. bfloat16 for the event GPU (RTX 3070);
    # Colab T4 has no native bf16, so the Colab config overrides this with "float16".
    "judge_dtype": "bfloat16",
    "use_judge": True,
    "dense_k": 40,
    "judge_passages": 6,
    "judge_batch_size": 4,
    "judge_max_input_tokens": 2048,
    "met_threshold": 0.5,
    "missing_probability": 0.3,
    "max_pages_per_document": 300,
    "max_passages": 6000,
    "span_chars": 400,
    "reserve_ms": 25000,  # stop starting new work when less than this is left
    "trl_mode": "blend",  # levels | classify | blend
    "classify_weight": 0.75,
    "overview_chars": 1500,
    # TRL decision. v8 defaults = the settings adopted in v6 (experiments on the 99 public cases)
    "overview_mode": "abstract",  # chars (first overview_chars) | abstract (whole abstract up to the next heading)
    "classify_levels": "v5-5",  # v3 | neutral | v5-5 | v5-56 | v5-765 (TRL level text, judge.LEVEL_SETS)
    "q_partial": 0.0,  # weights of the yes/no questions (0 = not asked; experiments only)
    "q_operational": 0.0,
    "q_qualified": 0.0,
    "system_min_trl": 7,  # a target the case defines as a "system" is TRL 7 or more (0 = off)
    # v9: when the TRL is 7 or more and the TRL 9 criterion is judged met, ask once more whether
    # the target was used in actual operations (real events or years of routine use); both must
    # agree to return 9. Asked before the criteria are reconciled with the TRL.
    "nine_check": True,
    # criterion evidence (B). v8 defaults = the settings adopted in v7
    "page_filter": True,  # drop passages before the abstract page and reference-list entries
    "fill_down": True,  # after the TRL: level criteria at or below it are met (with their own evidence)
    "fill_skip_levels": [4],  # levels never filled (laboratory validation is rare in field reports)
    "cap_above": False,  # after the TRL: level criteria above it are not met (no effect in v7)
    "quality_met": ["conditions", "target"],  # quality kinds met when evidence exists (C11, C12)
    "borrow_levels": [3, 5],  # filled levels whose evidence starts with the pages of the met levels 5..TRL
    # quoted spans (C) and evidence pages. v8 experiments; off by default
    "span_mode": "passage",  # passage (start of the passage) | sentence (best sentences for the criterion)
    "back_filter": False,  # also drop reference entries without initials and back-cover text
    "strip_title": False,  # passages of the abstract page start after "Abstract" (no title and authors)
    "fill_rerank": False,  # evidence of filled criteria: the passage with the best sentence first
}


# v3: tables of contents also contain the word "Abstract" ("Abstract ........ 1"), and in USGS
# reports the contents come before the abstract, so the old search returned the contents.
_LEADER = re.compile(r"(\.\s?){4,}|￾|�")
_TOCLINE = re.compile(
    r"\b(Introduction|Purpose and Scope|Methods|References Cited|Summary)\s*\.?\s*\d{1,3}\b"
)
_PAGENUM = re.compile(r"\s\d{1,3}\s+[A-Z]")


def _is_toc(text: str) -> bool:
    """True for table-of-contents text: dot leaders, 'Heading 12' entries, many page numbers."""
    return (
        len(_LEADER.findall(text)) >= 2
        or len(_TOCLINE.findall(text)) >= 2
        or len(_PAGENUM.findall(text)) >= 5
    )


def _overview(pages: list[str], limit: int) -> str:
    """The abstract of the first document (else its introduction or summary), never its contents."""
    for heading in ("Abstract", "Introduction", "Summary", "Executive Summary"):
        for text in pages[:30]:
            flat = re.sub(r"\s+", " ", text)
            for match in re.finditer(rf"\b{heading}\b", flat):
                body = flat[match.end() : match.end() + limit].strip(" .:—-")
                if len(body) >= 400 and not _is_toc(body[:600]):
                    return body
    for text in pages[:8]:
        flat = re.sub(r"\s+", " ", text).strip()
        if len(flat) > 600:
            return flat[:limit]
    return ""


_NEXT_HEADING = re.compile(
    r"\s(Introduction|Contents|Purpose and Scope|Background|Acknowledg(e)?ments|Conversion Factors)\b"
)


def _cut_abstract(text: str) -> str:
    """The abstract only: cut at the next section heading (kept when it is under 300 chars)."""
    match = _NEXT_HEADING.search(text, 300)
    return text[: match.start()].strip() if match else text


def question_items(
    criteria: list[Criterion], ranked: list, overview: str, document_id: str, names: list[str]
) -> list[tuple[str, list[Passage]]]:
    """(question, passages) for each named question: the overview and the best passages of the
    criteria at the levels the question separates."""
    from .judge import QUESTIONS

    levels = {"partial": (5, 6), "operational": (7, 9), "qualified": (8,)}
    head = [Passage(index=-1, document_id=document_id, page=1, text=overview)] if overview else []
    items = []
    for name in names:
        passages = list(head)
        for criterion, hits in zip(criteria, ranked):
            if criterion.trl in levels[name]:
                for passage, *_ in hits[:2]:
                    if passage not in passages:
                        passages.append(passage)
        items.append((QUESTIONS[name], passages))
    return items


def _abstract_page(pages: list[str]) -> int | None:
    """v7: 0-based index of the page that holds the abstract (the same search as _overview)."""
    for index, text in enumerate(pages[:30]):
        flat = re.sub(r"\s+", " ", text)
        for match in re.finditer(r"\bAbstract\b", flat):
            body = flat[match.end() : match.end() + 1500].strip(" .:—-")
            if len(body) >= 400 and not _is_toc(body[:600]):
                return index
    return None


_ABSTRACT_WORD = re.compile(r"\bAbstract\b[\s.:—-]*")


def _strip_title(passage: Passage) -> Passage:
    """v8: a passage that starts with the report title and authors ("... By A. Author ... Abstract
    Text") starts after "Abstract"; the rest is still text of the same page."""
    match = _ABSTRACT_WORD.search(passage.text[:700])
    if match and re.search(r"\bBy\b", passage.text[: match.start()]) and len(passage.text) - match.end() >= 60:
        return Passage(passage.index, passage.document_id, passage.page, passage.text[match.end() :])
    return passage


def _free_gpu() -> None:
    try:
        import gc

        import torch

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def _log(message: str) -> None:
    print(f"[link] {message}", file=sys.stderr, flush=True)


def _span(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in (". ", "; "):
        position = cut.rfind(mark)
        if position >= limit // 2:
            return cut[: position + 1].strip()
    position = cut.rfind(" ")
    return (cut[:position] if position > limit // 2 else cut).strip()


class AssessmentModule:
    def __init__(self) -> None:
        self.checklist: Mapping[str, Any] = {}
        self.criteria: list[Criterion] = []
        self.settings: dict[str, Any] = dict(DEFAULTS)
        self.device = "cpu"
        self.retriever: Any = None
        self.judge: Any = None
        self.load_error: str | None = None
        self.last_debug: dict[str, Any] = {}
        self.judge_name = ""

    # ------------------------------------------------------------------ load
    def load(self, config: Mapping[str, Any], asset_root: Path) -> None:
        self.checklist = config["checklist"]
        self.criteria = build_criteria(dict(self.checklist))
        self.settings.update(dict(config["module"].get("settings") or {}))
        compute = config.get("compute") or {}
        device = str(compute.get("device") or "cpu")
        seed = int(compute.get("seed") or 42)
        try:
            import torch

            torch.manual_seed(seed)
            if device.startswith("cuda") and not torch.cuda.is_available():
                error = RuntimeError("CUDA is not available to this worker")
                error.apctt_error_code = "CUDA_UNAVAILABLE"  # type: ignore[attr-defined]
                raise error
            self.device = device
        except ImportError:
            self.device = "cpu"

        store = Path(os.environ.get("APCTT_MODEL_STORE", ""))
        started = time.monotonic()
        try:
            from .retrieval import Retriever

            self.retriever = Retriever(
                store, self.settings["embedder"], self.settings["reranker"], self.device
            )
        except Exception as error:  # noqa: BLE001
            self.load_error = f"retriever: {type(error).__name__}"
            _log("retriever load failed\n" + traceback.format_exc())
            return
        if self.settings["use_judge"]:
            from .judge import Judge

            candidates = [(self.settings["judge"], self.settings.get("judge_quant", "none"))]
            if self.settings.get("judge_fallback"):
                candidates.append(
                    (self.settings["judge_fallback"], self.settings.get("judge_fallback_quant", "none"))
                )
            for model_path, quant in candidates:
                try:
                    self.judge = Judge(
                        store, model_path, self.device, seed, str(quant),
                        str(self.settings.get("judge_dtype", "bfloat16")),
                    )
                    self.judge_name = model_path
                    break
                except Exception as error:  # noqa: BLE001
                    self.judge = None
                    self.load_error = f"judge {model_path}: {type(error).__name__}"
                    _log(f"judge {model_path} load failed\n" + traceback.format_exc())
                    _free_gpu()
        _log(f"models loaded in {time.monotonic() - started:.1f}s on {self.device}")

    # ---------------------------------------------------------------- assess
    def assess(self, case: Mapping[str, Any], context: Any) -> dict[str, Any]:
        try:
            return self._assess(case, context)
        except Exception:  # noqa: BLE001 - never fail the case
            _log("assess failed, abstaining\n" + traceback.format_exc())
            return self._abstained(case, "The assessment pipeline stopped with an internal error.")

    def _base(self, case: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": case["schema_version"],
            "checklist_version": self.checklist["version"],
            "case_id": case["case_id"],
            "assessment_target": dict(case["assessment_target"]),
        }

    def _abstained(self, case: Mapping[str, Any], why: str) -> dict[str, Any]:
        ids = [c["criterion_id"] for c in self.checklist["criteria"]]
        result = self._base(case)
        result.update(
            assessment_status="abstained",
            predicted_trl=None,
            criterion_status={cid: "insufficient evidence" for cid in ids},
            evidence_reference={cid: [] for cid in ids},
            missing_evidence={cid: why for cid in ids},
            abstention_reason="insufficient evidence",
            error_code=None,
        )
        return result

    def _assess(self, case: Mapping[str, Any], context: Any) -> dict[str, Any]:
        s = self.settings
        started = time.monotonic()
        self._sentence_cache: dict[tuple[str, str], list[tuple[int, int, float]]] = {}

        def deadline() -> bool:
            return float(context.remaining_ms()) < float(s["reserve_ms"])

        if self.retriever is None:
            return self._abstained(case, "The evidence models could not be loaded.")

        # 1. text and passages
        passages: list[Passage] = []
        overview = ""
        for document in case["documents"]:
            limit = min(int(document["page_count"]), int(s["max_pages_per_document"]))
            pages = extract_pages(document["path"], limit)
            if not overview:
                if s["overview_mode"] == "abstract":
                    overview = _cut_abstract(_overview(pages, 4500))
                else:
                    overview = _overview(pages, int(s["overview_chars"]))
            found = split_passages(document["document_id"], pages, start_index=len(passages))
            first = _abstract_page(pages) if (s.get("page_filter") or s.get("strip_title")) else None
            if s.get("page_filter"):  # v7: no front matter, no reference-list entries
                found = [
                    p for p in found
                    if not (first is not None and p.page - 1 < first) and not is_reference_passage(p.text)
                ]
            if s.get("back_filter"):  # v8: no other reference entries, no back cover
                cover = len(pages) if pages and is_back_cover(pages[-1]) else 0
                found = [p for p in found if p.page != cover and not is_back_matter(p.text)]
            if s.get("strip_title") and first is not None:  # v8: no title and authors in quotes
                found = [_strip_title(p) if p.page - 1 == first else p for p in found]
            passages += found
        if s.get("page_filter") or s.get("back_filter") or s.get("strip_title"):
            passages = [Passage(i, p.document_id, p.page, p.text) for i, p in enumerate(passages)]
        passages = passages[: int(s["max_passages"])]
        _log(f"{len(passages)} passages in {time.monotonic() - started:.1f}s")
        if not passages:
            return self._abstained(case, "No readable text was found in the documents.")
        if deadline():
            return self._abstained(case, "The time budget ran out before the evidence search.")

        # 2. retrieval
        embeddings = self.retriever.encode_passages(passages)
        target_description = case["assessment_target"]["description"]
        queries = [retrieval_query(c, target_description) for c in self.criteria]
        ranked = self.retriever.search(
            queries, passages, embeddings, int(s["dense_k"]), int(s["judge_passages"])
        )
        _log(f"retrieval done at {time.monotonic() - started:.1f}s")

        # 3. judgement
        judgements: list[Any] = [None] * len(self.criteria)
        if self.judge is not None and not deadline():
            items = [(c, [p for p, _ in hits]) for c, hits in zip(self.criteria, ranked)]
            try:
                judgements = self.judge.judge(
                    dict(case),
                    items,
                    int(s["judge_batch_size"]),
                    int(s["judge_max_input_tokens"]),
                    deadline,
                )
            except Exception:  # noqa: BLE001
                _log("judge failed\n" + traceback.format_exc())
                judgements = [None] * len(self.criteria)
        _log(f"judgement done at {time.monotonic() - started:.1f}s")

        # 4. criteria
        status: dict[str, str] = {}
        evidence: dict[str, list[dict[str, Any]]] = {}
        missing: dict[str, str] = {}
        rationale: dict[str, str] = {}
        level_probability: dict[int, float] = {}
        judged = 0
        own: dict[str, list[Passage]] = {}  # v7: each criterion's passages, best first, one per page
        query_of = dict(zip((c.criterion_id for c in self.criteria), queries))
        for criterion, hits, judgement in zip(self.criteria, ranked, judgements):
            cid = criterion.criterion_id
            hit_passages = [p for p, _ in hits]
            preferred = (list(judgement.chosen) if judgement is not None else []) + list(range(len(hit_passages)))
            own[cid] = []
            for position in preferred:
                if hit_passages[position].page not in {p.page for p in own[cid] if p.document_id == hit_passages[position].document_id}:
                    own[cid].append(hit_passages[position])
            if judgement is None:
                p_yes = float(s["missing_probability"])
            else:
                judged += 1
                p_yes = judgement.p_yes
            if criterion.trl is not None:
                level_probability[criterion.trl] = max(
                    level_probability.get(criterion.trl, 0.0), p_yes
                )
            if judgement is not None and p_yes >= float(s["met_threshold"]) and hit_passages:
                order = list(judgement.chosen) + list(range(len(hit_passages)))
                items: list[dict[str, Any]] = []
                seen: set[tuple[str, int]] = set()
                for position in order:
                    passage = hit_passages[position]
                    key = (passage.document_id, passage.page)
                    if key in seen:
                        continue
                    seen.add(key)
                    items.append(self._item(passage, query_of[cid]))
                    if len(items) == 3:
                        break
                status[cid] = "met"
                evidence[cid] = items
                rationale[cid] = (
                    f"Judged met (p={p_yes:.2f}) from the passage on page {items[0]['page']}."
                )
            else:
                status[cid] = "insufficient evidence"
                evidence[cid] = []
                if judgement is None:
                    missing[cid] = "This criterion could not be judged within the time budget."
                else:
                    missing[cid] = (
                        "The most relevant passages found do not show that this criterion is "
                        f"satisfied (p={p_yes:.2f})."
                    )

        # 5. TRL
        result = self._base(case)
        trl = None
        distribution: dict[int, float] = {}
        level_distribution = aggregate.trl_distribution(level_probability) if judged else {}
        class_distribution: dict[int, float] = {}
        if self.judge is not None and s["trl_mode"] in ("classify", "blend") and not deadline():
            key: list[Passage] = []
            for hits in ranked:
                for passage, _ in hits[:1]:
                    if passage not in key:
                        key.append(passage)
            try:
                from .judge import LEVEL_SETS

                class_distribution = self.judge.classify(
                    dict(case), overview, key, int(s["judge_max_input_tokens"]) + 1024,
                    LEVEL_SETS[str(s["classify_levels"])],
                )
            except Exception:  # noqa: BLE001
                _log("classify failed\n" + traceback.format_exc())
        if s["trl_mode"] == "levels" or not class_distribution:
            combined = level_distribution
        elif s["trl_mode"] == "classify" or not level_distribution:
            combined = class_distribution
        else:
            w = float(s["classify_weight"])
            combined = {
                level: w * class_distribution.get(level, 0.0)
                + (1 - w) * level_distribution.get(level, 0.0)
                for level in range(1, 10)
            }
        answers: dict[str, float] = {}
        weights = {
            name: float(s[f"q_{name}"]) for name in ("partial", "operational", "qualified")
        }
        asked = [name for name, w in weights.items() if w > 0]
        if combined and asked and self.judge is not None and not deadline():
            try:
                items = question_items(
                    self.criteria, ranked, overview, case["documents"][0]["document_id"], asked
                )
                values = self.judge.ask(dict(case), items, int(s["judge_max_input_tokens"]))
                answers = dict(zip(asked, values))
                combined = aggregate.apply_questions(combined, answers, weights)
            except Exception:  # noqa: BLE001
                _log("questions failed\n" + traceback.format_exc())
        if combined and case["assessment_target"].get("type") == "system":
            combined = aggregate.apply_min_trl(combined, int(s["system_min_trl"]))
        if combined:
            trl, distribution, _ = aggregate.decide_from_distribution(combined)
        nine = None
        if (
            trl is not None and 7 <= trl < 9 and s.get("nine_check") and self.judge is not None
            and level_probability.get(9, 0.0) >= float(s["met_threshold"]) and not deadline()
        ):
            try:
                from .judge import NINE_QUERY, NINE_QUESTION

                hits = self.retriever.search(
                    [NINE_QUERY + " Assessed: " + target_description], passages, embeddings,
                    int(s["dense_k"]), 5,
                )[0]
                head = [Passage(index=-1, document_id="ov", page=0, text=overview)] if overview else []
                nine = self.judge.ask(
                    dict(case), [(NINE_QUESTION, head + [p for p, _ in hits])],
                    int(s["judge_max_input_tokens"]),
                )[0]
                if nine >= 0.5:
                    trl = 9
            except Exception:  # noqa: BLE001
                _log("nine check failed\n" + traceback.format_exc())
        changed: dict[str, str] = {}
        if trl is not None:  # v7: make the criteria agree with the TRL (off by default)
            changed = self._reconcile(int(trl), status, evidence, missing, rationale, own, query_of)
        result.update(
            criterion_status=status,
            evidence_reference=evidence,
            missing_evidence=missing,
            error_code=None,
        )
        if rationale:
            result["criterion_rationale"] = rationale
        self.last_debug = {
            "overview": overview[:300],
            "levels": level_distribution,
            "classify": class_distribution,
            "p": {c.criterion_id: (j.p_yes if j else None) for c, j in zip(self.criteria, judgements)},
            "questions": answers,
            "reconciled": changed,
            "nine": nine,
        }
        if trl is None:
            result.update(
                assessment_status="abstained",
                predicted_trl=None,
                abstention_reason="insufficient evidence",
            )
        else:
            met_levels = sorted(
                c.trl for c in self.criteria if c.trl is not None and status[c.criterion_id] == "met"
            )
            result.update(
                assessment_status="completed",
                predicted_trl=int(trl),
                abstention_reason=None,
                confidence=round(float(distribution.get(trl, 0.0)), 4),
                uncertainty={
                    "kind": "trl_interval",
                    "lower": max(1, trl - 1),
                    "upper": min(9, trl + 1),
                },
                trl_rationale=(
                    f"TRL {trl} has the highest expected agreement given the per-level "
                    f"judgements; levels judged met: {met_levels or 'none'}."
                ),
            )
        _log(f"done in {time.monotonic() - started:.1f}s, trl={trl}")
        return result

    # ------------------------------------------------------------ v7 evidence
    def _item(self, passage: Passage, query: str) -> dict[str, Any]:
        return {
            "document_id": passage.document_id,
            "page": passage.page,
            "supporting_span": self._span_for(passage.text, query),
        }

    def _sentences(self, text: str, query: str) -> list[tuple[int, int, float]]:
        """v8: (start, end, reranker score) of the sentences of text with 40+ characters; [] when
        the reranker is not available. Cached per case."""
        cache = getattr(self, "_sentence_cache", None)
        if cache is None:
            cache = self._sentence_cache = {}
        key = (query, text)
        if key not in cache:
            bounds = [(a, b) for a, b in sentence_bounds(text) if b - a >= 40]
            scored: list[tuple[int, int, float]] = []
            if bounds and self.retriever is not None:
                try:
                    values = self.retriever.reranker.predict(
                        [(query, text[a:b]) for a, b in bounds], batch_size=32, show_progress_bar=False
                    )
                    scored = [(a, b, float(v)) for (a, b), v in zip(bounds, values)]
                except Exception:  # noqa: BLE001
                    scored = []
            cache[key] = scored
        return cache[key]

    def _span_for(self, text: str, query: str) -> str:
        """The quoted span: the start of the passage, or (span_mode sentence) the sentence of the
        passage that the reranker finds closest to the criterion, extended with the sentences that
        follow it to about 160 characters. v8: the span is always one unbroken slice of the passage
        (v7 could skip short pieces between two sentences)."""
        limit = int(self.settings["span_chars"])
        if self.settings.get("span_mode") != "sentence":
            return _span(text, limit)
        scored = self._sentences(text, query)
        if len(scored) < 2:
            return _span(text, limit)
        start, end, _ = max(scored, key=lambda x: x[2])
        if end - start < 160:
            for a, b in sentence_bounds(text):
                if a >= end:
                    end = b
                    if end - start >= 160:
                        break
        return _span(text[start:end], limit)

    def _passage_score(self, passage: Passage, query: str) -> float:
        """v8 (fill_rerank): how well the best sentence of the passage fits the criterion."""
        scored = self._sentences(passage.text, query)
        return max((x[2] for x in scored), default=float("-inf"))

    def _reconcile(
        self,
        trl: int,
        status: dict[str, str],
        evidence: dict[str, list[dict[str, Any]]],
        missing: dict[str, str],
        rationale: dict[str, str],
        own: dict[str, list[Passage]],
        query_of: dict[str, str],
    ) -> dict[str, str]:
        """v7 (B): make the criterion statuses agree with the decided TRL. Off by default.

        fill_down     level criteria at or below the TRL (except fill_skip_levels) become met
        cap_above     level criteria above the TRL stop being met
        quality_met   quality kinds ("conditions", "target", ...) become met
        borrow_levels filled levels whose first evidence pages come from the met level criteria
                      from 5 up to the TRL (those pages often hold the calibration results)
        A criterion only becomes met when it has evidence passages; the spans are always text
        extracted from the cited page."""
        s = self.settings
        fill, cap = bool(s.get("fill_down")), bool(s.get("cap_above"))
        quality = {str(k) for k in (s.get("quality_met") or [])}
        if not (fill or cap or quality):
            return {}
        skip = {int(x) for x in (s.get("fill_skip_levels") or [])}
        borrow = {int(x) for x in (s.get("borrow_levels") or [])}
        donors: list[Passage] = []
        for criterion in sorted(
            (c for c in self.criteria if c.trl is not None and 5 <= c.trl <= max(trl, 5)
             and status[c.criterion_id] == "met"),
            key=lambda c: -c.trl,
        ):
            for passage in own[criterion.criterion_id][:2]:
                if passage not in donors:
                    donors.append(passage)
        changed: dict[str, str] = {}
        for criterion in self.criteria:
            cid, level = criterion.criterion_id, criterion.trl
            if status[cid] == "met":
                if cap and level is not None and level > trl:
                    status[cid] = "insufficient evidence"
                    evidence[cid] = []
                    rationale.pop(cid, None)
                    missing[cid] = f"Not counted as met: the criterion is above the decided TRL {trl}."
                    changed[cid] = "capped"
                continue
            reason = ""
            if fill and level is not None and level <= trl and level not in skip:
                reason = f"Counted as met: consistent with the decided TRL {trl}"
            elif criterion.kind in quality:
                reason = "Counted as met: the report describes this for the assessed target"
            if not reason:
                continue
            mine = own[cid]
            if s.get("fill_rerank"):  # v8: the passage whose best sentence fits best comes first
                mine = sorted(mine, key=lambda p: -self._passage_score(p, query_of[cid]))
            pool = (donors[:2] if level in borrow else []) + mine
            items: list[dict[str, Any]] = []
            seen: set[tuple[str, int]] = set()
            for passage in pool:
                key = (passage.document_id, passage.page)
                if key in seen:
                    continue
                seen.add(key)
                items.append(self._item(passage, query_of[cid]))
                if len(items) == 3:
                    break
            if not items:
                continue
            status[cid] = "met"
            evidence[cid] = items
            missing.pop(cid, None)
            rationale[cid] = f"{reason}; evidence from page {items[0]['page']}."
            changed[cid] = "borrowed" if level in borrow and donors else (
                "filled" if level is not None else "quality")
        return changed

    # --------------------------------------------------------------- cleanup
    def reset_case(self) -> None:
        pass

    def close(self) -> None:
        try:
            if self.judge is not None:
                self.judge.close()
        except Exception:  # noqa: BLE001
            pass
        self.judge = None
        self.retriever = None
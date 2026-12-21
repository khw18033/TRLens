"""Criterion judge: a small instruction model reads the retrieved passages of one criterion and
answers YES/NO plus the numbers of the supporting passages. It never writes evidence text itself:
the quoted span is always the extracted passage, so a quote cannot be fabricated."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .criteria import Criterion
from .pdftext import Passage

_SYSTEM = (
    "You are an expert assessor of Technology Readiness Levels (TRL) reading a technical report. "
    "Judge only from the passages you are given. Many assessed targets are models, software, "
    "methods or data products: read hardware words by analogy (a 'component' or 'breadboard' is "
    "an early version of the product, a 'prototype' a representative working version, a 'final "
    "system' the released product). A sentence that only claims a TRL number is not evidence. "
    "Evidence must describe what was built, tested, demonstrated or used, where, and with what "
    "result, and it must concern the assessed target itself."
)


@dataclass
class Judgement:
    p_yes: float
    chosen: list[int]  # positions (0-based) in the passage list, best first


def _prompt(case: dict, criterion: Criterion, passages: list[Passage]) -> str:
    target = case["assessment_target"]
    lines = [
        f"Assessed target ({target['type']}): {target['description']}",
        f"Intended application: {case.get('intended_application', '')}",
        f"Intended environment: {case.get('intended_environment', '')}",
        "",
        f"Criterion: {criterion.description}",
    ]
    if criterion.reading_hint:
        lines.append(f"How to read it here: {criterion.reading_hint}")
    lines += ["", "Passages from the report:"]
    for number, passage in enumerate(passages, start=1):
        lines.append(f"[{number}] (page {passage.page}) {passage.text}")
    lines += [
        "",
        "Be strict. Answer NO if the passages only describe the method, its purpose, plans, "
        "possible future uses, limitations, other projects or general background, or if they "
        "show a lower stage than the criterion requires. Answer YES only if a passage itself "
        "states what the criterion asks for, for this assessed target.",
        "Reply NO, or reply YES followed by the numbers of the supporting passages, best first "
        "(for example: YES 3 1).",
    ]
    return "\n".join(lines)


# v3: boundaries rewritten. 6 vs 7: 7 means the product itself was put into operational use.
_LEVELS = (
    "1: basic principles observed and reported (theory, physical processes, prior studies)\n"
    "2: concept and application formulated (what the product is for and how it is designed to "
    "work), no results yet\n"
    "3: analytical or computational proof of concept of the key function (first model runs, "
    "initial tests)\n"
    "4: early version tested in a controlled setting (test or synthetic data, example datasets, "
    "code verification)\n"
    "5: validated with real field data in the relevant environment, but only partly or with "
    "limited, mixed or inadequate results (calibrated at some sites only, not verified, low "
    "accuracy, short pilot)\n"
    "6: representative version calibrated and validated with satisfactory results for a real "
    "site or region; results used for a study, scenarios or planning\n"
    "7: product delivered into actual operational use: published in an operational service or "
    "web application used with real-time data or forecasts (for example flood-inundation map "
    "libraries in the USGS Flood Inundation Mapper, StreamStats), or a field system or survey "
    "carried out in the actual environment for operations\n"
    "8: final released version (numbered software release) completed and qualified: tested "
    "against stated requirements or compatibility, with user documentation\n"
    "9: final system used successfully in actual operations or real events over a stated period "
    "(for example sensors deployed at hundreds of sites during a hurricane)"
)


# v4 experiment: the same scale without surface cues (web application, release, user guide)
_LEVELS_NEUTRAL = (
    "1: basic principles observed and reported (theory, physical processes, prior studies)\n"
    "2: concept and application formulated (what the product is for and how it is designed to "
    "work), no results yet\n"
    "3: analytical or computational proof of concept of the key function (first model runs, "
    "initial tests)\n"
    "4: early version tested in a controlled setting (test or synthetic data, example datasets, "
    "code verification)\n"
    "5: validated with real field data in the relevant environment, but only partly or with "
    "limited, mixed or inadequate results (calibrated at some sites only, not verified, low "
    "accuracy, short pilot)\n"
    "6: representative version calibrated and validated with satisfactory results for a real "
    "site or region; results used for a study, scenarios or planning, or published once as a "
    "dataset or map set\n"
    "7: near-final version demonstrated in the actual operational environment: the assessed target "
    "itself is operated in its real environment as an ongoing operation (repeated monitoring or "
    "survey campaigns, an installed field system, a routine assessment program) or is in actual "
    "use by its intended users. Publishing a report, a dataset or maps, or making a tool "
    "available, is not by itself operational use\n"
    "8: final version completed and qualified: tests of the final version against stated "
    "requirements, standards or acceptance criteria are reported. A version number, a user guide "
    "or a software release alone is not qualification\n"
    "9: final system used successfully in actual operations or real events over a stated period, "
    "with the results of that use reported"
)
# v6: level texts from the v5 prompt comparison (the v3 text with single lines replaced)
def _swap_level(levels: str, number: int, line: str) -> str:
    lines = levels.split("\n")
    index = next(i for i, text in enumerate(lines) if text.startswith(f"{number}: "))
    lines[index] = line
    return "\n".join(lines)


_LINE_5_PARTIAL = (  # the TRL 5 line of v4 (+2.0 alone in the v5 comparison)
    "5: validated with real field data in the relevant environment, but the report itself says "
    "the validation was limited or the results were only partly acceptable (for example the "
    "model could not be calibrated or verified at some sites, acceptable accuracy only at part "
    "of the sites, poor or fair agreement, a short pilot at a few sites, or validation limited "
    "to one period or event)"
)
_LINE_6_SCENARIO = (  # +1.0 alone, no case worse
    "6: representative version calibrated and validated with satisfactory results for a real "
    "site or region; results used for a study, design-event or scenario simulations, or "
    "planning, without delivery into an operational service"
)
_LINE_7_SERVED = (  # 7 without the noun "map libraries"; the example hangs on real-time use
    "7: product delivered into actual operational use: the report states that it is served "
    "through an operational service or web application and used together with real-time "
    "observations or forecasts (for example maps served in the USGS Flood Inundation Mapper "
    "together with real-time streamgage data and NWS forecasts, or equations implemented in "
    "StreamStats), or a field system or survey carried out in the actual environment for "
    "operations"
)
_LEVELS_V5_5 = _swap_level(_LEVELS, 5, _LINE_5_PARTIAL)
_LEVELS_V5_56 = _swap_level(_LEVELS_V5_5, 6, _LINE_6_SCENARIO)
_LEVELS_V5_765 = _swap_level(_LEVELS_V5_56, 7, _LINE_7_SERVED)
LEVEL_SETS = {
    "v3": None,
    "neutral": _LEVELS_NEUTRAL,
    "v5-5": _LEVELS_V5_5,
    "v5-56": _LEVELS_V5_56,
    "v5-765": _LEVELS_V5_765,
}

# v4 experiment: yes/no questions that separate neighbouring levels
QUESTIONS = {
    "partial": (
        "Does the report state that the validation of the assessed target was only partial or not "
        "satisfactory? For example: it could be calibrated or verified at only some sites, it was "
        "not verified with independent data, its accuracy was judged inadequate or acceptable at "
        "only a minority of sites, or it was only a short pilot."
    ),
    "operational": (
        "Is the assessed target itself operated in its actual operational environment? For "
        "example: repeated field monitoring or survey campaigns, an installed field system that was "
        "monitored, a routine national or regional assessment program, or a service that its "
        "intended users actually use. A study, scenarios, or a one-time release of a report, data "
        "or maps is not operation."
    ),
    "qualified": (
        "Does the report describe tests of the final version of the assessed target against stated "
        "requirements, standards or acceptance criteria (qualification testing)? A version number, a "
        "user guide or example runs alone do not count."
    ),
}


def question_prompt(case: dict, question: str, passages: list[Passage]) -> str:
    target = case["assessment_target"]
    lines = [
        f"Assessed target ({target['type']}): {target['description']}",
        f"Intended application: {case.get('intended_application', '')}",
        f"Intended environment: {case.get('intended_environment', '')}",
        f"Report title: {case.get('title', '')}",
        "",
        f"Question: {question}",
        "",
        "Passages from the report:",
    ]
    for number, passage in enumerate(passages, start=1):
        lines.append(f"[{number}] (page {passage.page}) {passage.text}")
    lines += ["", "Answer from the passages only. Reply YES or NO."]
    return "\n".join(lines)


def classify_prompt(case: dict, overview: str, passages: list[Passage], levels: str | None = None) -> str:
    target = case["assessment_target"]
    lines = [
        f"Assessed target ({target['type']}): {target['description']}",
        f"Intended application: {case.get('intended_application', '')}",
        f"Intended environment: {case.get('intended_environment', '')}",
        f"Report title: {case.get('title', '')}",
        "",
        "Technology Readiness Levels (read by analogy for models, software and data products):",
        levels or _LEVELS,
        "",
        f"Report overview: {overview}",
        "",
        "Key passages from the report:",
    ]
    for number, passage in enumerate(passages, start=1):
        lines.append(f"[{number}] (page {passage.page}) {passage.text}")
    lines += [
        "",
        "Based on what the report shows was actually built, tested, demonstrated or used (not on "
        "claims or plans), what is the TRL of the assessed target? Reply with one digit from 1 "
        "to 9.",
    ]
    return "\n".join(lines)


class Judge:
    def __init__(
        self,
        store: Path,
        model_path: str,
        device: str,
        seed: int,
        quant: str = "none",
        compute_dtype: str = "bfloat16",
    ) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.manual_seed(seed)
        if compute_dtype not in ("bfloat16", "float16"):
            raise ValueError(f"judge_dtype must be bfloat16 or float16, not {compute_dtype!r}")
        cuda_dtype = getattr(torch, compute_dtype)
        folder = store / model_path
        self.device = device
        self.tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True)
        self.tokenizer.padding_side = "left"
        if self.tokenizer.pad_token is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        if quant == "nf4":
            from transformers import BitsAndBytesConfig

            if not device.startswith("cuda"):
                raise RuntimeError("nf4 models need a CUDA device")
            index = int(device.split(":")[1]) if ":" in device else 0
            self.model = AutoModelForCausalLM.from_pretrained(
                folder,
                local_files_only=True,
                dtype=cuda_dtype,
                quantization_config=BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=cuda_dtype,
                ),
                device_map={"": index},
            )
        else:
            dtype = cuda_dtype if device.startswith("cuda") else torch.float32
            self.model = AutoModelForCausalLM.from_pretrained(
                folder, local_files_only=True, dtype=dtype
            ).to(device)
        self.model.eval()
        self.yes_ids = self._first_ids(["YES", "Yes", " YES", "yes"])
        self.no_ids = self._first_ids(["NO", "No", " NO", "no"])

    def _first_ids(self, words: list[str]) -> list[int]:
        ids = {self.tokenizer.encode(w, add_special_tokens=False)[0] for w in words}
        return sorted(ids)

    def _chat(self, prompt: str) -> str:
        messages = [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": prompt}]
        try:
            return self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
            )
        except TypeError:
            return self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )

    def judge(
        self,
        case: dict,
        items: list[tuple[Criterion, list[Passage]]],
        batch_size: int,
        max_input_tokens: int,
        deadline: Any,
    ) -> list[Judgement | None]:
        """One Judgement per item; None where time ran out or the item had no passages."""
        import torch

        results: list[Judgement | None] = [None] * len(items)
        todo = [i for i, (_, passages) in enumerate(items) if passages]
        for start in range(0, len(todo), batch_size):
            if deadline():
                break
            batch = todo[start : start + batch_size]
            texts = [self._chat(_prompt(case, *items[i])) for i in batch]
            encoded = self.tokenizer(
                texts,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=max_input_tokens,
            ).to(self.device)
            with torch.inference_mode():
                output = self.model.generate(
                    **encoded,
                    max_new_tokens=10,
                    do_sample=False,
                    temperature=None,
                    top_p=None,
                    top_k=None,
                    output_scores=True,
                    return_dict_in_generate=True,
                    pad_token_id=self.tokenizer.pad_token_id,
                )
            first = torch.softmax(output.scores[0].float(), dim=-1)
            prompt_length = encoded["input_ids"].shape[1]
            for row, item_index in enumerate(batch):
                yes = float(first[row, self.yes_ids].sum())
                no = float(first[row, self.no_ids].sum())
                p_yes = yes / (yes + no) if yes + no > 0 else 0.0
                answer = self.tokenizer.decode(
                    output.sequences[row, prompt_length:], skip_special_tokens=True
                )
                count = len(items[item_index][1])
                chosen = []
                for token in re.findall(r"\d+", answer):
                    position = int(token) - 1
                    if 0 <= position < count and position not in chosen:
                        chosen.append(position)
                results[item_index] = Judgement(p_yes=p_yes, chosen=chosen)
            del output, encoded
        return results

    def classify(
        self,
        case: dict,
        overview: str,
        passages: list[Passage],
        max_input_tokens: int,
        levels: str | None = None,
    ) -> dict[int, float]:
        """Distribution over TRL 1..9 from the first generated digit."""
        import torch

        # v3: the abstract and the longer level definitions make this prompt longer. Truncation
        # cuts the end (the question), so drop key passages from the end until the prompt fits.
        keep = list(passages)
        text = self._chat(classify_prompt(case, overview, keep, levels))
        while keep and len(self.tokenizer(text, add_special_tokens=False)["input_ids"]) > max_input_tokens:
            keep.pop()
            text = self._chat(classify_prompt(case, overview, keep, levels))
        encoded = self.tokenizer(
            [text], return_tensors="pt", truncation=True, max_length=max_input_tokens
        ).to(self.device)
        with torch.inference_mode():
            logits = self.model(**encoded).logits[0, -1].float()
        digit_ids = [self.tokenizer.encode(str(d), add_special_tokens=False)[0] for d in range(1, 10)]
        probabilities = torch.softmax(logits[digit_ids], dim=-1).tolist()
        return {level: float(p) for level, p in zip(range(1, 10), probabilities)}

    def ask(
        self, case: dict, items: list[tuple[str, list[Passage]]], max_input_tokens: int
    ) -> list[float]:
        """P(YES) for each (question, passages); the question text sits before the passages, so
        truncation only drops passages from the end."""
        import torch

        answers: list[float] = []
        for question, passages in items:
            keep = list(passages)
            text = self._chat(question_prompt(case, question, keep))
            while len(keep) > 1 and len(self.tokenizer(text, add_special_tokens=False)["input_ids"]) > max_input_tokens:
                keep.pop()
                text = self._chat(question_prompt(case, question, keep))
            encoded = self.tokenizer(
                [text], return_tensors="pt", truncation=True, max_length=max_input_tokens
            ).to(self.device)
            with torch.inference_mode():
                logits = self.model(**encoded).logits[0, -1].float()
            probabilities = torch.softmax(logits, dim=-1)
            yes = float(probabilities[self.yes_ids].sum())
            no = float(probabilities[self.no_ids].sum())
            answers.append(yes / (yes + no) if yes + no > 0 else 0.5)
            del encoded, logits
        return answers

    def close(self) -> None:
        import torch

        self.model = None
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


# v9: TRL 9 confirmation (asked only when the TRL is 7 or 8 and the TRL 9 criterion is met)
NINE_QUERY = (
    "deployed during an actual flood, storm or hurricane, operated successfully in real operations "
    "over a stated period, results of the deployment"
)
NINE_QUESTION = (
    "Does the report describe the final assessed target being used in actual operations during "
    "real events (for example deployed during a real flood or hurricane) or run routinely over a "
    "stated multi-year period, and report the results of that use?"
)

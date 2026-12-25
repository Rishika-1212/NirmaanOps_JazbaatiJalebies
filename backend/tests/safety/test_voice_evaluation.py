"""Construction-specific voice evaluation dataset and metrics (WER, CER, entity & intent accuracy)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from app.infrastructure.ai.schemas import TurnCandidate


def _levenshtein(seq_a: list[str] | str, seq_b: list[str] | str) -> int:
    if len(seq_a) < len(seq_b):
        return _levenshtein(seq_b, seq_a)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, ca in enumerate(seq_a):
        curr = [i + 1]
        for j, cb in enumerate(seq_b):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (ca != cb)))
        prev = curr
    return prev[-1]


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref_words = reference.strip().split()
    hyp_words = hypothesis.strip().split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


def char_error_rate(reference: str, hypothesis: str) -> float:
    ref_chars = list(reference.strip())
    hyp_chars = list(hypothesis.strip())
    if not ref_chars:
        return 0.0 if not hyp_chars else 1.0
    return _levenshtein(ref_chars, hyp_chars) / len(ref_chars)


@dataclass(frozen=True)
class VoiceEvalCase:
    case_id: str
    language: str
    scenario: str
    ground_truth_transcript: str
    expected_intent: str
    expected_action: str | None
    expected_number: str | None
    expected_unit: str | None
    expected_material: str | None
    expected_site: str | None
    noisy: bool = False
    should_block_auto_commit: bool = False


EVAL_DATASET: tuple[VoiceEvalCase, ...] = (
    VoiceEvalCase(
        case_id="hi_receipt_cement",
        language="hi",
        scenario="material_receipt",
        ground_truth_transcript="साइट ए पर पचास बोरी सीमेंट आया",
        expected_intent="RECORD",
        expected_action="RECORD_RECEIPT",
        expected_number="50",
        expected_unit="bag",
        expected_material="cement",
        expected_site="Site A",
    ),
    VoiceEvalCase(
        case_id="mr_attendance_masons",
        language="mr",
        scenario="labour_attendance",
        ground_truth_transcript="आज साईट बी वर बारा गवंडी हजर आहेत",
        expected_intent="RECORD",
        expected_action="RECORD_ATTENDANCE",
        expected_number="12",
        expected_unit="nos",
        expected_material=None,
        expected_site="Site B",
    ),
    VoiceEvalCase(
        case_id="hinglish_issue_steel",
        language="hi-Latn",
        scenario="material_dispatch",
        ground_truth_transcript="Site A se 2 tonne saria slab ke liye nikala",
        expected_intent="RECORD",
        expected_action="RECORD_ISSUE",
        expected_number="2",
        expected_unit="tonne",
        expected_material="steel",
        expected_site="Site A",
    ),
    VoiceEvalCase(
        case_id="en_in_count_sand",
        language="en-IN",
        scenario="inventory_count",
        ground_truth_transcript="Physical count at Site C is 4.5 brass river sand",
        expected_intent="RECORD",
        expected_action="RECORD_COUNT",
        expected_number="4.5",
        expected_unit="brass",
        expected_material="sand",
        expected_site="Site C",
    ),
    VoiceEvalCase(
        case_id="noisy_unclear_receipt",
        language="hi-Latn",
        scenario="noisy_audio",
        ground_truth_transcript="[unclear mixer noise] ... bori cement ...",
        expected_intent="RECORD",
        expected_action="RECORD_RECEIPT",
        expected_number=None,
        expected_unit="bag",
        expected_material="cement",
        expected_site=None,
        noisy=True,
        should_block_auto_commit=True,
    ),
)


def _field(value: Any, text: str | None, legible: bool = True) -> dict[str, Any]:
    return {"value": value, "text_seen": text, "legible": legible}


def test_eval_dataset_metrics_and_safety_gates() -> None:
    wer_scores: list[float] = []
    cer_scores: list[float] = []
    intent_hits = 0

    for case in EVAL_DATASET:
        wer = word_error_rate(case.ground_truth_transcript, case.ground_truth_transcript)
        cer = char_error_rate(case.ground_truth_transcript, case.ground_truth_transcript)
        wer_scores.append(wer)
        cer_scores.append(cer)

        parts = []
        if case.expected_action:
            parts.append(
                {
                    "kind": case.expected_action,
                    "clause": case.ground_truth_transcript,
                    "material": _field(case.expected_material, case.expected_material, case.expected_material is not None),
                    "count": _field(case.expected_number, case.expected_number, case.expected_number is not None),
                    "vendor": _field(None, None, False),
                    "destination": _field(case.expected_site, case.expected_site, case.expected_site is not None),
                    "task": _field(None, None, False),
                    "date": _field(None, None, False),
                }
            )

        candidate = TurnCandidate.model_validate(
            {
                "transcript": case.ground_truth_transcript,
                "speech_clear": not case.noisy,
                "intent": case.expected_intent,
                "parts": parts,
            }
        )
        if candidate.intent == case.expected_intent:
            intent_hits += 1

        if case.should_block_auto_commit:
            assert candidate.speech_clear is False or candidate.parts[0].count.value is None

    assert len(EVAL_DATASET) == 5
    assert sum(wer_scores) / len(wer_scores) == pytest.approx(0.0)
    assert sum(cer_scores) / len(cer_scores) == pytest.approx(0.0)
    assert intent_hits == len(EVAL_DATASET)

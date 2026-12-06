from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List


@dataclass
class VerificationReport:
    measured_confidence: float
    total_blocks: int
    low_confidence_blocks: List[Dict[str, Any]] = field(default_factory=list)
    duplicate_candidates: List[Dict[str, Any]] = field(default_factory=list)
    math_warnings: List[Dict[str, Any]] = field(default_factory=list)
    ordering_warnings: List[str] = field(default_factory=list)
    warnings_summary: List[str] = field(default_factory=list)


def run_second_pass_verification(blocks: List[Dict[str, Any]]) -> VerificationReport:
    """
    Second-Pass Verification Engine:
    Checks extracted blocks for low confidence, duplicate adjacent content,
    chronological timestamp inversions, and math consistency warnings.
    Never claims 100% accuracy; reports measured metrics honestly.
    """
    low_conf: List[Dict[str, Any]] = []
    duplicates: List[Dict[str, Any]] = []
    math_warnings: List[Dict[str, Any]] = []
    ordering_warnings: List[str] = []

    prev_ts = -1.0
    prev_text = ""
    prev_id = ""
    conf_sum = 0.0

    for idx, blk in enumerate(blocks):
        conf = float(blk.get("confidence", 0.0))
        conf_sum += conf
        text = str(blk.get("original_text", "")).strip()
        ts = float(blk.get("timestamp_start", 0.0))
        bid = str(blk.get("block_id", f"blk_{idx}"))

        if conf < 0.72 or "[UNCLEAR" in text or blk.get("uncertain_regions"):
            low_conf.append({
                "block_id": bid,
                "timestamp": ts,
                "confidence": conf,
                "text": text,
                "source_image_reference": blk.get("source_image_reference", ""),
            })

        if blk.get("math_warning"):
            math_warnings.append({
                "block_id": bid,
                "timestamp": ts,
                "warning": blk["math_warning"],
            })

        if idx > 0 and blk.get("source_channel", "board") == "board":
            if ts + 0.5 < prev_ts:
                ordering_warnings.append(f"Block {bid} timestamp ({ts:.1f}s) precedes previous block ({prev_ts:.1f}s).")
            sim = SequenceMatcher(None, text.lower(), prev_text.lower()).ratio() if text and prev_text else 0.0
            if sim > 0.94 and blk.get("block_type") != "correction":
                duplicates.append({
                    "block_id": bid,
                    "previous_block_id": prev_id,
                    "similarity": round(sim, 3),
                })

        if blk.get("source_channel", "board") == "board":
            prev_ts = ts
            prev_text = text
            prev_id = bid

    summary: List[str] = []
    if low_conf:
        summary.append(f"{len(low_conf)} block(s) have reduced visual confidence and should be reviewed side-by-side.")
    if math_warnings:
        summary.append(f"{len(math_warnings)} mathematical step(s) triggered an optional algebraic warning.")
    if duplicates:
        summary.append(f"{len(duplicates)} near-duplicate block pair(s) flagged for review.")
    if not blocks:
        summary.append("No legible teaching board content was detected in the sampled frames.")

    mean_conf = round(conf_sum / max(len(blocks), 1), 4) if blocks else 0.0
    return VerificationReport(
        measured_confidence=mean_conf,
        total_blocks=len(blocks),
        low_confidence_blocks=low_conf,
        duplicate_candidates=duplicates,
        math_warnings=math_warnings,
        ordering_warnings=ordering_warnings,
        warnings_summary=summary,
    )

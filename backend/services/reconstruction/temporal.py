from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from services.reconstruction.math_engine import verify_equation_chain

STEP_NUM_RE = re.compile(r"^(?:step|चरण)\s*(\d+)", re.IGNORECASE)


def _same_step_or_unnumbered(a: str, b: str) -> bool:
    ma = STEP_NUM_RE.match(a.strip())
    mb = STEP_NUM_RE.match(b.strip())
    if ma and mb:
        return ma.group(1) == mb.group(1)
    return True


@dataclass
class FrameObservation:
    frame_id: str
    timestamp_sec: float
    board_hash: str
    ssim_prev: float
    quality_score: float
    occlusion_pct: float
    source_image_reference: str
    blocks: List[Dict[str, Any]]
    diagrams: List[Dict[str, Any]] = field(default_factory=list)
    sampling_reason: str = "adaptive"


@dataclass
class ReconstructedTimeline:
    board_states: List[Dict[str, Any]]
    board_events: List[Dict[str, Any]]
    blocks: List[Dict[str, Any]]
    diagrams: List[Dict[str, Any]]
    outline: List[Dict[str, Any]]
    content_markdown: str
    content_html: str
    stats: Dict[str, Any]


def _text_similarity(a: str, b: str) -> float:
    na = " ".join(a.lower().split())
    nb = " ".join(b.lower().split())
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def _bbox_overlap_or_near(b1: Dict[str, float], b2: Dict[str, float]) -> bool:
    y1 = b1.get("y", 0.0)
    h1 = b1.get("height", 0.08)
    y2 = b2.get("y", 0.0)
    h2 = b2.get("height", 0.08)
    cy1 = y1 + h1 / 2.0
    cy2 = y2 + h2 / 2.0
    x1 = b1.get("x", 0.0)
    w1 = b1.get("width", 0.3)
    x2 = b2.get("x", 0.0)
    w2 = b2.get("width", 0.3)
    horiz_overlap = min(x1 + w1, x2 + w2) - max(x1, x2)
    return abs(cy1 - cy2) <= 0.09 and (horiz_overlap > -0.15)


def reconstruct_temporal_board_history(
    observations: List[FrameObservation],
    *,
    extraction_mode: str = "board_exact",
    audio_segments: Optional[List[Dict[str, Any]]] = None,
    enable_sympy: bool = True,
) -> ReconstructedTimeline:
    """
    Stateful Temporal Board Reconstruction Engine.
    - Tracks incremental additions, updates, erasures, corrections, occlusions, and slide transitions.
    - Deduplicates unchanged blocks while preserving genuinely repeated teaching steps & corrections.
    - Never discards earlier mathematical steps when the teacher clears the board.
    """
    board_states: List[Dict[str, Any]] = []
    board_events: List[Dict[str, Any]] = []
    ledger_blocks: List[Dict[str, Any]] = []
    ledger_diagrams: List[Dict[str, Any]] = []

    active_screen_blocks: List[Dict[str, Any]] = []
    slide_number = 1
    event_counter = 0

    def _emit_event(
        event_type: str,
        ts: float,
        frame_id: str,
        content: str,
        bbox: Optional[Dict[str, float]] = None,
        conf: float = 1.0,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        nonlocal event_counter
        board_events.append(
            {
                "event_index": event_counter,
                "event_type": event_type,
                "timestamp_sec": round(ts, 3),
                "frame_id": frame_id,
                "recognized_content": content,
                "bbox_json": bbox or {},
                "confidence": round(conf, 4),
                "metadata_json": meta or {},
            }
        )
        event_counter += 1

    for state_idx, obs in enumerate(observations):
        if obs.occlusion_pct > 18.0:
            _emit_event(
                "OCCLUSION_DETECTED",
                obs.timestamp_sec,
                obs.frame_id,
                f"Teacher occluded {obs.occlusion_pct:.1f}% of board",
                conf=0.9,
            )

        # Detect whether board was cleared or slide changed relative to active_screen_blocks
        matched_prev_indices: set[int] = set()
        new_active_blocks: List[Dict[str, Any]] = []

        if active_screen_blocks:
            for blk in obs.blocks:
                for p_idx, prev_blk in enumerate(active_screen_blocks):
                    sim = _text_similarity(blk["original_text"], prev_blk["original_text"])
                    if sim >= 0.86 or (_bbox_overlap_or_near(blk["bounding_box"], prev_blk["bounding_box"]) and sim >= 0.62 and _same_step_or_unnumbered(blk["original_text"], prev_blk["original_text"])):
                        matched_prev_indices.add(p_idx)
                        break

            retention_ratio = len(matched_prev_indices) / float(len(active_screen_blocks))
            if obs.blocks and retention_ratio < 0.45 and (obs.ssim_prev < 0.92 or obs.sampling_reason in {"slide_or_scene_change", "erasure_or_clear"}):
                ev_type = "SLIDE_CHANGED" if obs.ssim_prev < 0.78 else "BOARD_CLEARED"
                _emit_event(
                    ev_type,
                    obs.timestamp_sec,
                    obs.frame_id,
                    f"{ev_type.replace('_', ' ').title()} before state {state_idx}",
                    conf=0.92,
                )
                if board_states:
                    board_states[-1]["was_cleared_after"] = True
                if ev_type == "SLIDE_CHANGED":
                    slide_number += 1
                active_screen_blocks = []
                matched_prev_indices = set()
            elif active_screen_blocks and len(matched_prev_indices) < len(active_screen_blocks):
                # Partial erasure: emit TEXT_ERASED for vanished blocks while keeping them forever in ledger_blocks!
                for p_idx, prev_blk in enumerate(active_screen_blocks):
                    if p_idx not in matched_prev_indices:
                        _emit_event(
                            "TEXT_ERASED",
                            obs.timestamp_sec,
                            obs.frame_id,
                            prev_blk["original_text"],
                            bbox=prev_blk["bounding_box"],
                            conf=0.85,
                            meta={"preserved_block_id": prev_blk["block_id"]},
                        )

        # Match incoming blocks against currently visible board blocks
        for blk in obs.blocks:
            best_match_idx: Optional[int] = None
            best_sim = 0.0
            for p_idx, prev_blk in enumerate(active_screen_blocks):
                sim = _text_similarity(blk["original_text"], prev_blk["original_text"])
                near = _bbox_overlap_or_near(blk["bounding_box"], prev_blk["bounding_box"])
                if sim >= 0.86 or (near and sim >= 0.62 and _same_step_or_unnumbered(blk["original_text"], prev_blk["original_text"])):
                    if sim > best_sim:
                        best_sim = sim
                        best_match_idx = p_idx

            if best_match_idx is not None:
                prev_blk = active_screen_blocks[best_match_idx]
                if best_sim >= 0.86:
                    # Deduplicate identical observation: extend timestamp_end, upgrade frame ref if sharper
                    prev_blk["timestamp_end"] = round(max(prev_blk["timestamp_end"], obs.timestamp_sec), 3)
                    if obs.quality_score > prev_blk.get("_frame_quality", 0.0) and blk.get("confidence", 0.0) >= prev_blk.get("confidence", 0.0) - 0.05:
                        prev_blk["original_text"] = blk["original_text"]
                        prev_blk["source_frame_id"] = obs.frame_id
                        prev_blk["source_image_reference"] = obs.source_image_reference
                        prev_blk["_frame_quality"] = obs.quality_score
                    new_active_blocks.append(prev_blk)
                else:
                    # Same spatial region modified -> correction or update! Preserve previous block in ledger AND append correction block!
                    is_math_correction = prev_blk["block_type"] in {"equation", "solution_step"} or blk["block_type"] in {"equation", "solution_step"}
                    ev_name = "CORRECTION_DETECTED" if is_math_correction else "TEXT_UPDATED"
                    _emit_event(
                        ev_name,
                        obs.timestamp_sec,
                        obs.frame_id,
                        f"{prev_blk['original_text']}  -->  {blk['original_text']}",
                        bbox=blk["bounding_box"],
                        conf=blk.get("confidence", 0.8),
                        meta={"previous_block_id": prev_blk["block_id"]},
                    )
                    corr_block = dict(blk)
                    corr_block["block_id"] = f"blk_{len(ledger_blocks)}"
                    corr_block["block_type"] = "correction" if is_math_correction else blk["block_type"]
                    corr_block["reading_order"] = len(ledger_blocks)
                    corr_block["previous_block_reference"] = prev_blk["block_id"]
                    corr_block["_frame_quality"] = obs.quality_score
                    corr_block["_slide_number"] = slide_number
                    ledger_blocks.append(corr_block)
                    new_active_blocks.append(corr_block)
            else:
                # Newly visible content on board!
                new_blk = dict(blk)
                new_blk["block_id"] = f"blk_{len(ledger_blocks)}"
                new_blk["reading_order"] = len(ledger_blocks)
                new_blk["previous_block_reference"] = ledger_blocks[-1]["block_id"] if ledger_blocks else None
                new_blk["_frame_quality"] = obs.quality_score
                new_blk["_slide_number"] = slide_number
                ledger_blocks.append(new_blk)
                new_active_blocks.append(new_blk)

                ev = "EQUATION_ADDED" if new_blk["block_type"] in {"equation", "solution_step"} else "TEXT_ADDED"
                _emit_event(
                    ev,
                    obs.timestamp_sec,
                    obs.frame_id,
                    new_blk["original_text"],
                    bbox=new_blk["bounding_box"],
                    conf=new_blk.get("confidence", 0.85),
                )

        # Deduplicate & register diagrams
        for diag in obs.diagrams:
            if not any(
                d.get("diagram_type") == diag.get("diagram_type")
                and abs(d.get("bbox", {}).get("x", 0) - diag.get("bbox", {}).get("x", 0)) < 0.08
                and abs(d.get("bbox", {}).get("y", 0) - diag.get("bbox", {}).get("y", 0)) < 0.08
                and (obs.timestamp_sec - d.get("timestamp_sec", 0)) < 15.0
                for d in ledger_diagrams
            ):
                diag_entry = dict(diag)
                diag_entry["timestamp_sec"] = round(obs.timestamp_sec, 3)
                diag_entry["source_frame_id"] = obs.frame_id
                ledger_diagrams.append(diag_entry)

                diag_blk = {
                    "block_id": f"blk_{len(ledger_blocks)}",
                    "block_type": "diagram",
                    "original_text": f"[Diagram: {diag.get('diagram_type', 'figure').title()}]",
                    "latex": None,
                    "language": "math",
                    "timestamp_start": round(obs.timestamp_sec, 3),
                    "timestamp_end": round(obs.timestamp_sec, 3),
                    "bounding_box": diag.get("bbox", {}),
                    "reading_order": len(ledger_blocks),
                    "confidence": diag.get("confidence", 0.8),
                    "source_frame_id": obs.frame_id,
                    "source_image_reference": diag.get("crop_image_path", obs.source_image_reference),
                    "uncertain_regions": [],
                    "previous_block_reference": ledger_blocks[-1]["block_id"] if ledger_blocks else None,
                    "source_channel": "board",
                    "svg_markup": diag.get("svg_markup"),
                }
                ledger_blocks.append(diag_blk)
                _emit_event(
                    "DIAGRAM_ADDED",
                    obs.timestamp_sec,
                    obs.frame_id,
                    diag_blk["original_text"],
                    bbox=diag_blk["bounding_box"],
                    conf=diag_blk["confidence"],
                )

        active_screen_blocks = new_active_blocks
        board_states.append(
            {
                "state_index": state_idx,
                "frame_id": obs.frame_id,
                "timestamp_start": round(obs.timestamp_sec, 3),
                "timestamp_end": round(obs.timestamp_sec, 3),
                "board_hash": obs.board_hash,
                "active_block_ids": [b["block_id"] for b in active_screen_blocks],
                "was_cleared_after": False,
                "slide_number": slide_number,
            }
        )

    # Apply Math-to-LaTeX & optional SymPy chain check across equation blocks
    math_indices = [i for i, b in enumerate(ledger_blocks) if b["block_type"] in {"equation", "solution_step", "correction"}]
    if math_indices:
        raw_math_steps = [ledger_blocks[i]["original_text"] for i in math_indices]
        math_results = verify_equation_chain(raw_math_steps) if enable_sympy else []
        for pos, blk_idx in enumerate(math_indices):
            if pos < len(math_results):
                res = math_results[pos]
                if not ledger_blocks[blk_idx].get("latex"):
                    ledger_blocks[blk_idx]["latex"] = res.latex
                if res.sympy_warning:
                    ledger_blocks[blk_idx]["math_warning"] = res.sympy_warning

    # Mode C: Interleave clearly separated spoken audio transcript blocks if provided
    if extraction_mode == "complete_lecture" and audio_segments:
        for seg in audio_segments:
            txt = seg.get("text", "").strip()
            if not txt:
                continue
            ledger_blocks.append(
                {
                    "block_id": f"blk_{len(ledger_blocks)}",
                    "block_type": "paragraph",
                    "original_text": txt,
                    "latex": None,
                    "language": seg.get("language", "auto"),
                    "timestamp_start": round(float(seg.get("timestamp_start", 0.0)), 3),
                    "timestamp_end": round(float(seg.get("timestamp_end", 0.0)), 3),
                    "bounding_box": {"x": 0.0, "y": 0.0, "width": 1.0, "height": 0.05},
                    "reading_order": len(ledger_blocks),
                    "confidence": 0.85,
                    "source_frame_id": "audio",
                    "source_image_reference": "",
                    "uncertain_regions": [],
                    "previous_block_reference": None,
                    "source_channel": "audio_transcript",
                }
            )
        ledger_blocks.sort(key=lambda b: (b["timestamp_start"], b["reading_order"]))
        for idx, b in enumerate(ledger_blocks):
            b["reading_order"] = idx

    # Build clean Markdown, HTML, and Document Outline
    md_lines: List[str] = []
    html_parts: List[str] = []
    outline: List[Dict[str, Any]] = []

    for b in ledger_blocks:
        btype = b["block_type"]
        text = b["original_text"]
        ts = b["timestamp_start"]
        ts_label = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
        channel_badge = "[Spoken Audio] " if b.get("source_channel") == "audio_transcript" else ""

        if btype == "heading":
            md_lines.append(f"\n## {text} `[{ts_label}]`\n")
            html_parts.append(f'<h2 data-block-id="{b["block_id"]}" data-timestamp="{ts}">{text}</h2>')
            outline.append({"block_id": b["block_id"], "title": text, "timestamp": ts})
        elif btype == "question":
            md_lines.append(f"\n**{text}** `[{ts_label}]`\n")
            html_parts.append(f'<p class="bv-question" data-block-id="{b["block_id"]}" data-timestamp="{ts}"><strong>{text}</strong></p>')
        elif btype in {"equation", "solution_step"}:
            tex = b.get("latex") or text
            md_lines.append(f"$$\n{tex}\n$$")
            html_parts.append(
                f'<div class="bv-math" data-block-id="{b["block_id"]}" data-timestamp="{ts}" data-latex="{tex}">{text}</div>'
            )
        elif btype == "correction":
            md_lines.append(f"> **[Teacher Correction @ {ts_label}]:** {text}")
            html_parts.append(
                f'<blockquote class="bv-correction" data-block-id="{b["block_id"]}" data-timestamp="{ts}"><strong>Correction:</strong> {text}</blockquote>'
            )
        elif btype == "diagram":
            md_lines.append(f"\n*{text}* `[{ts_label}]`\n")
            html_parts.append(
                f'<div class="bv-diagram" data-block-id="{b["block_id"]}" data-timestamp="{ts}">{text}</div>'
            )
        else:
            md_lines.append(f"{channel_badge}{text}")
            html_parts.append(
                f'<p data-block-id="{b["block_id"]}" data-timestamp="{ts}">{channel_badge}{text}</p>'
            )

    stats = {
        "total_states": len(board_states),
        "total_events": len(board_events),
        "total_blocks": len(ledger_blocks),
        "equation_count": sum(1 for b in ledger_blocks if b["block_type"] in {"equation", "solution_step"}),
        "diagram_count": len(ledger_diagrams),
        "correction_count": sum(1 for b in ledger_blocks if b["block_type"] == "correction"),
        "unclear_count": sum(1 for b in ledger_blocks if b.get("uncertain_regions") or "[UNCLEAR" in b.get("original_text", "")),
        "mean_confidence": round(sum(b.get("confidence", 0.0) for b in ledger_blocks) / max(len(ledger_blocks), 1), 4),
    }

    return ReconstructedTimeline(
        board_states=board_states,
        board_events=board_events,
        blocks=ledger_blocks,
        diagrams=ledger_diagrams,
        outline=outline,
        content_markdown="\n".join(md_lines).strip(),
        content_html="\n".join(html_parts).strip(),
        stats=stats,
    )

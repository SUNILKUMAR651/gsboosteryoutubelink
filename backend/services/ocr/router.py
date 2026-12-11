from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.db.models import AiProviderRequest, ExtractionCache
from services.ocr.language import detect_text_language
from services.ocr.providers import (
    OCRLineObservation,
    ProviderRecognitionResult,
    run_gemini_vision,
    run_local_vlm,
    run_rapidocr,
    run_tesseract_ocr,
)
from services.vision.enhancer import enhance_text_roi_for_ocr

MATH_SYMBOL_RE = re.compile(r"(=|\+|-|\*|/|×|÷|\^|√|∫|∑|π|θ|α|β|γ|≤|≥|≠|→|\\frac|\\sqrt|\d+\s*[a-zA-Z]\s*[\+\-=])")
QUESTION_PREFIX_RE = re.compile(r"^(Q\.?\s*\d+|Question\s*\d+|प्रश्न\s*\d+|Ex\.?\s*\d+|Example\s*\d+)", re.IGNORECASE)
STEP_PREFIX_RE = re.compile(r"^(Step\s*\d+|चरण\s*\d+|\(\d+\)|\d+\)|\=>|⇒|∴|Since|Therefore|Hence)", re.IGNORECASE)
HEADING_RE = re.compile(r"^(Chapter|Unit|Topic|Theorem|Definition|Formula|अध्याय|विषय|सूत्र|प्रमेय)\b", re.IGNORECASE)


@dataclass
class RegionRecognitionBundle:
    blocks: List[Dict[str, Any]] = field(default_factory=list)
    ocr_calls: int = 0
    vlm_calls: int = 0
    tokens_used: int = 0
    cost_inr: float = 0.0
    provider_used: str = "rapidocr"


def classify_line_block_type(text: str, bbox: Dict[str, float], line_index: int) -> str:
    stripped = text.strip()
    if not stripped:
        return "unknown"
    if HEADING_RE.match(stripped) or (line_index == 0 and bbox.get("y", 1.0) < 0.16 and len(stripped) < 64 and not MATH_SYMBOL_RE.search(stripped)):
        return "heading"
    if QUESTION_PREFIX_RE.match(stripped):
        return "question"
    if STEP_PREFIX_RE.match(stripped):
        return "solution_step"
    if MATH_SYMBOL_RE.search(stripped):
        return "equation"
    if "|" in stripped and stripped.count("|") >= 2:
        return "table"
    if any(tok in stripped for tok in ("def ", "class ", "import ", "return ", "for (", "printf(", "print(")):
        return "code"
    return "paragraph"


def _compute_image_cache_key(image_bgr: np.ndarray, mode: str, lang: str, model_tag: str) -> str:
    contig = np.ascontiguousarray(image_bgr)
    digest = hashlib.sha256(memoryview(contig))
    digest.update(f"|{image_bgr.shape}|{mode}|{lang}|{model_tag}".encode("utf-8"))
    return f"ocr:{digest.hexdigest()}"


def _convert_lines_to_structured_blocks(
    lines: List[OCRLineObservation],
    *,
    frame_id: str,
    timestamp_sec: float,
    source_image_ref: str,
    language_hint: str,
) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    prev_id: Optional[str] = None

    for idx, ln in enumerate(lines):
        block_id = f"{frame_id}_b{idx}"
        uncertain_regions: List[Dict[str, Any]] = []
        text = ln.text.strip()

        if ln.confidence < 0.42:
            uncertain_regions.append({
                "text": text,
                "reason": f"Low OCR recognition confidence ({ln.confidence:.2f})",
                "bounding_box": ln.bbox,
            })
            if ln.confidence < 0.25:
                text = f"[UNCLEAR: {text}]" if text else "[UNCLEAR]"

        btype = classify_line_block_type(text, ln.bbox, idx)
        detected_lang = ln.language if ln.language != "unknown" else (language_hint if language_hint != "auto" else detect_text_language(text))

        blocks.append(
            {
                "block_id": block_id,
                "block_type": btype,
                "original_text": text,
                "latex": None,
                "language": detected_lang,
                "timestamp_start": round(timestamp_sec, 3),
                "timestamp_end": round(timestamp_sec, 3),
                "bounding_box": ln.bbox,
                "reading_order": idx,
                "confidence": ln.confidence,
                "source_frame_id": frame_id,
                "source_image_reference": source_image_ref,
                "uncertain_regions": uncertain_regions,
                "previous_block_reference": prev_id,
                "source_channel": "board",
            }
        )
        prev_id = block_id

    return blocks


def recognize_board_frame(
    image_bgr: np.ndarray,
    *,
    frame_id: str,
    timestamp_sec: float,
    source_image_ref: str,
    board_type: str = "whiteboard",
    extraction_mode: str = "board_exact",
    language: str = "auto",
    quality_profile: str = "balanced",
    db: Optional[Session] = None,
    job_id: Optional[str] = None,
    source_sha256: str = "",
    remaining_budget_inr: float = 25.0,
) -> RegionRecognitionBundle:
    """
    Cost-optimized multimodal recognition router:
    1. Checks content-addressed ExtractionCache first.
    2. Runs local RapidOCR (and Tesseract fallback if configured / Hindi-heavy).
    3. Routes to Gemini Vision / Local VLM ONLY when configured, within budget,
       and local OCR confidence is low or dense handwriting/math requires multimodal verification.
    """
    settings = get_settings()
    model_tag = f"{settings.OCR_PRIMARY_PROVIDER}:{settings.GEMINI_VISION_MODEL or 'local'}"
    cache_key = _compute_image_cache_key(image_bgr, extraction_mode, language, model_tag)

    if db is not None:
        cached = db.query(ExtractionCache).filter(ExtractionCache.cache_key == cache_key).first()
        if cached and cached.result_json:
            cached_blocks = []
            for raw_blk in cached.result_json.get("blocks", []):
                b_copy = dict(raw_blk)
                b_copy["source_frame_id"] = frame_id
                b_copy["source_image_reference"] = source_image_ref
                cached_blocks.append(b_copy)
            db.add(
                AiProviderRequest(
                    job_id=job_id,
                    provider="cache",
                    model_name=model_tag,
                    cache_key=cache_key,
                    cache_hit=True,
                    status="cache_hit",
                )
            )
            db.commit()
            return RegionRecognitionBundle(blocks=cached_blocks, provider_used="cache")

    ocr_img = enhance_text_roi_for_ocr(image_bgr, board_type=board_type)
    primary_res = run_rapidocr(ocr_img)
    ocr_calls = 1
    vlm_calls = 0
    tokens_used = 0
    cost_inr = 0.0

    if db is not None:
        db.add(
            AiProviderRequest(
                job_id=job_id,
                provider=primary_res.provider,
                model_name=primary_res.model_name,
                cache_key=cache_key,
                cache_hit=False,
                latency_ms=primary_res.latency_ms,
                status="error" if primary_res.error else "success",
            )
        )

    lines = primary_res.lines

    # Also try RapidOCR on raw board image if enhanced ROI yielded very few lines
    if len(lines) == 0:
        alt_res = run_rapidocr(image_bgr)
        ocr_calls += 1
        if len(alt_res.lines) > len(lines):
            lines = alt_res.lines

    # Optional Tesseract baseline merge for Hindi/Devanagari or fallback when RapidOCR yields low confidence
    avg_conf = sum(l.confidence for l in lines) / max(len(lines), 1) if lines else 0.0
    if (not lines or avg_conf < 0.65 or language in {"hi", "hi-en", "sa"}) and settings.OCR_PRIMARY_PROVIDER in {"auto", "tesseract"}:
        tess_res = run_tesseract_ocr(ocr_img, lang=language)
        ocr_calls += 1
        if tess_res.lines and (not lines or sum(l.confidence for l in tess_res.lines) / len(tess_res.lines) > avg_conf + 0.08):
            lines = tess_res.lines
            avg_conf = sum(l.confidence for l in lines) / len(lines)

    blocks = _convert_lines_to_structured_blocks(
        lines,
        frame_id=frame_id,
        timestamp_sec=timestamp_sec,
        source_image_ref=source_image_ref,
        language_hint=language,
    )
    provider_used = primary_res.provider

    # Decide whether to escalate to Gemini Vision / Local VLM (only when configured & within cost ceiling)
    needs_vlm = (
        quality_profile == "high_precision"
        or len(lines) == 0
        or avg_conf < 0.72
        or any(b["block_type"] == "equation" for b in blocks)
    )
    has_vlm_provider = bool((settings.GEMINI_API_KEY and settings.GEMINI_VISION_MODEL) or (settings.LOCAL_VLM_ENDPOINT and settings.LOCAL_VLM_MODEL))

    if needs_vlm and has_vlm_provider and remaining_budget_inr > 0.25:
        hint = "\n".join(l.text for l in lines)
        vlm_res: ProviderRecognitionResult
        if settings.GEMINI_API_KEY and settings.GEMINI_VISION_MODEL:
            vlm_res = run_gemini_vision(
                image_bgr,
                frame_id=frame_id,
                timestamp_sec=timestamp_sec,
                source_image_ref=source_image_ref,
                ocr_hint_text=hint,
            )
        else:
            vlm_res = run_local_vlm(
                image_bgr,
                frame_id=frame_id,
                timestamp_sec=timestamp_sec,
                source_image_ref=source_image_ref,
            )

        vlm_calls += 1
        tokens_used += vlm_res.prompt_tokens + vlm_res.completion_tokens
        cost_inr += vlm_res.cost_inr

        if db is not None:
            db.add(
                AiProviderRequest(
                    job_id=job_id,
                    provider=vlm_res.provider,
                    model_name=vlm_res.model_name,
                    cache_key=cache_key,
                    cache_hit=False,
                    prompt_tokens=vlm_res.prompt_tokens,
                    completion_tokens=vlm_res.completion_tokens,
                    cost_inr=vlm_res.cost_inr,
                    latency_ms=vlm_res.latency_ms,
                    status="error" if vlm_res.error else "success",
                )
            )

        if not vlm_res.error and vlm_res.structured_blocks:
            blocks = []
            for idx, raw_blk in enumerate(vlm_res.structured_blocks):
                blocks.append(
                    {
                        "block_id": str(raw_blk.get("block_id") or f"{frame_id}_v{idx}"),
                        "block_type": str(raw_blk.get("block_type") or "paragraph"),
                        "original_text": str(raw_blk.get("original_text") or "").strip(),
                        "latex": raw_blk.get("latex"),
                        "language": str(raw_blk.get("language") or language),
                        "timestamp_start": float(raw_blk.get("timestamp_start") or timestamp_sec),
                        "timestamp_end": float(raw_blk.get("timestamp_end") or timestamp_sec),
                        "bounding_box": raw_blk.get("bounding_box") or {"x": 0.05, "y": 0.05, "width": 0.9, "height": 0.1},
                        "reading_order": int(raw_blk.get("reading_order") if raw_blk.get("reading_order") is not None else idx),
                        "confidence": float(raw_blk.get("confidence") or 0.88),
                        "source_frame_id": frame_id,
                        "source_image_reference": source_image_ref,
                        "uncertain_regions": raw_blk.get("uncertain_regions") or [],
                        "previous_block_reference": raw_blk.get("previous_block_reference"),
                        "source_channel": "board",
                    }
                )
            provider_used = vlm_res.provider

    if db is not None:
        if blocks:
            existing_cache = db.query(ExtractionCache).filter(ExtractionCache.cache_key == cache_key).first()
            if not existing_cache:
                db.add(
                    ExtractionCache(
                        cache_key=cache_key,
                        source_sha256=source_sha256 or "frame",
                        settings_hash=f"{extraction_mode}:{language}:{quality_profile}",
                        model_version=model_tag,
                        result_json={"blocks": blocks},
                    )
                )
        db.commit()

    return RegionRecognitionBundle(
        blocks=blocks,
        ocr_calls=ocr_calls,
        vlm_calls=vlm_calls,
        tokens_used=tokens_used,
        cost_inr=round(cost_inr, 4),
        provider_used=provider_used,
    )

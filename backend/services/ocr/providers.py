from __future__ import annotations

import base64
import json
import random
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import httpx
import numpy as np
import pytesseract

from services.api.app.core.config import get_settings
from services.ocr.language import detect_text_language
from services.ocr.prompts import BOARDVERSE_VISION_SYSTEM_PROMPT

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None  # type: ignore

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None  # type: ignore
    genai_types = None  # type: ignore


@dataclass
class OCRLineObservation:
    text: str
    confidence: float
    bbox: Dict[str, float]  # normalized x, y, width, height
    language: str
    provider: str


@dataclass
class ProviderRecognitionResult:
    provider: str
    model_name: str
    lines: List[OCRLineObservation] = field(default_factory=list)
    structured_blocks: List[Dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_inr: float = 0.0
    latency_ms: int = 0
    error: Optional[str] = None


_RAPID_OCR_SINGLETON: Optional[Any] = None


def _get_rapidocr():
    global _RAPID_OCR_SINGLETON
    if RapidOCR is None:
        return None
    if _RAPID_OCR_SINGLETON is None:
        _RAPID_OCR_SINGLETON = RapidOCR()
    return _RAPID_OCR_SINGLETON


def run_rapidocr(image_bgr: np.ndarray) -> ProviderRecognitionResult:
    t0 = time.perf_counter()
    engine = _get_rapidocr()
    if engine is None:
        return ProviderRecognitionResult(provider="rapidocr", model_name="unavailable", error="rapidocr_onnxruntime not installed")

    h, w = image_bgr.shape[:2]
    result, _ = engine(image_bgr)
    lines: List[OCRLineObservation] = []
    if result:
        for item in result:
            poly, text, conf = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            xs = [float(p[0]) for p in poly]
            ys = [float(p[1]) for p in poly]
            x_min, x_max = max(0.0, min(xs)), min(float(w), max(xs))
            y_min, y_max = max(0.0, min(ys)), min(float(h), max(ys))
            lines.append(
                OCRLineObservation(
                    text=text,
                    confidence=round(min(1.0, max(0.0, conf)), 4),
                    bbox={
                        "x": round(x_min / max(w, 1), 4),
                        "y": round(y_min / max(h, 1), 4),
                        "width": round(max(1.0, x_max - x_min) / max(w, 1), 4),
                        "height": round(max(1.0, y_max - y_min) / max(h, 1), 4),
                    },
                    language=detect_text_language(text),
                    provider="rapidocr",
                )
            )

    # Sort top-to-bottom, then left-to-right
    lines.sort(key=lambda ln: (round(ln.bbox["y"] * 20), ln.bbox["x"]))
    latency = int((time.perf_counter() - t0) * 1000)
    return ProviderRecognitionResult(
        provider="rapidocr",
        model_name="ppocr_onnx",
        lines=lines,
        latency_ms=latency,
    )


def run_tesseract_ocr(image_bgr: np.ndarray, lang: str = "eng") -> ProviderRecognitionResult:
    t0 = time.perf_counter()
    settings = get_settings()
    cmd = settings.TESSERACT_CMD or shutil.which("tesseract")
    if not cmd:
        return ProviderRecognitionResult(provider="tesseract", model_name="unavailable", error="tesseract binary not installed")
    pytesseract.pytesseract.tesseract_cmd = cmd

    h, w = image_bgr.shape[:2]
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    tess_lang = "hin+eng" if lang in {"hi", "hi-en", "auto"} else "eng"
    try:
        data = pytesseract.image_to_data(rgb, lang=tess_lang, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractError:
        data = pytesseract.image_to_data(rgb, lang="eng", output_type=pytesseract.Output.DICT)

    # Group words into lines by (block_num, par_num, line_num)
    grouped: Dict[tuple[int, int, int], List[tuple[str, float, int, int, int, int]]] = {}
    n = len(data["text"])
    for i in range(n):
        txt = str(data["text"][i]).strip()
        conf = float(data["conf"][i])
        if not txt or conf < 0:
            continue
        key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
        grouped.setdefault(key, []).append(
            (txt, conf / 100.0, int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i]))
        )

    lines: List[OCRLineObservation] = []
    for _, words in grouped.items():
        text = " ".join(w_item[0] for w_item in words).strip()
        avg_conf = sum(w_item[1] for w_item in words) / max(len(words), 1)
        x1 = min(w_item[2] for w_item in words)
        y1 = min(w_item[3] for w_item in words)
        x2 = max(w_item[2] + w_item[4] for w_item in words)
        y2 = max(w_item[3] + w_item[5] for w_item in words)
        lines.append(
            OCRLineObservation(
                text=text,
                confidence=round(min(1.0, max(0.0, avg_conf)), 4),
                bbox={
                    "x": round(x1 / max(w, 1), 4),
                    "y": round(y1 / max(h, 1), 4),
                    "width": round((x2 - x1) / max(w, 1), 4),
                    "height": round((y2 - y1) / max(h, 1), 4),
                },
                language=detect_text_language(text),
                provider="tesseract",
            )
        )

    lines.sort(key=lambda ln: (round(ln.bbox["y"] * 20), ln.bbox["x"]))
    return ProviderRecognitionResult(
        provider="tesseract",
        model_name=f"tesseract:{tess_lang}",
        lines=lines,
        latency_ms=int((time.perf_counter() - t0) * 1000),
    )


def _retry_with_backoff(fn, max_retries: int = 3, base_delay: float = 0.8):
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt == max_retries - 1:
                break
            sleep_for = base_delay * (2**attempt) + random.uniform(0.0, 0.25)
            time.sleep(sleep_for)
    raise last_exc  # type: ignore[misc]


def run_gemini_vision(
    image_bgr: np.ndarray,
    *,
    frame_id: str,
    timestamp_sec: float,
    source_image_ref: str,
    ocr_hint_text: str = "",
) -> ProviderRecognitionResult:
    settings = get_settings()
    if not settings.GEMINI_API_KEY or not settings.GEMINI_VISION_MODEL:
        return ProviderRecognitionResult(
            provider="gemini_vision",
            model_name="unconfigured",
            error="GEMINI_API_KEY and GEMINI_VISION_MODEL must both be set via environment to use Gemini Vision.",
        )
    if genai is None or genai_types is None:
        return ProviderRecognitionResult(provider="gemini_vision", model_name=settings.GEMINI_VISION_MODEL, error="google-genai SDK missing")

    t0 = time.perf_counter()
    ok, encoded = cv2.imencode(".png", image_bgr)
    if not ok:
        return ProviderRecognitionResult(provider="gemini_vision", model_name=settings.GEMINI_VISION_MODEL, error="Image encoding failed")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    user_instruction = (
        f"Frame ID: {frame_id}\n"
        f"Timestamp (sec): {timestamp_sec:.2f}\n"
        f"Source Reference: {source_image_ref}\n"
        f"Local OCR Preliminary Hints (verify visually, do not trust blindly):\n{ocr_hint_text[:1200]}\n\n"
        "Return a JSON array of extracted blocks strictly matching the schema. Do not include markdown fences."
    )

    def _call():
        return client.models.generate_content(
            model=settings.GEMINI_VISION_MODEL,
            contents=[
                genai_types.Part.from_bytes(data=encoded.tobytes(), mime_type="image/png"),
                user_instruction,
            ],
            config=genai_types.GenerateContentConfig(
                system_instruction=BOARDVERSE_VISION_SYSTEM_PROMPT,
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )

    try:
        resp = _retry_with_backoff(_call)
        raw_text = (resp.text or "[]").strip()
        parsed = json.loads(raw_text)
        blocks = parsed if isinstance(parsed, list) else parsed.get("blocks", [])
        usage = getattr(resp, "usage_metadata", None)
        p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        cost_inr = round(((p_tok * 0.000008) + (c_tok * 0.00003)), 4)
        return ProviderRecognitionResult(
            provider="gemini_vision",
            model_name=settings.GEMINI_VISION_MODEL,
            structured_blocks=blocks,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_inr=cost_inr,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    except Exception as exc:
        return ProviderRecognitionResult(
            provider="gemini_vision",
            model_name=settings.GEMINI_VISION_MODEL,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error=str(exc),
        )


def run_local_vlm(
    image_bgr: np.ndarray,
    *,
    frame_id: str,
    timestamp_sec: float,
    source_image_ref: str,
) -> ProviderRecognitionResult:
    """Call an OpenAI-compatible local VLM endpoint (e.g. Ollama/vLLM) if configured."""
    settings = get_settings()
    if not settings.LOCAL_VLM_ENDPOINT or not settings.LOCAL_VLM_MODEL:
        return ProviderRecognitionResult(provider="local_vlm", model_name="unconfigured", error="LOCAL_VLM_ENDPOINT/MODEL not set")

    t0 = time.perf_counter()
    ok, encoded = cv2.imencode(".png", image_bgr)
    if not ok:
        return ProviderRecognitionResult(provider="local_vlm", model_name=settings.LOCAL_VLM_MODEL, error="Image encode failed")
    b64 = base64.b64encode(encoded.tobytes()).decode("ascii")

    try:
        resp = httpx.post(
            settings.LOCAL_VLM_ENDPOINT.rstrip("/") + "/v1/chat/completions",
            json={
                "model": settings.LOCAL_VLM_MODEL,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": BOARDVERSE_VISION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Frame ID: {frame_id}, Timestamp: {timestamp_sec:.2f}s, Ref: {source_image_ref}. Return JSON list only."},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    },
                ],
            },
            timeout=45.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        content = payload["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        blocks = parsed if isinstance(parsed, list) else parsed.get("blocks", [])
        return ProviderRecognitionResult(
            provider="local_vlm",
            model_name=settings.LOCAL_VLM_MODEL,
            structured_blocks=blocks,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    except Exception as exc:
        return ProviderRecognitionResult(
            provider="local_vlm",
            model_name=settings.LOCAL_VLM_MODEL,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error=str(exc),
        )


def transcribe_audio_for_complete_lecture(video_path: Path, language: str = "auto") -> List[Dict[str, Any]]:
    """Optional Mode C spoken audio transcription via OpenAI Whisper API or local whisper if installed."""
    settings = get_settings()
    if settings.OPENAI_API_KEY:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=settings.OPENAI_API_KEY)
            with video_path.open("rb") as audio_file:
                resp = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    response_format="verbose_json",
                )
            segments = getattr(resp, "segments", None) or []
            return [
                {
                    "timestamp_start": float(seg.get("start", 0.0) if isinstance(seg, dict) else getattr(seg, "start", 0.0)),
                    "timestamp_end": float(seg.get("end", 0.0) if isinstance(seg, dict) else getattr(seg, "end", 0.0)),
                    "text": str(seg.get("text", "") if isinstance(seg, dict) else getattr(seg, "text", "")).strip(),
                    "language": language,
                }
                for seg in segments
            ]
        except Exception:
            return []
    return []

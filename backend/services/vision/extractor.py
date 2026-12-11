from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

import cv2
import imagehash
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim

from services.api.app.core.config import get_settings
from services.vision.board_detector import DetectedBoardRegion, detect_teaching_boards
from services.vision.enhancer import enhance_board_image
from services.vision.ingestion import VideoChunkSpec
from services.vision.occlusion import detect_teacher_occlusion, recover_occluded_board
from services.vision.quality import FrameQualityMetrics, score_frame_quality


@dataclass
class ExtractedKeyframe:
    frame_id: str
    chunk_index: int
    frame_number: int
    timestamp_sec: float
    raw_image_path: str
    enhanced_image_path: str
    perceptual_hash: str
    ssim_prev: float
    sampling_reason: str
    board_regions: List[DetectedBoardRegion]
    quality: FrameQualityMetrics
    recovered_from_occlusion: bool = False
    is_pre_erase_retention: bool = False
    enhanced_bgr: Optional[np.ndarray] = field(default=None, repr=False)


def compute_phash(image_bgr: np.ndarray) -> str:
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    return str(imagehash.phash(pil_img))


def compute_ssim_fast(img_a_bgr: np.ndarray, img_b_bgr: np.ndarray) -> float:
    small_a = cv2.cvtColor(cv2.resize(img_a_bgr, (256, 144)), cv2.COLOR_BGR2GRAY)
    small_b = cv2.cvtColor(cv2.resize(img_b_bgr, (256, 144)), cv2.COLOR_BGR2GRAY)
    score, _ = ssim(small_a, small_b, full=True)
    return float(score)


def _edge_density(image_bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(cv2.resize(image_bgr, (320, 180)), cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    return float(np.count_nonzero(edges)) / float(edges.size)


def _local_writing_change(img_a_bgr: np.ndarray, img_b_bgr: np.ndarray) -> tuple[int, float]:
    """Detect small localized handwriting/symbol edits (e.g. changing a single digit '7' -> '8')."""
    ga = cv2.cvtColor(cv2.resize(img_a_bgr, (640, 360)), cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(cv2.resize(img_b_bgr, (640, 360)), cv2.COLOR_BGR2GRAY)
    diff = cv2.absdiff(ga, gb)
    changed_px = int(np.count_nonzero(diff > 32))
    # Max mean-abs-diff across 8x8 cells to distinguish real glyph edits from global camera noise
    cells = diff.reshape(8, 45, 8, 80).transpose(0, 2, 1, 3).reshape(64, -1)
    max_cell_mad = float(np.max(np.mean(cells, axis=1)))
    return changed_px, max_cell_mad


def extract_adaptive_frames_for_chunk(
    video_path: Path,
    output_dir: Path,
    chunk: VideoChunkSpec,
    *,
    manual_roi: Optional[Dict[str, float]] = None,
    quality_profile: str = "balanced",
    static_fps: Optional[float] = None,
    active_fps: Optional[float] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> List[ExtractedKeyframe]:
    """
    Stage 2-6 Adaptive Frame Extractor:
    - Probes stream chunk-by-chunk without loading entire video into memory.
    - Adapts sampling density based on writing delta, motion intensity, slide transitions, and erasure events.
    - Retains sharpest unoccluded frame right before board erasures / slide switches.
    - Detects boards, enhances contrast/glare, recovers occlusions, and scores 9 quality dimensions.
    """
    settings = get_settings()
    output_dir.mkdir(parents=True, exist_ok=True)

    low_fps = static_fps or settings.ADAPTIVE_STATIC_FPS
    high_fps = active_fps or settings.ADAPTIVE_ACTIVE_FPS
    if quality_profile == "high_precision":
        high_fps = max(high_fps, 3.0)
    elif quality_profile == "fast":
        low_fps = min(low_fps, 0.35)
        high_fps = min(high_fps, 1.5)

    probe_step_sec = 1.0 / max(high_fps, 1.0)
    static_min_gap_sec = 1.0 / max(low_fps, 0.25)

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV could not open video stream: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    keyframes: List[ExtractedKeyframe] = []

    # Candidate frames sampled during probe pass using sequential grab/retrieve to avoid H.264 re-seeks
    raw_samples: List[tuple[int, float, np.ndarray, float, float, str]] = []
    prev_probe_bgr: Optional[np.ndarray] = None
    prev_probe_gray: Optional[np.ndarray] = None
    prev_edge = 0.0
    last_kept_ts = -999.0
    last_read_idx = -1

    start_idx = min(max(0, int(round(chunk.start_sec * fps))), max(0, total_frames - 1)) if total_frames > 0 else int(round(chunk.start_sec * fps))
    if start_idx > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_idx)
    cur_pos = start_idx

    t = chunk.start_sec
    while t <= chunk.end_sec + 1e-4:
        if cancel_check and cancel_check():
            break
        frame_idx = min(max(0, int(round(t * fps))), max(0, total_frames - 1)) if total_frames > 0 else int(round(t * fps))

        if frame_idx == last_read_idx and prev_probe_bgr is not None:
            frame_bgr = prev_probe_bgr
            ok = True
        elif frame_idx < cur_pos or (frame_idx - cur_pos) > 150:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame_bgr = cap.read()
            cur_pos = frame_idx + 1
        else:
            ok = True
            while cur_pos < frame_idx:
                if not cap.grab():
                    ok = False
                    break
                cur_pos += 1
            if ok:
                ok = cap.grab()
                if ok:
                    ok, frame_bgr = cap.retrieve()
                    cur_pos += 1
                else:
                    frame_bgr = None
            else:
                frame_bgr = None

        if not ok or frame_bgr is None:
            break
        last_read_idx = frame_idx

        cur_gray = cv2.cvtColor(cv2.resize(frame_bgr, (320, 180)), cv2.COLOR_BGR2GRAY)
        cur_edge = float(np.count_nonzero(cv2.Canny(cur_gray, 50, 150))) / float(cur_gray.size)
        if prev_probe_bgr is None:
            raw_samples.append((frame_idx, round(t, 3), frame_bgr, 0.0, cur_edge, "chunk_start"))
            prev_probe_bgr = frame_bgr
            prev_probe_gray = cur_gray
            prev_edge = cur_edge
            last_kept_ts = t
        else:
            diff_small = cv2.absdiff(prev_probe_gray, cur_gray)  # type: ignore[arg-type]
            mean_diff = float(np.mean(diff_small))
            edge_delta = cur_edge - prev_edge
            if mean_diff < 0.6 and abs(edge_delta) < 0.0015 and (t - last_kept_ts) < static_min_gap_sec:
                sim = 0.998
                changed_px = 0
                max_cell_mad = 0.0
            else:
                sim = compute_ssim_fast(prev_probe_bgr, frame_bgr)
                changed_px, max_cell_mad = _local_writing_change(prev_probe_bgr, frame_bgr)
            reason = ""
            # Pre-erase retention: if edges drop sharply (content erased or cleared), ensure previous frame was saved
            if prev_edge > 0.004 and edge_delta < -0.35 * prev_edge:
                if raw_samples and abs(raw_samples[-1][1] - (t - probe_step_sec)) > 0.25:
                    raw_samples.append((frame_idx - 1, round(max(chunk.start_sec, t - probe_step_sec), 3), prev_probe_bgr, sim, prev_edge, "pre_erasure_peak"))
                reason = "erasure_or_clear"
            elif sim < 0.82:
                reason = "slide_or_scene_change"
            elif abs(edge_delta) > 0.0025 or sim < 0.965 or (changed_px >= 90 and max_cell_mad >= 2.0):
                reason = "active_writing"
            elif (t - last_kept_ts) >= static_min_gap_sec:
                reason = "static_heartbeat"

            if reason:
                raw_samples.append((frame_idx, round(t, 3), frame_bgr, sim, cur_edge, reason))
                last_kept_ts = t

            prev_probe_bgr = frame_bgr
            prev_probe_gray = cur_gray
            prev_edge = cur_edge

        t += probe_step_sec

    cap.release()

    # Pass 2: Board detection, occlusion detection & nearby recovery, enhancement, quality scoring
    clean_board_history: List[np.ndarray] = []
    prev_board_bbox = None
    prev_kept_board: Optional[np.ndarray] = None

    for idx, (frame_idx, ts, frame_bgr, sim_prev, ed, reason) in enumerate(raw_samples):
        if cancel_check and cancel_check():
            break
        regions = detect_teaching_boards(frame_bgr, manual_roi=manual_roi, previous_bbox=prev_board_bbox)
        if not regions:
            # Keep minimal telemetry check only when no board is present across whole lecture
            continue

        primary = regions[0]
        prev_board_bbox = primary.pixel_bbox
        board_img = primary.rectified_image

        ref_clean = clean_board_history[-1] if clean_board_history else None
        occ = detect_teacher_occlusion(board_img, reference_board_bgr=ref_clean, board_type=primary.board_type)

        recovered = False
        if occ.occlusion_pct > 6.0 and clean_board_history:
            board_img, recovered, _ = recover_occluded_board(board_img, occ.occlusion_mask, clean_board_history[-4:])
        elif occ.occlusion_pct <= 4.0:
            clean_board_history.append(board_img.copy())
            if len(clean_board_history) > 12:
                clean_board_history.pop(0)

        enh = enhance_board_image(board_img, board_type=primary.board_type)
        board_vis = primary.bbox["width"] * primary.bbox["height"]
        q = score_frame_quality(
            enh.enhanced_bgr,
            board_visibility=board_vis,
            occlusion_pct=occ.occlusion_pct if not recovered else max(0.0, occ.occlusion_pct * 0.2),
            glare_score=enh.glare_score,
            contrast_score=enh.contrast_score,
            prev_edge_density=ed,
        )

        # Deduplicate near-identical static frames unless it's a pre-erasure peak, slide change, or localized edit
        board_ssim = compute_ssim_fast(prev_kept_board, board_img) if prev_kept_board is not None else 0.0
        board_changed_px, board_cell_mad = _local_writing_change(prev_kept_board, board_img) if prev_kept_board is not None else (9999, 99.0)
        if (
            prev_kept_board is not None
            and board_ssim > 0.992
            and board_changed_px < 90
            and board_cell_mad < 2.0
            and reason == "static_heartbeat"
            and q.composite_score <= 0.85
        ):
            continue

        frame_id = f"c{chunk.chunk_index}_f{frame_idx}"
        raw_path = output_dir / f"{frame_id}_raw.png"
        enh_path = output_dir / f"{frame_id}_enh.png"
        png_flags = [cv2.IMWRITE_PNG_COMPRESSION, 1]
        cv2.imwrite(str(raw_path), frame_bgr, png_flags)
        cv2.imwrite(str(enh_path), enh.enhanced_bgr, png_flags)

        phash = compute_phash(board_img)
        prev_kept_board = board_img.copy()

        keyframes.append(
            ExtractedKeyframe(
                frame_id=frame_id,
                chunk_index=chunk.chunk_index,
                frame_number=frame_idx,
                timestamp_sec=ts,
                raw_image_path=str(raw_path),
                enhanced_image_path=str(enh_path),
                perceptual_hash=phash,
                ssim_prev=round(board_ssim if board_ssim > 0 else sim_prev, 4),
                sampling_reason=reason,
                board_regions=regions,
                quality=q,
                recovered_from_occlusion=recovered,
                is_pre_erase_retention=(reason == "pre_erasure_peak"),
                enhanced_bgr=enh.enhanced_bgr,
            )
        )

    return keyframes

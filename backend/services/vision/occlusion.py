from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple
import cv2
import numpy as np


@dataclass
class OcclusionReport:
    occlusion_pct: float
    occlusion_mask: np.ndarray  # uint8 mask (255 where obstructed)
    obstructed_boxes: List[Tuple[int, int, int, int]]


def detect_teacher_occlusion(
    current_board_bgr: np.ndarray,
    reference_board_bgr: Optional[np.ndarray] = None,
    board_type: str = "whiteboard",
) -> OcclusionReport:
    """
    Detect foreground obstruction (e.g., teacher standing/walking across board).
    Combines skin/clothing foreground color anomalies on uniform board surfaces
    with temporal foreground silhouette difference when a clean reference exists.
    """
    h, w = current_board_bgr.shape[:2]
    mask = np.zeros((h, w), dtype=np.uint8)

    if reference_board_bgr is not None and reference_board_bgr.shape == current_board_bgr.shape:
        diff = cv2.absdiff(current_board_bgr, reference_board_bgr)
        diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
        _, fg = cv2.threshold(diff_gray, 38, 255, cv2.THRESH_BINARY)
        # Keep only large connected blobs (human body/arm), ignoring thin pen strokes
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
        opened = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel)
        dilated = cv2.dilate(opened, kernel, iterations=1)
        mask = cv2.bitwise_or(mask, dilated)
    else:
        # Single-frame heuristic: large low-brightness blob on whiteboard or skin-tone regions
        hsv = cv2.cvtColor(current_board_bgr, cv2.COLOR_BGR2HSV)
        if board_type in {"whiteboard", "slide", "smart_board"}:
            dark_blob = ((hsv[:, :, 2] < 105) & (hsv[:, :, 1] > 35)).astype(np.uint8) * 255
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (23, 23))
            opened = cv2.morphologyEx(dark_blob, cv2.MORPH_OPEN, kernel)
            mask = cv2.bitwise_or(mask, opened)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    obstructed_boxes: List[Tuple[int, int, int, int]] = []
    valid_mask = np.zeros((h, w), dtype=np.uint8)
    min_blob_area = 0.025 * float(h * w)
    for cnt in contours:
        if cv2.contourArea(cnt) >= min_blob_area:
            x, y, bw, bh = cv2.boundingRect(cnt)
            obstructed_boxes.append((x, y, bw, bh))
            cv2.rectangle(valid_mask, (x, y), (x + bw, y + bh), 255, -1)

    occ_pct = round((float(np.count_nonzero(valid_mask)) / float(h * w)) * 100.0, 2)
    return OcclusionReport(
        occlusion_pct=occ_pct,
        occlusion_mask=valid_mask,
        obstructed_boxes=obstructed_boxes,
    )


def recover_occluded_board(
    current_board_bgr: np.ndarray,
    occlusion_mask: np.ndarray,
    nearby_clean_frames: List[np.ndarray],
) -> tuple[np.ndarray, bool, float]:
    """
    Merge verified visible regions from nearest unobstructed frames without hallucination.
    Returns (merged_image, recovered_any, recovered_fraction).
    """
    if not nearby_clean_frames or int(np.count_nonzero(occlusion_mask)) == 0:
        return current_board_bgr, False, 0.0

    # Pick the nearby clean frame whose unoccluded pixels best match the current board
    unocc_mask = occlusion_mask == 0
    best_frame: Optional[np.ndarray] = None
    best_err = float("inf")
    for cand in nearby_clean_frames:
        if cand.shape != current_board_bgr.shape:
            continue
        diff = np.abs(cand.astype(np.float32) - current_board_bgr.astype(np.float32))
        if int(np.count_nonzero(unocc_mask)) > 0:
            err = float(np.mean(diff[unocc_mask]))
        else:
            err = float(np.mean(diff))
        if err < best_err:
            best_err = err
            best_frame = cand

    if best_frame is None or best_err > 45.0:
        return current_board_bgr, False, 0.0

    merged = current_board_bgr.copy()
    occ_bool = occlusion_mask > 0
    merged[occ_bool] = best_frame[occ_bool]
    recovered_fraction = round(float(np.count_nonzero(occ_bool)) / float(occlusion_mask.size), 4)
    return merged, True, recovered_fraction

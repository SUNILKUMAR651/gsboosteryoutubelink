from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


@dataclass
class DetectedBoardRegion:
    region_index: int
    board_type: str  # whiteboard, blackboard, smart_board, slide, tablet
    bbox: Dict[str, float]  # x, y, width, height in normalized 0..1 coordinates
    pixel_bbox: Tuple[int, int, int, int]  # x, y, w, h in pixels
    homography: Optional[List[List[float]]]
    confidence: float
    rectified_image: np.ndarray


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _classify_board_appearance(crop_bgr: np.ndarray) -> str:
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    v_mean = float(np.mean(hsv[:, :, 2]))
    s_mean = float(np.mean(hsv[:, :, 1]))
    # Check edge crispness for screen/slide vs physical board
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    hist_std = float(np.std(gray))
    if v_mean < 95:
        return "blackboard"
    if v_mean > 195 and s_mean < 35 and hist_std < 62:
        return "whiteboard"
    if s_mean < 40 and hist_std >= 40:
        return "smart_board"
    return "slide"


def _has_meaningful_writing_or_board_surface(frame_bgr: np.ndarray) -> tuple[bool, float]:
    """Check whether a frame contains a plausible teaching board / slide / writing surface."""
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    edge_density = float(np.count_nonzero(edges)) / float(edges.size)
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    # Pure solid frames (completely blank or no text/geometry at all) score very low
    if edge_density < 0.0012 and lap_var < 5.0:
        return False, 0.15
    # Heuristic: teaching boards have structured localized high-contrast text/diagram strokes
    # whereas random busy natural textures have high uniform edge clutter (>0.22) without planar regions
    blocks_x, blocks_y = 6, 4
    h, w = gray.shape
    bh, bw = max(1, h // blocks_y), max(1, w // blocks_x)
    planar_cells = 0
    for r in range(blocks_y):
        for c in range(blocks_x):
            cell = gray[r * bh : (r + 1) * bh, c * bw : (c + 1) * bw]
            if float(np.std(cell)) < 48.0:
                planar_cells += 1
    planar_ratio = planar_cells / float(blocks_x * blocks_y)
    # A board or slide has significant planar background cells OR clean text strokes
    has_board = planar_ratio >= 0.35 or (0.0015 <= edge_density <= 0.16)
    confidence = min(0.98, max(0.2, 0.45 + 0.45 * planar_ratio))
    return has_board, round(confidence, 3)


def detect_teaching_boards(
    frame_bgr: np.ndarray,
    manual_roi: Optional[Dict[str, float]] = None,
    previous_bbox: Optional[Tuple[int, int, int, int]] = None,
) -> List[DetectedBoardRegion]:
    """
    Detect one or more teaching board regions with perspective rectification and motion smoothing.
    Note: Generic pretrained object detectors are NOT assumed to localize classroom boards reliably;
    we combine planar quadrilateral contour detection, background uniformity analysis, and optional
    manual ROI / custom fine-tuned detector hooks.
    """
    h, w = frame_bgr.shape[:2]

    if manual_roi:
        x = max(0, int(manual_roi.get("x", 0.0) * w))
        y = max(0, int(manual_roi.get("y", 0.0) * h))
        rw = max(32, min(w - x, int(manual_roi.get("width", 1.0) * w)))
        rh = max(32, min(h - y, int(manual_roi.get("height", 1.0) * h)))
        crop = frame_bgr[y : y + rh, x : x + rw]
        btype = _classify_board_appearance(crop)
        return [
            DetectedBoardRegion(
                region_index=0,
                board_type=btype,
                bbox={"x": round(x / w, 4), "y": round(y / h, 4), "width": round(rw / w, 4), "height": round(rh / h, 4)},
                pixel_bbox=(x, y, rw, rh),
                homography=None,
                confidence=0.99,
                rectified_image=crop.copy(),
            )
        ]

    has_board, base_conf = _has_meaningful_writing_or_board_surface(frame_bgr)
    if not has_board:
        return []

    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 40, 130)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates: List[Tuple[float, np.ndarray, Tuple[int, int, int, int]]] = []
    frame_area = float(h * w)

    for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
        area = cv2.contourArea(cnt)
        if area < 0.20 * frame_area:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        bx, by, bw, bh = cv2.boundingRect(cnt)
        if len(approx) == 4 and bw >= 0.35 * w and bh >= 0.30 * h:
            candidates.append((area, approx.reshape(4, 2).astype("float32"), (bx, by, bw, bh)))

    regions: List[DetectedBoardRegion] = []
    if candidates:
        for idx, (area, quad, (bx, by, bw, bh)) in enumerate(candidates[:2]):
            ordered = _order_quad_points(quad)
            dst = np.array([[0, 0], [bw - 1, 0], [bw - 1, bh - 1], [0, bh - 1]], dtype="float32")
            # Only apply perspective warp if quad deviates noticeably from axis-aligned rect
            rect_corners = np.array([[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]], dtype="float32")
            skew = float(np.mean(np.linalg.norm(ordered - rect_corners, axis=1)))
            if skew > 12.0:
                matrix = cv2.getPerspectiveTransform(ordered, dst)
                rectified = cv2.warpPerspective(frame_bgr, matrix, (bw, bh))
                homography_list = matrix.tolist()
            else:
                rectified = frame_bgr[by : by + bh, bx : bx + bw].copy()
                homography_list = None

            btype = _classify_board_appearance(rectified)
            regions.append(
                DetectedBoardRegion(
                    region_index=idx,
                    board_type=btype,
                    bbox={
                        "x": round(bx / w, 4),
                        "y": round(by / h, 4),
                        "width": round(bw / w, 4),
                        "height": round(bh / h, 4),
                    },
                    pixel_bbox=(bx, by, bw, bh),
                    homography=homography_list,
                    confidence=round(min(0.97, base_conf + 0.1), 3),
                    rectified_image=rectified,
                )
            )
        return regions

    # Full-frame screen / board fallback with temporal camera-motion smoothing
    bx, by, bw, bh = 0, 0, w, h
    if previous_bbox:
        px, py, pw, ph = previous_bbox
        bx = int(0.7 * px + 0.3 * bx)
        by = int(0.7 * py + 0.3 * by)
        bw = int(0.7 * pw + 0.3 * bw)
        bh = int(0.7 * ph + 0.3 * bh)
    crop = frame_bgr[by : by + bh, bx : bx + bw].copy()
    btype = _classify_board_appearance(crop)
    return [
        DetectedBoardRegion(
            region_index=0,
            board_type=btype,
            bbox={"x": round(bx / w, 4), "y": round(by / h, 4), "width": round(bw / w, 4), "height": round(bh / h, 4)},
            pixel_bbox=(bx, by, bw, bh),
            homography=None,
            confidence=base_conf,
            rectified_image=crop,
        )
    ]

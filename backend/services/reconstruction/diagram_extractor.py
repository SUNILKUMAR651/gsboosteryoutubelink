from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


@dataclass
class ExtractedDiagram:
    diagram_id: str
    diagram_type: str  # triangle, circle, rectangle, graph, flowchart, figure
    bbox: Dict[str, float]
    crop_image_path: str
    svg_markup: Optional[str]
    labels: List[str] = field(default_factory=list)
    confidence: float = 0.75


def _bbox_iou(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = float((x2 - x1) * (y2 - y1))
    union = float(aw * ah + bw * bh - inter)
    return inter / max(union, 1.0)


def _contour_to_svg(cnt: np.ndarray, bx: int, by: int, bw: int, bh: int, shape_type: str) -> Optional[str]:
    if bw < 20 or bh < 20:
        return None
    pad = 12
    vw = bw + pad * 2
    vh = bh + pad * 2
    if shape_type == "circle":
        cx = vw / 2.0
        cy = vh / 2.0
        r = min(bw, bh) / 2.0
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}" width="100%" height="100%">'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="#065F46" stroke-width="2.5" />'
            f"</svg>"
        )

    peri = cv2.arcLength(cnt, True)
    approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
    pts = [(int(p[0][0] - bx + pad), int(p[0][1] - by + pad)) for p in approx]
    if len(pts) >= 3:
        pts_str = " ".join(f"{px},{py}" for px, py in pts)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}" width="100%" height="100%">'
            f'<polygon points="{pts_str}" fill="rgba(16,185,129,0.08)" stroke="#065F46" stroke-width="2.5" stroke-linejoin="round" />'
            f"</svg>"
        )
    return None


def extract_board_diagrams(
    board_bgr: np.ndarray,
    *,
    frame_id: str,
    text_boxes_norm: List[Dict[str, float]],
    output_dir: Path,
    board_type: str = "whiteboard",
    enable_svg: bool = True,
) -> List[ExtractedDiagram]:
    """
    Detect non-text geometric figures, coordinate graphs, and flowcharts on the board.
    Saves high-resolution board crop and optionally generates clean SVG for simple polygons/circles.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    h, w = board_bgr.shape[:2]
    gray = cv2.cvtColor(board_bgr, cv2.COLOR_BGR2GRAY)
    if board_type == "blackboard":
        gray = cv2.bitwise_not(gray)

    edges = cv2.Canny(gray, 50, 150)
    # Suppress outer board frame/bezel edges so inner diagrams remain external contours
    margin = max(6, min(h, w) // 45)
    edges[:margin, :] = 0
    edges[-margin:, :] = 0
    edges[:, :margin] = 0
    edges[:, -margin:] = 0
    # Mask out detected text line regions so words aren't misclassified as diagrams
    for tb in text_boxes_norm:
        tx = max(0, int(tb.get("x", 0) * w) - 4)
        ty = max(0, int(tb.get("y", 0) * h) - 4)
        tw = int(tb.get("width", 0) * w) + 8
        th = int(tb.get("height", 0) * h) + 8
        cv2.rectangle(edges, (tx, ty), (min(w, tx + tw), min(h, ty + th)), 0, -1)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    dilated = cv2.dilate(edges, kernel, iterations=2)
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    diagrams: List[ExtractedDiagram] = []
    seen_boxes: List[Tuple[int, int, int, int]] = []
    min_area = 0.015 * float(h * w)
    max_area = 0.72 * float(h * w)

    for idx, cnt in enumerate(sorted(contours, key=cv2.contourArea, reverse=True)[:8]):
        area = cv2.contourArea(cnt)
        if area < min_area or area > max_area:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        # Skip thin horizontal divider lines or tiny strips
        if bw < 50 or bh < 45 or (bw / max(bh, 1) > 8.0):
            continue
        if any(_bbox_iou((bx, by, bw, bh), sb) > 0.45 for sb in seen_boxes):
            continue
        seen_boxes.append((bx, by, bw, bh))

        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        circularity = (4.0 * np.pi * area) / max(peri * peri, 1.0)
        if circularity > 0.72 and len(approx) >= 7:
            shape_type = "circle"
        elif len(approx) == 3:
            shape_type = "triangle"
        elif len(approx) == 4:
            shape_type = "rectangle"
        else:
            shape_type = "figure"

        pad = 14
        cx1 = max(0, bx - pad)
        cy1 = max(0, by - pad)
        cx2 = min(w, bx + bw + pad)
        cy2 = min(h, by + bh + pad)
        crop = board_bgr[cy1:cy2, cx1:cx2]

        diag_id = f"{frame_id}_diag{len(diagrams)}"
        crop_path = output_dir / f"{diag_id}.png"
        cv2.imwrite(str(crop_path), crop)

        svg = _contour_to_svg(cnt, bx, by, bw, bh, shape_type) if (enable_svg and shape_type in {"circle", "triangle", "rectangle"}) else None

        diagrams.append(
            ExtractedDiagram(
                diagram_id=diag_id,
                diagram_type=shape_type,
                bbox={
                    "x": round(cx1 / max(w, 1), 4),
                    "y": round(cy1 / max(h, 1), 4),
                    "width": round((cx2 - cx1) / max(w, 1), 4),
                    "height": round((cy2 - cy1) / max(h, 1), 4),
                },
                crop_image_path=str(crop_path),
                svg_markup=svg,
                confidence=round(min(0.95, 0.65 + (area / float(h * w))), 3),
            )
        )

    return diagrams

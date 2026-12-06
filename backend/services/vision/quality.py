from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np


@dataclass
class FrameQualityMetrics:
    sharpness_score: float
    blur_score: float
    board_visibility: float
    occlusion_pct: float
    text_readability: float
    contrast_score: float
    glare_score: float
    resolution_score: float
    content_completeness: float
    composite_score: float


def score_frame_quality(
    board_bgr: np.ndarray,
    board_visibility: float,
    occlusion_pct: float,
    glare_score: float,
    contrast_score: float,
    prev_edge_density: float = 0.0,
) -> FrameQualityMetrics:
    """Compute 9-factor quality score in [0, 1] for selecting the sharpest complete board state."""
    gray = cv2.cvtColor(board_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharpness = min(1.0, lap_var / 320.0)

    # High-frequency FFT ratio estimates lack of motion blur
    f = np.fft.fft2(cv2.resize(gray, (256, 256)))
    fshift = np.fft.fftshift(f)
    mag = np.abs(fshift)
    total_energy = float(np.sum(mag)) + 1e-6
    center = mag[96:160, 96:160]
    high_freq_ratio = max(0.0, 1.0 - (float(np.sum(center)) / total_energy))
    blur_score = min(1.0, high_freq_ratio * 2.2)

    edges = cv2.Canny(gray, 50, 150)
    edge_density = float(np.count_nonzero(edges)) / float(edges.size)
    text_readability = min(1.0, (sharpness * 0.5 + contrast_score * 0.5)) if edge_density > 0.001 else 0.15

    pixel_count = w * h
    resolution_score = min(1.0, pixel_count / float(1280 * 720))

    # Content completeness rewards frames that are slightly denser or stabilized vs prior state
    content_completeness = min(1.0, 0.55 + min(0.45, edge_density * 6.0))
    if prev_edge_density > 0 and edge_density < prev_edge_density * 0.7:
        content_completeness *= 0.85

    occ_penalty = max(0.0, 1.0 - (occlusion_pct / 100.0))
    glare_penalty = max(0.0, 1.0 - glare_score * 2.5)

    composite = (
        0.18 * sharpness
        + 0.12 * blur_score
        + 0.12 * min(1.0, board_visibility)
        + 0.22 * occ_penalty
        + 0.12 * text_readability
        + 0.08 * contrast_score
        + 0.06 * glare_penalty
        + 0.05 * resolution_score
        + 0.05 * content_completeness
    )

    return FrameQualityMetrics(
        sharpness_score=round(sharpness, 4),
        blur_score=round(blur_score, 4),
        board_visibility=round(min(1.0, board_visibility), 4),
        occlusion_pct=round(occlusion_pct, 2),
        text_readability=round(text_readability, 4),
        contrast_score=round(contrast_score, 4),
        glare_score=round(glare_score, 4),
        resolution_score=round(resolution_score, 4),
        content_completeness=round(content_completeness, 4),
        composite_score=round(max(0.0, min(1.0, composite)), 4),
    )

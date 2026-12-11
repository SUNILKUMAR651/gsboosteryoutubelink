from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np


@dataclass
class EnhancementResult:
    enhanced_bgr: np.ndarray
    glare_score: float
    contrast_score: float


def detect_glare_ratio(image_bgr: np.ndarray) -> float:
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    # Specular glare has very high brightness and very low saturation
    glare_mask = (hsv[:, :, 2] > 246) & (hsv[:, :, 1] < 18)
    ratio = float(np.count_nonzero(glare_mask)) / float(glare_mask.size)
    return round(min(1.0, ratio), 4)


def enhance_board_image(
    image_bgr: np.ndarray,
    board_type: str = "whiteboard",
    apply_sharpen: bool = True,
    apply_denoise: bool = True,
) -> EnhancementResult:
    """
    Deterministic, non-generative image preprocessing for OCR & visual readability.
    Never uses generative super-resolution or symbol-altering synthesis.
    Always retains the original image separately on disk.
    """
    work = image_bgr.copy()
    glare = detect_glare_ratio(work)

    if apply_denoise:
        work = cv2.bilateralFilter(work, d=5, sigmaColor=35, sigmaSpace=35)

    # CLAHE on luminance channel for local contrast normalization
    lab = cv2.cvtColor(work, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.2 if board_type == "blackboard" else 1.8, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_chan)
    merged = cv2.merge((l_enhanced, a_chan, b_chan))
    work = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)

    if board_type == "whiteboard":
        # Fast illumination estimation via 4x downscaled median blur
        gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
        sh, sw = max(16, gray.shape[0] // 4), max(16, gray.shape[1] // 4)
        small_gray = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)
        small_bg = cv2.medianBlur(small_gray, 9)
        bg = cv2.resize(small_bg, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
        normalized = cv2.divide(gray, np.maximum(bg, 1), scale=255)
        # Blend normalized luminance back gently to keep colored ink intact while brightening uneven shadows
        work_hsv = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)
        work_hsv[:, :, 2] = cv2.addWeighted(work_hsv[:, :, 2], 0.55, normalized, 0.45, 0)
        work = cv2.cvtColor(work_hsv, cv2.COLOR_HSV2BGR)
    elif board_type == "blackboard":
        # Boost chalk luminance without clipping dark board texture
        work = cv2.convertScaleAbs(work, alpha=1.18, beta=6)

    if apply_sharpen:
        gaussian = cv2.GaussianBlur(work, (0, 0), 1.4)
        work = cv2.addWeighted(work, 1.35, gaussian, -0.35, 0)

    gray_out = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    contrast = round(float(np.std(gray_out)) / 128.0, 4)

    return EnhancementResult(
        enhanced_bgr=work,
        glare_score=glare,
        contrast_score=min(1.0, contrast),
    )


def enhance_text_roi_for_ocr(roi_bgr: np.ndarray, board_type: str = "whiteboard") -> np.ndarray:
    """Produce high-contrast grayscale/RGB ROI tailored for OCR without inventing strokes."""
    h, w = roi_bgr.shape[:2]
    if min(h, w) < 120:
        roi_bgr = cv2.resize(roi_bgr, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
    if board_type == "blackboard":
        # Invert dark board with bright chalk so OCR sees dark text on light background
        gray = cv2.bitwise_not(gray)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR)

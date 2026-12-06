from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _load_font(size: int = 34, devanagari: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [r"C:\Windows\Fonts\mangal.ttf", r"C:\Windows\Fonts\Nirmala.ttc", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"]
        if devanagari
        else [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_board_frame(
    lines: List[Tuple[int, int, str]],
    *,
    width: int = 1280,
    height: int = 720,
    bg_color: Tuple[int, int, int] = (248, 250, 249),
    text_color: Tuple[int, int, int] = (15, 23, 42),
    draw_triangle: bool = False,
    draw_circle: bool = False,
    occlude_box: Tuple[int, int, int, int] | None = None,
    blur_radius: float = 0.0,
    devanagari: bool = False,
    slide_banner: str | None = None,
) -> np.ndarray:
    """Create a realistic teaching board frame in BGR format."""
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    # Outer frame border so board contour detector sees clear planar board boundary
    border_col = (40, 60, 50) if bg_color[0] > 128 else (180, 200, 190)
    draw.rectangle([28, 24, width - 28, height - 24], outline=border_col, width=4)

    if slide_banner:
        draw.rectangle([32, 28, width - 32, 92], fill=(6, 78, 59))
        f_banner = _load_font(32, devanagari=devanagari)
        draw.text((54, 42), slide_banner, fill=(255, 255, 255), font=f_banner)

    font = _load_font(36, devanagari=devanagari)
    for x, y, txt in lines:
        draw.text((x, y), txt, fill=text_color, font=font)

    if draw_triangle:
        draw.polygon([(820, 220), (1080, 520), (720, 520)], outline=(6, 95, 70), width=5)

    if draw_circle:
        draw.ellipse([780, 220, 1020, 460], outline=(6, 95, 70), width=5)

    if occlude_box is not None:
        ox1, oy1, ox2, oy2 = occlude_box
        draw.rectangle([ox1, oy1, ox2, oy2], fill=(30, 41, 59))

    if blur_radius > 0.0:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    rgb = np.array(img)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def write_frames_to_mp4(frames_with_repeat: List[Tuple[np.ndarray, int]], output_path: Path, fps: float = 4.0) -> Path:
    """Write a sequence of (BGR frame, repeat_count) to a valid MP4 video file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames_with_repeat[0][0].shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"OpenCV VideoWriter failed to open {output_path}")
    for frame, count in frames_with_repeat:
        for _ in range(max(1, count)):
            writer.write(frame)
    writer.release()
    return output_path


def generate_no_board_video(output_path: Path, fps: float = 4.0) -> Path:
    """Scenario 11: Generate a video with pure low-contrast solid/noisy natural scene (no board)."""
    frames = []
    for i in range(8):
        img = np.full((360, 640, 3), 24 + (i % 3) * 2, dtype=np.uint8)
        frames.append((img, 1))
    return write_frames_to_mp4(frames, output_path, fps=fps)

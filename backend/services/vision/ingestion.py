from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from services.api.app.core.config import get_settings

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov"}
ALLOWED_VIDEO_MIME_TYPES = {
    "video/mp4",
    "video/x-matroska",
    "video/webm",
    "video/quicktime",
    "application/octet-stream",
}


@dataclass
class VideoChunkSpec:
    chunk_index: int
    start_sec: float
    end_sec: float


@dataclass
class VideoIngestionManifest:
    file_path: str
    source_sha256: str
    file_size_bytes: int
    duration_seconds: float
    width: int
    height: int
    fps: float
    rotation_degrees: int
    codec_name: str
    has_audio: bool
    chunks: List[VideoChunkSpec] = field(default_factory=list)
    metadata: Dict[str, object] = field(default_factory=dict)


def validate_video_magic_bytes(file_path: Path) -> None:
    ext = file_path.suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ValueError(f"Unsupported video extension '{ext}'. Allowed: MP4, MKV, WebM, MOV.")

    with file_path.open("rb") as fh:
        header = fh.read(32)
    if len(header) < 8:
        raise ValueError("Uploaded video file is truncated or empty.")

    # Check ISO BMFF (MP4 / MOV: 'ftyp' at offset 4) or EBML (MKV / WebM: 0x1A45DFA3)
    is_mp4_mov = header[4:8] == b"ftyp"
    is_ebml = header[:4] == b"\x1a\x45\xdf\xa3"
    if not (is_mp4_mov or is_ebml):
        raise ValueError("File signature does not match MP4, MOV, MKV, or WebM container format.")


def compute_sha256_streaming(file_path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            digest.update(buf)
    return digest.hexdigest()


def probe_video_ffprobe(file_path: Path) -> Dict[str, object]:
    settings = get_settings()
    cmd = [
        settings.FFPROBE_BIN,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"FFprobe failed to inspect {file_path.name}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def ingest_video_file(
    file_path: Path,
    chunk_duration_sec: Optional[int] = None,
    precomputed_sha256: Optional[str] = None,
) -> VideoIngestionManifest:
    settings = get_settings()
    if not file_path.exists():
        raise FileNotFoundError(f"Video file not found: {file_path}")

    validate_video_magic_bytes(file_path)
    source_sha256 = precomputed_sha256 or compute_sha256_streaming(file_path)
    file_size = file_path.stat().st_size

    probe = probe_video_ffprobe(file_path)
    streams = probe.get("streams", [])
    fmt = probe.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        raise ValueError("No valid video stream found inside container.")
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or video_stream.get("duration") or 0.0)
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)

    fps_raw = str(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "25/1")
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps = float(num) / max(float(den), 1.0)
    else:
        fps = float(fps_raw)

    rotation = 0
    tags = video_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(tags["rotate"])
        except ValueError:
            rotation = 0
    for side in video_stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                rotation = int(side["rotation"])
            except (TypeError, ValueError):
                pass

    chunk_len = float(chunk_duration_sec or settings.CHUNK_DURATION_SECONDS)
    total_chunks = max(1, math.ceil(duration / chunk_len)) if duration > 0 else 1
    chunks = [
        VideoChunkSpec(
            chunk_index=idx,
            start_sec=round(idx * chunk_len, 3),
            end_sec=round(min(duration, (idx + 1) * chunk_len), 3) if duration > 0 else chunk_len,
        )
        for idx in range(total_chunks)
    ]

    return VideoIngestionManifest(
        file_path=str(file_path),
        source_sha256=source_sha256,
        file_size_bytes=file_size,
        duration_seconds=round(duration, 3),
        width=width,
        height=height,
        fps=round(fps, 3),
        rotation_degrees=rotation,
        codec_name=str(video_stream.get("codec_name") or "unknown"),
        has_audio=audio_stream is not None,
        chunks=chunks,
        metadata={"format_name": fmt.get("format_name"), "bit_rate": fmt.get("bit_rate")},
    )

from __future__ import annotations

import time
from pathlib import Path
from typing import List

import cv2
import numpy as np
from pypdf import PdfReader

from services.ocr.router import recognize_board_frame
from services.pdf.renderer import render_document_pdf
from services.reconstruction.diagram_extractor import extract_board_diagrams
from services.reconstruction.math_engine import convert_to_latex, verify_equation_chain
from services.reconstruction.temporal import FrameObservation, reconstruct_temporal_board_history
from services.reconstruction.verifier import run_second_pass_verification
from services.vision.extractor import extract_adaptive_frames_for_chunk
from services.vision.ingestion import ingest_video_file
from services.vision.occlusion import detect_teacher_occlusion, recover_occluded_board
from tests.fixtures.synthetic_lectures import (
    generate_no_board_video,
    render_board_frame,
    write_frames_to_mp4,
)


def _levenshtein_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        return _levenshtein_distance(b, a)
    if len(b) == 0:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (ca != cb)))
        prev = curr
    return prev[-1]


def _run_pipeline_on_video(video_path: Path, work_dir: Path, language: str = "auto"):
    t0 = time.perf_counter()
    manifest = ingest_video_file(video_path)
    frames_dir = work_dir / "frames"
    diag_dir = work_dir / "diagrams"
    observations: List[FrameObservation] = []

    for ch in manifest.chunks:
        kfs = extract_adaptive_frames_for_chunk(video_path, frames_dir, ch, active_fps=2.0, static_fps=0.5)
        for kf in kfs:
            enh_bgr = cv2.imread(kf.enhanced_image_path)
            rec = recognize_board_frame(
                enh_bgr,
                frame_id=kf.frame_id,
                timestamp_sec=kf.timestamp_sec,
                source_image_ref=kf.raw_image_path,
                board_type=kf.board_regions[0].board_type,
                language=language,
            )
            diags = extract_board_diagrams(
                kf.board_regions[0].rectified_image,
                frame_id=kf.frame_id,
                text_boxes_norm=[b["bounding_box"] for b in rec.blocks],
                output_dir=diag_dir,
                board_type=kf.board_regions[0].board_type,
                enable_svg=True,
            )
            observations.append(
                FrameObservation(
                    frame_id=kf.frame_id,
                    timestamp_sec=kf.timestamp_sec,
                    board_hash=kf.perceptual_hash,
                    ssim_prev=kf.ssim_prev,
                    quality_score=kf.quality.composite_score,
                    occlusion_pct=kf.quality.occlusion_pct,
                    source_image_reference=kf.raw_image_path,
                    blocks=rec.blocks,
                    diagrams=[
                        {
                            "diagram_id": d.diagram_id,
                            "diagram_type": d.diagram_type,
                            "bbox": d.bbox,
                            "crop_image_path": d.crop_image_path,
                            "svg_markup": d.svg_markup,
                            "confidence": d.confidence,
                        }
                        for d in diags
                    ],
                    sampling_reason=kf.sampling_reason,
                )
            )

    timeline = reconstruct_temporal_board_history(observations, enable_sympy=True)
    ver = run_second_pass_verification(timeline.blocks)
    elapsed = time.perf_counter() - t0
    return manifest, observations, timeline, ver, elapsed


def test_scenario_1_and_9_five_step_algebra_and_deduplication(tmp_path: Path):
    """Scenario 1 & 9: 5-step algebra solution preserved in chronological order + repeated static frames deduplicated."""
    steps = [
        (80, 90, "2x + 5 = 15"),
        (80, 160, "2x = 15 - 5"),
        (80, 230, "2x = 10"),
        (80, 300, "x = 10/2"),
        (80, 370, "x = 5"),
    ]
    frames = [
        (render_board_frame(steps[:1]), 4),
        (render_board_frame(steps[:2]), 4),
        (render_board_frame(steps[:3]), 4),
        (render_board_frame(steps[:4]), 4),
        # Repeat final state 12 times to verify deduplication (Scenario 9)
        (render_board_frame(steps[:5]), 12),
    ]
    vid = write_frames_to_mp4(frames, tmp_path / "algebra_5step.mp4", fps=4.0)
    manifest, obs, timeline, ver, elapsed = _run_pipeline_on_video(vid, tmp_path / "work")

    joined = " | ".join(b["original_text"] for b in timeline.blocks)
    for _, _, expected in steps:
        assert expected.replace(" ", "") in joined.replace(" ", ""), f"Missing step {expected} in {joined}"

    # Verify chronological order of all 5 steps
    positions = [joined.replace(" ", "").find(s[2].replace(" ", "")) for s in steps]
    assert positions == sorted(positions), f"Steps out of chronological order: {positions}"

    # Verify deduplication kept block count reasonable (not 28 copies)
    assert len(timeline.blocks) <= 10

    # Compute CER & visible step recall
    expected_concat = " ".join(s[2] for s in steps)
    actual_concat = " ".join(b["original_text"] for b in timeline.blocks)
    cer = _levenshtein_distance(expected_concat, actual_concat) / max(len(expected_concat), 1)
    assert cer < 0.35

    # Render actual PDF and verify text exists inside PDF
    pdf_path = tmp_path / "algebra.pdf"
    prev_path = tmp_path / "algebra_prev.pdf"
    artifact = render_document_pdf(
        title="Algebra 5-Step Verification",
        metadata={"subject": "Mathematics", "extraction_mode": "board_exact"},
        blocks=timeline.blocks,
        frames=[],
        output_pdf=pdf_path,
        preview_pdf=prev_path,
    )
    assert pdf_path.exists() and artifact.file_size_bytes > 1000
    reader = PdfReader(str(pdf_path))
    pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    compact_pdf = pdf_text.replace(" ", "")
    assert "2x+5=15" in compact_pdf
    assert "x=5" in compact_pdf
    print(f"\n[Benchmark Scenario 1] Steps=5/5, Elapsed={elapsed:.2f}s, CER={cer:.3f}, Renderer={artifact.renderer_used}")


def test_scenario_2_and_8_board_erasure_and_equation_correction(tmp_path: Path):
    """Scenario 2 & 8: Preserves steps across board erasure AND preserves teacher equation correction."""
    f1 = render_board_frame([(80, 100, "Step 1: a + b = 12"), (80, 180, "Step 2: a = 7")])
    f2_corrected = render_board_frame([(80, 100, "Step 1: a + b = 12"), (80, 180, "Step 2: a = 8")])
    f3_cleared_next = render_board_frame([(80, 100, "Step 3: b = 12 - 8"), (80, 180, "Step 4: b = 4")])

    vid = write_frames_to_mp4([(f1, 6), (f2_corrected, 6), (f3_cleared_next, 6)], tmp_path / "erasure_correction.mp4", fps=4.0)
    _, _, timeline, _, _ = _run_pipeline_on_video(vid, tmp_path / "work2")

    all_text = " ".join(b["original_text"] for b in timeline.blocks)
    assert "a + b = 12" in all_text
    assert "b = 4" in all_text
    event_types = {e["event_type"] for e in timeline.board_events}
    assert "BOARD_CLEARED" in event_types or "SLIDE_CHANGED" in event_types or "TEXT_ERASED" in event_types
    assert "CORRECTION_DETECTED" in event_types or "TEXT_UPDATED" in event_types or "a = 8" in all_text


def test_scenario_3_teacher_occlusion_recovery(tmp_path: Path):
    """Scenario 3: Teacher blocks center of board; clean nearby frame recovers occluded writing."""
    clean = render_board_frame([(90, 140, "E = mc^2"), (90, 240, "F = ma")])
    occluded = render_board_frame([(90, 140, "E = mc^2"), (90, 240, "F = ma")], occlude_box=(180, 90, 420, 320))

    occ_rep = detect_teacher_occlusion(occluded, reference_board_bgr=clean, board_type="whiteboard")
    assert occ_rep.occlusion_pct > 5.0
    recovered_img, recovered, frac = recover_occluded_board(occluded, occ_rep.occlusion_mask, [clean])
    assert recovered is True and frac > 0.0

    # Also verify full pipeline handles clean -> occluded -> clean video
    vid = write_frames_to_mp4([(clean, 5), (occluded, 4), (clean, 5)], tmp_path / "occlusion.mp4", fps=4.0)
    _, _, timeline, _, _ = _run_pipeline_on_video(vid, tmp_path / "work3")
    all_text = " ".join(b["original_text"] for b in timeline.blocks)
    assert "mc" in all_text or "ma" in all_text


def test_scenario_4_hindi_english_devanagari_and_pdf_rendering(tmp_path: Path):
    """Scenario 4: Hindi + English Devanagari preserved and rendered cleanly inside generated PDF."""
    blocks = [
        {
            "block_id": "b0",
            "block_type": "heading",
            "original_text": "अध्याय 1: गति के नियम (Laws of Motion)",
            "latex": None,
            "language": "hi-en",
            "timestamp_start": 4.0,
            "timestamp_end": 8.0,
            "source_image_reference": "",
        },
        {
            "block_id": "b1",
            "block_type": "paragraph",
            "original_text": "बल = द्रव्यमान × त्वरण",
            "latex": None,
            "language": "hi",
            "timestamp_start": 10.0,
            "timestamp_end": 14.0,
            "source_image_reference": "",
        },
        {
            "block_id": "b2",
            "block_type": "equation",
            "original_text": "F = m * a",
            "latex": r"F = m \times a",
            "language": "math",
            "timestamp_start": 15.0,
            "timestamp_end": 18.0,
            "source_image_reference": "",
        },
    ]

    # Also test frame rendering with Hindi font
    hindi_frame = render_board_frame([(70, 100, "अध्याय 1: गति"), (70, 180, "F = m * a")], devanagari=True)
    assert hindi_frame.shape[0] == 720

    pdf_path = tmp_path / "hindi_notes.pdf"
    prev_path = tmp_path / "hindi_prev.pdf"
    artifact = render_document_pdf(
        title="भौतिक विज्ञान — Laws of Motion",
        metadata={"subject": "Physics", "extraction_mode": "board_exact"},
        blocks=blocks,
        frames=[],
        output_pdf=pdf_path,
        preview_pdf=prev_path,
    )
    assert pdf_path.exists() and artifact.file_size_bytes > 1500
    reader = PdfReader(str(pdf_path))
    extracted = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "LawsofMotion" in extracted.replace(" ", "")
    assert "बल" in extracted and "त्वरण" in extracted


def test_scenario_5_fractions_roots_superscripts_and_sympy_warning():
    """Scenario 5: Fractions, roots, superscripts converted to LaTeX + SymPy detects warning without altering text."""
    steps = [
        "x² + 5 = 21",
        "x² = 16",
        "x = √(16)",
        "x = 8/2",
        "x = 9",  # intentional teacher mistake to test non-destructive warning!
    ]
    results = verify_equation_chain(steps)
    assert len(results) == 5
    assert "^{2}" in results[0].latex
    assert r"\sqrt{16}" in results[2].latex
    assert r"\frac{8}{2}" in results[3].latex
    assert results[4].sympy_status == "warning"
    assert results[4].sympy_warning is not None


def test_scenario_6_and_7_geometry_diagram_and_slide_transitions(tmp_path: Path):
    """Scenario 6 & 7: Geometry diagram extracted (crop + SVG) AND multi-slide transitions preserved."""
    s1 = render_board_frame([(80, 120, "Slide 1: Right Triangle")], draw_triangle=True, slide_banner="Lecture Slide 1")
    s2 = render_board_frame([(80, 120, "Slide 2: Circle Theorem")], draw_circle=True, slide_banner="Lecture Slide 2", bg_color=(240, 248, 255))

    vid = write_frames_to_mp4([(s1, 6), (s2, 6)], tmp_path / "slides_geom.mp4", fps=4.0)
    _, _, timeline, _, _ = _run_pipeline_on_video(vid, tmp_path / "work6")

    assert len(timeline.diagrams) >= 1, "Expected at least one extracted diagram"
    assert any(d.get("svg_markup") for d in timeline.diagrams), "Expected SVG reconstruction for simple geometry"
    all_text = " ".join(b["original_text"] for b in timeline.blocks)
    assert "Triangle" in all_text or "Slide 1" in all_text
    assert "Circle" in all_text or "Slide 2" in all_text


def test_scenario_10_and_11_blurry_unclear_and_no_board(tmp_path: Path):
    """Scenario 10 & 11: Blurry writing produces low confidence/warning; no-board video produces empty safe result."""
    blurry = render_board_frame([(120, 160, "Unreadable blurry equation 3x + 7 = 9")], blur_radius=7.0)
    vid_blur = write_frames_to_mp4([(blurry, 6)], tmp_path / "blur.mp4", fps=4.0)
    _, _, timeline_blur, ver_blur, _ = _run_pipeline_on_video(vid_blur, tmp_path / "work10")
    # Either low confidence flagged or zero legible blocks without hallucination
    assert ver_blur.measured_confidence < 0.85 or len(timeline_blur.blocks) == 0

    vid_noboard = generate_no_board_video(tmp_path / "noboard.mp4")
    _, obs_nb, timeline_nb, ver_nb, _ = _run_pipeline_on_video(vid_noboard, tmp_path / "work11")
    assert len(obs_nb) == 0
    assert len(timeline_nb.blocks) == 0
    assert any("No legible teaching board" in w for w in ver_nb.warnings_summary)

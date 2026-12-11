from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import cv2
import httpx
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.core.security import validate_safe_external_url
from services.api.app.db.models import (
    BoardEvent,
    BoardRegion,
    BoardState,
    CreditTransaction,
    Diagram,
    Document,
    DocumentVersion,
    Equation,
    ExtractedBlock,
    Lecture,
    LectureSource,
    Notification,
    PdfExport,
    ProcessingChunk,
    ProcessingJob,
    UsageRecord,
    User,
    VideoFrame,
)
from services.api.app.db.session import SessionLocal
from services.ocr.providers import transcribe_audio_for_complete_lecture
from services.ocr.router import recognize_board_frame
from services.pdf.renderer import render_document_pdf
from services.reconstruction.diagram_extractor import extract_board_diagrams
from services.reconstruction.temporal import FrameObservation, reconstruct_temporal_board_history
from services.reconstruction.verifier import run_second_pass_verification
from services.vision.extractor import extract_adaptive_frames_for_chunk
from services.vision.ingestion import ALLOWED_VIDEO_EXTENSIONS, ingest_video_file, validate_video_magic_bytes

_ACTIVE_LOCAL_THREADS: Dict[str, threading.Thread] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _update_job_progress(
    db: Session,
    job: ProcessingJob,
    *,
    status: Optional[str] = None,
    stage_label: Optional[str] = None,
    progress_pct: Optional[float] = None,
    **kwargs: Any,
) -> None:
    if status is not None:
        job.status = status
    if stage_label is not None:
        job.stage_label = stage_label
    if progress_pct is not None:
        job.progress_pct = round(min(100.0, max(0.0, progress_pct)), 2)
    for k, v in kwargs.items():
        setattr(job, k, v)
    job.heartbeat_at = _utcnow()
    db.commit()


def _is_cancelled(db: Session, job_id: str) -> bool:
    row = db.query(ProcessingJob.cancel_requested).filter(ProcessingJob.id == job_id).first()
    return bool(row and row[0])


def execute_lecture_job(job_id: str) -> Dict[str, Any]:
    """
    Full checkpoint-resumable 10-stage BoardVerse extraction pipeline.
    Supports chunk resume if a previous run was interrupted mid-lecture.
    """
    settings = get_settings()
    db = SessionLocal()
    t_start = time.perf_counter()

    try:
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if not job:
            return {"error": f"Job {job_id} not found"}

        lecture = db.query(Lecture).filter(Lecture.id == job.lecture_id).first()
        source = db.query(LectureSource).filter(LectureSource.id == lecture.source_id).first() if lecture else None
        user = db.query(User).filter(User.id == job.owner_id).first()
        if not lecture or not source or not user:
            _update_job_progress(db, job, status="failed", stage_label="Missing lecture or source", error_message="Lecture or source missing.")
            return {"error": "Missing entities"}

        job.started_at = job.started_at or _utcnow()
        _update_job_progress(db, job, status="validating", stage_label="Validating lecture.", progress_pct=5.0)

        download_error: Optional[str] = None
        if not source.storage_path or not Path(source.storage_path).exists():
            if source.source_url:
                _update_job_progress(
                    db,
                    job,
                    status="validating",
                    stage_label="Fetching authorized lecture stream...",
                    progress_pct=7.0,
                )
                dest_stem = settings.storage_root / "uploads" / source.id
                downloaded: Optional[Path] = None
                if source.source_type == "cloud_url":
                    downloaded, download_error = _download_cloud_video(
                        source.source_url,
                        dest_stem,
                        max_bytes=settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024,
                    )
                    if not downloaded and settings.ALLOW_AUTHORIZED_YTDLP:
                        downloaded, ytdlp_err = _download_authorized_youtube_video(source.source_url, dest_stem)
                        if ytdlp_err and not downloaded:
                            download_error = ytdlp_err
                elif source.source_type == "youtube_playlist" and not source.external_video_id:
                    download_error = (
                        "Playlist URLs require choosing an individual lecture video first. "
                        "Click Validate URL and select a video, or paste a direct lecture link."
                    )
                elif settings.ALLOW_AUTHORIZED_YTDLP:
                    downloaded, download_error = _download_authorized_youtube_video(source.source_url, dest_stem)
                else:
                    download_error = (
                        "Direct stream download from external URLs is disabled on this server (ALLOW_AUTHORIZED_YTDLP=false)."
                    )

                if downloaded:
                    source.storage_path = str(downloaded)
                    db.commit()

        if not source.storage_path or not Path(source.storage_path).exists():
            msg = download_error or (
                "No local or authorized downloadable media stream is available for this lecture URL. "
                "Please upload your authorized MP4/MKV/WebM/MOV recording to process visual board frames."
            )
            _update_job_progress(db, job, status="failed", stage_label="Validation failed", error_message=msg)
            return {"status": "failed", "error": msg}

        if _is_cancelled(db, job_id):
            _update_job_progress(db, job, status="cancelled", stage_label="Cancelled by user")
            return {"status": "cancelled"}

        # Stage 2: Preparing video / ingestion manifest
        _update_job_progress(db, job, status="preparing", stage_label="Preparing video.", progress_pct=12.0)
        video_path = Path(source.storage_path)
        manifest = ingest_video_file(video_path)

        source.source_sha256 = manifest.source_sha256
        source.file_size_bytes = manifest.file_size_bytes
        source.duration_seconds = manifest.duration_seconds
        source.width = manifest.width
        source.height = manifest.height
        source.fps = manifest.fps
        job.total_duration_sec = manifest.duration_seconds
        job.total_chunks = len(manifest.chunks)

        # Persist chunk records for resumability
        for ch in manifest.chunks:
            existing_ch = (
                db.query(ProcessingChunk)
                .filter(ProcessingChunk.job_id == job.id, ProcessingChunk.chunk_index == ch.chunk_index)
                .first()
            )
            if not existing_ch:
                db.add(
                    ProcessingChunk(
                        job_id=job.id,
                        chunk_index=ch.chunk_index,
                        start_sec=ch.start_sec,
                        end_sec=ch.end_sec,
                        status="pending",
                    )
                )
        db.commit()

        # Check credit sufficiency before heavy CV/AI work
        required_credits = max(1.0, round((manifest.duration_seconds / 60.0) * 1.0, 2))
        job.estimated_credits = required_credits
        if user.credit_balance < required_credits:
            _update_job_progress(
                db,
                job,
                status="paused_credit_limit",
                stage_label="Insufficient credits to process full lecture",
                error_message=f"Required ~{required_credits:.1f} credits, available {user.credit_balance:.1f}.",
            )
            return {"status": "paused_credit_limit"}

        # Stage 3 & 4: Detect teaching board + Adaptive frame extraction (chunk-by-chunk resumable)
        _update_job_progress(db, job, status="detecting_board", stage_label="Detecting teaching board.", progress_pct=20.0)

        job_work_dir = settings.storage_root / "jobs" / job.id
        frames_dir = job_work_dir / "frames"
        diagrams_dir = job_work_dir / "diagrams"
        exports_dir = job_work_dir / "exports"
        frames_dir.mkdir(parents=True, exist_ok=True)
        diagrams_dir.mkdir(parents=True, exist_ok=True)
        exports_dir.mkdir(parents=True, exist_ok=True)

        checkpoint = dict(job.checkpoint_json or {})
        completed_chunk_indices = set(checkpoint.get("completed_chunks", []))
        all_observations: List[FrameObservation] = []
        total_ocr_calls = 0
        total_vlm_calls = 0
        total_tokens = 0
        total_cost_inr = float(job.actual_cost_inr or 0.0)

        # Reload existing frames if resuming an interrupted job
        if completed_chunk_indices:
            existing_frames = (
                db.query(VideoFrame)
                .filter(VideoFrame.job_id == job.id)
                .order_by(VideoFrame.timestamp_sec.asc())
                .all()
            )
            # Clear downstream blocks/events before re-running reconstruction cleanly
            db.query(BoardState).filter(BoardState.job_id == job.id).delete()
            db.query(BoardEvent).filter(BoardEvent.job_id == job.id).delete()
            db.commit()
            for vf in existing_frames:
                img_path = vf.enhanced_image_path or vf.raw_image_path
                img_bgr = cv2.imread(img_path)
                if img_bgr is None:
                    continue
                bundle = recognize_board_frame(
                    img_bgr,
                    frame_id=vf.id,
                    timestamp_sec=vf.timestamp_sec,
                    source_image_ref=vf.raw_image_path,
                    extraction_mode=lecture.extraction_mode,
                    language=lecture.language,
                    quality_profile=lecture.quality_profile,
                    db=db,
                    job_id=job.id,
                    source_sha256=manifest.source_sha256,
                    remaining_budget_inr=max(0.0, job.max_cost_ceiling_inr - total_cost_inr),
                )
                all_observations.append(
                    FrameObservation(
                        frame_id=vf.id,
                        timestamp_sec=vf.timestamp_sec,
                        board_hash=vf.perceptual_hash,
                        ssim_prev=vf.ssim_prev,
                        quality_score=vf.quality_score,
                        occlusion_pct=vf.occlusion_pct,
                        source_image_reference=vf.raw_image_path,
                        blocks=bundle.blocks,
                        sampling_reason=vf.sampling_reason,
                    )
                )

        manual_roi = (job.config_json or {}).get("board_roi_override") or lecture.board_roi_override

        for chunk in manifest.chunks:
            if _is_cancelled(db, job_id):
                _update_job_progress(db, job, status="cancelled", stage_label="Cancelled by user")
                return {"status": "cancelled"}

            if chunk.chunk_index in completed_chunk_indices:
                continue

            chunk_pct_base = 24.0 + (chunk.chunk_index / max(len(manifest.chunks), 1)) * 42.0
            _update_job_progress(
                db,
                job,
                status="extracting_frames",
                stage_label="Extracting important frames.",
                progress_pct=chunk_pct_base,
            )

            keyframes = extract_adaptive_frames_for_chunk(
                video_path,
                frames_dir,
                chunk,
                manual_roi=manual_roi,
                quality_profile=lecture.quality_profile,
                cancel_check=lambda: _is_cancelled(db, job_id),
            )

            _update_job_progress(
                db,
                job,
                status="recognizing_content",
                stage_label="Recognizing handwritten content.",
                progress_pct=chunk_pct_base + 14.0,
            )

            for kf in keyframes:
                if _is_cancelled(db, job_id):
                    _update_job_progress(db, job, status="cancelled", stage_label="Cancelled by user")
                    return {"status": "cancelled"}

                vf = VideoFrame(
                    job_id=job.id,
                    chunk_index=kf.chunk_index,
                    frame_number=kf.frame_number,
                    timestamp_sec=kf.timestamp_sec,
                    raw_image_path=kf.raw_image_path,
                    enhanced_image_path=kf.enhanced_image_path,
                    perceptual_hash=kf.perceptual_hash,
                    ssim_prev=kf.ssim_prev,
                    sharpness_score=kf.quality.sharpness_score,
                    blur_score=kf.quality.blur_score,
                    occlusion_pct=kf.quality.occlusion_pct,
                    glare_score=kf.quality.glare_score,
                    quality_score=kf.quality.composite_score,
                    is_keyframe=True,
                    sampling_reason=kf.sampling_reason,
                )
                db.add(vf)
                db.flush()

                primary_region = kf.board_regions[0]
                for reg in kf.board_regions:
                    db.add(
                        BoardRegion(
                            frame_id=vf.id,
                            region_index=reg.region_index,
                            board_type=reg.board_type,
                            bbox_json=reg.bbox,
                            homography_json=reg.homography,
                            rectified_image_path=kf.enhanced_image_path,
                            confidence=reg.confidence,
                        )
                    )

                remaining_budget = max(0.0, job.max_cost_ceiling_inr - total_cost_inr)
                if total_cost_inr > job.max_cost_ceiling_inr:
                    _update_job_progress(
                        db,
                        job,
                        status="paused_credit_limit",
                        stage_label="Paused at cost ceiling guardrail",
                        error_message=f"Job exceeded configured cost ceiling (₹{job.max_cost_ceiling_inr:.2f}).",
                    )
                    return {"status": "paused_credit_limit"}

                enh_bgr = kf.enhanced_bgr
                kf.enhanced_bgr = None
                if enh_bgr is None:
                    enh_bgr = cv2.imread(kf.enhanced_image_path)
                if enh_bgr is None:
                    enh_bgr = primary_region.rectified_image

                rec = recognize_board_frame(
                    enh_bgr,
                    frame_id=vf.id,
                    timestamp_sec=kf.timestamp_sec,
                    source_image_ref=kf.raw_image_path,
                    board_type=primary_region.board_type,
                    extraction_mode=lecture.extraction_mode,
                    language=lecture.language,
                    quality_profile=lecture.quality_profile,
                    db=db,
                    job_id=job.id,
                    source_sha256=manifest.source_sha256,
                    remaining_budget_inr=remaining_budget,
                )
                total_ocr_calls += rec.ocr_calls
                total_vlm_calls += rec.vlm_calls
                total_tokens += rec.tokens_used
                total_cost_inr = round(total_cost_inr + rec.cost_inr, 4)

                # Extract diagrams on non-text board areas
                text_boxes = [b["bounding_box"] for b in rec.blocks]
                diags = extract_board_diagrams(
                    primary_region.rectified_image,
                    frame_id=vf.id,
                    text_boxes_norm=text_boxes,
                    output_dir=diagrams_dir,
                    board_type=primary_region.board_type,
                    enable_svg=settings.ENABLE_SVG_DIAGRAMS,
                )
                diag_dicts = [
                    {
                        "diagram_id": d.diagram_id,
                        "diagram_type": d.diagram_type,
                        "bbox": d.bbox,
                        "crop_image_path": d.crop_image_path,
                        "svg_markup": d.svg_markup,
                        "confidence": d.confidence,
                    }
                    for d in diags
                ]

                all_observations.append(
                    FrameObservation(
                        frame_id=vf.id,
                        timestamp_sec=kf.timestamp_sec,
                        board_hash=kf.perceptual_hash,
                        ssim_prev=kf.ssim_prev,
                        quality_score=kf.quality.composite_score,
                        occlusion_pct=kf.quality.occlusion_pct,
                        source_image_reference=kf.raw_image_path,
                        blocks=rec.blocks,
                        diagrams=diag_dicts,
                        sampling_reason=kf.sampling_reason,
                    )
                )

            # Update chunk checkpoint
            ch_row = (
                db.query(ProcessingChunk)
                .filter(ProcessingChunk.job_id == job.id, ProcessingChunk.chunk_index == chunk.chunk_index)
                .first()
            )
            if ch_row:
                ch_row.status = "completed"
                ch_row.frame_count = len(keyframes)
            completed_chunk_indices.add(chunk.chunk_index)
            checkpoint["completed_chunks"] = sorted(completed_chunk_indices)
            _update_job_progress(
                db,
                job,
                completed_chunks=len(completed_chunk_indices),
                processed_duration_sec=round(chunk.end_sec, 2),
                extracted_frame_count=len(all_observations),
                detected_block_count=sum(len(o.blocks) for o in all_observations),
                actual_cost_inr=total_cost_inr,
                checkpoint_json=checkpoint,
            )

        # Stage 6 & 7: Temporal Reconstruction, Math & Diagrams
        _update_job_progress(db, job, status="reconstructing_math", stage_label="Reconstructing mathematical steps.", progress_pct=72.0)

        audio_segments: List[Dict[str, Any]] = []
        if lecture.extraction_mode == "complete_lecture" and manifest.has_audio:
            audio_segments = transcribe_audio_for_complete_lecture(video_path, language=lecture.language)

        timeline = reconstruct_temporal_board_history(
            all_observations,
            extraction_mode=lecture.extraction_mode,
            audio_segments=audio_segments,
            enable_sympy=settings.ENABLE_SYMPY_VERIFICATION,
        )

        _update_job_progress(
            db,
            job,
            status="extracting_diagrams",
            stage_label="Extracting diagrams.",
            progress_pct=80.0,
            detected_block_count=len(timeline.blocks),
            detected_equation_count=timeline.stats["equation_count"],
            detected_diagram_count=timeline.stats["diagram_count"],
        )

        # Stage 8: Second-Pass Verification
        _update_job_progress(db, job, status="verifying_content", stage_label="Verifying source content.", progress_pct=86.0)
        ver_report = run_second_pass_verification(timeline.blocks)

        quality_summary = {
            "measured_confidence": ver_report.measured_confidence,
            "total_blocks": ver_report.total_blocks,
            "equation_count": timeline.stats["equation_count"],
            "diagram_count": timeline.stats["diagram_count"],
            "correction_count": timeline.stats["correction_count"],
            "unclear_count": timeline.stats["unclear_count"],
            "low_confidence_blocks": ver_report.low_confidence_blocks,
            "math_warnings": ver_report.math_warnings,
            "duplicate_candidates": ver_report.duplicate_candidates,
            "warnings_summary": ver_report.warnings_summary,
            "no_board_detected": len(all_observations) == 0,
        }

        # Persist BoardStates and BoardEvents
        for bs in timeline.board_states:
            db.add(BoardState(job_id=job.id, **bs))
        for be in timeline.board_events:
            db.add(BoardEvent(job_id=job.id, **be))

        # Stage 9: Create Document + ExtractedBlocks + Equations + Diagrams + Version
        _update_job_progress(db, job, status="organizing_notes", stage_label="Organizing notes.", progress_pct=91.0)

        doc = db.query(Document).filter(Document.lecture_id == lecture.id).first()
        if not doc:
            doc = Document(
                lecture_id=lecture.id,
                owner_id=user.id,
                title=lecture.title,
                extraction_mode=lecture.extraction_mode,
                language=lecture.language,
                is_unlocked=True,
                preview_page_limit=1,
            )
            db.add(doc)
            db.flush()
        else:
            db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).delete()
            db.query(Equation).filter(Equation.document_id == doc.id).delete()
            db.query(Diagram).filter(Diagram.document_id == doc.id).delete()
            doc.current_version += 1

        doc.content_markdown = timeline.content_markdown
        doc.content_html = timeline.content_html
        doc.outline_json = timeline.outline
        doc.quality_summary_json = quality_summary

        block_orm_by_bid: Dict[str, ExtractedBlock] = {}
        eq_step = 1
        for blk in timeline.blocks:
            blk_row = ExtractedBlock(
                document_id=doc.id,
                job_id=job.id,
                block_id=blk["block_id"],
                block_type=blk["block_type"],
                original_text=blk["original_text"],
                latex=blk.get("latex"),
                language=blk.get("language", "en"),
                timestamp_start=float(blk.get("timestamp_start", 0.0)),
                timestamp_end=float(blk.get("timestamp_end", 0.0)),
                bounding_box_json=blk.get("bounding_box", {}),
                reading_order=int(blk.get("reading_order", 0)),
                confidence=float(blk.get("confidence", 0.0)),
                source_frame_id=str(blk.get("source_frame_id", "")),
                source_image_reference=str(blk.get("source_image_reference", "")),
                uncertain_regions_json=blk.get("uncertain_regions", []),
                previous_block_reference=blk.get("previous_block_reference"),
                source_channel=blk.get("source_channel", "board"),
                math_warning=blk.get("math_warning"),
            )
            db.add(blk_row)
            db.flush()
            block_orm_by_bid[blk["block_id"]] = blk_row

            if blk["block_type"] in {"equation", "solution_step"}:
                db.add(
                    Equation(
                        document_id=doc.id,
                        block_id=blk_row.id,
                        raw_text=blk["original_text"],
                        latex=blk.get("latex") or blk["original_text"],
                        step_number=eq_step,
                        sympy_status="warning" if blk.get("math_warning") else "verified",
                        sympy_warning=blk.get("math_warning"),
                        timestamp_sec=float(blk.get("timestamp_start", 0.0)),
                    )
                )
                eq_step += 1

            if blk["block_type"] == "diagram":
                db.add(
                    Diagram(
                        document_id=doc.id,
                        block_id=blk_row.id,
                        diagram_type="figure",
                        caption=blk["original_text"],
                        crop_image_path=blk.get("source_image_reference", ""),
                        svg_markup=blk.get("svg_markup"),
                        timestamp_sec=float(blk.get("timestamp_start", 0.0)),
                    )
                )

        db.add(
            DocumentVersion(
                document_id=doc.id,
                editor_id=user.id,
                version_number=doc.current_version,
                snapshot_blocks_json=timeline.blocks,
                content_html=timeline.content_html,
                change_summary="Initial AI board extraction",
            )
        )
        db.commit()

        # Stage 10: Generate PDF
        _update_job_progress(db, job, status="generating_pdf", stage_label="Generating PDF.", progress_pct=96.0)

        frame_dicts = [
            {
                "timestamp_sec": obs.timestamp_sec,
                "raw_image_path": obs.source_image_reference,
                "enhanced_image_path": obs.source_image_reference,
            }
            for obs in all_observations
        ]
        tpl = "original_snapshot" if lecture.extraction_mode == "original_snapshots" else lecture.pdf_template
        is_hybrid = bool((job.config_json or {}).get("hybrid_snapshots", False))
        hybrid_tag = "_hybrid" if is_hybrid else ""
        full_pdf_path = exports_dir / f"v{doc.current_version}_{doc.id}_{tpl}{hybrid_tag}.pdf"
        preview_pdf_path = exports_dir / f"v{doc.current_version}_{doc.id}_{tpl}{hybrid_tag}_preview.pdf"

        rendered_pdf = render_document_pdf(
            title=doc.title,
            metadata={
                "subject": lecture.subject,
                "chapter_name": lecture.chapter_name,
                "teacher_name": lecture.teacher_name,
                "channel_name": source.channel_name,
                "source_url": source.source_url,
                "extraction_mode": lecture.extraction_mode,
            },
            blocks=timeline.blocks,
            frames=frame_dicts,
            output_pdf=full_pdf_path,
            preview_pdf=preview_pdf_path,
            template_name=tpl,
            hybrid_snapshots=is_hybrid,
            preview_page_limit=doc.preview_page_limit,
        )

        db.add(
            PdfExport(
                document_id=doc.id,
                owner_id=user.id,
                export_format="pdf",
                template_name=tpl,
                page_size="A4_PORTRAIT",
                file_path=rendered_pdf.file_path,
                preview_file_path=rendered_pdf.preview_file_path,
                page_count=rendered_pdf.page_count,
                file_size_bytes=rendered_pdf.file_size_bytes,
                renderer_used=rendered_pdf.renderer_used,
            )
        )

        # Deduct credits transactionally (idempotent)
        charge_key = f"job_charge:{job.id}"
        if not db.query(CreditTransaction).filter(CreditTransaction.idempotency_key == charge_key).first():
            actual_credits = max(1.0, round((manifest.duration_seconds / 60.0) * 1.0, 2))
            user.credit_balance = round(max(0.0, user.credit_balance - actual_credits), 2)
            db.add(
                CreditTransaction(
                    user_id=user.id,
                    delta=-actual_credits,
                    balance_after=user.credit_balance,
                    reason=f"Processed lecture: {lecture.title[:60]}",
                    reference_id=job.id,
                    idempotency_key=charge_key,
                )
            )

        elapsed_sec = round(time.perf_counter() - t_start, 2)
        db.add(
            UsageRecord(
                user_id=user.id,
                job_id=job.id,
                video_minutes=round(manifest.duration_seconds / 60.0, 3),
                frames_processed=len(all_observations),
                ocr_calls=total_ocr_calls,
                vlm_calls=total_vlm_calls,
                tokens_used=total_tokens,
                gpu_seconds=elapsed_sec,
                storage_bytes=source.file_size_bytes + rendered_pdf.file_size_bytes,
                estimated_cost_inr=total_cost_inr,
            )
        )

        db.add(
            Notification(
                user_id=user.id,
                title="Lecture Notes Ready",
                body=f"'{lecture.title}' extracted {len(timeline.blocks)} block(s) across {rendered_pdf.page_count} page(s).",
                category="job_completed",
                link_url=f"/documents/{doc.id}",
            )
        )

        _update_job_progress(
            db,
            job,
            status="completed",
            stage_label="Completed",
            progress_pct=100.0,
            completed_at=_utcnow(),
            quality_metrics_json=quality_summary,
            actual_cost_inr=total_cost_inr,
        )
        return {"status": "completed", "document_id": doc.id, "blocks": len(timeline.blocks)}

    except Exception as exc:
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if job:
            _update_job_progress(
                db,
                job,
                status="failed",
                stage_label="Processing failed",
                error_message=str(exc),
            )
        return {"status": "failed", "error": str(exc)}
    finally:
        db.close()


def _download_cloud_video(url: str, dest_stem: Path, max_bytes: int) -> Tuple[Optional[Path], Optional[str]]:
    """Stream an authorized, SSRF-validated direct video URL (MP4/MKV/WebM/MOV) to disk."""
    dest_path: Optional[Path] = None
    try:
        clean_url = validate_safe_external_url(url)
        ext = Path(urlparse(clean_url).path).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            ext = ".mp4"
        dest_stem.parent.mkdir(parents=True, exist_ok=True)
        dest_path = dest_stem.with_suffix(ext)

        total = 0
        with httpx.stream("GET", clean_url, follow_redirects=True, timeout=60.0) as resp:
            validate_safe_external_url(str(resp.url))
            if resp.status_code >= 400:
                return None, f"Remote media URL returned HTTP {resp.status_code}."
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/html" in ctype:
                return None, "URL returned an HTML webpage rather than a direct video stream."
            with dest_path.open("wb") as out_fh:
                for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        out_fh.close()
                        dest_path.unlink(missing_ok=True)
                        return None, "Remote video exceeds maximum allowed file size."
                    out_fh.write(chunk)

        validate_video_magic_bytes(dest_path)
        return dest_path, None
    except Exception as exc:
        if dest_path is not None:
            dest_path.unlink(missing_ok=True)
        return None, f"Could not download cloud video URL: {exc}"


def _download_authorized_youtube_video(url: str, dest_stem: Path) -> Tuple[Optional[Path], Optional[str]]:
    """Download public, non-DRM YouTube video ONLY when ALLOW_AUTHORIZED_YTDLP=true."""
    settings = get_settings()
    cookie_path: Optional[Path] = None
    try:
        import yt_dlp

        validate_safe_external_url(url)
        dest_stem.parent.mkdir(parents=True, exist_ok=True)
        # Support either a stem path or a legacy .mp4 path passed by callers/tests
        stem = dest_stem.with_suffix("") if dest_stem.suffix.lower() in ALLOWED_VIDEO_EXTENSIONS else dest_stem
        expected_mp4 = stem.with_suffix(".mp4")

        ydl_opts: Dict[str, Any] = {
            "format": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best",
            "merge_output_format": "mp4",
            "outtmpl": f"{stem}.%(ext)s",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 25,
            "retries": 2,
            "max_filesize": settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024,
        }
        if shutil.which("node"):
            ydl_opts["js_runtimes"] = {"node": {}}

        cookies_txt = (settings.YTDLP_COOKIES_TXT or "").strip()
        if cookies_txt:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
                tf.write(cookies_txt)
                cookie_path = Path(tf.name)
            ydl_opts["cookiefile"] = str(cookie_path)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        if expected_mp4.exists():
            return expected_mp4, None
        for cand in sorted(stem.parent.glob(f"{stem.name}.*")):
            if cand.suffix.lower() in ALLOWED_VIDEO_EXTENSIONS and cand.exists():
                return cand, None
        return None, "Downloaded media did not produce a supported MP4/MKV/WebM/MOV file."
    except Exception as exc:
        err = str(exc).replace("ERROR:", "").strip()
        lower = err.lower()
        if "confirm you're not a bot" in lower or "confirm you’re not a bot" in lower or "sign in to confirm" in lower:
            return (
                None,
                "YouTube blocked automated download from the cloud server IP (bot verification required). "
                "Please upload your authorized MP4/MKV/WebM/MOV recording directly, or configure YTDLP_COOKIES_TXT on the backend.",
            )
        if "private video" in lower or "drm" in lower or "members-only" in lower:
            return (
                None,
                "This video is private, members-only, or DRM-protected and cannot be downloaded automatically. "
                "Please upload an authorized local recording instead.",
            )
        return None, f"Could not fetch lecture video from URL: {err[:220] or 'stream unavailable'}. Please try uploading the MP4/MKV/WebM/MOV file directly."
    finally:
        if cookie_path is not None:
            try:
                os.unlink(cookie_path)
            except OSError:
                pass


def dispatch_lecture_job(job_id: str) -> str:
    """Enqueue job to Celery/Redis or run asynchronously in local worker thread."""
    settings = get_settings()
    if not settings.USE_LOCAL_TASK_RUNNER:
        try:
            from services.worker.celery_app import process_lecture_job_task

            task = process_lecture_job_task.apply_async(args=[job_id], queue="ingestion")
            return str(task.id)
        except Exception:
            pass

    t = threading.Thread(target=execute_lecture_job, args=(job_id,), daemon=True, name=f"bv-job-{job_id[:8]}")
    _ACTIVE_LOCAL_THREADS[job_id] = t
    t.start()
    return f"local-{job_id[:12]}"

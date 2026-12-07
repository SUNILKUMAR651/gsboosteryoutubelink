from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from services.api.app.db.models import Document, ExtractedBlock, ProcessingJob, User, VideoFrame
from services.api.app.db.session import SessionLocal, get_db
from services.api.app.dependencies import get_current_user
from services.worker.pipeline import dispatch_lecture_job

router = APIRouter(tags=["Processing Jobs"])

TERMINAL_STATUSES = {"completed", "failed", "cancelled", "paused_credit_limit"}


def _serialize_job(job: ProcessingJob, db: Session) -> dict:
    doc = db.query(Document).filter(Document.lecture_id == job.lecture_id).first()
    partial_blocks = []
    if doc:
        blks = (
            db.query(ExtractedBlock)
            .filter(ExtractedBlock.document_id == doc.id)
            .order_by(ExtractedBlock.reading_order.asc())
            .limit(12)
            .all()
        )
        partial_blocks = [
            {
                "block_id": b.block_id,
                "block_type": b.block_type,
                "original_text": b.original_text,
                "timestamp_start": b.timestamp_start,
            }
            for b in blks
        ]

    elapsed = 0.0
    if job.started_at:
        end_dt = job.completed_at or datetime.now(timezone.utc)
        started = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
        end_dt = end_dt if end_dt.tzinfo else end_dt.replace(tzinfo=timezone.utc)
        elapsed = round(max(0.0, (end_dt - started).total_seconds()), 1)

    return {
        "job_id": job.id,
        "lecture_id": job.lecture_id,
        "document_id": doc.id if doc else None,
        "status": job.status,
        "stage_label": job.stage_label,
        "progress_pct": job.progress_pct,
        "processed_duration_sec": job.processed_duration_sec,
        "total_duration_sec": job.total_duration_sec,
        "extracted_frame_count": job.extracted_frame_count,
        "detected_block_count": job.detected_block_count,
        "detected_equation_count": job.detected_equation_count,
        "detected_diagram_count": job.detected_diagram_count,
        "completed_chunks": job.completed_chunks,
        "total_chunks": job.total_chunks,
        "elapsed_sec": elapsed,
        "estimated_cost_inr": job.actual_cost_inr,
        "quality_metrics": job.quality_metrics_json,
        "error_message": job.error_message,
        "partial_blocks": partial_blocks,
    }


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id, ProcessingJob.owner_id == current_user.id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return _serialize_job(job, db)


@router.get("/jobs/{job_id}/events")
async def stream_job_events(job_id: str, current_user: User = Depends(get_current_user)):
    async def event_generator():
        last_signature = None
        while True:
            db = SessionLocal()
            try:
                job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id, ProcessingJob.owner_id == current_user.id).first()
                if not job:
                    yield f"event: error\ndata: {json.dumps({'detail': 'Job not found'})}\n\n"
                    break
                payload = _serialize_job(job, db)
            finally:
                db.close()

            sig = (payload["status"], payload["progress_pct"], payload["stage_label"], payload["extracted_frame_count"], payload["detected_block_count"])
            if sig != last_signature:
                yield f"data: {json.dumps(payload)}\n\n"
                last_signature = sig

            if payload["status"] in TERMINAL_STATUSES:
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id, ProcessingJob.owner_id == current_user.id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    job.cancel_requested = True
    if job.status in {"queued", "paused_credit_limit"}:
        job.status = "cancelled"
        job.stage_label = "Cancelled by user"
    db.commit()
    return {"job_id": job.id, "cancel_requested": True, "status": job.status}


@router.post("/jobs/{job_id}/retry")
def retry_or_resume_job(job_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id, ProcessingJob.owner_id == current_user.id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if job.status not in {"failed", "cancelled", "paused_credit_limit"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only interrupted, cancelled, or failed jobs can be retried.")

    job.cancel_requested = False
    job.error_message = None
    job.status = "queued"
    job.stage_label = "Resuming from last saved checkpoint"
    db.commit()

    task_id = dispatch_lecture_job(job.id)
    job.celery_task_id = task_id
    db.commit()
    return {"job_id": job.id, "status": job.status, "task_id": task_id, "resumed_chunks": job.completed_chunks}


@router.get("/jobs/{job_id}/frames/{frame_id}/image")
def get_frame_image(
    job_id: str,
    frame_id: str,
    variant: str = "raw",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id, ProcessingJob.owner_id == current_user.id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    vf = db.query(VideoFrame).filter(VideoFrame.id == frame_id, VideoFrame.job_id == job.id).first()
    if not vf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Frame not found.")

    img_path = Path(vf.enhanced_image_path if (variant == "enhanced" and vf.enhanced_image_path) else vf.raw_image_path)
    if not img_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Frame image file missing on storage.")
    return FileResponse(path=str(img_path), media_type="image/png")

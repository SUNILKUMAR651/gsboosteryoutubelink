from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.db.models import Document, Lecture, LectureSource, ProcessingJob, User
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user, rate_limit, record_audit_log
from services.api.app.schemas import (
    CreateLectureRequest,
    ProcessLectureRequest,
    ValidateLectureRequest,
    ValidateLectureResponse,
)
from services.vision.ingestion import ALLOWED_VIDEO_EXTENSIONS, ingest_video_file
from services.vision.youtube import validate_lecture_source_url
from services.worker.pipeline import dispatch_lecture_job

router = APIRouter(tags=["Lectures & Uploads"])


def _estimate_credits_and_cost(duration_seconds: float, quality_profile: str = "balanced") -> tuple[float, float]:
    mins = max(1.0, duration_seconds / 60.0) if duration_seconds > 0 else 5.0
    multiplier = {"fast": 0.75, "balanced": 1.0, "high_precision": 1.5}.get(quality_profile, 1.0)
    credits = round(mins * multiplier, 2)
    est_inr = round(credits * 0.45, 2)
    return credits, est_inr


@router.post("/lectures/validate", response_model=ValidateLectureResponse, dependencies=[Depends(rate_limit(30, 60))])
def validate_lecture(payload: ValidateLectureRequest):
    try:
        res = validate_lecture_source_url(payload.source_type, payload.url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    credits, cost_inr = _estimate_credits_and_cost(res.duration_seconds)
    return ValidateLectureResponse(
        valid=res.valid,
        source_type=res.source_type,
        video_id=res.video_id,
        playlist_id=res.playlist_id,
        title=res.title,
        channel_name=res.channel_name,
        thumbnail_url=res.thumbnail_url,
        duration_seconds=res.duration_seconds,
        source_available=res.source_available,
        direct_stream_permitted=res.direct_stream_permitted,
        requires_authorized_upload_fallback=res.requires_authorized_upload_fallback,
        estimated_credits=credits,
        estimated_cost_inr=cost_inr,
        playlist_items=res.playlist_items,
        warnings=res.warnings,
    )


@router.post("/uploads", status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit(20, 60))])
async def upload_lecture_videos(
    request: Request,
    files: List[UploadFile] = File(...),
    permission_confirmed: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not permission_confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must confirm permission to process the uploaded lecture media.",
        )

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_dir = settings.storage_root / "uploads" / current_user.id
    upload_dir.mkdir(parents=True, exist_ok=True)

    uploaded_sources = []
    for file in files:
        orig_name = Path(file.filename or "lecture.mp4").name
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file extension '{ext}'. Allowed formats: MP4, MKV, WebM, MOV.",
            )

        source_id = str(uuid.uuid4())
        dest_path = upload_dir / f"{source_id}{ext}"

        size = 0
        try:
            with dest_path.open("wb") as out_fh:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        out_fh.close()
                        dest_path.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Upload exceeds maximum limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
                        )
                    out_fh.write(chunk)

            manifest = ingest_video_file(dest_path)
        except HTTPException:
            raise
        except Exception as exc:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid lecture video '{orig_name}': {exc}") from exc

        src = LectureSource(
            id=source_id,
            owner_id=current_user.id,
            source_type="local_upload",
            storage_path=str(dest_path),
            original_filename=orig_name,
            mime_type=file.content_type or "video/mp4",
            file_size_bytes=manifest.file_size_bytes,
            source_sha256=manifest.source_sha256,
            title=Path(orig_name).stem.replace("_", " ").replace("-", " ").title(),
            duration_seconds=manifest.duration_seconds,
            width=manifest.width,
            height=manifest.height,
            fps=manifest.fps,
            metadata_json=manifest.metadata,
            permission_confirmed=True,
        )
        db.add(src)
        db.commit()
        db.refresh(src)

        credits, cost_inr = _estimate_credits_and_cost(src.duration_seconds)
        uploaded_sources.append({
            "source_id": src.id,
            "title": src.title,
            "original_filename": src.original_filename,
            "duration_seconds": src.duration_seconds,
            "width": src.width,
            "height": src.height,
            "fps": src.fps,
            "file_size_bytes": src.file_size_bytes,
            "estimated_credits": credits,
            "estimated_cost_inr": cost_inr,
        })

    record_audit_log(
        db,
        actor_id=current_user.id,
        action="lecture.upload",
        resource_type="lecture_source",
        resource_id=uploaded_sources[0]["source_id"] if uploaded_sources else None,
        ip_address=request.client.host if request.client else None,
        details={"count": len(uploaded_sources)},
    )
    return {"sources": uploaded_sources}


@router.post("/lectures", status_code=status.HTTP_201_CREATED)
def create_lecture(
    payload: CreateLectureRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not payload.permission_confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please confirm you have permission to process this lecture content.",
        )

    source: Optional[LectureSource] = None
    if payload.source_id:
        source = (
            db.query(LectureSource)
            .filter(LectureSource.id == payload.source_id, LectureSource.owner_id == current_user.id)
            .first()
        )
        if not source:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded source not found.")
    else:
        if not payload.source_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Either source_id or source_url is required.")
        try:
            val = validate_lecture_source_url(payload.source_type, payload.source_url)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        source = LectureSource(
            owner_id=current_user.id,
            source_type=val.source_type,
            source_url=payload.source_url,
            external_video_id=val.video_id,
            playlist_id=val.playlist_id,
            title=payload.title or val.title,
            channel_name=val.channel_name,
            thumbnail_url=val.thumbnail_url,
            duration_seconds=val.duration_seconds,
            permission_confirmed=True,
        )
        db.add(source)
        db.flush()

    lecture = Lecture(
        owner_id=current_user.id,
        source_id=source.id,
        project_id=payload.project_id,
        folder_id=payload.folder_id,
        title=payload.title.strip(),
        subject=payload.subject.strip(),
        chapter_name=payload.chapter_name,
        teacher_name=payload.teacher_name or source.channel_name,
        extraction_mode=payload.extraction_mode,
        language=payload.language,
        pdf_template=payload.pdf_template,
        quality_profile=payload.quality_profile,
        board_roi_override=payload.board_roi_override,
    )
    db.add(lecture)
    db.commit()
    db.refresh(lecture)

    credits, cost_inr = _estimate_credits_and_cost(source.duration_seconds, lecture.quality_profile)
    return {
        "id": lecture.id,
        "source_id": source.id,
        "title": lecture.title,
        "subject": lecture.subject,
        "extraction_mode": lecture.extraction_mode,
        "language": lecture.language,
        "pdf_template": lecture.pdf_template,
        "quality_profile": lecture.quality_profile,
        "duration_seconds": source.duration_seconds,
        "thumbnail_url": source.thumbnail_url,
        "estimated_credits": credits,
        "estimated_cost_inr": cost_inr,
        "created_at": lecture.created_at.isoformat(),
    }


@router.get("/lectures")
def list_lectures(
    q: Optional[str] = Query(default=None),
    favorites_only: bool = Query(default=False),
    trashed_only: bool = Query(default=False),
    project_id: Optional[str] = Query(default=None),
    folder_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Lecture).filter(Lecture.owner_id == current_user.id, Lecture.is_trashed == trashed_only)
    if favorites_only:
        query = query.filter(Lecture.is_favorite == True)  # noqa: E712
    if project_id:
        query = query.filter(Lecture.project_id == project_id)
    if folder_id:
        query = query.filter(Lecture.folder_id == folder_id)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(Lecture.title.ilike(pattern) | Lecture.subject.ilike(pattern))

    total = query.count()
    items = query.order_by(Lecture.created_at.desc()).offset(offset).limit(limit).all()

    result = []
    for lec in items:
        src = db.query(LectureSource).filter(LectureSource.id == lec.source_id).first()
        latest_job = db.query(ProcessingJob).filter(ProcessingJob.lecture_id == lec.id).order_by(ProcessingJob.created_at.desc()).first()
        doc = db.query(Document).filter(Document.lecture_id == lec.id).first()
        result.append({
            "id": lec.id,
            "title": lec.title,
            "subject": lec.subject,
            "extraction_mode": lec.extraction_mode,
            "language": lec.language,
            "pdf_template": lec.pdf_template,
            "is_favorite": lec.is_favorite,
            "is_trashed": lec.is_trashed,
            "duration_seconds": src.duration_seconds if src else 0.0,
            "thumbnail_url": src.thumbnail_url if src else None,
            "source_type": src.source_type if src else "local_upload",
            "latest_job_id": latest_job.id if latest_job else None,
            "latest_job_status": latest_job.status if latest_job else None,
            "document_id": doc.id if doc else None,
            "created_at": lec.created_at.isoformat(),
        })
    return {"total": total, "items": result}


@router.get("/lectures/{lecture_id}")
def get_lecture(lecture_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    lec = db.query(Lecture).filter(Lecture.id == lecture_id, Lecture.owner_id == current_user.id).first()
    if not lec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.")
    src = db.query(LectureSource).filter(LectureSource.id == lec.source_id).first()
    latest_job = db.query(ProcessingJob).filter(ProcessingJob.lecture_id == lec.id).order_by(ProcessingJob.created_at.desc()).first()
    doc = db.query(Document).filter(Document.lecture_id == lec.id).first()
    return {
        "id": lec.id,
        "title": lec.title,
        "subject": lec.subject,
        "chapter_name": lec.chapter_name,
        "teacher_name": lec.teacher_name,
        "extraction_mode": lec.extraction_mode,
        "language": lec.language,
        "pdf_template": lec.pdf_template,
        "quality_profile": lec.quality_profile,
        "is_favorite": lec.is_favorite,
        "is_trashed": lec.is_trashed,
        "board_roi_override": lec.board_roi_override,
        "source": {
            "id": src.id,
            "source_type": src.source_type,
            "source_url": src.source_url,
            "duration_seconds": src.duration_seconds,
            "thumbnail_url": src.thumbnail_url,
            "channel_name": src.channel_name,
            "original_filename": src.original_filename,
        } if src else None,
        "latest_job_id": latest_job.id if latest_job else None,
        "document_id": doc.id if doc else None,
        "created_at": lec.created_at.isoformat(),
    }


@router.patch("/lectures/{lecture_id}")
def update_lecture_flags(
    lecture_id: str,
    is_favorite: Optional[bool] = None,
    is_trashed: Optional[bool] = None,
    board_roi_override: Optional[dict] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    lec = db.query(Lecture).filter(Lecture.id == lecture_id, Lecture.owner_id == current_user.id).first()
    if not lec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.")
    if is_favorite is not None:
        lec.is_favorite = is_favorite
    if is_trashed is not None:
        lec.is_trashed = is_trashed
        lec.trashed_at = datetime.now(timezone.utc) if is_trashed else None
    if board_roi_override is not None:
        lec.board_roi_override = board_roi_override
    db.commit()
    return {"id": lec.id, "is_favorite": lec.is_favorite, "is_trashed": lec.is_trashed}


@router.delete("/lectures/{lecture_id}")
def delete_lecture(lecture_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    lec = db.query(Lecture).filter(Lecture.id == lecture_id, Lecture.owner_id == current_user.id).first()
    if not lec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.")
    src = db.query(LectureSource).filter(LectureSource.id == lec.source_id).first()
    if src and src.storage_path:
        Path(src.storage_path).unlink(missing_ok=True)
    jobs = db.query(ProcessingJob).filter(ProcessingJob.lecture_id == lec.id).all()
    settings = get_settings()
    for j in jobs:
        shutil.rmtree(settings.storage_root / "jobs" / j.id, ignore_errors=True)
    db.delete(lec)
    db.commit()
    return {"deleted": True, "lecture_id": lecture_id}


@router.post("/lectures/{lecture_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_lecture(
    lecture_id: str,
    payload: ProcessLectureRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    lec = db.query(Lecture).filter(Lecture.id == lecture_id, Lecture.owner_id == current_user.id).first()
    if not lec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.")

    if payload.extraction_mode:
        lec.extraction_mode = payload.extraction_mode
    if payload.language:
        lec.language = payload.language
    if payload.quality_profile:
        lec.quality_profile = payload.quality_profile
    if payload.pdf_template:
        lec.pdf_template = payload.pdf_template
    if payload.board_roi_override is not None:
        lec.board_roi_override = payload.board_roi_override

    src = db.query(LectureSource).filter(LectureSource.id == lec.source_id).first()
    est_credits, _ = _estimate_credits_and_cost(src.duration_seconds if src else 0.0, lec.quality_profile)

    job = ProcessingJob(
        lecture_id=lec.id,
        owner_id=current_user.id,
        status="queued",
        stage_label="Queued for visual extraction",
        total_duration_sec=src.duration_seconds if src else 0.0,
        estimated_credits=est_credits,
        max_cost_ceiling_inr=payload.max_cost_ceiling_inr or settings.DEFAULT_MAX_LECTURE_COST_INR,
        config_json={
            "hybrid_snapshots": payload.hybrid_snapshots,
            "translate_to": payload.translate_to,
            "board_roi_override": lec.board_roi_override,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    task_id = dispatch_lecture_job(job.id)
    job.celery_task_id = task_id
    db.commit()

    return {
        "job_id": job.id,
        "lecture_id": lec.id,
        "status": job.status,
        "task_id": task_id,
    }

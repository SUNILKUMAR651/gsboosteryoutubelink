from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.db.models import Document, Lecture, LectureSource, ProcessingJob, User
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user, rate_limit, record_audit_log
from services.api.app.schemas import (
    ChunkedUploadInitRequest,
    CreateLectureRequest,
    ProcessLectureRequest,
    ValidateLectureRequest,
    ValidateLectureResponse,
)
from services.vision.ingestion import ALLOWED_VIDEO_EXTENSIONS, ingest_video_file
from services.vision.youtube import validate_lecture_source_url
from services.worker.pipeline import dispatch_lecture_job

router = APIRouter(tags=["Lectures & Uploads"])

CHUNKED_UPLOAD_CHUNK_BYTES = 1024 * 1024 * 2  # 2 MB recommended client chunk size


def _estimate_credits_and_cost(duration_seconds: float, quality_profile: str = "balanced") -> tuple[float, float]:
    mins = max(1.0, duration_seconds / 60.0) if duration_seconds > 0 else 5.0
    multiplier = {"fast": 0.75, "balanced": 1.0, "high_precision": 1.5}.get(quality_profile, 1.0)
    credits = round(mins * multiplier, 2)
    est_inr = round(credits * 0.45, 2)
    return credits, est_inr


def _validate_upload_request(filename: Optional[str], permission_confirmed: bool) -> tuple[str, str]:
    if not permission_confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must confirm permission to process the uploaded lecture media.",
        )
    orig_name = Path(filename or "lecture.mp4").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed formats: MP4, MKV, WebM, MOV.",
        )
    return orig_name, ext


def _staging_dir_for_upload(user_id: str, upload_id: str) -> Path:
    try:
        normalized = str(uuid.UUID(upload_id))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload session ID.") from exc
    settings = get_settings()
    return settings.storage_root / "uploads" / user_id / "staging" / normalized


def _persist_ingested_source(
    *,
    db: Session,
    current_user: User,
    source_id: str,
    dest_path: Path,
    orig_name: str,
    mime_type: Optional[str],
    sha256_hex: str,
) -> dict:
    try:
        manifest = ingest_video_file(dest_path, precomputed_sha256=sha256_hex)
    except HTTPException:
        dest_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid lecture video '{orig_name}': {exc}",
        ) from exc

    src = LectureSource(
        id=source_id,
        owner_id=current_user.id,
        source_type="local_upload",
        storage_path=str(dest_path),
        original_filename=orig_name,
        mime_type=mime_type or "video/mp4",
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
    return {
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
    }


def _assemble_chunked_parts_sync(stage_dir: Path, dest_path: Path, total_chunks: int, max_bytes: int) -> str:
    digest = hashlib.sha256()
    total_written = 0
    with dest_path.open("wb") as out_fh:
        for idx in range(total_chunks):
            part_path = stage_dir / f"part_{idx:06d}.bin"
            with part_path.open("rb") as in_fh:
                while True:
                    buf = in_fh.read(4 * 1024 * 1024)
                    if not buf:
                        break
                    total_written += len(buf)
                    if total_written > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Upload exceeds maximum limit of {max_bytes // (1024 * 1024)} MB.",
                        )
                    digest.update(buf)
                    out_fh.write(buf)
            part_path.unlink(missing_ok=True)
    return digest.hexdigest()


async def _finalize_uploaded_video(
    *,
    db: Session,
    current_user: User,
    source_id: str,
    dest_path: Path,
    orig_name: str,
    mime_type: Optional[str],
    sha256_hex: str,
) -> dict:
    return await run_in_threadpool(
        _persist_ingested_source,
        db=db,
        current_user=current_user,
        source_id=source_id,
        dest_path=dest_path,
        orig_name=orig_name,
        mime_type=mime_type,
        sha256_hex=sha256_hex,
    )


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


@router.post("/uploads/chunked/init", status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit(30, 60))])
def init_chunked_upload(
    payload: ChunkedUploadInitRequest,
    current_user: User = Depends(get_current_user),
):
    orig_name, ext = _validate_upload_request(payload.filename, payload.permission_confirmed)
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if payload.file_size_bytes > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Upload exceeds maximum limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    upload_id = str(uuid.uuid4())
    stage_dir = _staging_dir_for_upload(current_user.id, upload_id)
    stage_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "upload_id": upload_id,
        "owner_id": current_user.id,
        "original_filename": orig_name,
        "ext": ext,
        "mime_type": payload.content_type or "video/mp4",
        "file_size_bytes": payload.file_size_bytes,
        "total_chunks": payload.total_chunks,
    }
    (stage_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return {
        "upload_id": upload_id,
        "chunk_size_bytes": CHUNKED_UPLOAD_CHUNK_BYTES,
        "total_chunks": payload.total_chunks,
    }


@router.post("/uploads/chunked/{upload_id}/chunk", dependencies=[Depends(rate_limit(300, 60))])
async def upload_video_chunk(
    upload_id: str,
    chunk_index: int = Form(...),
    chunk: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    stage_dir = _staging_dir_for_upload(current_user.id, upload_id)
    meta_path = stage_dir / "meta.json"
    if not meta_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload session not found or expired.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("owner_id") != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unauthorized upload session.")

    total_chunks = int(meta["total_chunks"])
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chunk index out of range.")

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    part_tmp = stage_dir / f"part_{chunk_index:06d}.bin.tmp"
    part_final = stage_dir / f"part_{chunk_index:06d}.bin"

    size = 0
    try:
        with part_tmp.open("wb") as out_fh:
            while True:
                buf = await chunk.read(1024 * 1024)
                if not buf:
                    break
                size += len(buf)
                if size > max_bytes:
                    out_fh.close()
                    part_tmp.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"Upload exceeds maximum limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
                    )
                out_fh.write(buf)
        part_tmp.replace(part_final)
    except HTTPException:
        raise
    except Exception as exc:
        part_tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to store upload chunk: {exc}") from exc

    return {"upload_id": upload_id, "chunk_index": chunk_index, "received_bytes": size}


@router.post("/uploads/chunked/{upload_id}/complete", status_code=status.HTTP_201_CREATED)
async def complete_chunked_upload(
    upload_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stage_dir = _staging_dir_for_upload(current_user.id, upload_id)
    meta_path = stage_dir / "meta.json"
    if not meta_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload session not found or expired.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("owner_id") != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unauthorized upload session.")

    total_chunks = int(meta["total_chunks"])
    missing = [idx for idx in range(total_chunks) if not (stage_dir / f"part_{idx:06d}.bin").exists()]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing uploaded video chunks: {missing[:5]}",
        )

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_dir = settings.storage_root / "uploads" / current_user.id
    upload_dir.mkdir(parents=True, exist_ok=True)

    source_id = str(uuid.uuid4())
    dest_path = upload_dir / f"{source_id}{meta['ext']}"

    try:
        sha256_hex = await run_in_threadpool(
            _assemble_chunked_parts_sync,
            stage_dir,
            dest_path,
            total_chunks,
            max_bytes,
        )
    except HTTPException:
        dest_path.unlink(missing_ok=True)
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to assemble uploaded video: {exc}") from exc
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    source_dict = await _finalize_uploaded_video(
        db=db,
        current_user=current_user,
        source_id=source_id,
        dest_path=dest_path,
        orig_name=meta["original_filename"],
        mime_type=meta.get("mime_type"),
        sha256_hex=sha256_hex,
    )

    record_audit_log(
        db,
        actor_id=current_user.id,
        action="lecture.upload",
        resource_type="lecture_source",
        resource_id=source_dict["source_id"],
        ip_address=request.client.host if request.client else None,
        details={"count": 1, "chunked": True, "chunks": total_chunks},
    )
    return {"sources": [source_dict]}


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
        orig_name, ext = _validate_upload_request(file.filename, permission_confirmed)

        source_id = str(uuid.uuid4())
        dest_path = upload_dir / f"{source_id}{ext}"

        size = 0
        digest = hashlib.sha256()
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
                    digest.update(chunk)
                    out_fh.write(chunk)
        except HTTPException:
            raise
        except Exception as exc:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid lecture video '{orig_name}': {exc}") from exc

        uploaded_sources.append(
            await _finalize_uploaded_video(
                db=db,
                current_user=current_user,
                source_id=source_id,
                dest_path=dest_path,
                orig_name=orig_name,
                mime_type=file.content_type,
                sha256_hex=digest.hexdigest(),
            )
        )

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

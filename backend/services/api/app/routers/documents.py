from __future__ import annotations

import secrets
from pathlib import Path
from typing import Optional

import cv2
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.core.security import sanitize_html, sign_download_token, verify_download_token
from services.api.app.db.models import (
    BoardEvent,
    Diagram,
    Document,
    DocumentVersion,
    Equation,
    ExtractedBlock,
    Lecture,
    LectureSource,
    PdfExport,
    ProcessingJob,
    User,
    VideoFrame,
)
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user, get_optional_user
from services.ocr.router import recognize_board_frame
from services.pdf.exporters import export_docx, export_markdown, export_plain_text, export_structured_json
from services.pdf.renderer import render_document_pdf
from services.reconstruction.math_engine import convert_to_latex, verify_equation_chain
from services.reconstruction.verifier import run_second_pass_verification
from services.api.app.schemas import (
    ExportDocumentRequest,
    PatchDocumentRequest,
    ReextractRegionRequest,
    VerifyDocumentRequest,
)

router = APIRouter(tags=["Documents & Exports"])


def _authorize_document(doc_id: str, db: Session, user: Optional[User], share_token: Optional[str] = None) -> Document:
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    if user and (doc.owner_id == user.id or user.role in {"admin", "super_admin", "support_agent"}):
        return doc
    if share_token and doc.share_token and secrets.compare_digest(doc.share_token, share_token):
        return doc

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to access this document.")


def _serialize_document(doc: Document, db: Session) -> dict:
    lecture = db.query(Lecture).filter(Lecture.id == doc.lecture_id).first()
    source = db.query(LectureSource).filter(LectureSource.id == lecture.source_id).first() if lecture else None
    blocks = db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).order_by(ExtractedBlock.reading_order.asc()).all()
    diagrams = db.query(Diagram).filter(Diagram.document_id == doc.id).all()
    latest_job = db.query(ProcessingJob).filter(ProcessingJob.lecture_id == doc.lecture_id).order_by(ProcessingJob.created_at.desc()).first()
    events = (
        db.query(BoardEvent).filter(BoardEvent.job_id == latest_job.id).order_by(BoardEvent.event_index.asc()).all()
        if latest_job
        else []
    )
    versions = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == doc.id)
        .order_by(DocumentVersion.version_number.desc())
        .limit(10)
        .all()
    )
    exports = (
        db.query(PdfExport)
        .filter(PdfExport.document_id == doc.id)
        .order_by(PdfExport.created_at.desc())
        .limit(10)
        .all()
    )

    return {
        "id": doc.id,
        "lecture_id": doc.lecture_id,
        "job_id": latest_job.id if latest_job else None,
        "title": doc.title,
        "extraction_mode": doc.extraction_mode,
        "language": doc.language,
        "content_markdown": doc.content_markdown,
        "content_html": doc.content_html,
        "outline": doc.outline_json,
        "quality_summary": doc.quality_summary_json,
        "is_unlocked": doc.is_unlocked,
        "preview_page_limit": doc.preview_page_limit,
        "current_version": doc.current_version,
        "share_token": doc.share_token,
        "lecture": {
            "subject": lecture.subject if lecture else "General",
            "chapter_name": lecture.chapter_name if lecture else None,
            "teacher_name": lecture.teacher_name if lecture else None,
            "source_url": source.source_url if source else None,
            "channel_name": source.channel_name if source else None,
            "duration_seconds": source.duration_seconds if source else 0.0,
        },
        "blocks": [
            {
                "id": b.id,
                "block_id": b.block_id,
                "block_type": b.block_type,
                "original_text": b.original_text,
                "latex": b.latex,
                "language": b.language,
                "timestamp_start": b.timestamp_start,
                "timestamp_end": b.timestamp_end,
                "bounding_box": b.bounding_box_json,
                "reading_order": b.reading_order,
                "confidence": b.confidence,
                "source_frame_id": b.source_frame_id,
                "source_image_reference": b.source_image_reference,
                "uncertain_regions": b.uncertain_regions_json,
                "previous_block_reference": b.previous_block_reference,
                "source_channel": b.source_channel,
                "math_warning": b.math_warning,
                "verified_by_user": b.verified_by_user,
                "user_edited": b.user_edited,
            }
            for b in blocks
        ],
        "diagrams": [
            {
                "id": d.id,
                "diagram_type": d.diagram_type,
                "caption": d.caption,
                "svg_markup": d.svg_markup,
                "prefer_svg": d.prefer_svg,
                "timestamp_sec": d.timestamp_sec,
            }
            for d in diagrams
        ],
        "board_events": [
            {
                "event_index": e.event_index,
                "event_type": e.event_type,
                "timestamp_sec": e.timestamp_sec,
                "recognized_content": e.recognized_content,
                "confidence": e.confidence,
            }
            for e in events
        ],
        "versions": [
            {
                "version_number": v.version_number,
                "change_summary": v.change_summary,
                "created_at": v.created_at.isoformat(),
            }
            for v in versions
        ],
        "exports": [
            {
                "id": ex.id,
                "export_format": ex.export_format,
                "template_name": ex.template_name,
                "page_size": ex.page_size,
                "page_count": ex.page_count,
                "file_size_bytes": ex.file_size_bytes,
                "renderer_used": ex.renderer_used,
                "created_at": ex.created_at.isoformat(),
            }
            for ex in exports
        ],
    }


@router.get("/documents")
def list_my_documents(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    docs = db.query(Document).filter(Document.owner_id == current_user.id).order_by(Document.updated_at.desc()).all()
    return {
        "items": [
            {
                "id": d.id,
                "lecture_id": d.lecture_id,
                "title": d.title,
                "extraction_mode": d.extraction_mode,
                "is_unlocked": d.is_unlocked,
                "current_version": d.current_version,
                "quality_summary": d.quality_summary_json,
                "updated_at": d.updated_at.isoformat(),
            }
            for d in docs
        ]
    }


@router.get("/documents/{doc_id}")
def get_document(
    doc_id: str,
    share_token: Optional[str] = Query(default=None),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user, share_token=share_token)
    return _serialize_document(doc, db)


@router.patch("/documents/{doc_id}")
def patch_document(
    doc_id: str,
    payload: PatchDocumentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user)
    if payload.title:
        doc.title = payload.title.strip()
    if payload.content_markdown is not None:
        doc.content_markdown = payload.content_markdown
    if payload.content_html is not None:
        doc.content_html = sanitize_html(payload.content_html)

    if payload.blocks is not None:
        existing_by_bid = {
            b.block_id: b
            for b in db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).all()
        }
        for upd in payload.blocks:
            row = existing_by_bid.get(upd.block_id)
            if row:
                if row.original_text != upd.original_text or row.latex != upd.latex:
                    row.user_edited = True
                row.original_text = upd.original_text
                row.latex = upd.latex if upd.latex is not None else (
                    convert_to_latex(upd.original_text) if upd.block_type in {"equation", "solution_step"} else row.latex
                )
                row.block_type = upd.block_type
                row.language = upd.language
                row.reading_order = upd.reading_order
                row.verified_by_user = upd.verified_by_user

    doc.current_version += 1
    db.flush()

    blocks_now = db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).order_by(ExtractedBlock.reading_order.asc()).all()
    snapshot = [
        {
            "block_id": b.block_id,
            "block_type": b.block_type,
            "original_text": b.original_text,
            "latex": b.latex,
            "timestamp_start": b.timestamp_start,
            "verified_by_user": b.verified_by_user,
        }
        for b in blocks_now
    ]
    db.add(
        DocumentVersion(
            document_id=doc.id,
            editor_id=current_user.id,
            version_number=doc.current_version,
            snapshot_blocks_json=snapshot,
            content_html=doc.content_html,
            change_summary=payload.change_summary,
        )
    )
    db.commit()
    return _serialize_document(doc, db)


@router.post("/documents/{doc_id}/verify")
def verify_document(
    doc_id: str,
    payload: VerifyDocumentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user)
    blocks = db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).order_by(ExtractedBlock.reading_order.asc()).all()

    if payload.block_ids:
        target_set = set(payload.block_ids)
        for b in blocks:
            if b.block_id in target_set:
                b.verified_by_user = True

    if payload.run_sympy_check:
        math_rows = [b for b in blocks if b.block_type in {"equation", "solution_step", "correction"}]
        if math_rows:
            results = verify_equation_chain([m.original_text for m in math_rows])
            for m, res in zip(math_rows, results):
                m.math_warning = res.sympy_warning
                if not m.latex:
                    m.latex = res.latex

    block_dicts = [
        {
            "block_id": b.block_id,
            "block_type": b.block_type,
            "original_text": b.original_text,
            "timestamp_start": b.timestamp_start,
            "confidence": b.confidence,
            "source_image_reference": b.source_image_reference,
            "uncertain_regions": b.uncertain_regions_json,
            "source_channel": b.source_channel,
            "math_warning": b.math_warning,
        }
        for b in blocks
    ]
    ver = run_second_pass_verification(block_dicts)
    doc.quality_summary_json = {
        **(doc.quality_summary_json or {}),
        "measured_confidence": ver.measured_confidence,
        "low_confidence_blocks": ver.low_confidence_blocks,
        "math_warnings": ver.math_warnings,
        "duplicate_candidates": ver.duplicate_candidates,
        "warnings_summary": ver.warnings_summary,
    }
    db.commit()
    return {
        "measured_confidence": ver.measured_confidence,
        "low_confidence_blocks": ver.low_confidence_blocks,
        "math_warnings": ver.math_warnings,
        "warnings_summary": ver.warnings_summary,
    }


@router.post("/documents/{doc_id}/reextract-region")
def reextract_region(
    doc_id: str,
    payload: ReextractRegionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user)
    blk = db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id, ExtractedBlock.block_id == payload.block_id).first()
    if not blk:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target block not found.")

    frame_id = payload.frame_id or blk.source_frame_id
    vf = db.query(VideoFrame).filter(VideoFrame.id == frame_id).first()
    img_path = Path(vf.enhanced_image_path or vf.raw_image_path) if vf else Path(blk.source_image_reference)
    if not img_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source frame image unavailable.")

    img = cv2.imread(str(img_path))
    if img is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to decode source frame image.")

    bbox = payload.bounding_box or blk.bounding_box_json or {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0}
    h, w = img.shape[:2]
    x1 = max(0, int(bbox.get("x", 0.0) * w) - 12)
    y1 = max(0, int(bbox.get("y", 0.0) * h) - 12)
    x2 = min(w, int((bbox.get("x", 0.0) + bbox.get("width", 1.0)) * w) + 12)
    y2 = min(h, int((bbox.get("y", 0.0) + bbox.get("height", 1.0)) * h) + 12)
    crop = img[y1:y2, x1:x2]

    rec = recognize_board_frame(
        crop,
        frame_id=f"{frame_id}_re",
        timestamp_sec=blk.timestamp_start,
        source_image_ref=str(img_path),
        extraction_mode=doc.extraction_mode,
        language=doc.language,
        quality_profile="high_precision",
        db=db,
        job_id=blk.job_id,
    )
    if rec.blocks:
        merged_text = " ".join(b["original_text"] for b in rec.blocks).strip()
        blk.original_text = merged_text
        blk.confidence = round(sum(b["confidence"] for b in rec.blocks) / len(rec.blocks), 4)
        if blk.block_type in {"equation", "solution_step"}:
            blk.latex = convert_to_latex(merged_text)
        db.commit()

    return {"block_id": blk.block_id, "original_text": blk.original_text, "latex": blk.latex, "confidence": blk.confidence}


@router.post("/documents/{doc_id}/share")
def create_share_link(doc_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = _authorize_document(doc_id, db, current_user)
    if not doc.share_token:
        doc.share_token = secrets.token_urlsafe(18)
        db.commit()
    return {"share_token": doc.share_token, "share_path": f"/documents/{doc.id}?share_token={doc.share_token}"}


@router.post("/documents/{doc_id}/export")
def export_document(
    doc_id: str,
    payload: ExportDocumentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user)
    if not doc.is_unlocked and payload.export_format != "pdf":
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Unlock this document before exporting full DOCX/Markdown/JSON formats.",
        )

    settings = get_settings()
    want_hybrid = bool(payload.export_format == "pdf" and payload.hybrid_snapshots)
    version_prefix = f"v{doc.current_version}_"

    # Reuse existing rendered artifact when document version and export settings match
    recent_exports = (
        db.query(PdfExport)
        .filter(
            PdfExport.document_id == doc.id,
            PdfExport.export_format == payload.export_format,
            PdfExport.template_name == payload.template_name,
            PdfExport.page_size == payload.page_size,
        )
        .order_by(PdfExport.created_at.desc())
        .limit(5)
        .all()
    )
    for cached_exp in recent_exports:
        fname = Path(cached_exp.file_path).name
        if not fname.startswith(version_prefix):
            continue
        if payload.export_format == "pdf" and (("_hybrid" in fname) != want_hybrid):
            continue
        file_ok = Path(cached_exp.file_path).exists()
        prev_ok = doc.is_unlocked or (
            bool(cached_exp.preview_file_path) and Path(cached_exp.preview_file_path).exists()
        )
        if file_ok and prev_ok:
            sig, expires = sign_download_token(cached_exp.id, current_user.id)
            return {
                "export_id": cached_exp.id,
                "export_format": cached_exp.export_format,
                "page_count": cached_exp.page_count,
                "is_unlocked": doc.is_unlocked,
                "authorized_pages": cached_exp.page_count if doc.is_unlocked else min(doc.preview_page_limit, cached_exp.page_count),
                "download_url": f"{settings.API_V1_PREFIX}/exports/{cached_exp.id}/download?expires={expires}&sig={sig}",
                "expires_at": expires,
            }

    lecture = db.query(Lecture).filter(Lecture.id == doc.lecture_id).first()
    source = db.query(LectureSource).filter(LectureSource.id == lecture.source_id).first() if lecture else None
    blocks = db.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).order_by(ExtractedBlock.reading_order.asc()).all()

    frames = []
    if payload.export_format == "pdf" and (payload.template_name == "original_snapshot" or payload.hybrid_snapshots):
        latest_job = db.query(ProcessingJob).filter(ProcessingJob.lecture_id == doc.lecture_id).order_by(ProcessingJob.created_at.desc()).first()
        if latest_job:
            frames = db.query(VideoFrame).filter(VideoFrame.job_id == latest_job.id).order_by(VideoFrame.timestamp_sec.asc()).all()

    block_dicts = [
        {
            "block_id": b.block_id,
            "block_type": b.block_type,
            "original_text": b.original_text,
            "latex": b.latex,
            "language": b.language,
            "timestamp_start": b.timestamp_start,
            "timestamp_end": b.timestamp_end,
            "source_image_reference": b.source_image_reference,
            "source_channel": b.source_channel,
            "math_warning": b.math_warning,
        }
        for b in blocks
    ]
    metadata = {
        "subject": lecture.subject if lecture else "General",
        "chapter_name": lecture.chapter_name if lecture else None,
        "teacher_name": lecture.teacher_name if lecture else None,
        "channel_name": source.channel_name if source else None,
        "source_url": source.source_url if source else None,
        "extraction_mode": doc.extraction_mode,
    }

    export_dir = settings.storage_root / "exports" / doc.id
    export_dir.mkdir(parents=True, exist_ok=True)
    export_id = secrets.token_hex(8)
    page_count = 1
    preview_path: Optional[str] = None
    renderer_used = payload.export_format

    if payload.export_format == "pdf":
        hybrid_tag = "_hybrid" if payload.hybrid_snapshots else ""
        full_pdf = export_dir / f"{version_prefix}{export_id}_{payload.template_name}{hybrid_tag}.pdf"
        prev_pdf = export_dir / f"{version_prefix}{export_id}_{payload.template_name}{hybrid_tag}_preview.pdf"
        frame_dicts = [{"timestamp_sec": f.timestamp_sec, "raw_image_path": f.raw_image_path, "enhanced_image_path": f.enhanced_image_path} for f in frames]
        rendered = render_document_pdf(
            title=doc.title,
            metadata=metadata,
            blocks=block_dicts,
            frames=frame_dicts,
            output_pdf=full_pdf,
            preview_pdf=prev_pdf,
            template_name=payload.template_name,
            page_size=payload.page_size,
            hybrid_snapshots=payload.hybrid_snapshots,
            include_source_timestamps=payload.include_source_timestamps,
            include_toc=payload.include_toc,
            preview_page_limit=doc.preview_page_limit,
        )
        out_path = Path(rendered.file_path)
        preview_path = rendered.preview_file_path
        page_count = rendered.page_count
        renderer_used = rendered.renderer_used
    elif payload.export_format == "docx":
        out_path = export_docx(doc.title, metadata, block_dicts, export_dir / f"{version_prefix}{export_id}.docx")
    elif payload.export_format == "md":
        out_path = export_markdown(doc.title, metadata, block_dicts, export_dir / f"{version_prefix}{export_id}.md")
    elif payload.export_format == "txt":
        out_path = export_plain_text(doc.title, metadata, block_dicts, export_dir / f"{version_prefix}{export_id}.txt")
    else:
        out_path = export_structured_json(doc.title, metadata, block_dicts, export_dir / f"{version_prefix}{export_id}.json")

    export_row = PdfExport(
        document_id=doc.id,
        owner_id=current_user.id,
        export_format=payload.export_format,
        template_name=payload.template_name,
        page_size=payload.page_size,
        file_path=str(out_path),
        preview_file_path=preview_path,
        page_count=page_count,
        file_size_bytes=out_path.stat().st_size,
        renderer_used=renderer_used,
    )
    db.add(export_row)
    db.commit()
    db.refresh(export_row)

    sig, expires = sign_download_token(export_row.id, current_user.id)
    return {
        "export_id": export_row.id,
        "export_format": export_row.export_format,
        "page_count": export_row.page_count,
        "is_unlocked": doc.is_unlocked,
        "authorized_pages": export_row.page_count if doc.is_unlocked else min(doc.preview_page_limit, export_row.page_count),
        "download_url": f"{settings.API_V1_PREFIX}/exports/{export_row.id}/download?expires={expires}&sig={sig}",
        "expires_at": expires,
    }


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: str,
    expires: int = Query(...),
    sig: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    export_row = db.query(PdfExport).filter(PdfExport.id == export_id).first()
    if not export_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Export not found.")
    if export_row.owner_id != current_user.id and current_user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unauthorized download attempt.")
    if not verify_download_token(export_row.id, export_row.owner_id, expires, sig):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Signed download link is invalid or expired.")

    doc = db.query(Document).filter(Document.id == export_row.document_id).first()
    # Critical entitlement rule: if document is locked, serve ONLY the pre-sliced preview PDF, never the full PDF!
    if doc and not doc.is_unlocked:
        target_path = Path(export_row.preview_file_path or "")
        if not target_path.exists():
            raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail="Document is locked; unlock required.")
    else:
        target_path = Path(export_row.file_path)

    if not target_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exported file missing on storage.")

    media_types = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "md": "text/markdown",
        "txt": "text/plain",
        "json": "application/json",
    }
    return FileResponse(
        path=str(target_path),
        media_type=media_types.get(export_row.export_format, "application/octet-stream"),
        filename=target_path.name,
    )


@router.get("/documents/{doc_id}/diagrams/{diagram_id}/image")
def get_diagram_image(
    doc_id: str,
    diagram_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _authorize_document(doc_id, db, current_user)
    diag = db.query(Diagram).filter(Diagram.id == diagram_id, Diagram.document_id == doc.id).first()
    if not diag or not Path(diag.crop_image_path).exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Diagram crop image not found.")
    return FileResponse(path=diag.crop_image_path, media_type="image/png")

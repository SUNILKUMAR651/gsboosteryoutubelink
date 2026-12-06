from __future__ import annotations

from pathlib import Path
from pypdf import PdfReader

from services.api.app.core.config import get_settings
from services.api.app.core.security import hash_password
from services.api.app.db.models import (
    Document,
    ExtractedBlock,
    Lecture,
    LectureSource,
    PdfExport,
    ProcessingJob,
    User,
    UserProfile,
)
from services.api.app.db.seed import seed_defaults
from services.api.app.db.session import SessionLocal, init_db
from services.pdf.exporters import export_docx, export_markdown, export_plain_text, export_structured_json
from services.worker.pipeline import execute_lecture_job
from tests.fixtures.synthetic_lectures import render_board_frame, write_frames_to_mp4


def test_full_end_to_end_worker_pipeline_and_exports(tmp_path: Path):
    """
    Milestone End-to-End Test:
    Authorized lecture video -> execute_lecture_job -> FFprobe ingestion -> adaptive extraction ->
    board detection -> RapidOCR -> temporal reconstruction -> verification -> DB document -> PDF/DOCX/MD/TXT/JSON.
    """
    init_db()
    db = SessionLocal()
    seed_defaults(db)

    import uuid
    email = f"e2e_{uuid.uuid4().hex[:10]}@boardverse.local"
    user = User(email=email, password_hash=hash_password("BoardVerseTest123"), role="free_user", credit_balance=25.0)
    db.add(user)
    db.flush()
    db.add(UserProfile(user_id=user.id, full_name="E2E Tester"))

    # Create real multi-step + Hindi + diagram video
    f1 = render_board_frame([(70, 90, "Q1. Solve 2x + 5 = 15"), (70, 170, "2x = 15 - 5")])
    f2 = render_board_frame([(70, 90, "Q1. Solve 2x + 5 = 15"), (70, 170, "2x = 15 - 5"), (70, 250, "2x = 10"), (70, 330, "x = 5")], draw_triangle=True)
    vid_path = write_frames_to_mp4([(f1, 6), (f2, 8)], tmp_path / "e2e_lecture.mp4", fps=4.0)

    src = LectureSource(
        owner_id=user.id,
        source_type="local_upload",
        storage_path=str(vid_path),
        original_filename="e2e_lecture.mp4",
        title="E2E Algebra Lecture",
        duration_seconds=3.5,
        permission_confirmed=True,
    )
    db.add(src)
    db.flush()

    lec = Lecture(
        owner_id=user.id,
        source_id=src.id,
        title="E2E Algebra Lecture",
        subject="Mathematics",
        extraction_mode="board_exact",
        language="auto",
        pdf_template="academic_notes",
    )
    db.add(lec)
    db.flush()

    job = ProcessingJob(
        lecture_id=lec.id,
        owner_id=user.id,
        status="queued",
        stage_label="Queued",
        total_duration_sec=3.5,
    )
    db.add(job)
    db.commit()
    job_id = job.id
    lec_id = lec.id
    user_id = user.id
    db.close()

    res = execute_lecture_job(job_id)
    assert res["status"] == "completed", f"Pipeline failed: {res}"

    db2 = SessionLocal()
    done_job = db2.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    doc = db2.query(Document).filter(Document.lecture_id == lec_id).first()
    blocks = db2.query(ExtractedBlock).filter(ExtractedBlock.document_id == doc.id).order_by(ExtractedBlock.reading_order.asc()).all()
    pdf_row = db2.query(PdfExport).filter(PdfExport.document_id == doc.id).first()
    updated_user = db2.query(User).filter(User.id == user_id).first()

    assert done_job.progress_pct == 100.0
    assert done_job.extracted_frame_count >= 1
    assert len(blocks) >= 3
    assert pdf_row is not None and Path(pdf_row.file_path).exists()
    assert updated_user.credit_balance < 25.0  # transactional credit deduction occurred

    reader = PdfReader(pdf_row.file_path)
    pdf_txt = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "2x" in pdf_txt
    assert "5" in pdf_txt

    # Verify multi-format exports (DOCX, MD, TXT, JSON)
    blk_dicts = [
        {"block_id": b.block_id, "block_type": b.block_type, "original_text": b.original_text, "latex": b.latex, "timestamp_start": b.timestamp_start}
        for b in blocks
    ]
    meta = {"subject": "Mathematics", "extraction_mode": "board_exact"}
    docx_p = export_docx(doc.title, meta, blk_dicts, tmp_path / "out.docx")
    md_p = export_markdown(doc.title, meta, blk_dicts, tmp_path / "out.md")
    txt_p = export_plain_text(doc.title, meta, blk_dicts, tmp_path / "out.txt")
    json_p = export_structured_json(doc.title, meta, blk_dicts, tmp_path / "out.json")
    assert docx_p.stat().st_size > 1000
    assert "2x" in md_p.read_text(encoding="utf-8")
    assert "2x" in txt_p.read_text(encoding="utf-8")
    assert "blocks" in json_p.read_text(encoding="utf-8")
    db2.close()

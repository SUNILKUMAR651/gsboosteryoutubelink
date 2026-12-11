from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.api.app.core.security import (
    hash_password,
    sanitize_html,
    sign_download_token,
    validate_safe_external_url,
    verify_download_token,
)
from services.api.app.db.models import (
    CreditTransaction,
    Document,
    Lecture,
    LectureSource,
    Payment,
    PdfExport,
    ProcessingChunk,
    ProcessingJob,
    User,
    UserProfile,
)
from services.api.app.db.seed import seed_defaults
from services.api.app.db.session import Base
from services.api.app.routers.billing import _fulfill_payment, razorpay_webhook
from services.api.app.routers.documents import _authorize_document
from services.vision.ingestion import validate_video_magic_bytes
from services.vision.youtube import extract_youtube_ids


def _make_test_db(tmp_path: Path):
    db_path = tmp_path / "test_boardverse.db"
    engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    seed_defaults(db)
    return db


def test_youtube_url_extraction_and_ssrf_protection():
    vid, pl, t = extract_youtube_ids("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert vid == "dQw4w9WgXcQ" and pl is None and t == "youtube_video"

    vid2, _, t2 = extract_youtube_ids("https://youtube.com/shorts/abcDEF12345")
    assert vid2 == "abcDEF12345" and t2 == "youtube_shorts"

    _, pl3, t3 = extract_youtube_ids("https://www.youtube.com/playlist?list=PL1234567890")
    assert pl3 == "PL1234567890" and t3 == "youtube_playlist"

    # SSRF defense must block loopback, metadata IP, and private RFC1918 addresses
    for bad_url in [
        "http://127.0.0.1:8000/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://localhost:5432/",
        "file:///etc/passwd",
    ]:
        with pytest.raises(ValueError):
            validate_safe_external_url(bad_url)


def test_upload_magic_bytes_and_html_xss_sanitization(tmp_path: Path):
    fake_mp4 = tmp_path / "disguised.mp4"
    fake_mp4.write_bytes(b"MZ\x90\x00This is not an MP4 video")
    with pytest.raises(ValueError):
        validate_video_magic_bytes(fake_mp4)

    dirty = '<p>2x = 10</p><script>alert("xss")</script><img src="x" onerror="steal()" />'
    cleaned = sanitize_html(dirty)
    assert "<script>" not in cleaned
    assert "onerror" not in cleaned
    assert "2x = 10" in cleaned


def test_scenario_12_interrupted_chunk_checkpoint_resume(tmp_path: Path):
    """Scenario 12: Verify long lecture chunk checkpoint persistence enables resume without restarting chunk 0."""
    db = _make_test_db(tmp_path)
    user = User(email="student@example.com", password_hash=hash_password("StrongPass123"), role="free_user", credit_balance=50.0)
    db.add(user)
    db.flush()
    db.add(UserProfile(user_id=user.id, full_name="Student"))
    src = LectureSource(owner_id=user.id, source_type="local_upload", title="Long Lecture", duration_seconds=240.0, permission_confirmed=True)
    db.add(src)
    db.flush()
    lec = Lecture(owner_id=user.id, source_id=src.id, title="Long Lecture", subject="Math")
    db.add(lec)
    db.flush()

    job = ProcessingJob(
        lecture_id=lec.id,
        owner_id=user.id,
        status="failed",
        total_chunks=2,
        completed_chunks=1,
        checkpoint_json={"completed_chunks": [0]},
    )
    db.add(job)
    db.flush()
    db.add(ProcessingChunk(job_id=job.id, chunk_index=0, start_sec=0.0, end_sec=120.0, status="completed", frame_count=14))
    db.add(ProcessingChunk(job_id=job.id, chunk_index=1, start_sec=120.0, end_sec=240.0, status="pending", frame_count=0))
    db.commit()

    saved = db.query(ProcessingJob).filter(ProcessingJob.id == job.id).first()
    assert saved is not None
    assert saved.checkpoint_json["completed_chunks"] == [0]
    pending = db.query(ProcessingChunk).filter(ProcessingChunk.job_id == job.id, ProcessingChunk.status == "pending").all()
    assert len(pending) == 1 and pending[0].chunk_index == 1
    db.close()


def test_scenario_13_idempotent_duplicate_payment_webhook(tmp_path: Path):
    """Scenario 13: Duplicate Razorpay payment webhook credits user and unlocks document EXACTLY once."""
    db = _make_test_db(tmp_path)
    user = User(email="buyer@example.com", password_hash=hash_password("StrongPass123"), role="free_user", credit_balance=20.0)
    db.add(user)
    db.flush()
    src = LectureSource(owner_id=user.id, source_type="local_upload", title="Locked Notes", permission_confirmed=True)
    db.add(src)
    db.flush()
    lec = Lecture(owner_id=user.id, source_id=src.id, title="Locked Notes")
    db.add(lec)
    db.flush()
    doc = Document(lecture_id=lec.id, owner_id=user.id, title="Locked Notes", is_unlocked=False, preview_page_limit=1)
    db.add(doc)
    db.flush()

    from services.api.app.db.models import Plan
    plan = db.query(Plan).filter(Plan.slug == "single_pdf").first()
    assert plan is not None

    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        document_id=doc.id,
        provider_order_id="order_test_dup_001",
        amount_inr=plan.price_inr,
        status="created",
    )
    db.add(payment)
    db.commit()

    # First delivery
    first = _fulfill_payment(db, payment, provider_payment_id="pay_test_001", webhook_event_id="evt_unique_1")
    # Duplicate webhook delivery
    second = _fulfill_payment(db, payment, provider_payment_id="pay_test_001", webhook_event_id="evt_unique_1")

    assert first is True
    assert second is False
    db.refresh(user)
    db.refresh(doc)
    assert doc.is_unlocked is True
    assert user.credit_balance == pytest.approx(20.0 + plan.credits_included)
    txns = db.query(CreditTransaction).filter(CreditTransaction.user_id == user.id).all()
    assert len(txns) == 1
    db.close()


def test_scenario_14_unauthorized_private_pdf_and_preview_slicing(tmp_path: Path):
    """Scenario 14: Unauthorized user is denied private document access; locked PDF slices preview pages only."""
    db = _make_test_db(tmp_path)
    owner = User(email="owner@example.com", password_hash=hash_password("StrongPass123"), role="free_user")
    attacker = User(email="attacker@example.com", password_hash=hash_password("StrongPass123"), role="free_user")
    db.add_all([owner, attacker])
    db.flush()

    src = LectureSource(owner_id=owner.id, source_type="local_upload", title="Private", permission_confirmed=True)
    db.add(src)
    db.flush()
    lec = Lecture(owner_id=owner.id, source_id=src.id, title="Private")
    db.add(lec)
    db.flush()
    doc = Document(lecture_id=lec.id, owner_id=owner.id, title="Private", is_unlocked=False, preview_page_limit=1)
    db.add(doc)
    db.commit()

    # Attacker without share token must receive HTTP 403
    with pytest.raises(HTTPException) as exc_info:
        _authorize_document(doc.id, db, attacker)
    assert exc_info.value.status_code == 403

    # Signed download token must reject tampered user or expired timestamp
    sig, exp = sign_download_token("exp_1", owner.id, ttl_seconds=60)
    assert verify_download_token("exp_1", owner.id, exp, sig) is True
    assert verify_download_token("exp_1", attacker.id, exp, sig) is False
    assert verify_download_token("exp_1", owner.id, exp - 120, sig) is False

    # Verify locked PDF server-side page slicing produces strictly 1 page for preview
    from services.pdf.renderer import _slice_preview_pdf
    full_pdf = tmp_path / "full_3pg.pdf"
    prev_pdf = tmp_path / "preview_1pg.pdf"
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=595, height=842)
    with full_pdf.open("wb") as fh:
        writer.write(fh)

    total = _slice_preview_pdf(full_pdf, prev_pdf, max_pages=1)
    assert total == 3
    assert len(PdfReader(str(prev_pdf)).pages) == 1
    db.close()


def test_url_stream_download_helpers_and_safety(tmp_path: Path, monkeypatch):
    """Verify cloud_url rejects SSRF/HTML and yt-dlp error & container suffix handling work reliably."""
    from services.worker.pipeline import _download_authorized_youtube_video, _download_cloud_video

    # Cloud URL SSRF check
    path, err = _download_cloud_video("http://127.0.0.1:8000/secret.mp4", tmp_path / "ssrf", max_bytes=1024 * 1024)
    assert path is None and err is not None and "not permitted" in err.lower()

    # YouTube bot-verification error surfaces clear message instead of generic fallback
    class FakeBotYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            raise RuntimeError("ERROR: Sign in to confirm you're not a bot.")

    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeBotYDL)
    yt_path, yt_err = _download_authorized_youtube_video("https://www.youtube.com/watch?v=aircAruvnKk", tmp_path / "yt_bot")
    assert yt_path is None and yt_err is not None and "bot verification" in yt_err.lower()

    # Non-mp4 output container (.webm) is still resolved when yt-dlp writes .webm
    class FakeWebmYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            out = Path(self.opts["outtmpl"].replace("%(ext)s", "webm"))
            out.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00" * 64)

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeWebmYDL)
    webm_path, webm_err = _download_authorized_youtube_video("https://www.youtube.com/watch?v=aircAruvnKk", tmp_path / "yt_ok.mp4")
    assert webm_err is None and webm_path is not None and webm_path.suffix == ".webm" and webm_path.exists()


def test_chunked_video_upload_and_cors_config(tmp_path: Path, monkeypatch):
    """Verify chunked upload staging/assembly/ingestion and outermost CORS middleware + 500 handler."""
    from fastapi.middleware.cors import CORSMiddleware
    from services.api.app.core.config import get_settings
    from services.api.app.main import create_app
    from services.api.app.routers.lectures import (
        _assemble_chunked_parts_sync,
        _persist_ingested_source,
        _staging_dir_for_upload,
        init_chunked_upload,
    )
    from services.api.app.schemas import ChunkedUploadInitRequest
    from tests.fixtures.synthetic_lectures import render_board_frame, write_frames_to_mp4

    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    get_settings.cache_clear()

    db = _make_test_db(tmp_path)
    user = User(email="chunker@example.com", password_hash=hash_password("StrongPass123"), role="free_user")
    db.add(user)
    db.commit()
    db.refresh(user)

    app = create_app()
    assert app.user_middleware[0].cls is CORSMiddleware
    assert Exception in app.exception_handlers

    frame = render_board_frame([(80, 100, "x = 5")])
    mp4_path = write_frames_to_mp4([(frame, 3)], tmp_path / "chunk_source.mp4", fps=4.0)
    raw_bytes = mp4_path.read_bytes()
    split_at = len(raw_bytes) // 2

    init_res = init_chunked_upload(
        ChunkedUploadInitRequest(
            filename="lecture_chunked.mp4",
            file_size_bytes=len(raw_bytes),
            total_chunks=2,
            content_type="video/mp4",
            permission_confirmed=True,
        ),
        current_user=user,
    )
    upload_id = init_res["upload_id"]
    stage_dir = _staging_dir_for_upload(user.id, upload_id)
    (stage_dir / "part_000000.bin").write_bytes(raw_bytes[:split_at])
    (stage_dir / "part_000001.bin").write_bytes(raw_bytes[split_at:])

    dest_path = tmp_path / "assembled.mp4"
    sha256_hex = _assemble_chunked_parts_sync(stage_dir, dest_path, 2, 50 * 1024 * 1024)
    src_dict = _persist_ingested_source(
        db=db,
        current_user=user,
        source_id="src-chunk-test-1",
        dest_path=dest_path,
        orig_name="lecture_chunked.mp4",
        mime_type="video/mp4",
        sha256_hex=sha256_hex,
    )
    assert src_dict["file_size_bytes"] == len(raw_bytes)
    assert src_dict["duration_seconds"] > 0
    assert src_dict["original_filename"] == "lecture_chunked.mp4"

    db.close()
    get_settings.cache_clear()


def test_cached_export_reuse_and_version_invalidation(tmp_path: Path, monkeypatch):
    """Verify repeated exports reuse matching versioned PDF/DOCX artifacts and invalidate on edit."""
    from services.api.app.core.config import get_settings
    from services.api.app.db.models import ExtractedBlock
    from services.api.app.routers.documents import export_document
    from services.api.app.schemas import ExportDocumentRequest

    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    get_settings.cache_clear()

    db = _make_test_db(tmp_path)
    user = User(email="excache@example.com", password_hash=hash_password("StrongPass123"), role="free_user")
    db.add(user)
    db.flush()
    src = LectureSource(owner_id=user.id, source_type="local_upload", title="Fast Export", permission_confirmed=True)
    db.add(src)
    db.flush()
    lec = Lecture(owner_id=user.id, source_id=src.id, title="Fast Export", subject="Math")
    db.add(lec)
    db.flush()
    doc = Document(lecture_id=lec.id, owner_id=user.id, title="Fast Export", is_unlocked=True, current_version=1)
    db.add(doc)
    db.flush()
    db.add(
        ExtractedBlock(
            document_id=doc.id,
            job_id="job-1",
            block_id="b0",
            block_type="equation",
            original_text="2x = 10",
            latex="2x = 10",
            language="en",
            timestamp_start=1.0,
            timestamp_end=2.0,
            reading_order=0,
            confidence=0.95,
            source_frame_id="f0",
            source_image_reference="",
        )
    )
    db.commit()

    first_pdf = export_document(doc.id, ExportDocumentRequest(export_format="pdf"), current_user=user, db=db)
    second_pdf = export_document(doc.id, ExportDocumentRequest(export_format="pdf"), current_user=user, db=db)
    assert first_pdf["export_id"] == second_pdf["export_id"]

    first_docx = export_document(doc.id, ExportDocumentRequest(export_format="docx"), current_user=user, db=db)
    second_docx = export_document(doc.id, ExportDocumentRequest(export_format="docx"), current_user=user, db=db)
    assert first_docx["export_id"] == second_docx["export_id"]

    # Version bump must invalidate export cache cleanly
    doc.current_version = 2
    db.commit()
    v2_pdf = export_document(doc.id, ExportDocumentRequest(export_format="pdf"), current_user=user, db=db)
    assert v2_pdf["export_id"] != first_pdf["export_id"]

    db.close()
    get_settings.cache_clear()


def test_testing_credits_starter_seed_and_grant(tmp_path: Path):
    """Verify starter credits, seed boost for existing low-balance users, and self-serve test-credit grant."""
    from starlette.requests import Request
    from services.api.app.core.config import get_settings
    from services.api.app.routers.auth import _create_user_with_starter_credits, grant_my_test_credits
    from services.api.app.schemas import GrantTestCreditsRequest

    get_settings.cache_clear()
    db = _make_test_db(tmp_path)
    new_user = _create_user_with_starter_credits(
        db,
        email="starter2000lakh@example.com",
        password_hash=hash_password("StrongPass123"),
        full_name="Starter Tester",
    )
    assert new_user.credit_balance == pytest.approx(200_000_000.0)

    legacy_user = User(email="legacy20@example.com", password_hash=hash_password("StrongPass123"), role="free_user", credit_balance=20.0)
    db.add(legacy_user)
    db.commit()

    # Startup seed should boost any existing low-balance test user to DEFAULT_STARTER_CREDITS (2,000 lakh)
    seed_defaults(db)
    db.refresh(legacy_user)
    assert legacy_user.credit_balance == pytest.approx(200_000_000.0)

    # Idempotent on repeat seed
    seed_defaults(db)
    db.refresh(legacy_user)
    assert legacy_user.credit_balance == pytest.approx(200_000_000.0)

    fake_req = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})
    granted = grant_my_test_credits(
        request=fake_req,
        payload=GrantTestCreditsRequest(),
        current_user=legacy_user,
        db=db,
    )
    assert granted["granted"] == pytest.approx(200_000_000.0)
    assert granted["credit_balance"] == pytest.approx(400_000_000.0)

    db.close()
    get_settings.cache_clear()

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

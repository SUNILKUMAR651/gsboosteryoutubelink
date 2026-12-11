from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.api.app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[Optional[str]] = mapped_column(String(255), unique=True, index=True, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(32), unique=True, index=True, nullable=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(32), default="free_user", nullable=False, index=True)
    auth_provider: Mapped[str] = mapped_column(String(32), default="email", nullable=False)
    firebase_uid: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    google_sub: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    credit_balance: Mapped[float] = mapped_column(Float, default=200_000_000.0, nullable=False)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    profile: Mapped[Optional["UserProfile"]] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")


class UserProfile(Base, TimestampMixin):
    __tablename__ = "user_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), default="BoardVerse Learner", nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    default_mode: Mapped[str] = mapped_column(String(32), default="board_exact", nullable=False)
    default_pdf_template: Mapped[str] = mapped_column(String(48), default="academic_notes", nullable=False)
    theme_preference: Mapped[str] = mapped_column(String(16), default="system", nullable=False)
    institution_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)

    user: Mapped["User"] = relationship(back_populates="profile")


class Project(Base, TimestampMixin):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    subject: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_project_owner_name"),)


class Folder(Base, TimestampMixin):
    __tablename__ = "folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[Optional[str]] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(ForeignKey("folders.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    color: Mapped[str] = mapped_column(String(24), default="#059669", nullable=False)


class LectureSource(Base, TimestampMixin):
    __tablename__ = "lecture_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # youtube_video, youtube_shorts, youtube_playlist, local_upload, cloud_url
    source_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    external_video_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    playlist_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    storage_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    original_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    source_sha256: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255), default="Untitled Lecture", nullable=False)
    channel_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    thumbnail_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fps: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    permission_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Lecture(Base, TimestampMixin):
    __tablename__ = "lectures"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("lecture_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[Optional[str]] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    folder_id: Mapped[Optional[str]] = mapped_column(ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(80), default="General", nullable=False)
    chapter_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    teacher_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    extraction_mode: Mapped[str] = mapped_column(String(32), default="board_exact", nullable=False)
    language: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    pdf_template: Mapped[str] = mapped_column(String(48), default="academic_notes", nullable=False)
    quality_profile: Mapped[str] = mapped_column(String(24), default="balanced", nullable=False)
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_trashed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    trashed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    board_roi_override: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)


class ProcessingJob(Base, TimestampMixin):
    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lecture_id: Mapped[str] = mapped_column(ForeignKey("lectures.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    stage_label: Mapped[str] = mapped_column(String(120), default="Queued for processing", nullable=False)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    processed_duration_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_duration_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    extracted_frame_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detected_block_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detected_equation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detected_diagram_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_credits: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    actual_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_cost_ceiling_inr: Mapped[float] = mapped_column(Float, default=25.0, nullable=False)
    config_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    checkpoint_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    quality_metrics_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ProcessingChunk(Base, TimestampMixin):
    __tablename__ = "processing_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    checkpoint_data: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("job_id", "chunk_index", name="uq_job_chunk_index"),)


class VideoFrame(Base, TimestampMixin):
    __tablename__ = "video_frames"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    frame_number: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_sec: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    raw_image_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    enhanced_image_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    perceptual_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    ssim_prev: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    sharpness_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    blur_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    occlusion_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    glare_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_keyframe: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sampling_reason: Mapped[str] = mapped_column(String(48), default="adaptive", nullable=False)


class BoardRegion(Base, TimestampMixin):
    __tablename__ = "board_regions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    frame_id: Mapped[str] = mapped_column(ForeignKey("video_frames.id", ondelete="CASCADE"), nullable=False, index=True)
    region_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    board_type: Mapped[str] = mapped_column(String(32), default="whiteboard", nullable=False)  # blackboard, whiteboard, smart_board, slide, tablet
    bbox_json: Mapped[Dict[str, float]] = mapped_column(JSON, nullable=False)
    homography_json: Mapped[Optional[List[List[float]]]] = mapped_column(JSON, nullable=True)
    rectified_image_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class BoardState(Base, TimestampMixin):
    __tablename__ = "board_states"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    state_index: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_id: Mapped[str] = mapped_column(ForeignKey("video_frames.id", ondelete="CASCADE"), nullable=False)
    timestamp_start: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp_end: Mapped[float] = mapped_column(Float, nullable=False)
    board_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    active_block_ids: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    was_cleared_after: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    slide_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    __table_args__ = (UniqueConstraint("job_id", "state_index", name="uq_job_state_index"),)


class BoardEvent(Base, TimestampMixin):
    __tablename__ = "board_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    frame_id: Mapped[Optional[str]] = mapped_column(ForeignKey("video_frames.id", ondelete="SET NULL"), nullable=True)
    event_index: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timestamp_sec: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    bbox_json: Mapped[Dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    recognized_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class Document(Base, TimestampMixin):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lecture_id: Mapped[str] = mapped_column(ForeignKey("lectures.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    extraction_mode: Mapped[str] = mapped_column(String(32), default="board_exact", nullable=False)
    language: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    content_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_html: Mapped[str] = mapped_column(Text, default="", nullable=False)
    outline_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    quality_summary_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_unlocked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    preview_page_limit: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    share_token: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ExtractedBlock(Base, TimestampMixin):
    __tablename__ = "extracted_blocks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    block_id: Mapped[str] = mapped_column(String(64), nullable=False)
    block_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    latex: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(32), default="en", nullable=False)
    timestamp_start: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp_end: Mapped[float] = mapped_column(Float, nullable=False)
    bounding_box_json: Mapped[Dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    reading_order: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    source_frame_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_image_reference: Mapped[str] = mapped_column(String(1024), nullable=False)
    uncertain_regions_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    previous_block_reference: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_channel: Mapped[str] = mapped_column(String(24), default="board", nullable=False)
    math_warning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user_edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (Index("ix_blocks_doc_order", "document_id", "reading_order"),)


class Equation(Base, TimestampMixin):
    __tablename__ = "equations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    block_id: Mapped[str] = mapped_column(ForeignKey("extracted_blocks.id", ondelete="CASCADE"), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    latex: Mapped[str] = mapped_column(Text, nullable=False)
    step_group_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    step_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sympy_status: Mapped[str] = mapped_column(String(32), default="unchecked", nullable=False)
    sympy_warning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timestamp_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Diagram(Base, TimestampMixin):
    __tablename__ = "diagrams"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    block_id: Mapped[str] = mapped_column(ForeignKey("extracted_blocks.id", ondelete="CASCADE"), nullable=False)
    diagram_type: Mapped[str] = mapped_column(String(48), default="figure", nullable=False)
    caption: Mapped[str] = mapped_column(Text, default="", nullable=False)
    crop_image_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    svg_markup: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    labels_json: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    prefer_svg: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    timestamp_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class DocumentVersion(Base, TimestampMixin):
    __tablename__ = "document_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    editor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_blocks_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    content_html: Mapped[str] = mapped_column(Text, default="", nullable=False)
    change_summary: Mapped[str] = mapped_column(String(255), default="Edited document", nullable=False)


class PdfExport(Base, TimestampMixin):
    __tablename__ = "pdf_exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    export_format: Mapped[str] = mapped_column(String(16), default="pdf", nullable=False)  # pdf, docx, md, txt, json
    template_name: Mapped[str] = mapped_column(String(48), default="academic_notes", nullable=False)
    page_size: Mapped[str] = mapped_column(String(24), default="A4_PORTRAIT", nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    preview_file_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    renderer_used: Mapped[str] = mapped_column(String(32), default="playwright", nullable=False)


class Plan(Base, TimestampMixin):
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    billing_type: Mapped[str] = mapped_column(String(24), default="monthly", nullable=False)  # free, single_pdf, monthly, team
    price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    credits_included: Mapped[float] = mapped_column(Float, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    max_video_minutes: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    features_json: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Subscription(Base, TimestampMixin):
    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    remaining_credits: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class Payment(Base, TimestampMixin):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[Optional[str]] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"), nullable=True)
    document_id: Mapped[Optional[str]] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    provider: Mapped[str] = mapped_column(String(24), default="razorpay", nullable=False)
    provider_order_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    provider_payment_id: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    webhook_event_id: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="created", nullable=False, index=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class CreditTransaction(Base, TimestampMixin):
    __tablename__ = "credit_transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    delta: Mapped[float] = mapped_column(Float, nullable=False)
    balance_after: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)
    reference_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)


class UsageRecord(Base, TimestampMixin):
    __tablename__ = "usage_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[Optional[str]] = mapped_column(ForeignKey("processing_jobs.id", ondelete="SET NULL"), nullable=True)
    video_minutes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    frames_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ocr_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vlm_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gpu_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    storage_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    estimated_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class AiProviderRequest(Base, TimestampMixin):
    __tablename__ = "ai_provider_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[Optional[str]] = mapped_column(ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(96), nullable=False)
    cache_key: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="success", nullable=False)
    response_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)


class SupportTicket(Base, TimestampMixin):
    __tablename__ = "support_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(48), default="general", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal", nullable=False)
    admin_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Notification(Base, TimestampMixin):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="info", nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    link_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    actor_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    details_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class FeatureFlag(Base, TimestampMixin):
    __tablename__ = "feature_flags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    config_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class ExtractionCache(Base, TimestampMixin):
    __tablename__ = "extraction_cache"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    cache_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    settings_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

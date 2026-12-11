from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, EmailStr, Field


ExtractionModeType = Literal["board_exact", "smart_board_notes", "complete_lecture", "original_snapshots"]
QualityProfileType = Literal["fast", "balanced", "high_precision"]
PdfTemplateType = Literal[
    "single_column",
    "two_column",
    "original_snapshot",
    "math_focused",
    "academic_notes",
    "compact_revision",
    "hybrid_verification",
]
PdfPageSizeType = Literal["A4_PORTRAIT", "A4_LANDSCAPE", "LETTER"]
ExportFormatType = Literal["pdf", "docx", "md", "txt", "json"]


class ErrorEnvelope(BaseModel):
    request_id: str
    error_code: str
    message: str
    details: Optional[Any] = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    preferred_language: str = "auto"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class OtpRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)


class OtpVerifyRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    otp_code: str = Field(min_length=4, max_length=10)
    full_name: Optional[str] = None


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(min_length=10)


class FirebaseAuthRequest(BaseModel):
    firebase_token: str = Field(min_length=10)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: Dict[str, Any]


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    preferred_language: Optional[str] = None
    default_mode: Optional[ExtractionModeType] = None
    default_pdf_template: Optional[PdfTemplateType] = None
    theme_preference: Optional[Literal["light", "dark", "system"]] = None
    institution_name: Optional[str] = Field(default=None, max_length=160)


class ValidateLectureRequest(BaseModel):
    source_type: Literal["youtube_video", "youtube_shorts", "youtube_playlist", "cloud_url"] = "youtube_video"
    url: str = Field(min_length=5, max_length=1024)


class ValidateLectureResponse(BaseModel):
    valid: bool
    source_type: str
    video_id: Optional[str] = None
    playlist_id: Optional[str] = None
    title: str
    channel_name: Optional[str] = None
    thumbnail_url: Optional[str] = None
    duration_seconds: float
    source_available: bool
    direct_stream_permitted: bool
    requires_authorized_upload_fallback: bool
    estimated_credits: float
    estimated_cost_inr: float
    playlist_items: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class CreateLectureRequest(BaseModel):
    source_id: Optional[str] = None
    source_type: Literal["youtube_video", "youtube_shorts", "youtube_playlist", "local_upload", "cloud_url"]
    source_url: Optional[str] = None
    title: str = Field(min_length=1, max_length=255)
    subject: str = Field(default="General", max_length=80)
    chapter_name: Optional[str] = Field(default=None, max_length=160)
    teacher_name: Optional[str] = Field(default=None, max_length=160)
    extraction_mode: ExtractionModeType = "board_exact"
    language: str = "auto"
    pdf_template: PdfTemplateType = "academic_notes"
    quality_profile: QualityProfileType = "balanced"
    project_id: Optional[str] = None
    folder_id: Optional[str] = None
    permission_confirmed: bool = False
    board_roi_override: Optional[Dict[str, float]] = None


class ChunkedUploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    file_size_bytes: int = Field(gt=0)
    total_chunks: int = Field(ge=1, le=5000)
    content_type: Optional[str] = "video/mp4"
    permission_confirmed: bool = False


class ProcessLectureRequest(BaseModel):
    extraction_mode: Optional[ExtractionModeType] = None
    language: Optional[str] = None
    quality_profile: Optional[QualityProfileType] = None
    pdf_template: Optional[PdfTemplateType] = None
    hybrid_snapshots: bool = False
    translate_to: Optional[str] = None
    board_roi_override: Optional[Dict[str, float]] = None
    max_cost_ceiling_inr: Optional[float] = Field(default=None, ge=0.0, le=500.0)


class ExtractedBlockUpdate(BaseModel):
    id: Optional[str] = None
    block_id: str
    block_type: str
    original_text: str
    latex: Optional[str] = None
    language: str = "en"
    reading_order: int = 0
    verified_by_user: bool = False


class PatchDocumentRequest(BaseModel):
    title: Optional[str] = None
    content_markdown: Optional[str] = None
    content_html: Optional[str] = None
    blocks: Optional[List[ExtractedBlockUpdate]] = None
    change_summary: str = "Manual user edit"


class VerifyDocumentRequest(BaseModel):
    block_ids: Optional[List[str]] = None
    run_sympy_check: bool = True


class ReextractRegionRequest(BaseModel):
    block_id: str
    frame_id: Optional[str] = None
    bounding_box: Optional[Dict[str, float]] = None


class ExportDocumentRequest(BaseModel):
    export_format: ExportFormatType = "pdf"
    template_name: PdfTemplateType = "academic_notes"
    page_size: PdfPageSizeType = "A4_PORTRAIT"
    hybrid_snapshots: bool = False
    include_source_timestamps: bool = True
    include_toc: bool = True


class CreateOrderRequest(BaseModel):
    plan_slug: Optional[str] = None
    document_id: Optional[str] = None


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: Optional[str] = None
    subject: Optional[str] = None


class CreateFolderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    project_id: Optional[str] = None
    color: str = "#059669"


class SupportTicketRequest(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5)
    category: str = "general"
    priority: Literal["low", "normal", "high", "urgent"] = "normal"


class AdminPlanUpdateRequest(BaseModel):
    name: Optional[str] = None
    price_inr: Optional[float] = Field(default=None, ge=0.0)
    credits_included: Optional[float] = Field(default=None, ge=0.0)
    is_active: Optional[bool] = None
    is_featured: Optional[bool] = None


class GrantTestCreditsRequest(BaseModel):
    amount: float = Field(default=200_000_000.0, gt=0.0, le=1_000_000_000.0)

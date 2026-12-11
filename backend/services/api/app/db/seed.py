from __future__ import annotations

import uuid
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.db.models import CreditTransaction, FeatureFlag, Plan, User


DEFAULT_PLANS = [
    {
        "slug": "free",
        "name": "Free Starter",
        "description": "Try BoardVerse AI visual extraction with 2,000 Lakh (200,000,000) testing processing credits.",
        "billing_type": "free",
        "price_inr": 0.0,
        "credits_included": 200_000_000.0,
        "duration_days": 30,
        "max_video_minutes": 600,
        "features_json": [
            "2,000 Lakh (200,000,000) testing credits",
            "Board Exact & Smart Notes modes",
            "Page 1 preview + full export while credits remain",
            "KaTeX mathematical notation rendering",
        ],
        "is_active": True,
        "is_featured": False,
    },
    {
        "slug": "single_pdf",
        "name": "Single PDF Unlock",
        "description": "Pay once to unlock and export a specific generated lecture PDF without a subscription.",
        "billing_type": "single_pdf",
        "price_inr": 15.0,
        "credits_included": 10.0,
        "duration_days": 365,
        "max_video_minutes": 180,
        "features_json": [
            "Unlock any single locked lecture document",
            "All PDF layouts (Academic, Math, Two-Column, Hybrid)",
            "DOCX, Markdown, Plain Text & JSON exports",
            "No recurring charges",
        ],
        "is_active": True,
        "is_featured": False,
    },
    {
        "slug": "student",
        "name": "Student Monthly",
        "description": "Built for JEE, NEET, UPSC, and university students studying daily video lectures.",
        "billing_type": "monthly",
        "price_inr": 99.0,
        "credits_included": 150.0,
        "duration_days": 30,
        "max_video_minutes": 180,
        "features_json": [
            "150 processing credits / month",
            "Up to 3-hour multi-chunk lectures",
            "Hindi + Devanagari + English + Hinglish OCR",
            "Split-screen verification & TipTap notes editor",
        ],
        "is_active": True,
        "is_featured": False,
    },
    {
        "slug": "pro",
        "name": "Pro Scholar",
        "description": "High-capacity monthly plan with priority vision processing and hybrid board snapshots.",
        "billing_type": "monthly",
        "price_inr": 249.0,
        "credits_included": 500.0,
        "duration_days": 30,
        "max_video_minutes": 360,
        "features_json": [
            "500 processing credits / month",
            "All 4 modes including Complete Lecture & Snapshots",
            "SymPy mathematical consistency warnings",
            "Selective region re-extraction & version history",
        ],
        "is_active": True,
        "is_featured": True,
    },
    {
        "slug": "institute",
        "name": "Institute & Coaching",
        "description": "Bulk lecture processing, shared subject folders, and team seats for educators and coaching institutes.",
        "billing_type": "team",
        "price_inr": 1499.0,
        "credits_included": 4000.0,
        "duration_days": 30,
        "max_video_minutes": 600,
        "features_json": [
            "4,000 shared institute credits / month",
            "Multi-seat team collaboration & shared libraries",
            "Bulk playlist & classroom recording queues",
            "Priority support & audit trails",
        ],
        "is_active": True,
        "is_featured": False,
    },
]

DEFAULT_FLAGS = [
    ("enable_youtube_metadata", True, "Allow official YouTube Data API metadata resolution"),
    ("enable_sympy_verification", True, "Run optional non-destructive SymPy algebra checks"),
    ("enable_svg_diagrams", True, "Generate SVG reconstructions alongside original board crops"),
    ("enable_whisper_mode_c", True, "Enable optional speech recognition for Complete Lecture mode"),
    ("enable_playwright_pdf", True, "Prefer Playwright Chromium HTML+KaTeX PDF rendering"),
]


def seed_defaults(db: Session) -> None:
    settings = get_settings()
    target_credits = float(settings.DEFAULT_STARTER_CREDITS)

    for item in DEFAULT_PLANS:
        existing = db.query(Plan).filter(Plan.slug == item["slug"]).first()
        if not existing:
            plan_data = dict(item)
            if plan_data["slug"] == "free":
                plan_data["credits_included"] = target_credits
            db.add(Plan(id=str(uuid.uuid4()), **plan_data))
        elif existing.slug == "free" and existing.credits_included < target_credits:
            existing.credits_included = target_credits
            existing.max_video_minutes = max(existing.max_video_minutes or 0, 600)
            existing.description = item["description"]
            existing.features_json = item["features_json"]

    for key, enabled, desc in DEFAULT_FLAGS:
        existing_flag = db.query(FeatureFlag).filter(FeatureFlag.key == key).first()
        if not existing_flag:
            db.add(FeatureFlag(id=str(uuid.uuid4()), key=key, enabled=enabled, description=desc))

    if settings.ALLOW_TEST_BILLING_SIMULATION or settings.APP_ENV != "production":
        low_users = db.query(User).filter(User.credit_balance < target_credits).all()
        for user in low_users:
            boost_key = f"testing_boost:{int(target_credits)}:{user.id}"
            if db.query(CreditTransaction).filter(CreditTransaction.idempotency_key == boost_key).first():
                continue
            delta = round(target_credits - float(user.credit_balance or 0.0), 2)
            if delta <= 0:
                continue
            user.credit_balance = round(target_credits, 2)
            db.add(
                CreditTransaction(
                    user_id=user.id,
                    delta=delta,
                    balance_after=user.credit_balance,
                    reason="Testing credit boost (2,000 Lakh credits)",
                    idempotency_key=boost_key,
                )
            )

    db.commit()

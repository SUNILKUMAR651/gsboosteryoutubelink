from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from services.api.app.db.models import (
    CreditTransaction,
    UsageRecord,
    User,
    UserProfile,
)
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user, rate_limit, record_audit_log
from services.api.app.schemas import (
    FirebaseAuthRequest,
    GoogleAuthRequest,
    GrantTestCreditsRequest,
    LoginRequest,
    OtpRequest,
    OtpVerifyRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
users_router = APIRouter(prefix="/users", tags=["Users"])

# Ephemeral store for OTP & reset tokens (in production, store hashed in Redis)
_OTP_STORE: Dict[str, tuple[str, float]] = {}
_RESET_STORE: Dict[str, tuple[str, float]] = {}


def _serialize_user(user: User) -> dict:
    profile = user.profile
    return {
        "id": user.id,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "auth_provider": user.auth_provider,
        "email_verified": user.email_verified,
        "credit_balance": round(user.credit_balance, 2),
        "profile": {
            "full_name": profile.full_name if profile else "BoardVerse Learner",
            "avatar_url": profile.avatar_url if profile else None,
            "preferred_language": profile.preferred_language if profile else "auto",
            "default_mode": profile.default_mode if profile else "board_exact",
            "default_pdf_template": profile.default_pdf_template if profile else "academic_notes",
            "theme_preference": profile.theme_preference if profile else "system",
            "institution_name": profile.institution_name if profile else None,
        },
    }


def _create_user_with_starter_credits(
    db: Session,
    *,
    email: str | None = None,
    phone: str | None = None,
    password_hash: str | None = None,
    full_name: str = "BoardVerse Learner",
    auth_provider: str = "email",
    google_sub: str | None = None,
    firebase_uid: str | None = None,
    email_verified: bool = False,
    preferred_language: str = "auto",
) -> User:
    starter_credits = float(get_settings().DEFAULT_STARTER_CREDITS)
    user = User(
        email=email,
        phone=phone,
        password_hash=password_hash,
        role="free_user",
        auth_provider=auth_provider,
        google_sub=google_sub,
        firebase_uid=firebase_uid,
        email_verified=email_verified,
        credit_balance=starter_credits,
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()

    profile = UserProfile(
        user_id=user.id,
        full_name=full_name,
        preferred_language=preferred_language,
    )
    db.add(profile)

    ledger = CreditTransaction(
        user_id=user.id,
        delta=starter_credits,
        balance_after=starter_credits,
        reason="Testing starter credit allocation (2,000 Lakh credits)",
        idempotency_key=f"starter:{user.id}",
    )
    db.add(ledger)
    db.commit()
    db.refresh(user)
    return user


@router.post("/register", response_model=TokenResponse, dependencies=[Depends(rate_limit(20, 60))])
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    user = _create_user_with_starter_credits(
        db,
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        auth_provider="email",
        preferred_language=payload.preferred_language,
        email_verified=False,
    )
    record_audit_log(
        db,
        actor_id=user.id,
        action="user.register",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
        user=_serialize_user(user),
    )


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(rate_limit(30, 60))])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated.")

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    record_audit_log(
        db,
        actor_id=user.id,
        action="user.login",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
        user=_serialize_user(user),
    )


@router.post("/otp/request", dependencies=[Depends(rate_limit(10, 60))])
def request_otp(payload: OtpRequest):
    settings = get_settings()
    phone = payload.phone.strip()
    code = "123456" if (settings.ALLOW_DEV_OTP_CODE and settings.APP_ENV != "production") else f"{secrets.randbelow(900000) + 100000}"
    expires = datetime.now(timezone.utc).timestamp() + 300
    _OTP_STORE[phone] = (hashlib.sha256(code.encode()).hexdigest(), expires)
    response = {"sent": True, "phone": phone, "expires_in_seconds": 300}
    if settings.ALLOW_DEV_OTP_CODE and settings.APP_ENV != "production":
        response["dev_otp_hint"] = "Configured development OTP delivery enabled (use 123456)"
    return response


@router.post("/otp/verify", response_model=TokenResponse, dependencies=[Depends(rate_limit(15, 60))])
def verify_otp(payload: OtpVerifyRequest, request: Request, db: Session = Depends(get_db)):
    phone = payload.phone.strip()
    stored = _OTP_STORE.get(phone)
    now_ts = datetime.now(timezone.utc).timestamp()
    if not stored or stored[1] < now_ts:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="OTP expired or not requested.")
    if hashlib.sha256(payload.otp_code.strip().encode()).hexdigest() != stored[0]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid verification code.")
    _OTP_STORE.pop(phone, None)

    user = db.query(User).filter(User.phone == phone).first()
    if not user:
        user = _create_user_with_starter_credits(
            db,
            phone=phone,
            full_name=payload.full_name or f"Student {phone[-4:]}",
            auth_provider="phone_otp",
            email_verified=True,
        )
    else:
        user.last_login_at = datetime.now(timezone.utc)
        db.commit()

    record_audit_log(
        db,
        actor_id=user.id,
        action="user.login_otp",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
        user=_serialize_user(user),
    )


@router.post("/google", response_model=TokenResponse, dependencies=[Depends(rate_limit(20, 60))])
def google_sign_in(payload: GoogleAuthRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Sign-In is not configured on this server (missing GOOGLE_CLIENT_ID).",
        )

    try:
        resp = httpx.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"id_token": payload.id_token},
            timeout=10.0,
        )
        resp.raise_for_status()
        info = resp.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Failed to verify Google ID token.") from exc

    if info.get("aud") != settings.GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google token audience mismatch.")

    sub = info.get("sub")
    email = (info.get("email") or "").lower() or None
    user = db.query(User).filter((User.google_sub == sub) | (User.email == email)).first()
    if not user:
        user = _create_user_with_starter_credits(
            db,
            email=email,
            full_name=info.get("name") or "Google User",
            auth_provider="google",
            google_sub=sub,
            email_verified=bool(info.get("email_verified")),
        )
    else:
        user.google_sub = user.google_sub or sub
        user.last_login_at = datetime.now(timezone.utc)
        db.commit()

    record_audit_log(
        db,
        actor_id=user.id,
        action="user.login_google",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
        user=_serialize_user(user),
    )


@router.post("/firebase", response_model=TokenResponse)
def firebase_sign_in(payload: FirebaseAuthRequest):
    settings = get_settings()
    if not settings.FIREBASE_PROJECT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase Auth is not configured (missing FIREBASE_PROJECT_ID). Configure Firebase credentials or use Email/OTP login.",
        )
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Configure FIREBASE_CREDENTIALS_PATH service account JSON for Firebase Admin verification.",
    )


@router.post("/refresh")
def refresh_token(refresh_token: str, db: Session = Depends(get_db)):
    try:
        payload = decode_token(refresh_token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
    user = db.query(User).filter(User.id == payload.get("sub"), User.is_active == True).first()  # noqa: E712
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")
    return {
        "access_token": create_access_token(user.id, user.role),
        "token_type": "bearer",
    }


@router.post("/verify-email")
def verify_email(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.email_verified = True
    db.commit()
    return {"email_verified": True}


@router.post("/password-reset/request")
def password_reset_request(email: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == email.lower().strip()).first()
    if user:
        token = secrets.token_urlsafe(24)
        _RESET_STORE[token] = (user.id, datetime.now(timezone.utc).timestamp() + 900)
    return {"message": "If an account exists for that email, a password reset link has been prepared."}


@router.post("/password-reset/confirm")
def password_reset_confirm(token: str, new_password: str, db: Session = Depends(get_db)):
    entry = _RESET_STORE.pop(token, None)
    if not entry or entry[1] < datetime.now(timezone.utc).timestamp():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token.")
    if len(new_password) < 8:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must be at least 8 characters.")
    user = db.query(User).filter(User.id == entry[0]).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.password_hash = hash_password(new_password)
    db.commit()
    return {"reset": True}


@users_router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return _serialize_user(current_user)


@users_router.patch("/me/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = current_user.profile
    if not profile:
        profile = UserProfile(user_id=current_user.id)
        db.add(profile)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    db.commit()
    db.refresh(current_user)
    return _serialize_user(current_user)


@users_router.get("/me/usage")
def get_my_usage(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    records = (
        db.query(UsageRecord)
        .filter(UsageRecord.user_id == current_user.id)
        .order_by(UsageRecord.created_at.desc())
        .limit(50)
        .all()
    )
    txns = (
        db.query(CreditTransaction)
        .filter(CreditTransaction.user_id == current_user.id)
        .order_by(CreditTransaction.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "credit_balance": round(current_user.credit_balance, 2),
        "totals": {
            "video_minutes": round(sum(r.video_minutes for r in records), 2),
            "frames_processed": sum(r.frames_processed for r in records),
            "ocr_calls": sum(r.ocr_calls for r in records),
            "vlm_calls": sum(r.vlm_calls for r in records),
            "tokens_used": sum(r.tokens_used for r in records),
            "estimated_cost_inr": round(sum(r.estimated_cost_inr for r in records), 2),
        },
        "usage_records": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "video_minutes": r.video_minutes,
                "frames_processed": r.frames_processed,
                "ocr_calls": r.ocr_calls,
                "vlm_calls": r.vlm_calls,
                "tokens_used": r.tokens_used,
                "estimated_cost_inr": r.estimated_cost_inr,
                "created_at": r.created_at.isoformat(),
            }
            for r in records
        ],
        "credit_transactions": [
            {
                "id": t.id,
                "delta": t.delta,
                "balance_after": t.balance_after,
                "reason": t.reason,
                "reference_id": t.reference_id,
                "created_at": t.created_at.isoformat(),
            }
            for t in txns
        ],
    }


@users_router.post("/me/test-credits")
def grant_my_test_credits(
    request: Request,
    payload: Optional[GrantTestCreditsRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if not settings.ALLOW_TEST_BILLING_SIMULATION and settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-serve testing credit grants are disabled in production mode.",
        )

    grant_amount = round(float(payload.amount if payload else settings.DEFAULT_STARTER_CREDITS), 2)
    current_user.credit_balance = round(float(current_user.credit_balance or 0.0) + grant_amount, 2)
    db.add(
        CreditTransaction(
            user_id=current_user.id,
            delta=grant_amount,
            balance_after=current_user.credit_balance,
            reason="Self-serve testing credit grant (2,000 Lakh)",
            idempotency_key=f"test_credit_grant:{current_user.id}:{uuid.uuid4()}",
        )
    )
    record_audit_log(
        db,
        actor_id=current_user.id,
        action="user.grant_test_credits",
        resource_type="user",
        resource_id=current_user.id,
        ip_address=request.client.host if request.client else None,
        details={"granted": grant_amount, "balance_after": current_user.credit_balance},
    )
    db.commit()
    db.refresh(current_user)
    return {
        "granted": grant_amount,
        "credit_balance": round(current_user.credit_balance, 2),
        "user": _serialize_user(current_user),
    }


@users_router.delete("/me")
def delete_my_account(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.id
    record_audit_log(
        db,
        actor_id=user_id,
        action="user.delete_account",
        resource_type="user",
        resource_id=user_id,
        ip_address=request.client.host if request.client else None,
    )
    db.delete(current_user)
    db.commit()
    return {"deleted": True, "user_id": user_id}

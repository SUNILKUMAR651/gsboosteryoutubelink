from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from services.api.app.core.config import get_settings
from services.api.app.core.security import verify_razorpay_signature, verify_razorpay_webhook_signature
from services.api.app.db.models import (
    CreditTransaction,
    Document,
    Notification,
    Payment,
    Plan,
    Subscription,
    User,
)
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user, record_audit_log
from services.api.app.schemas import CreateOrderRequest, VerifyPaymentRequest

router = APIRouter(tags=["Billing & Plans"])


@router.get("/plans")
def list_plans(db: Session = Depends(get_db)):
    plans = db.query(Plan).filter(Plan.is_active == True).order_by(Plan.price_inr.asc()).all()  # noqa: E712
    return {
        "items": [
            {
                "id": p.id,
                "slug": p.slug,
                "name": p.name,
                "description": p.description,
                "billing_type": p.billing_type,
                "price_inr": p.price_inr,
                "credits_included": p.credits_included,
                "duration_days": p.duration_days,
                "max_video_minutes": p.max_video_minutes,
                "features": p.features_json,
                "is_featured": p.is_featured,
            }
            for p in plans
        ]
    }


def _fulfill_payment(
    db: Session,
    payment: Payment,
    *,
    provider_payment_id: str,
    webhook_event_id: Optional[str] = None,
) -> bool:
    """Idempotently capture payment, allocate credits/subscription, and unlock document if applicable."""
    if payment.status == "captured":
        return False

    if webhook_event_id:
        existing_evt = db.query(Payment).filter(Payment.webhook_event_id == webhook_event_id).first()
        if existing_evt:
            return False
        payment.webhook_event_id = webhook_event_id

    payment.status = "captured"
    payment.provider_payment_id = provider_payment_id
    payment.invoice_number = payment.invoice_number or f"BV-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{payment.id[:6].upper()}"

    user = db.query(User).filter(User.id == payment.user_id).first()
    plan = db.query(Plan).filter(Plan.id == payment.plan_id).first() if payment.plan_id else None

    if user and plan:
        idem_key = f"payment_credit:{payment.id}"
        existing_txn = db.query(CreditTransaction).filter(CreditTransaction.idempotency_key == idem_key).first()
        if not existing_txn and plan.credits_included > 0:
            user.credit_balance = round(user.credit_balance + plan.credits_included, 2)
            if user.role == "free_user" and plan.billing_type in {"monthly", "team"}:
                user.role = "paid_user"
            db.add(
                CreditTransaction(
                    user_id=user.id,
                    delta=plan.credits_included,
                    balance_after=user.credit_balance,
                    reason=f"Purchased {plan.name}",
                    reference_id=payment.id,
                    idempotency_key=idem_key,
                )
            )

        if plan.billing_type in {"monthly", "team"}:
            now = datetime.now(timezone.utc)
            db.add(
                Subscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    status="active",
                    starts_at=now,
                    expires_at=now + timedelta(days=plan.duration_days),
                    remaining_credits=plan.credits_included,
                )
            )

    if payment.document_id:
        doc = db.query(Document).filter(Document.id == payment.document_id, Document.owner_id == payment.user_id).first()
        if doc:
            doc.is_unlocked = True

    if user:
        db.add(
            Notification(
                user_id=user.id,
                title="Payment Confirmed",
                body=f"Invoice {payment.invoice_number} for ₹{payment.amount_inr:.2f} processed successfully.",
                category="billing",
            )
        )

    db.commit()
    return True


@router.post("/payments/orders")
def create_order(
    payload: CreateOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    plan: Optional[Plan] = None

    if payload.plan_slug:
        plan = db.query(Plan).filter(Plan.slug == payload.plan_slug, Plan.is_active == True).first()  # noqa: E712
    elif payload.document_id:
        plan = db.query(Plan).filter(Plan.slug == "single_pdf", Plan.is_active == True).first()  # noqa: E712

    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected pricing plan was not found.")
    if plan.price_inr <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Free plan does not require payment checkout.")

    if payload.document_id:
        doc = db.query(Document).filter(Document.id == payload.document_id, Document.owner_id == current_user.id).first()
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found.")

    amount_paise = int(round(plan.price_inr * 100))
    receipt = f"bv_{secrets.token_hex(6)}"
    checkout_mode = "razorpay_live" if settings.RAZORPAY_MODE == "live" else "razorpay_test"

    if settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET:
        try:
            resp = httpx.post(
                "https://api.razorpay.com/v1/orders",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                json={
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": receipt,
                    "notes": {
                        "user_id": current_user.id,
                        "plan_slug": plan.slug,
                        "document_id": payload.document_id or "",
                    },
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            rzp_order = resp.json()
            provider_order_id = rzp_order["id"]
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Razorpay order creation failed: {exc}") from exc
    else:
        if not settings.ALLOW_TEST_BILLING_SIMULATION or settings.APP_ENV == "production":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Razorpay credentials are not configured.",
            )
        checkout_mode = "test_simulation"
        provider_order_id = f"order_test_{secrets.token_hex(8)}"

    payment = Payment(
        user_id=current_user.id,
        plan_id=plan.id,
        document_id=payload.document_id,
        provider="razorpay",
        provider_order_id=provider_order_id,
        amount_inr=plan.price_inr,
        currency="INR",
        status="created",
        metadata_json={"receipt": receipt, "mode": checkout_mode},
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    record_audit_log(
        db,
        actor_id=current_user.id,
        action="payment.order_created",
        resource_type="payment",
        resource_id=payment.id,
        ip_address=request.client.host if request.client else None,
        details={"plan_slug": plan.slug, "amount_inr": plan.price_inr, "mode": checkout_mode},
    )

    return {
        "payment_id": payment.id,
        "provider_order_id": provider_order_id,
        "amount_paise": amount_paise,
        "amount_inr": plan.price_inr,
        "currency": "INR",
        "key_id": settings.RAZORPAY_KEY_ID or "rzp_test_local_simulation",
        "mode": checkout_mode,
        "plan": {"slug": plan.slug, "name": plan.name, "credits_included": plan.credits_included},
    }


@router.post("/payments/verify")
def verify_payment(
    payload: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    payment = (
        db.query(Payment)
        .filter(Payment.provider_order_id == payload.razorpay_order_id, Payment.user_id == current_user.id)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    secret = settings.RAZORPAY_KEY_SECRET
    if not secret:
        if not settings.ALLOW_TEST_BILLING_SIMULATION or settings.APP_ENV == "production":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Razorpay secret missing.")
        secret = "test_simulation_secret"

    if not verify_razorpay_signature(payload.razorpay_order_id, payload.razorpay_payment_id, payload.razorpay_signature, secret):
        payment.status = "failed"
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Razorpay payment signature.")

    fulfilled = _fulfill_payment(db, payment, provider_payment_id=payload.razorpay_payment_id)
    return {
        "verified": True,
        "already_processed": not fulfilled,
        "invoice_number": payment.invoice_number,
        "credit_balance": round(current_user.credit_balance, 2),
    }


@router.post("/payments/webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None),
    x_razorpay_event_id: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    body = await request.body()
    webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET or ("test_webhook_secret" if settings.ALLOW_TEST_BILLING_SIMULATION else "")
    if not webhook_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook secret not configured.")
    if not x_razorpay_signature or not verify_razorpay_webhook_signature(body, x_razorpay_signature, webhook_secret):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook signature.")

    try:
        event_data = json.loads(body.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed webhook JSON.") from exc

    event_name = event_data.get("event", "")
    entity = event_data.get("payload", {}).get("payment", {}).get("entity", {})
    order_id = entity.get("order_id")
    payment_id = entity.get("id")
    event_id = x_razorpay_event_id or event_data.get("event_id") or f"{event_name}:{payment_id}"

    if not order_id or not payment_id:
        return {"received": True, "ignored": True}

    payment = db.query(Payment).filter(Payment.provider_order_id == order_id).first()
    if not payment:
        return {"received": True, "unknown_order": order_id}

    if event_name == "payment.captured":
        applied = _fulfill_payment(db, payment, provider_payment_id=payment_id, webhook_event_id=event_id)
        return {"received": True, "applied": applied, "idempotent_duplicate": not applied}
    if event_name == "payment.failed":
        if payment.status != "captured":
            payment.status = "failed"
            db.commit()
        return {"received": True, "status": payment.status}
    if event_name == "refund.processed":
        payment.status = "refunded"
        db.commit()
        return {"received": True, "status": "refunded"}

    return {"received": True, "event": event_name}


@router.get("/payments/history")
def payment_history(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(Payment).filter(Payment.user_id == current_user.id).order_by(Payment.created_at.desc()).all()
    return {
        "items": [
            {
                "id": p.id,
                "provider_order_id": p.provider_order_id,
                "provider_payment_id": p.provider_payment_id,
                "amount_inr": p.amount_inr,
                "currency": p.currency,
                "status": p.status,
                "invoice_number": p.invoice_number,
                "document_id": p.document_id,
                "created_at": p.created_at.isoformat(),
            }
            for p in items
        ]
    }

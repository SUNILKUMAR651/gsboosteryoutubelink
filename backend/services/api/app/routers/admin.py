from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from services.api.app.db.models import (
    AiProviderRequest,
    AuditLog,
    CreditTransaction,
    FeatureFlag,
    Payment,
    PdfExport,
    Plan,
    ProcessingJob,
    Subscription,
    SupportTicket,
    UsageRecord,
    User,
)
from services.api.app.db.session import get_db
from services.api.app.dependencies import record_audit_log, require_roles
from services.api.app.schemas import AdminPlanUpdateRequest
from services.worker.pipeline import dispatch_lecture_job

router = APIRouter(prefix="/admin", tags=["Admin Console"])

ADMIN_ROLES = ("admin", "super_admin")


@router.get("/overview")
def admin_overview(
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    total_users = db.query(func.count(User.id)).scalar() or 0
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0  # noqa: E712
    paid_users = db.query(func.count(User.id)).filter(User.role.in_(["paid_user", "institute_member"])).scalar() or 0
    total_jobs = db.query(func.count(ProcessingJob.id)).scalar() or 0
    completed_jobs = db.query(func.count(ProcessingJob.id)).filter(ProcessingJob.status == "completed").scalar() or 0
    failed_jobs = db.query(func.count(ProcessingJob.id)).filter(ProcessingJob.status == "failed").scalar() or 0
    pdf_count = db.query(func.count(PdfExport.id)).filter(PdfExport.export_format == "pdf").scalar() or 0

    revenue_inr = db.query(func.coalesce(func.sum(Payment.amount_inr), 0.0)).filter(Payment.status == "captured").scalar() or 0.0
    api_expense_inr = db.query(func.coalesce(func.sum(AiProviderRequest.cost_inr), 0.0)).scalar() or 0.0
    gpu_seconds = db.query(func.coalesce(func.sum(UsageRecord.gpu_seconds), 0.0)).scalar() or 0.0
    storage_bytes = db.query(func.coalesce(func.sum(UsageRecord.storage_bytes), 0)).scalar() or 0
    credits_consumed = abs(
        db.query(func.coalesce(func.sum(CreditTransaction.delta), 0.0)).filter(CreditTransaction.delta < 0).scalar() or 0.0
    )

    return {
        "total_users": total_users,
        "active_users": active_users,
        "paid_users": paid_users,
        "total_jobs": total_jobs,
        "successful_jobs": completed_jobs,
        "failed_jobs": failed_jobs,
        "pdf_exports": pdf_count,
        "revenue_inr": round(float(revenue_inr), 2),
        "api_expenses_inr": round(float(api_expense_inr), 4),
        "gpu_expenses_inr": round(float(gpu_seconds) * 0.02, 2),
        "storage_mb": round(float(storage_bytes) / (1024.0 * 1024.0), 2),
        "avg_processing_time_sec": round(float(gpu_seconds) / max(completed_jobs, 1), 2),
        "cost_per_lecture_inr": round(float(api_expense_inr) / max(completed_jobs, 1), 4),
        "credits_consumed": round(float(credits_consumed), 2),
    }


@router.get("/jobs")
def admin_list_jobs(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    jobs = db.query(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(100).all()
    return {
        "items": [
            {
                "id": j.id,
                "owner_id": j.owner_id,
                "status": j.status,
                "stage_label": j.stage_label,
                "progress_pct": j.progress_pct,
                "actual_cost_inr": j.actual_cost_inr,
                "error_summary": (j.error_message[:180] if j.error_message else None),
                "created_at": j.created_at.isoformat(),
            }
            for j in jobs
        ]
    }


@router.post("/jobs/{job_id}/retry")
def admin_retry_job(job_id: str, current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    job.status = "queued"
    job.cancel_requested = False
    job.error_message = None
    db.commit()
    task_id = dispatch_lecture_job(job.id)
    record_audit_log(db, actor_id=current_user.id, action="admin.retry_job", resource_type="processing_job", resource_id=job.id)
    return {"job_id": job.id, "task_id": task_id, "status": "queued"}


@router.get("/users")
def admin_list_users(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.created_at.desc()).limit(100).all()
    return {
        "items": [
            {
                "id": u.id,
                "email": u.email,
                "phone": u.phone,
                "role": u.role,
                "is_active": u.is_active,
                "credit_balance": u.credit_balance,
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ]
    }


@router.patch("/users/{user_id}/role")
def admin_update_user_role(
    user_id: str,
    role: str,
    is_active: bool = True,
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.role = role
    user.is_active = is_active
    db.commit()
    record_audit_log(db, actor_id=current_user.id, action="admin.update_role", resource_type="user", resource_id=user.id, details={"role": role, "is_active": is_active})
    return {"id": user.id, "role": user.role, "is_active": user.is_active}


@router.patch("/plans/{plan_id}")
def admin_update_plan(
    plan_id: str,
    payload: AdminPlanUpdateRequest,
    current_user: User = Depends(require_roles(*ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(plan, k, v)
    db.commit()
    record_audit_log(db, actor_id=current_user.id, action="admin.update_plan", resource_type="plan", resource_id=plan.id)
    return {"id": plan.id, "slug": plan.slug, "price_inr": plan.price_inr, "credits_included": plan.credits_included}


@router.get("/payments")
def admin_list_payments(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    items = db.query(Payment).order_by(Payment.created_at.desc()).limit(100).all()
    return {
        "items": [
            {
                "id": p.id,
                "user_id": p.user_id,
                "provider_order_id": p.provider_order_id,
                "amount_inr": p.amount_inr,
                "status": p.status,
                "invoice_number": p.invoice_number,
                "created_at": p.created_at.isoformat(),
            }
            for p in items
        ]
    }


@router.get("/subscriptions")
def admin_list_subscriptions(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    items = db.query(Subscription).order_by(Subscription.created_at.desc()).limit(100).all()
    return {
        "items": [
            {
                "id": s.id,
                "user_id": s.user_id,
                "plan_id": s.plan_id,
                "status": s.status,
                "expires_at": s.expires_at.isoformat(),
            }
            for s in items
        ]
    }


@router.get("/tickets")
def admin_list_tickets(current_user: User = Depends(require_roles("support_agent", *ADMIN_ROLES)), db: Session = Depends(get_db)):
    items = db.query(SupportTicket).order_by(SupportTicket.created_at.desc()).limit(100).all()
    return {
        "items": [
            {
                "id": t.id,
                "user_id": t.user_id,
                "subject": t.subject,
                "status": t.status,
                "priority": t.priority,
                "admin_reply": t.admin_reply,
                "created_at": t.created_at.isoformat(),
            }
            for t in items
        ]
    }


@router.patch("/tickets/{ticket_id}")
def admin_reply_ticket(
    ticket_id: str,
    status_val: str = "resolved",
    admin_reply: str = "",
    current_user: User = Depends(require_roles("support_agent", *ADMIN_ROLES)),
    db: Session = Depends(get_db),
):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    ticket.status = status_val
    ticket.admin_reply = admin_reply
    db.commit()
    return {"id": ticket.id, "status": ticket.status}


@router.get("/flags")
def admin_list_flags(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    flags = db.query(FeatureFlag).order_by(FeatureFlag.key.asc()).all()
    return {"items": [{"key": f.key, "enabled": f.enabled, "description": f.description} for f in flags]}


@router.patch("/flags/{key}")
def admin_toggle_flag(key: str, enabled: bool, current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    flag = db.query(FeatureFlag).filter(FeatureFlag.key == key).first()
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature flag not found.")
    flag.enabled = enabled
    db.commit()
    record_audit_log(db, actor_id=current_user.id, action="admin.toggle_flag", resource_type="feature_flag", resource_id=flag.key, details={"enabled": enabled})
    return {"key": flag.key, "enabled": flag.enabled}


@router.get("/audit-logs")
def admin_audit_logs(current_user: User = Depends(require_roles(*ADMIN_ROLES)), db: Session = Depends(get_db)):
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(150).all()
    return {
        "items": [
            {
                "id": l.id,
                "actor_id": l.actor_id,
                "action": l.action,
                "resource_type": l.resource_type,
                "resource_id": l.resource_id,
                "details": l.details_json,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ]
    }

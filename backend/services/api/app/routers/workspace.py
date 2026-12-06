from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from services.api.app.db.models import Folder, Notification, Project, SupportTicket, User
from services.api.app.db.session import get_db
from services.api.app.dependencies import get_current_user
from services.api.app.schemas import CreateFolderRequest, CreateProjectRequest, SupportTicketRequest

router = APIRouter(tags=["Workspace"])


@router.get("/projects")
def list_projects(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(Project).filter(Project.owner_id == current_user.id).order_by(Project.created_at.desc()).all()
    return {"items": [{"id": p.id, "name": p.name, "description": p.description, "subject": p.subject, "created_at": p.created_at.isoformat()} for p in items]}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: CreateProjectRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.query(Project).filter(Project.owner_id == current_user.id, Project.name == payload.name.strip()).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Project name already exists.")
    item = Project(
        owner_id=current_user.id,
        name=payload.name.strip(),
        description=payload.description,
        subject=payload.subject,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "name": item.name, "description": item.description, "subject": item.subject}


@router.get("/folders")
def list_folders(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(Folder).filter(Folder.owner_id == current_user.id).order_by(Folder.created_at.desc()).all()
    return {"items": [{"id": f.id, "name": f.name, "project_id": f.project_id, "color": f.color} for f in items]}


@router.post("/folders", status_code=status.HTTP_201_CREATED)
def create_folder(payload: CreateFolderRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = Folder(
        owner_id=current_user.id,
        name=payload.name.strip(),
        project_id=payload.project_id,
        color=payload.color,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "name": item.name, "project_id": item.project_id, "color": item.color}


@router.get("/notifications")
def list_notifications(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(Notification).filter(Notification.user_id == current_user.id).order_by(Notification.created_at.desc()).limit(30).all()
    return {"items": [{"id": n.id, "title": n.title, "body": n.body, "category": n.category, "is_read": n.is_read, "link_url": n.link_url, "created_at": n.created_at.isoformat()} for n in items]}


@router.post("/support/tickets", status_code=status.HTTP_201_CREATED)
def create_support_ticket(payload: SupportTicketRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ticket = SupportTicket(
        user_id=current_user.id,
        subject=payload.subject.strip(),
        description=payload.description.strip(),
        category=payload.category,
        priority=payload.priority,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return {"id": ticket.id, "status": ticket.status, "subject": ticket.subject, "created_at": ticket.created_at.isoformat()}


@router.get("/support/tickets")
def list_my_tickets(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    items = db.query(SupportTicket).filter(SupportTicket.user_id == current_user.id).order_by(SupportTicket.created_at.desc()).all()
    return {"items": [{"id": t.id, "subject": t.subject, "status": t.status, "priority": t.priority, "admin_reply": t.admin_reply, "created_at": t.created_at.isoformat()} for t in items]}

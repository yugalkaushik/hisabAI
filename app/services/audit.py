"""Audit log: every AI suggestion and every confirmation (rule R19, FREE-AI oversight)."""

from typing import Any

from sqlmodel import Session

from app.models import Actor, AuditEvent


def log(session: Session, merchant_id: int, actor: Actor, action: str, **details: Any) -> AuditEvent:
    event = AuditEvent(merchant_id=merchant_id, actor=actor, action=action, details=details)
    session.add(event)
    return event

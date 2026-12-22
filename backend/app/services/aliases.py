import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import SessionAlias, User, UserRole, UserSession

HEX8_RE = re.compile(r"^[0-9a-f]{8}$")


def route_hex_for_role(role: UserRole) -> str:
    if role == UserRole.admin:
        return settings.ADMIN_ROUTE_HEX
    if role == UserRole.guide:
        return settings.GUIDE_ROUTE_HEX
    return settings.STUDENT_ROUTE_HEX


def route_prefix_for_session(role: UserRole, user_ref: str) -> str:
    return f"/api/{route_hex_for_role(role)}/{user_ref}"


def _generate_unique_alias(db: Session, session_id: uuid.UUID) -> str:
    for _ in range(25):
        candidate = secrets.token_hex(4)  # 8 lowercase hex chars
        exists = (
            db.query(SessionAlias.id)
            .filter(SessionAlias.session_id == session_id, SessionAlias.alias == candidate)
            .first()
        )
        if not exists:
            return candidate
    raise RuntimeError("Unable to generate unique 8-hex session alias")


def create_user_session(db: Session, user: User) -> UserSession:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    user_ref = secrets.token_hex(4)
    session = UserSession(
        user_id=user.id,
        user_ref=user_ref,
        expires_at=expires_at,
    )
    db.add(session)
    db.flush()
    db.add(
        SessionAlias(
            session_id=session.id,
            entity_type="user",
            entity_id=user.id,
            alias=user_ref,
        )
    )
    db.flush()
    return session


def revoke_user_session(db: Session, session: UserSession) -> None:
    session.revoked_at = datetime.now(timezone.utc)
    db.query(SessionAlias).filter(SessionAlias.session_id == session.id).delete()
    db.flush()


def encode_ref(db: Session, session_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID | None) -> str | None:
    if entity_id is None:
        return None
    existing = (
        db.query(SessionAlias)
        .filter(
            SessionAlias.session_id == session_id,
            SessionAlias.entity_type == entity_type,
            SessionAlias.entity_id == entity_id,
        )
        .first()
    )
    if existing:
        return existing.alias

    alias = _generate_unique_alias(db, session_id)
    db.add(
        SessionAlias(
            session_id=session_id,
            entity_type=entity_type,
            entity_id=entity_id,
            alias=alias,
        )
    )
    db.flush()
    return alias


def decode_ref(db: Session, session_id: uuid.UUID, entity_type: str, alias: str) -> uuid.UUID:
    normalized = (alias or "").strip().lower()
    if not HEX8_RE.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invalid {entity_type} reference",
        )
    row = (
        db.query(SessionAlias)
        .filter(
            SessionAlias.session_id == session_id,
            SessionAlias.entity_type == entity_type,
            SessionAlias.alias == normalized,
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{entity_type.capitalize()} reference not found in active session",
        )
    return row.entity_id

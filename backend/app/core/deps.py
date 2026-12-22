import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Path, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.database import get_db
from app.models import User, UserRole, UserSession, UserStatus

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    user: User
    session: UserSession
    db: Session


def _build_auth_dependency(
    *,
    required_role: UserRole | None = None,
    allow_password_reset_only: bool = False,
):
    def _dependency(
        user_ref: str = Path(..., min_length=8, max_length=8),
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
        db: Session = Depends(get_db),
    ) -> AuthContext:
        if not credentials or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token required",
            )

        try:
            payload = decode_access_token(credentials.credentials)
            user_id = uuid.UUID(str(payload["sub"]))
            session_id = uuid.UUID(str(payload["sid"]))
            token_role = str(payload["role"])
            token_ref = str(payload["uref"])
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session token",
            )

        session = (
            db.query(UserSession)
            .filter(UserSession.id == session_id, UserSession.user_id == user_id)
            .first()
        )
        now = datetime.now(timezone.utc)
        if not session or session.revoked_at is not None or session.expires_at <= now:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired or revoked",
            )

        if user_ref.lower() != session.user_ref.lower() or token_ref.lower() != session.user_ref.lower():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User reference does not match active session",
            )

        user = db.query(User).filter(User.id == user_id).first()
        if not user or user.status == UserStatus.suspended:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is unavailable or suspended",
            )

        if user.role.value != token_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Role mismatch on session token",
            )

        if required_role is not None and user.role != required_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Strict role violation: {required_role.value} access required",
            )

        if user.must_change_password and not allow_password_reset_only:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="PASSWORD_CHANGE_REQUIRED: Update temporary password before accessing workspace",
            )

        user.last_active_at = now
        db.commit()
        return AuthContext(user=user, session=session, db=db)

    return _dependency


require_authenticated_any = _build_auth_dependency(allow_password_reset_only=True)
require_admin = _build_auth_dependency(required_role=UserRole.admin)
require_guide = _build_auth_dependency(required_role=UserRole.guide)
require_student = _build_auth_dependency(required_role=UserRole.student)

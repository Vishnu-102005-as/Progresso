from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import AuthContext, require_authenticated_any
from app.core.security import create_access_token, hash_password, verify_password
from app.db.database import get_db
from app.models import (
    Group,
    GroupMembership,
    JoinMethod,
    User,
    UserRole,
    UserStatus,
)
from app.schemas.contracts import (
    AuthTokenResponse,
    ChangePasswordRequest,
    LoginRequest,
    MessageResponse,
    SessionInfoResponse,
    StudentRegisterJoinRequest,
    VerifyJoinCodeRequest,
    VerifyJoinCodeResponse,
)
from app.services.aliases import (
    create_user_session,
    revoke_user_session,
    route_prefix_for_session,
)
from app.services.domain import compute_guide_profile_completion, record_audit

router = APIRouter(prefix=f"/api/{settings.AUTH_ROUTE_HEX}", tags=["auth"])


@router.post("/login", response_model=AuthTokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthTokenResponse:
    identifier = payload.email_or_id.strip()
    user = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.email) == identifier.lower(),
                func.lower(User.register_or_emp_id) == identifier.lower(),
            )
        )
        .first()
    )

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    if user.role != payload.role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This account does not belong to {payload.role.value} mode",
        )

    if user.status == UserStatus.suspended:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is suspended. Contact Admin.",
        )

    user.last_active_at = datetime.now(timezone.utc)
    session = create_user_session(db, user)
    token = create_access_token(
        subject=str(user.id),
        role=user.role.value,
        extra={"sid": str(session.id), "uref": session.user_ref},
    )
    db.commit()

    return AuthTokenResponse(
        access_token=token,
        role=user.role,
        route_prefix=route_prefix_for_session(user.role, session.user_ref),
        auth_prefix=f"/api/{settings.AUTH_ROUTE_HEX}/{session.user_ref}",
        user_ref=session.user_ref,
        full_name=user.full_name,
        email=user.email,
        must_change_password=user.must_change_password,
        status=user.status,
    )


@router.post("/verify-code", response_model=VerifyJoinCodeResponse)
def verify_join_code(payload: VerifyJoinCodeRequest, db: Session = Depends(get_db)) -> VerifyJoinCodeResponse:
    code = payload.join_code.strip().upper()
    group = db.query(Group).filter(Group.join_code == code).first()
    if not group or not group.join_code_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or inactive group join code",
        )

    return VerifyJoinCodeResponse(
        valid=True,
        join_code=group.join_code,
        group_label=group.label,
        guide_name=group.guide.full_name if group.guide else "Assigned Guide",
        department_code=group.department.code if group.department else None,
        project_title=group.project.title if group.project else None,
        student_count=len(group.memberships),
        max_students=group.max_students,
        teammates=[m.student.full_name for m in group.memberships if m.student],
    )


@router.post("/join", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def student_register_and_join(
    payload: StudentRegisterJoinRequest, db: Session = Depends(get_db)
) -> AuthTokenResponse:
    code = payload.join_code.strip().upper()
    group = db.query(Group).filter(Group.join_code == code).first()
    if not group or not group.join_code_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or inactive group join code",
        )

    if len(group.memberships) >= group.max_students:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This group has reached its maximum student capacity",
        )

    reg_no = payload.register_number.strip().upper()
    email = (payload.email or f"{reg_no.lower()}@student.college.edu").strip().lower()

    existing = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.email) == email,
                func.lower(User.register_or_emp_id) == reg_no.lower(),
            )
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email or register number already exists. Sign in to join another group.",
        )

    now = datetime.now(timezone.utc)
    student = User(
        role=UserRole.student,
        full_name=payload.full_name.strip(),
        email=email,
        register_or_emp_id=reg_no,
        department_id=group.department_id,
        password_hash=hash_password(payload.password),
        status=UserStatus.active,
        must_change_password=False,
        last_active_at=now,
    )
    db.add(student)
    db.flush()

    db.add(
        GroupMembership(
            group_id=group.id,
            student_id=student.id,
            project_role=payload.project_role or "Member",
            joined_via=JoinMethod.code,
        )
    )
    record_audit(
        db,
        actor=student,
        actor_role=UserRole.student,
        action="Registered and joined group via code",
        target_type="group",
        target_id=group.id,
        target_summary=f"{group.label} ({group.join_code})",
        metadata={"register_number": reg_no},
    )

    session = create_user_session(db, student)
    token = create_access_token(
        subject=str(student.id),
        role=student.role.value,
        extra={"sid": str(session.id), "uref": session.user_ref},
    )
    db.commit()

    return AuthTokenResponse(
        access_token=token,
        role=student.role,
        route_prefix=route_prefix_for_session(student.role, session.user_ref),
        auth_prefix=f"/api/{settings.AUTH_ROUTE_HEX}/{session.user_ref}",
        user_ref=session.user_ref,
        full_name=student.full_name,
        email=student.email,
        must_change_password=False,
        status=student.status,
    )


@router.post("/{user_ref}/password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    ctx: AuthContext = Depends(require_authenticated_any),
) -> MessageResponse:
    user = ctx.user
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from current password",
        )

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    if user.status == UserStatus.invited:
        user.status = UserStatus.active

    record_audit(
        ctx.db,
        actor=user,
        actor_role=user.role,
        action="Updated account password",
        target_type="user",
        target_id=user.id,
        target_summary=user.email,
    )
    ctx.db.commit()
    return MessageResponse(message="Password updated successfully")


@router.get("/{user_ref}/session", response_model=SessionInfoResponse)
def get_session_info(ctx: AuthContext = Depends(require_authenticated_any)) -> SessionInfoResponse:
    user = ctx.user
    profile_pct = None
    if user.role == UserRole.guide:
        profile_pct, _ = compute_guide_profile_completion(user, user.guide_profile)

    return SessionInfoResponse(
        user_ref=ctx.session.user_ref,
        role=user.role,
        route_prefix=route_prefix_for_session(user.role, ctx.session.user_ref),
        full_name=user.full_name,
        email=user.email,
        register_or_emp_id=user.register_or_emp_id,
        department_code=user.department.code if user.department else None,
        status=user.status,
        must_change_password=user.must_change_password,
        profile_completion_pct=profile_pct,
    )


@router.post("/{user_ref}/logout", response_model=MessageResponse)
def logout(ctx: AuthContext = Depends(require_authenticated_any)) -> MessageResponse:
    record_audit(
        ctx.db,
        actor=ctx.user,
        actor_role=ctx.user.role,
        action="Signed out and revoked session aliases",
        target_type="session",
        target_id=ctx.session.id,
        target_summary=ctx.user.email,
    )
    revoke_user_session(ctx.db, ctx.session)
    ctx.db.commit()
    return MessageResponse(message="Signed out and session aliases purged")

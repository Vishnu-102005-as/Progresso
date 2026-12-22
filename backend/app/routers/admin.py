from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import AuthContext, require_admin
from app.core.security import generate_temp_password, hash_password
from app.models import (
    AuditLog,
    Department,
    Group,
    GuideProfile,
    Project,
    User,
    UserRole,
    UserStatus,
)
from app.schemas.contracts import (
    AdminAnalyticsResponse,
    AdminGroupAllocationItem,
    AdminGuideDetailResponse,
    AdminGuideRow,
    AdminOverviewResponse,
    AuditLogItem,
    CreateDepartmentRequest,
    CreateGuideRequest,
    CreateGuideResponse,
    DepartmentProgressItem,
    MessageResponse,
    ReassignGroupRequest,
    ResetCredentialsResponse,
    UnassignedGroupAlert,
    UpdateGuideRequest,
)
from app.services.aliases import decode_ref, encode_ref
from app.services.domain import compute_guide_profile_completion, record_audit

router = APIRouter(prefix=f"/api/{settings.ADMIN_ROUTE_HEX}/{{user_ref}}", tags=["admin"])


def _build_department_progress(db: Session, session_id) -> list[DepartmentProgressItem]:
    departments = db.query(Department).order_by(Department.code.asc()).all()
    items: list[DepartmentProgressItem] = []
    for dept in departments:
        guides_count = (
            db.query(func.count(User.id))
            .filter(User.role == UserRole.guide, User.department_id == dept.id)
            .scalar()
            or 0
        )
        dept_groups = db.query(Group).filter(Group.department_id == dept.id).all()
        students_count = sum(len(g.memberships) for g in dept_groups)
        project_scores = [g.project.overall_completion_pct for g in dept_groups if g.project]
        avg_progress = round(sum(project_scores) / len(project_scores)) if project_scores else 0
        items.append(
            DepartmentProgressItem(
                dept_ref=encode_ref(db, session_id, "department", dept.id) or "",
                code=dept.code,
                name=dept.name,
                guides_count=guides_count,
                groups_count=len(dept_groups),
                students_count=students_count,
                avg_progress_pct=avg_progress,
            )
        )
    return items


def _serialize_admin_guide_row(db: Session, session_id, guide: User) -> AdminGuideRow:
    groups = guide.supervised_groups
    students_count = sum(len(g.memberships) for g in groups)
    scores = [g.project.overall_completion_pct for g in groups if g.project]
    avg_progress = round(sum(scores) / len(scores)) if scores else 0
    prof_pct, _ = compute_guide_profile_completion(guide, guide.guide_profile)
    return AdminGuideRow(
        guide_ref=encode_ref(db, session_id, "guide", guide.id) or "",
        full_name=guide.full_name,
        email=guide.email,
        employee_id=guide.register_or_emp_id,
        department_code=guide.department.code if guide.department else None,
        dept_ref=encode_ref(db, session_id, "department", guide.department_id) if guide.department_id else None,
        group_labels=[g.label for g in groups],
        groups_count=len(groups),
        students_count=students_count,
        avg_progress_pct=avg_progress,
        profile_completion_pct=prof_pct,
        status=guide.status,
        last_active_at=guide.last_active_at,
    )


def _resolve_department(db: Session, session_id, department_code: str | None, dept_ref: str | None) -> Department | None:
    if dept_ref:
        dept_id = decode_ref(db, session_id, "department", dept_ref)
        dept = db.query(Department).filter(Department.id == dept_id).first()
        if not dept:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
        return dept
    if department_code:
        code = department_code.strip().upper()
        dept = db.query(Department).filter(func.upper(Department.code) == code).first()
        if not dept:
            dept = Department(code=code, name=code)
            db.add(dept)
            db.flush()
        return dept
    return None


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(ctx: AuthContext = Depends(require_admin)) -> AdminOverviewResponse:
    db = ctx.db
    guides_count = db.query(func.count(User.id)).filter(User.role == UserRole.guide).scalar() or 0
    students_count = db.query(func.count(User.id)).filter(User.role == UserRole.student).scalar() or 0
    total_users = guides_count + students_count

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    active_this_week = (
        db.query(func.count(User.id))
        .filter(User.role.in_([UserRole.guide, UserRole.student]), User.last_active_at >= week_ago)
        .scalar()
        or 0
    )
    active_pct = round((active_this_week / total_users) * 100) if total_users > 0 else 0

    groups_count = db.query(func.count(Group.id)).scalar() or 0
    projects_count = db.query(func.count(Project.id)).scalar() or 0
    groups_without_project = max(0, groups_count - projects_count)

    dept_progress = _build_department_progress(db, ctx.session.id)
    db.commit()

    return AdminOverviewResponse(
        total_users=total_users,
        guides_count=guides_count,
        students_count=students_count,
        active_this_week=active_this_week,
        active_pct=active_pct,
        groups_count=groups_count,
        projects_count=projects_count,
        groups_without_project=groups_without_project,
        department_progress=dept_progress,
    )


@router.get("/departments", response_model=list[DepartmentProgressItem])
def list_departments(ctx: AuthContext = Depends(require_admin)) -> list[DepartmentProgressItem]:
    items = _build_department_progress(ctx.db, ctx.session.id)
    ctx.db.commit()
    return items


@router.post("/departments", response_model=DepartmentProgressItem, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: CreateDepartmentRequest, ctx: AuthContext = Depends(require_admin)
) -> DepartmentProgressItem:
    db = ctx.db
    code = payload.code.strip().upper()
    existing = db.query(Department).filter(func.upper(Department.code) == code).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Department {code} already exists")

    dept = Department(code=code, name=payload.name.strip())
    db.add(dept)
    db.flush()

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.admin,
        action="Created department",
        target_type="department",
        target_id=dept.id,
        target_summary=f"{dept.code} · {dept.name}",
    )
    dept_ref = encode_ref(db, ctx.session.id, "department", dept.id) or ""
    db.commit()
    return DepartmentProgressItem(
        dept_ref=dept_ref,
        code=dept.code,
        name=dept.name,
        guides_count=0,
        groups_count=0,
        students_count=0,
        avg_progress_pct=0,
    )


@router.get("/guides", response_model=list[AdminGuideRow])
def list_guides(
    search: str | None = Query(default=None),
    status_filter: UserStatus | None = Query(default=None, alias="status"),
    dept_ref: str | None = Query(default=None),
    ctx: AuthContext = Depends(require_admin),
) -> list[AdminGuideRow]:
    db = ctx.db
    q = db.query(User).filter(User.role == UserRole.guide)
    if status_filter is not None:
        q = q.filter(User.status == status_filter)
    if dept_ref:
        dept_id = decode_ref(db, ctx.session.id, "department", dept_ref)
        q = q.filter(User.department_id == dept_id)

    guides = q.order_by(User.created_at.desc()).all()
    rows = [_serialize_admin_guide_row(db, ctx.session.id, g) for g in guides]
    if search and search.strip():
        needle = search.strip().lower()
        rows = [
            r
            for r in rows
            if needle in r.full_name.lower()
            or needle in r.email.lower()
            or (r.department_code and needle in r.department_code.lower())
            or any(needle in gl.lower() for gl in r.group_labels)
        ]

    db.commit()
    return rows


@router.post("/guides", response_model=CreateGuideResponse, status_code=status.HTTP_201_CREATED)
def create_guide(payload: CreateGuideRequest, ctx: AuthContext = Depends(require_admin)) -> CreateGuideResponse:
    db = ctx.db
    email = payload.email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A user with this email already exists")

    emp_id = payload.employee_id.strip().upper() if payload.employee_id else None
    if emp_id and db.query(User).filter(func.upper(User.register_or_emp_id) == emp_id).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Employee ID already in use")

    dept = _resolve_department(db, ctx.session.id, payload.department_code, payload.dept_ref)
    temp_password = generate_temp_password()

    guide = User(
        role=UserRole.guide,
        full_name=payload.full_name.strip(),
        email=email,
        register_or_emp_id=emp_id,
        department_id=dept.id if dept else None,
        password_hash=hash_password(temp_password),
        status=UserStatus.invited,
        must_change_password=True,
        created_by=ctx.user.id,
    )
    db.add(guide)
    db.flush()

    db.add(GuideProfile(user_id=guide.id, max_groups=payload.max_groups))
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.admin,
        action="Provisioned guide account & generated temporary credentials",
        target_type="user",
        target_id=guide.id,
        target_summary=f"{guide.full_name} ({dept.code if dept else 'Unassigned'})",
    )
    guide_ref = encode_ref(db, ctx.session.id, "guide", guide.id) or ""
    db.commit()

    return CreateGuideResponse(
        guide_ref=guide_ref,
        full_name=guide.full_name,
        email=guide.email,
        employee_id=guide.register_or_emp_id,
        department_code=dept.code if dept else None,
        temporary_password=temp_password,
        status=guide.status,
        must_change_password=guide.must_change_password,
    )


@router.get("/guides/{guide_ref}", response_model=AdminGuideDetailResponse)
def get_guide_detail(guide_ref: str, ctx: AuthContext = Depends(require_admin)) -> AdminGuideDetailResponse:
    db = ctx.db
    guide_id = decode_ref(db, ctx.session.id, "guide", guide_ref)
    guide = db.query(User).filter(User.id == guide_id, User.role == UserRole.guide).first()
    if not guide:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guide not found")

    row = _serialize_admin_guide_row(db, ctx.session.id, guide)
    profile = guide.guide_profile
    allocations: list[AdminGroupAllocationItem] = []
    for grp in guide.supervised_groups:
        proj = grp.project
        allocations.append(
            AdminGroupAllocationItem(
                group_ref=encode_ref(db, ctx.session.id, "group", grp.id) or "",
                label=grp.label,
                join_code=grp.join_code,
                project_title=proj.title if proj else None,
                review_status=proj.review_status if proj else None,
                overall_completion_pct=proj.overall_completion_pct if proj else 0,
                due_date=proj.due_date if proj else None,
                students=[
                    {
                        "student_ref": encode_ref(db, ctx.session.id, "student", m.student_id),
                        "full_name": m.student.full_name if m.student else "",
                        "register_number": m.student.register_or_emp_id if m.student else None,
                    }
                    for m in grp.memberships
                ],
            )
        )

    db.commit()
    return AdminGuideDetailResponse(
        guide=row,
        designation=profile.designation if profile else None,
        research_area=profile.research_area if profile else None,
        office_hours=profile.office_hours if profile else None,
        max_groups=profile.max_groups if profile else 5,
        groups=allocations,
    )


@router.patch("/guides/{guide_ref}", response_model=AdminGuideRow)
def update_guide(
    guide_ref: str, payload: UpdateGuideRequest, ctx: AuthContext = Depends(require_admin)
) -> AdminGuideRow:
    db = ctx.db
    guide_id = decode_ref(db, ctx.session.id, "guide", guide_ref)
    guide = db.query(User).filter(User.id == guide_id, User.role == UserRole.guide).first()
    if not guide:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guide not found")

    if payload.status is not None:
        guide.status = payload.status
    if payload.department_code or payload.dept_ref:
        dept = _resolve_department(db, ctx.session.id, payload.department_code, payload.dept_ref)
        guide.department_id = dept.id if dept else None
    if payload.max_groups is not None:
        if not guide.guide_profile:
            db.add(GuideProfile(user_id=guide.id, max_groups=payload.max_groups))
        else:
            guide.guide_profile.max_groups = payload.max_groups

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.admin,
        action="Updated guide configuration",
        target_type="user",
        target_id=guide.id,
        target_summary=f"{guide.full_name} ({guide.status.value})",
    )
    row = _serialize_admin_guide_row(db, ctx.session.id, guide)
    db.commit()
    return row


@router.post("/guides/{guide_ref}/reset", response_model=ResetCredentialsResponse)
def reset_guide_credentials(
    guide_ref: str, ctx: AuthContext = Depends(require_admin)
) -> ResetCredentialsResponse:
    db = ctx.db
    guide_id = decode_ref(db, ctx.session.id, "guide", guide_ref)
    guide = db.query(User).filter(User.id == guide_id, User.role == UserRole.guide).first()
    if not guide:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guide not found")

    temp_password = generate_temp_password()
    guide.password_hash = hash_password(temp_password)
    guide.must_change_password = True

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.admin,
        action="Reset guide credentials",
        target_type="user",
        target_id=guide.id,
        target_summary=guide.email,
    )
    db.commit()
    return ResetCredentialsResponse(
        guide_ref=guide_ref,
        email=guide.email,
        temporary_password=temp_password,
        must_change_password=True,
    )


@router.patch("/groups/{group_ref}/reassign", response_model=MessageResponse)
def reassign_group(
    group_ref: str, payload: ReassignGroupRequest, ctx: AuthContext = Depends(require_admin)
) -> MessageResponse:
    db = ctx.db
    group_id = decode_ref(db, ctx.session.id, "group", group_ref)
    new_guide_id = decode_ref(db, ctx.session.id, "guide", payload.new_guide_ref)

    group = db.query(Group).filter(Group.id == group_id).first()
    if not group:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")

    new_guide = (
        db.query(User)
        .filter(User.id == new_guide_id, User.role == UserRole.guide, User.status != UserStatus.suspended)
        .first()
    )
    if not new_guide:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target guide not found or suspended")

    group.guide_id = new_guide.id
    if new_guide.department_id:
        group.department_id = new_guide.department_id

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.admin,
        action="Reassigned group to another guide",
        target_type="group",
        target_id=group.id,
        target_summary=f"{group.label} -> {new_guide.full_name}",
    )
    db.commit()
    return MessageResponse(message=f"Group {group.label} reassigned to {new_guide.full_name}")


@router.get("/analytics", response_model=AdminAnalyticsResponse)
def get_admin_analytics(ctx: AuthContext = Depends(require_admin)) -> AdminAnalyticsResponse:
    db = ctx.db
    users = db.query(User).filter(User.role.in_([UserRole.guide, UserRole.student])).all()
    now = datetime.now(timezone.utc)
    high = moderate = low = inactive = 0
    for u in users:
        if not u.last_active_at:
            inactive += 1
        else:
            days = (now - u.last_active_at).days
            if days <= 3:
                high += 1
            elif days <= 7:
                moderate += 1
            elif days <= 14:
                low += 1
            else:
                inactive += 1

    all_groups = db.query(Group).all()
    unassigned = [
        UnassignedGroupAlert(
            group_ref=encode_ref(db, ctx.session.id, "group", g.id) or "",
            label=g.label,
            guide_name=g.guide.full_name if g.guide else "Guide",
            department_code=g.department.code if g.department else None,
            students_count=len(g.memberships),
        )
        for g in all_groups
        if g.project is None
    ]

    dept_progress = _build_department_progress(db, ctx.session.id)
    db.commit()

    return AdminAnalyticsResponse(
        total_users=len(users),
        high_activity_users=high,
        moderate_activity_users=moderate,
        low_activity_users=low,
        inactive_users=inactive,
        department_progress=dept_progress,
        groups_without_project=unassigned,
    )


@router.get("/audit", response_model=list[AuditLogItem])
def get_audit_logs(
    role: UserRole | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_admin),
) -> list[AuditLogItem]:
    db = ctx.db
    q = db.query(AuditLog)
    if role is not None:
        q = q.filter(AuditLog.actor_role == role)
    logs = q.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit).all()

    actor_ids = {l.actor_id for l in logs if l.actor_id}
    actors = {u.id: u.full_name for u in db.query(User).filter(User.id.in_(actor_ids)).all()} if actor_ids else {}

    items = [
        AuditLogItem(
            log_ref=encode_ref(db, ctx.session.id, "audit", l.id) or "",
            actor_name=actors.get(l.actor_id, "System") if l.actor_id else "System",
            actor_role=l.actor_role,
            action=l.action,
            target_type=l.target_type,
            target_summary=l.target_summary,
            metadata=l.metadata_json or {},
            created_at=l.created_at,
        )
        for l in logs
    ]
    db.commit()
    return items

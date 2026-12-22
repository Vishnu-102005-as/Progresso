from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import AuthContext, require_guide
from app.core.security import generate_temp_password, hash_password
from app.models import (
    Department,
    FeedbackChecklistItem,
    Group,
    GroupMembership,
    GuideFeedback,
    GuideProfile,
    JoinMethod,
    ProgressLog,
    Project,
    ProjectPhase,
    ReviewStatus,
    User,
    UserRole,
    UserStatus,
)
from app.schemas.contracts import (
    AddStudentToGroupRequest,
    CreateFeedbackRequest,
    CreateGroupRequest,
    FeedbackItemOut,
    GuideDashboardResponse,
    GuideGroupDetailResponse,
    GuideGroupSummary,
    GuideProfileResponse,
    MessageResponse,
    ProgressLogItem,
    RosterStudentItem,
    RotateCodeRequest,
    UpdateGuideProfileRequest,
)
from app.services.aliases import decode_ref, encode_ref
from app.services.domain import ensure_unique_join_code, record_audit
from app.services.serializers import (
    serialize_feedback,
    serialize_guide_group_summary,
    serialize_guide_profile,
    serialize_log,
    serialize_phases,
)

router = APIRouter(prefix=f"/api/{settings.GUIDE_ROUTE_HEX}/{{user_ref}}", tags=["guide"])


def _get_owned_group(db: Session, ctx: AuthContext, group_ref: str) -> Group:
    group_id = decode_ref(db, ctx.session.id, "group", group_ref)
    group = db.query(Group).filter(Group.id == group_id, Group.guide_id == ctx.user.id).first()
    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found under your supervision",
        )
    return group


@router.get("/profile", response_model=GuideProfileResponse)
def get_guide_profile(ctx: AuthContext = Depends(require_guide)) -> GuideProfileResponse:
    res = serialize_guide_profile(ctx.db, ctx.session.id, ctx.user, ctx.user.guide_profile)
    ctx.db.commit()
    return res


@router.put("/profile", response_model=GuideProfileResponse)
def update_guide_profile(
    payload: UpdateGuideProfileRequest, ctx: AuthContext = Depends(require_guide)
) -> GuideProfileResponse:
    db = ctx.db
    user = ctx.user
    profile = user.guide_profile
    if not profile:
        profile = GuideProfile(user_id=user.id)
        db.add(profile)
        db.flush()

    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.department_code is not None:
        code = payload.department_code.strip().upper()
        dept = db.query(Department).filter(func.upper(Department.code) == code).first()
        if not dept:
            dept = Department(code=code, name=code)
            db.add(dept)
            db.flush()
        user.department_id = dept.id
    if payload.designation is not None:
        profile.designation = payload.designation.strip()
    if payload.research_area is not None:
        profile.research_area = payload.research_area.strip()
    if payload.office_hours is not None:
        profile.office_hours = payload.office_hours.strip()
    if payload.max_groups is not None:
        profile.max_groups = payload.max_groups
    if payload.inactivity_alert_days is not None:
        profile.inactivity_alert_days = payload.inactivity_alert_days

    record_audit(
        db,
        actor=user,
        actor_role=UserRole.guide,
        action="Updated guide profile",
        target_type="guide_profile",
        target_id=user.id,
        target_summary=user.full_name,
    )
    res = serialize_guide_profile(db, ctx.session.id, user, profile)
    db.commit()
    return res


@router.get("/dashboard", response_model=GuideDashboardResponse)
def get_guide_dashboard(ctx: AuthContext = Depends(require_guide)) -> GuideDashboardResponse:
    db = ctx.db
    profile = serialize_guide_profile(db, ctx.session.id, ctx.user, ctx.user.guide_profile)
    groups = (
        db.query(Group)
        .filter(Group.guide_id == ctx.user.id)
        .order_by(Group.created_at.asc())
        .all()
    )
    summaries = [serialize_guide_group_summary(db, ctx.session.id, g) for g in groups]
    attention = sorted(
        [
            s
            for s in summaries
            if s.overall_completion_pct < 50
            or s.review_status in (ReviewStatus.blocked, ReviewStatus.needs_revision, ReviewStatus.pending)
            or s.project_title is None
        ],
        key=lambda s: s.overall_completion_pct,
    )
    db.commit()
    return GuideDashboardResponse(
        profile=profile,
        groups=summaries,
        projects_needing_attention=attention,
    )


@router.get("/groups", response_model=list[GuideGroupSummary])
def list_guide_groups(ctx: AuthContext = Depends(require_guide)) -> list[GuideGroupSummary]:
    db = ctx.db
    groups = (
        db.query(Group)
        .filter(Group.guide_id == ctx.user.id)
        .order_by(Group.created_at.asc())
        .all()
    )
    res = [serialize_guide_group_summary(db, ctx.session.id, g) for g in groups]
    db.commit()
    return res


@router.post("/groups", response_model=GuideGroupSummary, status_code=status.HTTP_201_CREATED)
def create_group(payload: CreateGroupRequest, ctx: AuthContext = Depends(require_guide)) -> GuideGroupSummary:
    db = ctx.db
    max_allowed = ctx.user.guide_profile.max_groups if ctx.user.guide_profile else 5
    current_count = db.query(func.count(Group.id)).filter(Group.guide_id == ctx.user.id).scalar() or 0
    if current_count >= max_allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Maximum group limit ({max_allowed}) reached",
        )

    join_code = ensure_unique_join_code(db)
    group = Group(
        label=payload.label.strip().upper(),
        guide_id=ctx.user.id,
        department_id=ctx.user.department_id,
        join_code=join_code,
        join_code_active=True,
        max_students=payload.max_students,
        academic_term=payload.academic_term.strip(),
    )
    db.add(group)
    db.flush()

    if payload.initial_project_title and payload.initial_project_title.strip():
        project = Project(
            group_id=group.id,
            title=payload.initial_project_title.strip(),
            due_date=payload.due_date,
            review_status=ReviewStatus.pending,
            overall_completion_pct=0,
            created_by=ctx.user.id,
        )
        db.add(project)
        db.flush()
        for idx, (name, weight) in enumerate([("Design", 30), ("Development", 45), ("Testing", 25)]):
            db.add(
                ProjectPhase(
                    project_id=project.id,
                    name=name,
                    weight_pct=weight,
                    completion_pct=0,
                    sort_order=idx,
                )
            )

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.guide,
        action="Created student group & generated join code",
        target_type="group",
        target_id=group.id,
        target_summary=f"{group.label} · {join_code}",
    )
    res = serialize_guide_group_summary(db, ctx.session.id, group)
    db.commit()
    return res


@router.get("/groups/{group_ref}", response_model=GuideGroupDetailResponse)
def get_guide_group_detail(group_ref: str, ctx: AuthContext = Depends(require_guide)) -> GuideGroupDetailResponse:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    proj = group.project

    roster: list[RosterStudentItem] = []
    for m in group.memberships:
        st = m.student
        if not st:
            continue
        logs_count = 0
        if proj:
            logs_count = (
                db.query(func.count(ProgressLog.id))
                .filter(ProgressLog.project_id == proj.id, ProgressLog.student_id == st.id)
                .scalar()
                or 0
            )
        roster.append(
            RosterStudentItem(
                student_ref=encode_ref(db, ctx.session.id, "student", st.id) or "",
                full_name=st.full_name,
                register_number=st.register_or_emp_id,
                email=st.email,
                project_role=m.project_role,
                joined_via=m.joined_via.value,
                logs_count=logs_count,
                last_active_at=st.last_active_at,
            )
        )

    latest_log = None
    if proj and proj.progress_logs:
        latest_log = serialize_log(db, ctx.session.id, proj.progress_logs[0])

    phases = serialize_phases(db, ctx.session.id, proj)
    db.commit()

    return GuideGroupDetailResponse(
        group_ref=encode_ref(db, ctx.session.id, "group", group.id) or "",
        label=group.label,
        join_code=group.join_code,
        join_code_active=group.join_code_active,
        max_students=group.max_students,
        academic_term=group.academic_term,
        project_title=proj.title if proj else None,
        abstract=proj.abstract if proj else None,
        tech_stack=list(proj.tech_stack) if proj and proj.tech_stack else [],
        due_date=proj.due_date if proj else None,
        review_status=proj.review_status if proj else None,
        overall_completion_pct=proj.overall_completion_pct if proj else 0,
        phases=phases,
        students=roster,
        latest_log=latest_log,
    )


@router.post("/groups/{group_ref}/rotate-code", response_model=GuideGroupSummary)
def rotate_group_code(
    group_ref: str,
    payload: RotateCodeRequest,
    ctx: AuthContext = Depends(require_guide),
) -> GuideGroupSummary:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    if payload.rotate:
        group.join_code = ensure_unique_join_code(db)
    if payload.join_code_active is not None:
        group.join_code_active = payload.join_code_active

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.guide,
        action="Updated group join code",
        target_type="group",
        target_id=group.id,
        target_summary=f"{group.label} · {group.join_code}",
    )
    res = serialize_guide_group_summary(db, ctx.session.id, group)
    db.commit()
    return res


@router.post("/groups/{group_ref}/students", response_model=RosterStudentItem, status_code=status.HTTP_201_CREATED)
def add_student_to_group(
    group_ref: str,
    payload: AddStudentToGroupRequest,
    ctx: AuthContext = Depends(require_guide),
) -> RosterStudentItem:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    if len(group.memberships) >= group.max_students:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group {group.label} is full ({group.max_students} students max)",
        )

    reg_no = payload.register_number.strip().upper()
    email = (payload.email or f"{reg_no.lower()}@student.college.edu").strip().lower()

    student = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.email) == email,
                func.upper(User.register_or_emp_id) == reg_no,
            )
        )
        .first()
    )
    if student and student.role != UserRole.student:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Matched account is not a student account",
        )

    if not student:
        student = User(
            role=UserRole.student,
            full_name=payload.full_name.strip(),
            email=email,
            register_or_emp_id=reg_no,
            department_id=group.department_id,
            password_hash=hash_password(generate_temp_password()),
            status=UserStatus.invited,
            must_change_password=True,
            created_by=ctx.user.id,
        )
        db.add(student)
        db.flush()

    already = (
        db.query(GroupMembership)
        .filter(GroupMembership.group_id == group.id, GroupMembership.student_id == student.id)
        .first()
    )
    if already:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Student is already in this group")

    membership = GroupMembership(
        group_id=group.id,
        student_id=student.id,
        project_role=payload.project_role or "Member",
        joined_via=JoinMethod.guide_added,
    )
    db.add(membership)
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.guide,
        action="Added student to group",
        target_type="group",
        target_id=group.id,
        target_summary=f"{student.full_name} ({reg_no}) -> {group.label}",
    )
    student_ref = encode_ref(db, ctx.session.id, "student", student.id) or ""
    db.commit()

    return RosterStudentItem(
        student_ref=student_ref,
        full_name=student.full_name,
        register_number=student.register_or_emp_id,
        email=student.email,
        project_role=membership.project_role,
        joined_via=membership.joined_via.value,
        logs_count=0,
        last_active_at=student.last_active_at,
    )


@router.delete("/groups/{group_ref}/students/{student_ref}", response_model=MessageResponse)
def remove_student_from_group(
    group_ref: str,
    student_ref: str,
    ctx: AuthContext = Depends(require_guide),
) -> MessageResponse:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    student_id = decode_ref(db, ctx.session.id, "student", student_ref)
    membership = (
        db.query(GroupMembership)
        .filter(GroupMembership.group_id == group.id, GroupMembership.student_id == student_id)
        .first()
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not in this group")

    student_name = membership.student.full_name if membership.student else "Student"
    db.delete(membership)
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.guide,
        action="Removed student from group",
        target_type="group",
        target_id=group.id,
        target_summary=f"{student_name} removed from {group.label}",
    )
    db.commit()
    return MessageResponse(message=f"{student_name} removed from {group.label}")


@router.get("/groups/{group_ref}/logs", response_model=list[ProgressLogItem])
def list_group_logs(group_ref: str, ctx: AuthContext = Depends(require_guide)) -> list[ProgressLogItem]:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    if not group.project:
        return []
    logs = (
        db.query(ProgressLog)
        .filter(ProgressLog.project_id == group.project.id)
        .order_by(ProgressLog.created_at.desc())
        .all()
    )
    res = [serialize_log(db, ctx.session.id, l) for l in logs]
    db.commit()
    return res


@router.get("/groups/{group_ref}/feedback", response_model=list[FeedbackItemOut])
def list_group_feedback(group_ref: str, ctx: AuthContext = Depends(require_guide)) -> list[FeedbackItemOut]:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    if not group.project:
        return []
    feedbacks = (
        db.query(GuideFeedback)
        .filter(GuideFeedback.project_id == group.project.id)
        .order_by(GuideFeedback.created_at.desc())
        .all()
    )
    res = [serialize_feedback(db, ctx.session.id, fb) for fb in feedbacks]
    db.commit()
    return res


@router.post("/groups/{group_ref}/feedback", response_model=FeedbackItemOut, status_code=status.HTTP_201_CREATED)
def post_group_feedback(
    group_ref: str,
    payload: CreateFeedbackRequest,
    ctx: AuthContext = Depends(require_guide),
) -> FeedbackItemOut:
    db = ctx.db
    group = _get_owned_group(db, ctx, group_ref)
    if not group.project:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Group has not registered a project yet",
        )

    progress_log_id = None
    if payload.log_ref:
        log_id = decode_ref(db, ctx.session.id, "log", payload.log_ref)
        log_row = (
            db.query(ProgressLog)
            .filter(ProgressLog.id == log_id, ProgressLog.project_id == group.project.id)
            .first()
        )
        if not log_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced progress log not found")
        progress_log_id = log_row.id
    elif group.project.progress_logs:
        progress_log_id = group.project.progress_logs[0].id

    fb = GuideFeedback(
        project_id=group.project.id,
        guide_id=ctx.user.id,
        progress_log_id=progress_log_id,
        verdict=payload.verdict,
        message=payload.message.strip(),
    )
    db.add(fb)
    db.flush()

    for label in payload.checklist_items:
        clean = label.strip()
        if clean:
            db.add(FeedbackChecklistItem(feedback_id=fb.id, label=clean, is_done=False))

    group.project.review_status = payload.verdict
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.guide,
        action=f"Posted project feedback ({payload.verdict.value})",
        target_type="project",
        target_id=group.project.id,
        target_summary=f"{group.label} · {group.project.title}",
    )
    db.flush()
    db.refresh(fb)
    res = serialize_feedback(db, ctx.session.id, fb)
    db.commit()
    return res

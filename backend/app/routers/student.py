from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import AuthContext, require_student
from app.models import (
    FeedbackChecklistItem,
    Group,
    GroupMembership,
    GuideFeedback,
    JoinMethod,
    ProgressLog,
    ProgressStatus,
    Project,
    ProjectPhase,
    ReviewStatus,
    UserRole,
)
from app.schemas.contracts import (
    ChecklistItemOut,
    CreateProgressLogRequest,
    FeedbackItemOut,
    ProgressLogItem,
    StudentDashboardResponse,
    StudentGroupCard,
    StudentJoinGroupRequest,
    ToggleChecklistRequest,
    UpsertProjectRequest,
)
from app.services.aliases import decode_ref, encode_ref
from app.services.domain import recalculate_project_overall, record_audit
from app.services.serializers import (
    serialize_checklist_item,
    serialize_feedback,
    serialize_log,
    serialize_phases,
)

router = APIRouter(prefix=f"/api/{settings.STUDENT_ROUTE_HEX}/{{user_ref}}", tags=["student"])


def _get_student_group(db: Session, ctx: AuthContext, group_ref: str) -> Group:
    group_id = decode_ref(db, ctx.session.id, "group", group_ref)
    membership = (
        db.query(GroupMembership)
        .filter(GroupMembership.group_id == group_id, GroupMembership.student_id == ctx.user.id)
        .first()
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not enrolled in this group",
        )
    return membership.group


def _serialize_student_group_card(db: Session, session_id, group: Group) -> StudentGroupCard:
    proj = group.project
    return StudentGroupCard(
        group_ref=encode_ref(db, session_id, "group", group.id) or "",
        label=group.label,
        join_code=group.join_code,
        guide_name=group.guide.full_name if group.guide else "Assigned Guide",
        department_code=group.department.code if group.department else None,
        project_title=proj.title if proj else None,
        review_status=proj.review_status if proj else None,
        overall_completion_pct=proj.overall_completion_pct if proj else 0,
        due_date=proj.due_date if proj else None,
        teammates=[
            {
                "full_name": m.student.full_name if m.student else "",
                "register_number": m.student.register_or_emp_id if m.student else None,
                "project_role": m.project_role,
            }
            for m in group.memberships
        ],
    )


@router.get("/groups", response_model=list[StudentGroupCard])
def list_student_groups(ctx: AuthContext = Depends(require_student)) -> list[StudentGroupCard]:
    db = ctx.db
    memberships = (
        db.query(GroupMembership)
        .filter(GroupMembership.student_id == ctx.user.id)
        .order_by(GroupMembership.joined_at.asc())
        .all()
    )
    cards = [_serialize_student_group_card(db, ctx.session.id, m.group) for m in memberships if m.group]
    db.commit()
    return cards


@router.post("/groups/join", response_model=StudentGroupCard, status_code=status.HTTP_201_CREATED)
def join_another_group(
    payload: StudentJoinGroupRequest, ctx: AuthContext = Depends(require_student)
) -> StudentGroupCard:
    db = ctx.db
    code = payload.join_code.strip().upper()
    group = db.query(Group).filter(Group.join_code == code).first()
    if not group or not group.join_code_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or inactive group join code",
        )

    existing = (
        db.query(GroupMembership)
        .filter(GroupMembership.group_id == group.id, GroupMembership.student_id == ctx.user.id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You are already a member of this group")

    if len(group.memberships) >= group.max_students:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This group has reached maximum capacity")

    db.add(
        GroupMembership(
            group_id=group.id,
            student_id=ctx.user.id,
            project_role=payload.project_role or "Member",
            joined_via=JoinMethod.code,
        )
    )
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.student,
        action="Joined group via join code",
        target_type="group",
        target_id=group.id,
        target_summary=f"{group.label} ({group.join_code})",
    )
    db.flush()
    db.refresh(group)
    card = _serialize_student_group_card(db, ctx.session.id, group)
    db.commit()
    return card


@router.get("/groups/{group_ref}/dashboard", response_model=StudentDashboardResponse)
def get_student_dashboard(group_ref: str, ctx: AuthContext = Depends(require_student)) -> StudentDashboardResponse:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
    proj = group.project

    latest_fb = serialize_feedback(db, ctx.session.id, proj.feedbacks[0]) if proj and proj.feedbacks else None
    recent_logs = [serialize_log(db, ctx.session.id, l) for l in (proj.progress_logs[:5] if proj else [])]
    phases = serialize_phases(db, ctx.session.id, proj)
    encoded_group_ref = encode_ref(db, ctx.session.id, "group", group.id) or ""
    db.commit()

    return StudentDashboardResponse(
        group_ref=encoded_group_ref,
        group_label=group.label,
        guide_name=group.guide.full_name if group.guide else "Assigned Guide",
        project_exists=proj is not None,
        project_title=proj.title if proj else None,
        abstract=proj.abstract if proj else None,
        tech_stack=list(proj.tech_stack) if proj and proj.tech_stack else [],
        due_date=proj.due_date if proj else None,
        review_status=proj.review_status if proj else None,
        overall_completion_pct=proj.overall_completion_pct if proj else 0,
        phases=phases,
        latest_feedback=latest_fb,
        recent_logs=recent_logs,
    )


@router.post("/groups/{group_ref}/project", response_model=StudentDashboardResponse, status_code=status.HTTP_201_CREATED)
def create_group_project(
    group_ref: str,
    payload: UpsertProjectRequest,
    ctx: AuthContext = Depends(require_student),
) -> StudentDashboardResponse:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
    if group.project is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Group already has a project. Use PUT to update it.",
        )

    project = Project(
        group_id=group.id,
        title=payload.title.strip(),
        abstract=payload.abstract.strip() if payload.abstract else None,
        tech_stack=[t.strip() for t in payload.tech_stack if t.strip()],
        due_date=payload.due_date,
        review_status=ReviewStatus.pending,
        overall_completion_pct=0,
        created_by=ctx.user.id,
    )
    db.add(project)
    db.flush()

    for idx, ph in enumerate(payload.phases):
        db.add(
            ProjectPhase(
                project_id=project.id,
                name=ph.name.strip(),
                weight_pct=ph.weight_pct,
                completion_pct=0,
                sort_order=idx,
            )
        )

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.student,
        action="Registered group project",
        target_type="project",
        target_id=project.id,
        target_summary=f"{group.label} · {project.title}",
    )
    db.commit()
    return get_student_dashboard(group_ref, ctx)


@router.put("/groups/{group_ref}/project", response_model=StudentDashboardResponse)
def update_group_project(
    group_ref: str,
    payload: UpsertProjectRequest,
    ctx: AuthContext = Depends(require_student),
) -> StudentDashboardResponse:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
    project = group.project
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No project exists yet for this group")

    project.title = payload.title.strip()
    project.abstract = payload.abstract.strip() if payload.abstract else None
    project.tech_stack = [t.strip() for t in payload.tech_stack if t.strip()]
    project.due_date = payload.due_date

    existing_by_name = {ph.name.lower(): ph for ph in project.phases}
    incoming_names = {ph.name.strip().lower() for ph in payload.phases}

    # Remove phases that were dropped
    for old_name, old_ph in list(existing_by_name.items()):
        if old_name not in incoming_names:
            db.delete(old_ph)

    # Update existing or create new phases preserving completion_pct
    for idx, ph in enumerate(payload.phases):
        key = ph.name.strip().lower()
        if key in existing_by_name:
            existing_by_name[key].weight_pct = ph.weight_pct
            existing_by_name[key].sort_order = idx
        else:
            db.add(
                ProjectPhase(
                    project_id=project.id,
                    name=ph.name.strip(),
                    weight_pct=ph.weight_pct,
                    completion_pct=0,
                    sort_order=idx,
                )
            )

    db.flush()
    db.refresh(project)
    recalculate_project_overall(project)
    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.student,
        action="Updated project configuration & phase weights",
        target_type="project",
        target_id=project.id,
        target_summary=f"{group.label} · {project.title}",
    )
    db.commit()
    return get_student_dashboard(group_ref, ctx)


@router.get("/groups/{group_ref}/logs", response_model=list[ProgressLogItem])
def list_student_logs(
    group_ref: str,
    phase_ref: str | None = Query(default=None),
    status_filter: ProgressStatus | None = Query(default=None, alias="status"),
    ctx: AuthContext = Depends(require_student),
) -> list[ProgressLogItem]:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
    if not group.project:
        return []

    q = db.query(ProgressLog).filter(ProgressLog.project_id == group.project.id)
    if phase_ref:
        phase_id = decode_ref(db, ctx.session.id, "phase", phase_ref)
        q = q.filter(ProgressLog.phase_id == phase_id)
    if status_filter is not None:
        q = q.filter(ProgressLog.status == status_filter)

    logs = q.order_by(ProgressLog.created_at.desc()).all()
    res = [serialize_log(db, ctx.session.id, l) for l in logs]
    db.commit()
    return res


@router.post("/groups/{group_ref}/logs", response_model=ProgressLogItem, status_code=status.HTTP_201_CREATED)
def submit_progress_log(
    group_ref: str,
    payload: CreateProgressLogRequest,
    ctx: AuthContext = Depends(require_student),
) -> ProgressLogItem:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
    project = group.project
    if not project:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Register a project before logging progress updates",
        )

    phase_id = decode_ref(db, ctx.session.id, "phase", payload.phase_ref)
    phase = (
        db.query(ProjectPhase)
        .filter(ProjectPhase.id == phase_id, ProjectPhase.project_id == project.id)
        .first()
    )
    if not phase:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project phase not found")

    before_overall = project.overall_completion_pct
    phase.completion_pct = payload.phase_completion_pct
    db.flush()
    db.refresh(project)
    after_overall = recalculate_project_overall(project)

    log = ProgressLog(
        project_id=project.id,
        phase_id=phase.id,
        student_id=ctx.user.id,
        phase_completion_pct=payload.phase_completion_pct,
        overall_before_pct=before_overall,
        overall_after_pct=after_overall,
        status=payload.status,
        summary_and_blockers=payload.summary_and_blockers.strip(),
        artifact_url=payload.artifact_url.strip() if payload.artifact_url else None,
    )
    db.add(log)
    db.flush()

    record_audit(
        db,
        actor=ctx.user,
        actor_role=UserRole.student,
        action=f"Logged {phase.name} progress ({before_overall}% -> {after_overall}%)",
        target_type="project",
        target_id=project.id,
        target_summary=f"{group.label} · {project.title}",
        metadata={"phase": phase.name, "phase_pct": payload.phase_completion_pct, "status": payload.status.value},
    )
    db.refresh(log)
    res = serialize_log(db, ctx.session.id, log)
    db.commit()
    return res


@router.get("/groups/{group_ref}/feedback", response_model=list[FeedbackItemOut])
def list_student_feedback(group_ref: str, ctx: AuthContext = Depends(require_student)) -> list[FeedbackItemOut]:
    db = ctx.db
    group = _get_student_group(db, ctx, group_ref)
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


@router.patch("/feedback/{fb_ref}/ack", response_model=FeedbackItemOut)
def acknowledge_feedback(fb_ref: str, ctx: AuthContext = Depends(require_student)) -> FeedbackItemOut:
    db = ctx.db
    fb_id = decode_ref(db, ctx.session.id, "feedback", fb_ref)
    fb = db.query(GuideFeedback).filter(GuideFeedback.id == fb_id).first()
    if not fb or not fb.project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")

    member = (
        db.query(GroupMembership)
        .filter(GroupMembership.group_id == fb.project.group_id, GroupMembership.student_id == ctx.user.id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this feedback")

    fb.acknowledged_by = ctx.user.id
    fb.acknowledged_at = datetime.now(timezone.utc)
    res = serialize_feedback(db, ctx.session.id, fb)
    db.commit()
    return res


@router.patch("/checklist/{item_ref}", response_model=ChecklistItemOut)
def toggle_checklist_item(
    item_ref: str,
    payload: ToggleChecklistRequest,
    ctx: AuthContext = Depends(require_student),
) -> ChecklistItemOut:
    db = ctx.db
    item_id = decode_ref(db, ctx.session.id, "checklist", item_ref)
    item = db.query(FeedbackChecklistItem).filter(FeedbackChecklistItem.id == item_id).first()
    if not item or not item.feedback or not item.feedback.project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checklist item not found")

    member = (
        db.query(GroupMembership)
        .filter(
            GroupMembership.group_id == item.feedback.project.group_id,
            GroupMembership.student_id == ctx.user.id,
        )
        .first()
    )
    if not member:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this checklist item")

    item.is_done = payload.is_done
    if payload.is_done:
        item.completed_by = ctx.user.id
        item.completed_at = datetime.now(timezone.utc)
    else:
        item.completed_by = None
        item.completed_at = None

    res = serialize_checklist_item(db, ctx.session.id, item)
    db.commit()
    return res

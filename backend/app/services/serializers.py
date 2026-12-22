import uuid

from sqlalchemy.orm import Session

from app.models import (
    FeedbackChecklistItem,
    Group,
    GuideFeedback,
    GuideProfile,
    ProgressLog,
    Project,
    User,
)
from app.schemas.contracts import (
    ChecklistItemOut,
    FeedbackItemOut,
    GuideGroupSummary,
    GuideProfileResponse,
    PhaseSummary,
    ProgressLogItem,
)
from app.services.aliases import encode_ref
from app.services.domain import compute_guide_profile_completion


def serialize_guide_profile(db: Session, session_id: uuid.UUID, user: User, profile: GuideProfile | None) -> GuideProfileResponse:
    pct, missing = compute_guide_profile_completion(user, profile)
    return GuideProfileResponse(
        user_ref=encode_ref(db, session_id, "user", user.id) or "",
        full_name=user.full_name,
        email=user.email,
        employee_id=user.register_or_emp_id,
        department_code=user.department.code if user.department else None,
        designation=profile.designation if profile else None,
        research_area=profile.research_area if profile else None,
        office_hours=profile.office_hours if profile else None,
        max_groups=profile.max_groups if profile else 5,
        inactivity_alert_days=profile.inactivity_alert_days if profile else 7,
        profile_completion_pct=pct,
        missing_fields=missing,
    )


def serialize_phases(db: Session, session_id: uuid.UUID, project: Project | None) -> list[PhaseSummary]:
    if not project:
        return []
    return [
        PhaseSummary(
            phase_ref=encode_ref(db, session_id, "phase", ph.id) or "",
            name=ph.name,
            weight_pct=ph.weight_pct,
            completion_pct=ph.completion_pct,
            sort_order=ph.sort_order,
        )
        for ph in sorted(project.phases, key=lambda p: (p.sort_order, p.name))
    ]


def serialize_log(db: Session, session_id: uuid.UUID, log: ProgressLog) -> ProgressLogItem:
    return ProgressLogItem(
        log_ref=encode_ref(db, session_id, "log", log.id) or "",
        author_name=log.student.full_name if log.student else "Unknown",
        author_register=log.student.register_or_emp_id if log.student else None,
        phase_ref=encode_ref(db, session_id, "phase", log.phase_id) if log.phase_id else None,
        phase_name=log.phase.name if log.phase else None,
        phase_completion_pct=log.phase_completion_pct,
        overall_before_pct=log.overall_before_pct,
        overall_after_pct=log.overall_after_pct,
        delta_pct=log.overall_after_pct - log.overall_before_pct,
        status=log.status,
        summary_and_blockers=log.summary_and_blockers,
        artifact_url=log.artifact_url,
        created_at=log.created_at,
    )


def serialize_checklist_item(db: Session, session_id: uuid.UUID, item: FeedbackChecklistItem) -> ChecklistItemOut:
    return ChecklistItemOut(
        item_ref=encode_ref(db, session_id, "checklist", item.id) or "",
        label=item.label,
        is_done=item.is_done,
        completed_at=item.completed_at,
    )


def serialize_feedback(db: Session, session_id: uuid.UUID, fb: GuideFeedback) -> FeedbackItemOut:
    snapshot_label = None
    if fb.progress_log:
        phase_part = fb.progress_log.phase.name if fb.progress_log.phase else "Update"
        snapshot_label = f"{fb.progress_log.created_at.strftime('%d %b')} · {fb.progress_log.overall_after_pct}% · {phase_part}"

    return FeedbackItemOut(
        fb_ref=encode_ref(db, session_id, "feedback", fb.id) or "",
        guide_name=fb.guide.full_name if fb.guide else "Guide",
        verdict=fb.verdict,
        message=fb.message,
        log_ref=encode_ref(db, session_id, "log", fb.progress_log_id) if fb.progress_log_id else None,
        snapshot_label=snapshot_label,
        acknowledged=fb.acknowledged_at is not None,
        acknowledged_at=fb.acknowledged_at,
        checklist_items=[serialize_checklist_item(db, session_id, item) for item in fb.checklist_items],
        created_at=fb.created_at,
    )


def serialize_guide_group_summary(db: Session, session_id: uuid.UUID, group: Group) -> GuideGroupSummary:
    proj = group.project
    return GuideGroupSummary(
        group_ref=encode_ref(db, session_id, "group", group.id) or "",
        label=group.label,
        join_code=group.join_code,
        join_code_active=group.join_code_active,
        project_title=proj.title if proj else None,
        review_status=proj.review_status if proj else None,
        overall_completion_pct=proj.overall_completion_pct if proj else 0,
        students_count=len(group.memberships),
        max_students=group.max_students,
        due_date=proj.due_date if proj else None,
    )

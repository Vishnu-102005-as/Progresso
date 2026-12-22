import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.security import generate_join_code
from app.models import AuditLog, Group, GuideProfile, Project, User, UserRole


def compute_guide_profile_completion(user: User, profile: GuideProfile | None) -> tuple[int, list[str]]:
    score = 20
    missing: list[str] = []

    if user.full_name and user.full_name.strip():
        score += 20
    else:
        missing.append("full_name")

    if user.department_id is not None:
        score += 20
    else:
        missing.append("department")

    if profile and profile.office_hours and profile.office_hours.strip():
        score += 20
    else:
        missing.append("office_hours")

    if profile and profile.research_area and profile.research_area.strip():
        score += 20
    else:
        missing.append("research_area")

    return min(100, score), missing


def recalculate_project_overall(project: Project) -> int:
    if not project.phases:
        project.overall_completion_pct = 0
        return 0
    total_weight = sum(p.weight_pct for p in project.phases)
    if total_weight <= 0:
        project.overall_completion_pct = 0
        return 0
    weighted = sum(p.completion_pct * p.weight_pct for p in project.phases)
    overall = max(0, min(100, round(weighted / total_weight)))
    project.overall_completion_pct = overall
    return overall


def ensure_unique_join_code(db: Session) -> str:
    for _ in range(30):
        candidate = generate_join_code()
        exists = db.query(Group.id).filter(Group.join_code == candidate).first()
        if not exists:
            return candidate
    raise RuntimeError("Failed to generate unique group join code")


def record_audit(
    db: Session,
    *,
    actor: User | None,
    actor_role: UserRole,
    action: str,
    target_type: str,
    target_id: uuid.UUID | None,
    target_summary: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            target_summary=target_summary,
            metadata_json=metadata or {},
        )
    )
    db.flush()

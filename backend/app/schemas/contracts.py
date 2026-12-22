from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.enums import ProgressStatus, ReviewStatus, UserRole, UserStatus


# =====================================================================
# AUTH & ONBOARDING SCHEMAS (Zero raw UUIDs exposed)
# =====================================================================
class LoginRequest(BaseModel):
    email_or_id: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=4, max_length=128)
    role: UserRole


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: UserRole
    route_prefix: str
    auth_prefix: str
    user_ref: str
    full_name: str
    email: str
    must_change_password: bool
    status: UserStatus


class VerifyJoinCodeRequest(BaseModel):
    join_code: str = Field(..., min_length=4, max_length=24)


class VerifyJoinCodeResponse(BaseModel):
    valid: bool
    join_code: str
    group_label: str
    guide_name: str
    department_code: str | None
    project_title: str | None
    student_count: int
    max_students: int
    teammates: list[str]


class StudentRegisterJoinRequest(BaseModel):
    join_code: str = Field(..., min_length=4, max_length=24)
    full_name: str = Field(..., min_length=2, max_length=120)
    register_number: str = Field(..., min_length=3, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    project_role: str | None = Field(default=None, max_length=100)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=4, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class SessionInfoResponse(BaseModel):
    user_ref: str
    role: UserRole
    route_prefix: str
    full_name: str
    email: str
    register_or_emp_id: str | None
    department_code: str | None
    status: UserStatus
    must_change_password: bool
    profile_completion_pct: int | None = None


class MessageResponse(BaseModel):
    message: str


# =====================================================================
# ADMIN SCHEMAS
# =====================================================================
class DepartmentProgressItem(BaseModel):
    dept_ref: str
    code: str
    name: str
    guides_count: int
    groups_count: int
    students_count: int
    avg_progress_pct: int


class CreateDepartmentRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=20)
    name: str = Field(..., min_length=2, max_length=120)


class AdminOverviewResponse(BaseModel):
    total_users: int
    guides_count: int
    students_count: int
    active_this_week: int
    active_pct: int
    groups_count: int
    projects_count: int
    groups_without_project: int
    department_progress: list[DepartmentProgressItem]


class AdminGuideRow(BaseModel):
    guide_ref: str
    full_name: str
    email: str
    employee_id: str | None
    department_code: str | None
    dept_ref: str | None
    group_labels: list[str]
    groups_count: int
    students_count: int
    avg_progress_pct: int
    profile_completion_pct: int
    status: UserStatus
    last_active_at: datetime | None


class CreateGuideRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=255)
    department_code: str | None = None
    dept_ref: str | None = None
    employee_id: str | None = Field(default=None, max_length=50)
    max_groups: int = Field(default=5, ge=1, le=30)


class CreateGuideResponse(BaseModel):
    guide_ref: str
    full_name: str
    email: str
    employee_id: str | None
    department_code: str | None
    temporary_password: str
    status: UserStatus
    must_change_password: bool


class UpdateGuideRequest(BaseModel):
    status: UserStatus | None = None
    department_code: str | None = None
    dept_ref: str | None = None
    max_groups: int | None = Field(default=None, ge=1, le=30)


class ResetCredentialsResponse(BaseModel):
    guide_ref: str
    email: str
    temporary_password: str
    must_change_password: bool


class AdminGroupAllocationItem(BaseModel):
    group_ref: str
    label: str
    join_code: str
    project_title: str | None
    review_status: ReviewStatus | None
    overall_completion_pct: int
    due_date: date | None
    students: list[dict[str, str | None]]


class AdminGuideDetailResponse(BaseModel):
    guide: AdminGuideRow
    designation: str | None
    research_area: str | None
    office_hours: str | None
    max_groups: int
    groups: list[AdminGroupAllocationItem]


class ReassignGroupRequest(BaseModel):
    new_guide_ref: str = Field(..., min_length=8, max_length=8)


class UnassignedGroupAlert(BaseModel):
    group_ref: str
    label: str
    guide_name: str
    department_code: str | None
    students_count: int


class AdminAnalyticsResponse(BaseModel):
    total_users: int
    high_activity_users: int
    moderate_activity_users: int
    low_activity_users: int
    inactive_users: int
    department_progress: list[DepartmentProgressItem]
    groups_without_project: list[UnassignedGroupAlert]


class AuditLogItem(BaseModel):
    log_ref: str
    actor_name: str
    actor_role: UserRole
    action: str
    target_type: str
    target_summary: str
    metadata: dict[str, Any]
    created_at: datetime


# =====================================================================
# GUIDE SCHEMAS
# =====================================================================
class GuideProfileResponse(BaseModel):
    user_ref: str
    full_name: str
    email: str
    employee_id: str | None
    department_code: str | None
    designation: str | None
    research_area: str | None
    office_hours: str | None
    max_groups: int
    inactivity_alert_days: int
    profile_completion_pct: int
    missing_fields: list[str]


class UpdateGuideProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    department_code: str | None = Field(default=None, max_length=20)
    designation: str | None = Field(default=None, max_length=120)
    research_area: str | None = Field(default=None, max_length=255)
    office_hours: str | None = Field(default=None, max_length=180)
    max_groups: int | None = Field(default=None, ge=1, le=30)
    inactivity_alert_days: int | None = Field(default=None, ge=1, le=90)


class PhaseSummary(BaseModel):
    phase_ref: str
    name: str
    weight_pct: int
    completion_pct: int
    sort_order: int


class GuideGroupSummary(BaseModel):
    group_ref: str
    label: str
    join_code: str
    join_code_active: bool
    project_title: str | None
    review_status: ReviewStatus | None
    overall_completion_pct: int
    students_count: int
    max_students: int
    due_date: date | None


class GuideDashboardResponse(BaseModel):
    profile: GuideProfileResponse
    groups: list[GuideGroupSummary]
    projects_needing_attention: list[GuideGroupSummary]


class CreateGroupRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=32)
    max_students: int = Field(default=5, ge=1, le=20)
    academic_term: str = Field(default="2026-27", max_length=40)
    initial_project_title: str | None = Field(default=None, max_length=200)
    due_date: date | None = None


class RotateCodeRequest(BaseModel):
    rotate: bool = True
    join_code_active: bool | None = None


class AddStudentToGroupRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    register_number: str = Field(..., min_length=3, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    project_role: str | None = Field(default="Member", max_length=100)


class RosterStudentItem(BaseModel):
    student_ref: str
    full_name: str
    register_number: str | None
    email: str
    project_role: str | None
    joined_via: str
    logs_count: int
    last_active_at: datetime | None


class ProgressLogItem(BaseModel):
    log_ref: str
    author_name: str
    author_register: str | None
    phase_ref: str | None
    phase_name: str | None
    phase_completion_pct: int
    overall_before_pct: int
    overall_after_pct: int
    delta_pct: int
    status: ProgressStatus
    summary_and_blockers: str
    artifact_url: str | None
    created_at: datetime


class ChecklistItemOut(BaseModel):
    item_ref: str
    label: str
    is_done: bool
    completed_at: datetime | None


class FeedbackItemOut(BaseModel):
    fb_ref: str
    guide_name: str
    verdict: ReviewStatus
    message: str
    log_ref: str | None
    snapshot_label: str | None
    acknowledged: bool
    acknowledged_at: datetime | None
    checklist_items: list[ChecklistItemOut]
    created_at: datetime


class GuideGroupDetailResponse(BaseModel):
    group_ref: str
    label: str
    join_code: str
    join_code_active: bool
    max_students: int
    academic_term: str
    project_title: str | None
    abstract: str | None
    tech_stack: list[str]
    due_date: date | None
    review_status: ReviewStatus | None
    overall_completion_pct: int
    phases: list[PhaseSummary]
    students: list[RosterStudentItem]
    latest_log: ProgressLogItem | None


class CreateFeedbackRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=2000)
    verdict: ReviewStatus = ReviewStatus.on_track
    log_ref: str | None = Field(default=None, min_length=8, max_length=8)
    checklist_items: list[str] = Field(default_factory=list)


# =====================================================================
# STUDENT SCHEMAS
# =====================================================================
class StudentGroupCard(BaseModel):
    group_ref: str
    label: str
    join_code: str
    guide_name: str
    department_code: str | None
    project_title: str | None
    review_status: ReviewStatus | None
    overall_completion_pct: int
    due_date: date | None
    teammates: list[dict[str, str | None]]


class StudentJoinGroupRequest(BaseModel):
    join_code: str = Field(..., min_length=4, max_length=24)
    project_role: str | None = Field(default="Member", max_length=100)


class PhaseInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    weight_pct: int = Field(..., ge=1, le=100)


class UpsertProjectRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    abstract: str | None = Field(default=None, max_length=4000)
    tech_stack: list[str] = Field(default_factory=list)
    due_date: date | None = None
    phases: list[PhaseInput] = Field(
        default_factory=lambda: [
            PhaseInput(name="Design", weight_pct=30),
            PhaseInput(name="Development", weight_pct=45),
            PhaseInput(name="Testing", weight_pct=25),
        ]
    )

    @field_validator("phases")
    @classmethod
    def validate_phase_weights(cls, phases: list[PhaseInput]) -> list[PhaseInput]:
        if not phases:
            raise ValueError("At least one project phase is required")
        total = sum(p.weight_pct for p in phases)
        if total != 100:
            raise ValueError(f"Phase weights must sum to 100% (got {total}%)")
        names = [p.name.strip().lower() for p in phases]
        if len(names) != len(set(names)):
            raise ValueError("Phase names must be unique within a project")
        return phases


class CreateProgressLogRequest(BaseModel):
    phase_ref: str = Field(..., min_length=8, max_length=8)
    phase_completion_pct: int = Field(..., ge=0, le=100)
    status: ProgressStatus = ProgressStatus.in_progress
    summary_and_blockers: str = Field(..., min_length=2, max_length=4000)
    artifact_url: str | None = Field(default=None, max_length=1000)


class StudentDashboardResponse(BaseModel):
    group_ref: str
    group_label: str
    guide_name: str
    project_exists: bool
    project_title: str | None
    abstract: str | None
    tech_stack: list[str]
    due_date: date | None
    review_status: ReviewStatus | None
    overall_completion_pct: int
    phases: list[PhaseSummary]
    latest_feedback: FeedbackItemOut | None
    recent_logs: list[ProgressLogItem]


class ToggleChecklistRequest(BaseModel):
    is_done: bool

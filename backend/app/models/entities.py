import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.enums import (
    JoinMethod,
    ProgressStatus,
    ReviewStatus,
    UserRole,
    UserStatus,
)


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    users: Mapped[list["User"]] = relationship(back_populates="department")
    groups: Mapped[list["Group"]] = relationship(back_populates="department")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    role: Mapped[UserRole] = mapped_column(SAEnum(UserRole, name="user_role"), nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    register_or_emp_id: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True, index=True)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        SAEnum(UserStatus, name="user_status"), nullable=False, default=UserStatus.active, index=True
    )
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    department: Mapped["Department | None"] = relationship(back_populates="users")
    guide_profile: Mapped["GuideProfile | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    supervised_groups: Mapped[list["Group"]] = relationship(back_populates="guide", foreign_keys="Group.guide_id")
    group_memberships: Mapped[list["GroupMembership"]] = relationship(
        back_populates="student", foreign_keys="GroupMembership.student_id", cascade="all, delete-orphan"
    )


class GuideProfile(Base):
    __tablename__ = "guide_profiles"
    __table_args__ = (
        CheckConstraint("max_groups >= 1 AND max_groups <= 30", name="ck_guide_profiles_max_groups"),
        CheckConstraint("inactivity_alert_days >= 1 AND inactivity_alert_days <= 90", name="ck_guide_profiles_alert_days"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    research_area: Mapped[str | None] = mapped_column(String(255), nullable=True)
    office_hours: Mapped[str | None] = mapped_column(String(180), nullable=True)
    max_groups: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=5)
    inactivity_alert_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=7)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="guide_profile")


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (
        CheckConstraint("max_students >= 1 AND max_students <= 20", name="ck_groups_max_students"),
        Index("ix_groups_guide_dept", "guide_id", "department_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    label: Mapped[str] = mapped_column(String(32), nullable=False)
    guide_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    join_code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    join_code_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_students: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=5)
    academic_term: Mapped[str] = mapped_column(String(40), nullable=False, default="2026-27")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    guide: Mapped["User"] = relationship(back_populates="supervised_groups", foreign_keys=[guide_id])
    department: Mapped["Department | None"] = relationship(back_populates="groups")
    memberships: Mapped[list["GroupMembership"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )
    project: Mapped["Project | None"] = relationship(
        back_populates="group", uselist=False, cascade="all, delete-orphan"
    )


class GroupMembership(Base):
    __tablename__ = "group_memberships"
    __table_args__ = (
        UniqueConstraint("group_id", "student_id", name="uq_group_memberships_group_student"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_role: Mapped[str | None] = mapped_column(String(100), nullable=True)
    joined_via: Mapped[JoinMethod] = mapped_column(
        SAEnum(JoinMethod, name="join_method"), nullable=False, default=JoinMethod.code
    )
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    group: Mapped["Group"] = relationship(back_populates="memberships")
    student: Mapped["User"] = relationship(back_populates="group_memberships", foreign_keys=[student_id])


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "overall_completion_pct >= 0 AND overall_completion_pct <= 100",
            name="ck_projects_overall_completion_pct",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("groups.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    abstract: Mapped[str | None] = mapped_column(Text, nullable=True)
    tech_stack: Mapped[list[str]] = mapped_column(ARRAY(String(60)), nullable=False, default=list)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_status: Mapped[ReviewStatus] = mapped_column(
        SAEnum(ReviewStatus, name="review_status"), nullable=False, default=ReviewStatus.pending, index=True
    )
    overall_completion_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    group: Mapped["Group"] = relationship(back_populates="project")
    phases: Mapped[list["ProjectPhase"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ProjectPhase.sort_order"
    )
    progress_logs: Mapped[list["ProgressLog"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ProgressLog.created_at.desc()"
    )
    feedbacks: Mapped[list["GuideFeedback"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="GuideFeedback.created_at.desc()"
    )


class ProjectPhase(Base):
    __tablename__ = "project_phases"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_project_phases_project_name"),
        CheckConstraint("weight_pct >= 1 AND weight_pct <= 100", name="ck_project_phases_weight_pct"),
        CheckConstraint("completion_pct >= 0 AND completion_pct <= 100", name="ck_project_phases_completion_pct"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    weight_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    completion_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)

    project: Mapped["Project"] = relationship(back_populates="phases")


class ProgressLog(Base):
    __tablename__ = "progress_logs"
    __table_args__ = (
        CheckConstraint(
            "phase_completion_pct >= 0 AND phase_completion_pct <= 100",
            name="ck_progress_logs_phase_pct",
        ),
        CheckConstraint(
            "overall_before_pct >= 0 AND overall_before_pct <= 100",
            name="ck_progress_logs_overall_before",
        ),
        CheckConstraint(
            "overall_after_pct >= 0 AND overall_after_pct <= 100",
            name="ck_progress_logs_overall_after",
        ),
        Index("ix_progress_logs_project_created", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    phase_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("project_phases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    phase_completion_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    overall_before_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    overall_after_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[ProgressStatus] = mapped_column(
        SAEnum(ProgressStatus, name="progress_status"), nullable=False, default=ProgressStatus.in_progress
    )
    summary_and_blockers: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    project: Mapped["Project"] = relationship(back_populates="progress_logs")
    phase: Mapped["ProjectPhase | None"] = relationship()
    student: Mapped["User"] = relationship(foreign_keys=[student_id])


class GuideFeedback(Base):
    __tablename__ = "guide_feedback"
    __table_args__ = (
        Index("ix_guide_feedback_project_created", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    guide_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    progress_log_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("progress_logs.id", ondelete="SET NULL"), nullable=True
    )
    verdict: Mapped[ReviewStatus] = mapped_column(
        SAEnum(ReviewStatus, name="review_status"), nullable=False, default=ReviewStatus.on_track
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    project: Mapped["Project"] = relationship(back_populates="feedbacks")
    guide: Mapped["User"] = relationship(foreign_keys=[guide_id])
    progress_log: Mapped["ProgressLog | None"] = relationship()
    checklist_items: Mapped[list["FeedbackChecklistItem"]] = relationship(
        back_populates="feedback", cascade="all, delete-orphan"
    )


class FeedbackChecklistItem(Base):
    __tablename__ = "feedback_checklist_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feedback_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("guide_feedback.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    is_done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    feedback: Mapped["GuideFeedback"] = relationship(back_populates="checklist_items")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created_desc", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_role: Mapped[UserRole] = mapped_column(SAEnum(UserRole, name="user_role"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(200), nullable=False)
    target_type: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    target_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_active", "user_id", "revoked_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_ref: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    aliases: Mapped[list["SessionAlias"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class SessionAlias(Base):
    __tablename__ = "session_aliases"
    __table_args__ = (
        UniqueConstraint("session_id", "alias", name="uq_session_aliases_session_alias"),
        UniqueConstraint("session_id", "entity_type", "entity_id", name="uq_session_aliases_session_entity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    alias: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    session: Mapped["UserSession"] = relationship(back_populates="aliases")

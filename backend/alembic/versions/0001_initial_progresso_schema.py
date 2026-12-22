"""Initial Progresso schema with strict 3-role Postgres integrity triggers.

Revision ID: 0001_initial_progresso_schema
Revises:
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_progresso_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    user_role = postgresql.ENUM("admin", "guide", "student", name="user_role", create_type=False)
    user_status = postgresql.ENUM("invited", "active", "suspended", name="user_status", create_type=False)
    join_method = postgresql.ENUM("code", "guide_added", name="join_method", create_type=False)
    review_status = postgresql.ENUM(
        "pending", "on_track", "needs_revision", "blocked", "approved", name="review_status", create_type=False
    )
    progress_status = postgresql.ENUM(
        "on_track", "in_progress", "blocked", "completed", name="progress_status", create_type=False
    )

    user_role.create(op.get_bind(), checkfirst=True)
    user_status.create(op.get_bind(), checkfirst=True)
    join_method.create(op.get_bind(), checkfirst=True)
    review_status.create(op.get_bind(), checkfirst=True)
    progress_status.create(op.get_bind(), checkfirst=True)

    # 1. departments
    op.create_table(
        "departments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_departments_code", "departments", ["code"], unique=True)

    # 2. users
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("role", user_role, nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("register_or_emp_id", sa.String(50), nullable=True, unique=True),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("departments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("status", user_status, nullable=False, server_default="active"),
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_register_or_emp_id", "users", ["register_or_emp_id"], unique=True)
    op.create_index("ix_users_department_id", "users", ["department_id"])
    op.create_index("ix_users_status", "users", ["status"])
    op.create_index("ix_users_last_active_at", "users", ["last_active_at"])

    # 3. guide_profiles
    op.create_table(
        "guide_profiles",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("designation", sa.String(120), nullable=True),
        sa.Column("research_area", sa.String(255), nullable=True),
        sa.Column("office_hours", sa.String(180), nullable=True),
        sa.Column("max_groups", sa.SmallInteger(), nullable=False, server_default="5"),
        sa.Column("inactivity_alert_days", sa.SmallInteger(), nullable=False, server_default="7"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("max_groups >= 1 AND max_groups <= 30", name="ck_guide_profiles_max_groups"),
        sa.CheckConstraint(
            "inactivity_alert_days >= 1 AND inactivity_alert_days <= 90", name="ck_guide_profiles_alert_days"
        ),
    )

    # 4. groups
    op.create_table(
        "groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("label", sa.String(32), nullable=False),
        sa.Column(
            "guide_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("departments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("join_code", sa.String(24), nullable=False, unique=True),
        sa.Column("join_code_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("max_students", sa.SmallInteger(), nullable=False, server_default="5"),
        sa.Column("academic_term", sa.String(40), nullable=False, server_default="2026-27"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("max_students >= 1 AND max_students <= 20", name="ck_groups_max_students"),
    )
    op.create_index("ix_groups_guide_id", "groups", ["guide_id"])
    op.create_index("ix_groups_department_id", "groups", ["department_id"])
    op.create_index("ix_groups_join_code", "groups", ["join_code"], unique=True)
    op.create_index("ix_groups_guide_dept", "groups", ["guide_id", "department_id"])

    # 5. group_memberships
    op.create_table(
        "group_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("project_role", sa.String(100), nullable=True),
        sa.Column("joined_via", join_method, nullable=False, server_default="code"),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("group_id", "student_id", name="uq_group_memberships_group_student"),
    )
    op.create_index("ix_group_memberships_group_id", "group_memberships", ["group_id"])
    op.create_index("ix_group_memberships_student_id", "group_memberships", ["student_id"])

    # 6. projects
    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("tech_stack", postgresql.ARRAY(sa.String(60)), nullable=False, server_default="{}"),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("review_status", review_status, nullable=False, server_default="pending"),
        sa.Column("overall_completion_pct", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "overall_completion_pct >= 0 AND overall_completion_pct <= 100",
            name="ck_projects_overall_completion_pct",
        ),
    )
    op.create_index("ix_projects_group_id", "projects", ["group_id"], unique=True)
    op.create_index("ix_projects_review_status", "projects", ["review_status"])

    # 7. project_phases
    op.create_table(
        "project_phases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("weight_pct", sa.SmallInteger(), nullable=False),
        sa.Column("completion_pct", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.UniqueConstraint("project_id", "name", name="uq_project_phases_project_name"),
        sa.CheckConstraint("weight_pct >= 1 AND weight_pct <= 100", name="ck_project_phases_weight_pct"),
        sa.CheckConstraint("completion_pct >= 0 AND completion_pct <= 100", name="ck_project_phases_completion_pct"),
    )
    op.create_index("ix_project_phases_project_id", "project_phases", ["project_id"])

    # 8. progress_logs
    op.create_table(
        "progress_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "phase_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("project_phases.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "student_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("phase_completion_pct", sa.SmallInteger(), nullable=False),
        sa.Column("overall_before_pct", sa.SmallInteger(), nullable=False),
        sa.Column("overall_after_pct", sa.SmallInteger(), nullable=False),
        sa.Column("status", progress_status, nullable=False, server_default="in_progress"),
        sa.Column("summary_and_blockers", sa.Text(), nullable=False),
        sa.Column("artifact_url", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("phase_completion_pct >= 0 AND phase_completion_pct <= 100", name="ck_progress_logs_phase_pct"),
        sa.CheckConstraint("overall_before_pct >= 0 AND overall_before_pct <= 100", name="ck_progress_logs_overall_before"),
        sa.CheckConstraint("overall_after_pct >= 0 AND overall_after_pct <= 100", name="ck_progress_logs_overall_after"),
    )
    op.create_index("ix_progress_logs_project_id", "progress_logs", ["project_id"])
    op.create_index("ix_progress_logs_phase_id", "progress_logs", ["phase_id"])
    op.create_index("ix_progress_logs_student_id", "progress_logs", ["student_id"])
    op.create_index("ix_progress_logs_project_created", "progress_logs", ["project_id", "created_at"])

    # 9. guide_feedback
    op.create_table(
        "guide_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "guide_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "progress_log_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("progress_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verdict", review_status, nullable=False, server_default="on_track"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "acknowledged_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_guide_feedback_project_id", "guide_feedback", ["project_id"])
    op.create_index("ix_guide_feedback_guide_id", "guide_feedback", ["guide_id"])
    op.create_index("ix_guide_feedback_project_created", "guide_feedback", ["project_id", "created_at"])

    # 10. feedback_checklist_items
    op.create_table(
        "feedback_checklist_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "feedback_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("guide_feedback.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("is_done", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "completed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_feedback_checklist_items_feedback_id", "feedback_checklist_items", ["feedback_id"])

    # 11. audit_logs
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", user_role, nullable=False),
        sa.Column("action", sa.String(200), nullable=False),
        sa.Column("target_type", sa.String(60), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_summary", sa.String(255), nullable=False),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_actor_role", "audit_logs", ["actor_role"])
    op.create_index("ix_audit_logs_created_desc", "audit_logs", ["created_at"])

    # Strict 3-Role Integrity Trigger Function at the PostgreSQL Engine Level
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_user_role()
        RETURNS TRIGGER AS $$
        DECLARE
            actual_role user_role;
            target_user_id UUID;
            expected_role user_role := TG_ARGV[0]::user_role;
            col_name TEXT := TG_ARGV[1];
        BEGIN
            EXECUTE format('SELECT ($1).%I', col_name) INTO target_user_id USING NEW;
            IF target_user_id IS NULL THEN
                RETURN NEW;
            END IF;
            SELECT role INTO actual_role FROM users WHERE id = target_user_id;
            IF actual_role IS DISTINCT FROM expected_role THEN
                RAISE EXCEPTION 'Role violation on %.%: user % has role %, expected %',
                    TG_TABLE_NAME, col_name, target_user_id, actual_role, expected_role;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_guide_profiles_role
            BEFORE INSERT OR UPDATE OF user_id ON guide_profiles
            FOR EACH ROW EXECUTE FUNCTION enforce_user_role('guide', 'user_id');

        CREATE TRIGGER trg_groups_guide_role
            BEFORE INSERT OR UPDATE OF guide_id ON groups
            FOR EACH ROW EXECUTE FUNCTION enforce_user_role('guide', 'guide_id');

        CREATE TRIGGER trg_group_memberships_student_role
            BEFORE INSERT OR UPDATE OF student_id ON group_memberships
            FOR EACH ROW EXECUTE FUNCTION enforce_user_role('student', 'student_id');

        CREATE TRIGGER trg_progress_logs_student_role
            BEFORE INSERT OR UPDATE OF student_id ON progress_logs
            FOR EACH ROW EXECUTE FUNCTION enforce_user_role('student', 'student_id');

        CREATE TRIGGER trg_guide_feedback_guide_role
            BEFORE INSERT OR UPDATE OF guide_id ON guide_feedback
            FOR EACH ROW EXECUTE FUNCTION enforce_user_role('guide', 'guide_id');
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_guide_feedback_guide_role ON guide_feedback;
        DROP TRIGGER IF EXISTS trg_progress_logs_student_role ON progress_logs;
        DROP TRIGGER IF EXISTS trg_group_memberships_student_role ON group_memberships;
        DROP TRIGGER IF EXISTS trg_groups_guide_role ON groups;
        DROP TRIGGER IF EXISTS trg_guide_profiles_role ON guide_profiles;
        DROP FUNCTION IF EXISTS enforce_user_role();
        """
    )

    op.drop_table("audit_logs")
    op.drop_table("feedback_checklist_items")
    op.drop_table("guide_feedback")
    op.drop_table("progress_logs")
    op.drop_table("project_phases")
    op.drop_table("projects")
    op.drop_table("group_memberships")
    op.drop_table("groups")
    op.drop_table("guide_profiles")
    op.drop_table("users")
    op.drop_table("departments")

    op.execute("DROP TYPE IF EXISTS progress_status;")
    op.execute("DROP TYPE IF EXISTS review_status;")
    op.execute("DROP TYPE IF EXISTS join_method;")
    op.execute("DROP TYPE IF EXISTS user_status;")
    op.execute("DROP TYPE IF EXISTS user_role;")

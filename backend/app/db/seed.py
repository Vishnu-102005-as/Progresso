"""Idempotent seed script for Progresso Supabase database.

Creates default college departments and the bootstrap Admin account.
"""
from app.core.security import hash_password
from app.db.database import SessionLocal
from app.models import AuditLog, Department, User, UserRole, UserStatus

DEFAULT_DEPARTMENTS = [
    ("CSE", "Computer Science & Engineering"),
    ("ECE", "Electronics & Communication Engineering"),
    ("IT", "Information Technology"),
    ("MECH", "Mechanical Engineering"),
    ("AIDS", "Artificial Intelligence & Data Science"),
]

ADMIN_EMAIL = "admin@college.edu"
ADMIN_INITIAL_PASSWORD = "Admin@Progresso2026"


def seed() -> None:
    db = SessionLocal()
    try:
        created_depts = 0
        for code, name in DEFAULT_DEPARTMENTS:
            existing = db.query(Department).filter(Department.code == code).first()
            if not existing:
                db.add(Department(code=code, name=name))
                created_depts += 1
        db.flush()

        admin = db.query(User).filter(User.email == ADMIN_EMAIL).first()
        admin_created = False
        if not admin:
            admin = User(
                role=UserRole.admin,
                full_name="Progresso Admin",
                email=ADMIN_EMAIL,
                register_or_emp_id="ADM-001",
                password_hash=hash_password(ADMIN_INITIAL_PASSWORD),
                status=UserStatus.active,
                must_change_password=False,
            )
            db.add(admin)
            db.flush()
            db.add(
                AuditLog(
                    actor_id=admin.id,
                    actor_role=UserRole.admin,
                    action="Initialized Progresso database & bootstrap admin",
                    target_type="system",
                    target_id=admin.id,
                    target_summary=ADMIN_EMAIL,
                    metadata_json={"departments_seeded": len(DEFAULT_DEPARTMENTS)},
                )
            )
            admin_created = True

        db.commit()
        print(
            f"Seed complete: {created_depts} new departments added "
            f"(total {db.query(Department).count()}), "
            f"admin {'created' if admin_created else 'already exists'} ({ADMIN_EMAIL})."
        )
    finally:
        db.close()


if __name__ == "__main__":
    seed()

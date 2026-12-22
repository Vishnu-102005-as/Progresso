import re
import secrets

from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.seed import ADMIN_EMAIL, ADMIN_INITIAL_PASSWORD
from app.main import app
from app.models import AuditLog, Group, User

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
HEX8_RE = re.compile(r"^[0-9a-f]{8}$")

client = TestClient(app)


def assert_no_uuid_leak(resp) -> dict | list:
    raw = resp.text
    assert not UUID_RE.search(raw), f"Raw UUID leaked in response: {raw}"
    return resp.json()


def test_full_progresso_lifecycle_against_live_supabase() -> None:
    suffix = secrets.token_hex(3)
    guide_email = f"guide.{suffix}@college.edu"
    guide_emp = f"FAC-{suffix.upper()}"
    student_reg = f"22CSE{suffix.upper()}"
    student_email = f"student.{suffix}@college.edu"

    try:
        # 1. Live Supabase health check
        r = client.get("/api/health")
        assert r.status_code == 200, r.text
        assert assert_no_uuid_leak(r) == {"status": "ok", "database": "connected"}

        # 2. Admin login via opaque Auth hex prefix
        auth_base = f"/api/{settings.AUTH_ROUTE_HEX}"
        r = client.post(
            f"{auth_base}/login",
            json={"email_or_id": ADMIN_EMAIL, "password": ADMIN_INITIAL_PASSWORD, "role": "admin"},
        )
        assert r.status_code == 200, r.text
        admin_auth = assert_no_uuid_leak(r)
        assert HEX8_RE.match(admin_auth["user_ref"])
        admin_prefix = admin_auth["route_prefix"]
        assert settings.ADMIN_ROUTE_HEX in admin_prefix
        admin_headers = {"Authorization": f"Bearer {admin_auth['access_token']}"}

        # Wrong role login blocked
        r = client.post(
            f"{auth_base}/login",
            json={"email_or_id": ADMIN_EMAIL, "password": ADMIN_INITIAL_PASSWORD, "role": "student"},
        )
        assert r.status_code == 403

        # Tampered user_ref blocked
        r = client.get(f"/api/{settings.ADMIN_ROUTE_HEX}/deadbeef/overview", headers=admin_headers)
        assert r.status_code == 403

        # 3. Admin overview & departments
        r = client.get(f"{admin_prefix}/overview", headers=admin_headers)
        assert r.status_code == 200, r.text
        overview = assert_no_uuid_leak(r)
        assert overview["department_progress"]

        r = client.get(f"{admin_prefix}/departments", headers=admin_headers)
        assert r.status_code == 200
        depts = assert_no_uuid_leak(r)
        cse = next(d for d in depts if d["code"] == "CSE")
        assert HEX8_RE.match(cse["dept_ref"])

        # 4. Admin provisions a Guide with temporary password
        r = client.post(
            f"{admin_prefix}/guides",
            headers=admin_headers,
            json={
                "full_name": f"Dr. Test Guide {suffix}",
                "email": guide_email,
                "dept_ref": cse["dept_ref"],
                "employee_id": guide_emp,
                "max_groups": 4,
            },
        )
        assert r.status_code == 201, r.text
        created_guide = assert_no_uuid_leak(r)
        assert HEX8_RE.match(created_guide["guide_ref"])
        assert created_guide["must_change_password"] is True
        assert created_guide["status"] == "invited"
        temp_pass = created_guide["temporary_password"]

        # 5. Guide logs in with temp password -> locked out of workspace until password change
        r = client.post(
            f"{auth_base}/login",
            json={"email_or_id": guide_email, "password": temp_pass, "role": "guide"},
        )
        assert r.status_code == 200, r.text
        guide_auth = assert_no_uuid_leak(r)
        guide_prefix = guide_auth["route_prefix"]
        guide_auth_prefix = guide_auth["auth_prefix"]
        guide_headers = {"Authorization": f"Bearer {guide_auth['access_token']}"}
        assert guide_auth["must_change_password"] is True

        # Must be blocked from Guide dashboard before changing password
        r = client.get(f"{guide_prefix}/dashboard", headers=guide_headers)
        assert r.status_code == 403
        assert "PASSWORD_CHANGE_REQUIRED" in r.text

        # Guide activates permanent password
        new_guide_pass = "GuideSecure@2026"
        r = client.post(
            f"{guide_auth_prefix}/password",
            headers=guide_headers,
            json={"current_password": temp_pass, "new_password": new_guide_pass},
        )
        assert r.status_code == 200, r.text

        # Strict RBAC: Guide CANNOT access Admin routes
        r = client.get(f"/api/{settings.ADMIN_ROUTE_HEX}/{guide_auth['user_ref']}/overview", headers=guide_headers)
        assert r.status_code == 403

        # 6. Guide completes profile (80% -> 100%)
        r = client.put(
            f"{guide_prefix}/profile",
            headers=guide_headers,
            json={
                "designation": "Associate Professor",
                "research_area": "Computer Vision & Systems",
                "office_hours": "Mon & Wed 2-4 PM",
            },
        )
        assert r.status_code == 200, r.text
        prof = assert_no_uuid_leak(r)
        assert prof["profile_completion_pct"] == 100

        # 7. Guide creates a student group & rotates join code
        r = client.post(
            f"{guide_prefix}/groups",
            headers=guide_headers,
            json={"label": f"GT-{suffix.upper()}", "max_students": 5, "academic_term": "2026-27"},
        )
        assert r.status_code == 201, r.text
        grp = assert_no_uuid_leak(r)
        assert HEX8_RE.match(grp["group_ref"])
        join_code = grp["join_code"]

        r = client.post(
            f"{guide_prefix}/groups/{grp['group_ref']}/rotate-code",
            headers=guide_headers,
            json={"rotate": True},
        )
        assert r.status_code == 200, r.text
        rotated = assert_no_uuid_leak(r)
        assert rotated["join_code"] != join_code
        join_code = rotated["join_code"]

        # 8. Public student join-code verification
        r = client.post(f"{auth_base}/verify-code", json={"join_code": join_code})
        assert r.status_code == 200, r.text
        verified = assert_no_uuid_leak(r)
        assert verified["valid"] is True
        assert verified["group_label"] == grp["label"]

        # 9. Student registers and joins via code
        r = client.post(
            f"{auth_base}/join",
            json={
                "join_code": join_code,
                "full_name": f"Bala Test {suffix}",
                "register_number": student_reg,
                "email": student_email,
                "password": "StudentPass@2026",
                "project_role": "CV Pipeline Lead",
            },
        )
        assert r.status_code == 201, r.text
        st_auth = assert_no_uuid_leak(r)
        st_prefix = st_auth["route_prefix"]
        st_headers = {"Authorization": f"Bearer {st_auth['access_token']}"}
        assert HEX8_RE.match(st_auth["user_ref"])

        # Strict RBAC: Student CANNOT access Guide routes
        r = client.get(f"/api/{settings.GUIDE_ROUTE_HEX}/{st_auth['user_ref']}/dashboard", headers=st_headers)
        assert r.status_code == 403

        # 10. Student lists groups, creates project with weighted phases (40/40/20)
        r = client.get(f"{st_prefix}/groups", headers=st_headers)
        assert r.status_code == 200, r.text
        st_groups = assert_no_uuid_leak(r)
        assert len(st_groups) == 1
        st_group_ref = st_groups[0]["group_ref"]
        assert HEX8_RE.match(st_group_ref)
        # Session isolation: student's 8-hex alias is independent from guide's alias!
        assert st_group_ref != grp["group_ref"]

        r = client.post(
            f"{st_prefix}/groups/{st_group_ref}/project",
            headers=st_headers,
            json={
                "title": "Smart Attendance System",
                "abstract": "Edge classroom attendance tracker with low-light calibration.",
                "tech_stack": ["FastAPI", "React", "OpenCV"],
                "due_date": "2027-03-30",
                "phases": [
                    {"name": "Design", "weight_pct": 40},
                    {"name": "Development", "weight_pct": 40},
                    {"name": "Testing", "weight_pct": 20},
                ],
            },
        )
        assert r.status_code == 201, r.text
        st_dash = assert_no_uuid_leak(r)
        phases_by_name = {p["name"]: p["phase_ref"] for p in st_dash["phases"]}

        # 11. Student submits progress logs -> server recalculates exact 62% overall (90*0.4 + 55*0.4 + 20*0.2 = 62)
        for p_name, pct, st_val, note in [
            ("Design", 90, "on_track", "Screens designed and approved."),
            ("Development", 55, "in_progress", "Face capture works; calibrating low-light."),
            ("Testing", 20, "blocked", "Blocked on classroom C-204 low-light samples."),
        ]:
            r = client.post(
                f"{st_prefix}/groups/{st_group_ref}/logs",
                headers=st_headers,
                json={
                    "phase_ref": phases_by_name[p_name],
                    "phase_completion_pct": pct,
                    "status": st_val,
                    "summary_and_blockers": note,
                },
            )
            assert r.status_code == 201, r.text
            assert_no_uuid_leak(r)

        r = client.get(f"{st_prefix}/groups/{st_group_ref}/dashboard", headers=st_headers)
        assert r.status_code == 200
        st_dash = assert_no_uuid_leak(r)
        assert st_dash["overall_completion_pct"] == 62

        # 12. Guide inspects group detail & posts feedback + checklist
        r = client.get(f"{guide_prefix}/groups/{grp['group_ref']}", headers=guide_headers)
        assert r.status_code == 200, r.text
        g_detail = assert_no_uuid_leak(r)
        assert g_detail["overall_completion_pct"] == 62
        assert g_detail["latest_log"] is not None

        r = client.post(
            f"{guide_prefix}/groups/{grp['group_ref']}/feedback",
            headers=guide_headers,
            json={
                "message": "Good progress. Test with 20 low-light samples before Friday.",
                "verdict": "on_track",
                "log_ref": g_detail["latest_log"]["log_ref"],
                "checklist_items": ["Collect 20 low-light samples", "Apply CLAHE filter"],
            },
        )
        assert r.status_code == 201, r.text
        assert_no_uuid_leak(r)

        # 13. Student reads feedback, toggles checklist item, acknowledges feedback
        r = client.get(f"{st_prefix}/groups/{st_group_ref}/feedback", headers=st_headers)
        assert r.status_code == 200, r.text
        fbs = assert_no_uuid_leak(r)
        assert len(fbs) == 1
        fb_ref = fbs[0]["fb_ref"]
        item_ref = fbs[0]["checklist_items"][0]["item_ref"]

        r = client.patch(f"{st_prefix}/checklist/{item_ref}", headers=st_headers, json={"is_done": True})
        assert r.status_code == 200, r.text
        assert assert_no_uuid_leak(r)["is_done"] is True

        r = client.patch(f"{st_prefix}/feedback/{fb_ref}/ack", headers=st_headers)
        assert r.status_code == 200, r.text
        assert assert_no_uuid_leak(r)["acknowledged"] is True

        # 14. Admin inspects guide detail, analytics, and audit logs
        r = client.get(f"{admin_prefix}/guides/{created_guide['guide_ref']}", headers=admin_headers)
        assert r.status_code == 200, r.text
        g_alloc = assert_no_uuid_leak(r)
        assert len(g_alloc["groups"]) == 1
        assert g_alloc["groups"][0]["overall_completion_pct"] == 62

        r = client.get(f"{admin_prefix}/analytics", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert_no_uuid_leak(r)

        r = client.get(f"{admin_prefix}/audit?limit=10", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert len(assert_no_uuid_leak(r)) >= 3

        # 15. Logout purges session aliases & invalidates token immediately
        r = client.post(f"{st_auth['auth_prefix']}/logout", headers=st_headers)
        assert r.status_code == 200, r.text
        r = client.get(f"{st_prefix}/groups", headers=st_headers)
        assert r.status_code == 401

        client.post(f"{guide_auth_prefix}/logout", headers=guide_headers)
        client.post(f"{admin_auth['auth_prefix']}/logout", headers=admin_headers)
    finally:
        # Clean up temporary test records from live Supabase
        db = SessionLocal()
        try:
            test_users = (
                db.query(User)
                .filter(User.email.in_([guide_email, student_email]))
                .all()
            )
            test_user_ids = [u.id for u in test_users]
            if test_user_ids:
                db.query(Group).filter(Group.guide_id.in_(test_user_ids)).delete(synchronize_session=False)
                db.query(AuditLog).filter(AuditLog.actor_id.in_(test_user_ids)).delete(synchronize_session=False)
                db.query(AuditLog).filter(AuditLog.target_id.in_(test_user_ids)).delete(synchronize_session=False)
                db.query(User).filter(User.id.in_(test_user_ids)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

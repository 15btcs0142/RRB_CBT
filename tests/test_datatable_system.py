"""Comprehensive tests for the SHINE Reusable DataTable Engine & Admin List UIs."""

import datetime
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import core.database as core_db  # noqa: E402
import core.extensions as core_ext  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture()
def dt_client(tmp_path, monkeypatch):
    """Isolated SQLite DB seeded with students, teachers, questions, reattempts, audit logs, results, and test papers."""
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "dt_test.db"

    src = sqlite3.connect(orig_db)
    dst = sqlite3.connect(str(tmp_db))
    for (ddl,) in src.execute(
        "SELECT sql FROM sqlite_master WHERE type IN ('table', 'index') AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
    ).fetchall():
        if "_fts" in ddl:
            continue
        try:
            dst.execute(ddl)
        except sqlite3.OperationalError:
            pass
    dst.commit()
    dst.close()
    src.close()

    monkeypatch.setattr(core_ext, "DB_PATH", str(tmp_db), raising=False)
    monkeypatch.setattr(core_db, "DB_PATH", str(tmp_db), raising=False)

    app.config["TESTING"] = True
    core_db.init_db()

    conn = core_db.get_db()
    c = conn.cursor()

    # Teachers + assignment
    c.execute("INSERT INTO teachers (id, name, mobile, password, status) VALUES (1, 'Anita Sharma', '9876543210', 'pw', 'active')")
    c.execute("INSERT INTO teacher_assignments (teacher_id, class, section, subject, is_class_teacher) VALUES (1, '5', 'A', 'Mathematics', 1)")

    # 35 Students across Class 5-A and Class 6-B
    for i in range(1, 36):
        cls = "5" if i <= 25 else "6"
        sec = "A" if i <= 20 else "B"
        subj = "Mathematics" if cls == "5" else "Science"
        st = "Submitted" if i % 3 == 0 else ("In Progress" if i % 3 == 1 else "Not Started")
        c.execute(
            """INSERT INTO students
               (student_id, admission_no, name, class, section, subject, test_no, status, exam_started_at, system_name, ip)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (f"STU{i:03d}", f"ADM{1000+i}", f"Student {i:02d}", cls, sec, subj, "Test01", st, "2026-12-01 10:00:00", f"PC-{i}", f"10.0.0.{i}"),
        )
    c.execute("INSERT INTO student_class_lock (student_id, class, section) VALUES ('STU001', '5', 'A')")

    # 20 Questions (Mathematics & Science) + 1 Question Bank Item + 1 Question Bank Paper
    for i in range(1, 21):
        cls = "5" if i <= 12 else "6"
        subj = "Mathematics" if cls == "5" else "Science"
        q_txt = f"What is photosynthesis formula question {i}?" if i == 1 else f"Sample math question number {i} about fractions?"
        c.execute(
            """INSERT INTO questions
               (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, question_type, approved, board)
               VALUES (?, ?, 'A', ?, 'Test01', 'Ch01', ?, 'A1', 'B1', 'C1', 'D1', 'A', 'MCQ', ?, 'CBSE')""",
            (i, cls, subj, q_txt, 1 if i % 2 == 0 else 0),
        )
    c.execute("INSERT INTO question_bank_papers (id, uploaded_by, uploader_type, original_filename, board, class, subject, chapter, question_type, status) VALUES (1, 'admin', 'admin', 'sample.pdf', 'CBSE', '5', 'Mathematics', 'Ch1', 'MCQ', 'processed')")
    c.execute("INSERT INTO question_bank_items (id, paper_id, board, class, subject, chapter, topic, question_type, raw_question_text, raw_answer, approved) VALUES (1, 1, 'CBSE', '5', 'Mathematics', 'Fractions', 'Addition', 'MCQ', 'Add half plus quarter cleanly', '3/4', 1)")

    # Reattempt requests: 2 pending, 1 approved
    c.execute("INSERT INTO reattempt_requests (id, student_id, class, subject, status, answered_count, submission_reason) VALUES (1, 'STU001', '5', 'Mathematics', 'pending', 5, 'power_cut')")
    c.execute("INSERT INTO reattempt_requests (id, student_id, class, subject, status, answered_count, submission_reason) VALUES (2, 'STU002', '5', 'Mathematics', 'pending', 7, 'network_drop')")
    c.execute("INSERT INTO reattempt_requests (id, student_id, class, subject, status, answered_count, submission_reason) VALUES (3, 'STU003', '6', 'Science', 'approved', 10, 'manual')")

    # Results & Audit Logs & Test Paper
    c.execute("INSERT INTO results (student_id, name, class, section, subject, chapter, score, total_questions, percentage, test_date) VALUES ('STU003', 'Student 03', '5', 'A', 'Mathematics', 'Test01', 18, 20, 90.0, '2026-12-01 11:00:00')")
    c.execute("INSERT INTO audit_logs (user_type, user_id, action, target_table, target_id, ip_address) VALUES ('admin', 'admin', 'EXAM_START', 'exam_control', '1', '127.0.0.1')")
    c.execute("INSERT INTO test_papers (id, filename, class, section, subject, test_no, canonical_test_no, chapter, question_count, is_active, status, uploaded_by, uploader_type, board) VALUES (1, '5A_Math_Test01', '5', 'A', 'Mathematics', 'Test01', 'Test01', 'Fractions', 12, 1, 'active', 'admin', 'admin', 'CBSE')")

    conn.commit()
    conn.close()

    with app.test_client() as client:
        yield client


def _login_admin(client):
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True


def _login_teacher(client, tid=1, name="Anita Sharma"):
    with client.session_transaction() as sess:
        sess["teacher_logged_in"] = True
        sess["teacher_id"] = tid
        sess["teacher_name"] = name


def test_list_auth_and_role_guards(dt_client):
    # Unauthenticated -> 401
    r = dt_client.get("/admin/api/lists/students")
    assert r.status_code == 401

    # Teacher blocked on admin-only list -> 403
    _login_teacher(dt_client)
    assert dt_client.get("/admin/api/lists/students").status_code == 403
    assert dt_client.get("/admin/api/lists/audit_logs").status_code == 403

    # Teacher allowed & scoped on questions -> only Class 5 Mathematics (12 rows)
    r_q = dt_client.get("/admin/api/lists/questions")
    assert r_q.status_code == 200
    assert r_q.get_json()["total"] == 12

    # Admin sees all 20 questions and 35 students
    _login_admin(dt_client)
    assert dt_client.get("/admin/api/lists/questions").get_json()["total"] == 20
    assert dt_client.get("/admin/api/lists/students").get_json()["total"] == 35


def test_pagination_sorting_filtering_and_whitelist_security(dt_client):
    _login_admin(dt_client)

    # Default per_page=15 across 35 students -> 3 pages
    p1 = dt_client.get("/admin/api/lists/students?page=1&per_page=15&include_facets=1").get_json()
    assert p1["total"] == 35
    assert p1["total_pages"] == 3
    assert len(p1["items"]) == 15
    assert "classes" in p1["facets"]

    # Last page & out-of-range clamp
    p3 = dt_client.get("/admin/api/lists/students?page=99&per_page=15").get_json()
    assert p3["page"] == 3
    assert len(p3["items"]) == 5

    # Per-page clamp max=100
    p_max = dt_client.get("/admin/api/lists/students?per_page=999").get_json()
    assert p_max["per_page"] == 100
    assert len(p_max["items"]) == 35

    # Filters & Search
    flt = dt_client.get("/admin/api/lists/students?class=5&section=A&locked=1").get_json()
    assert flt["total"] == 1
    assert flt["items"][0]["student_id"] == "STU001"

    # Malicious SQL injection attempt in sort/dir falls back safely to whitelist default
    inj = dt_client.get("/admin/api/lists/students?sort=name;DROP TABLE students;--&dir=sideways").get_json()
    assert inj["status"] == "success"
    assert inj["total"] == 35
    assert inj["sort"] == "name"
    assert inj["dir"] == "asc"


def test_fts5_search_and_resilient_fallback(dt_client):
    _login_admin(dt_client)

    # Multi-char keyword hits questions_fts cleanly
    res = dt_client.get("/admin/api/lists/questions?q=photosynthesis").get_json()
    assert res["total"] == 1
    assert res["items"][0]["id"] == 1

    # Question bank FTS5 search
    qb = dt_client.get("/admin/api/lists/question_bank?q=quarter").get_json()
    assert qb["total"] == 1
    assert qb["items"][0]["id"] == 1

    # Special chars & syntax symbols never raise SQL error
    sym = dt_client.get("/admin/api/lists/questions?q=C%2B%2B%20AND%20%22(1/2)*%22").get_json()
    assert sym["status"] == "success"

    # Short 1-2 char LIKE fallback
    short = dt_client.get("/admin/api/lists/questions?q=10").get_json()
    assert short["total"] >= 1


def test_details_endpoints(dt_client):
    _login_admin(dt_client)

    det_stu = dt_client.get("/admin/api/lists/students/STU001").get_json()
    assert det_stu["status"] == "success"
    assert det_stu["record"]["class_locked"] == 1

    det_q = dt_client.get("/admin/api/lists/questions/1").get_json()
    assert det_q["status"] == "success"
    assert "photosynthesis" in det_q["record"]["question"]

    det_ra = dt_client.get("/admin/api/lists/reattempts/1").get_json()
    assert det_ra["status"] == "success"
    assert det_ra["record"]["student_id"] == "STU001"

    assert dt_client.get("/admin/api/lists/students/DOES_NOT_EXIST").status_code == 404
    assert dt_client.get("/admin/api/lists/unknown_list").status_code == 404


def test_bulk_ids_filter_mode_idempotency_and_partial_skip(dt_client):
    _login_admin(dt_client)

    # 1. Reattempts bulk approve in mode='ids' including 1 non-pending row -> skips non-pending cleanly
    tok = "tok_reattempt_1"
    r1 = dt_client.post(
        "/admin/api/lists/reattempts/bulk",
        json={"action": "approve", "mode": "ids", "ids": [1, 3], "token": tok, "params": {"mode": "resume", "extra_minutes": 5}},
    )
    d1 = r1.get_json()
    assert r1.status_code == 200
    assert d1["done"] == 1
    assert d1["skipped"] == 1

    # Same idempotency token replays without re-executing
    r_replay = dt_client.post(
        "/admin/api/lists/reattempts/bulk",
        json={"action": "approve", "mode": "ids", "ids": [1, 3], "token": tok},
    )
    assert r_replay.get_json().get("idempotent_replay") is True

    # 2. Questions bulk approve in mode='filter' excluding 1 ID
    # Class 6 has IDs 13..20 (odd ones 13, 15, 17, 19 have approved=0). Exclude id=13 -> approves 15, 17, 19 (3) and skips even ones.
    r_filt = dt_client.post(
        "/admin/api/lists/questions/bulk",
        json={"action": "approve", "mode": "filter", "filters": {"class": "6"}, "excluded_ids": [13], "token": "tok_q_filt"},
    )
    df = r_filt.get_json()
    assert r_filt.status_code == 200
    assert df["done"] == 3

    # 3. Students bulk unlock class & bulk delete
    r_unl = dt_client.post(
        "/admin/api/lists/students/bulk",
        json={"action": "unlock_class", "mode": "ids", "ids": ["STU001"], "token": "tok_unl_1"},
    )
    assert r_unl.get_json()["done"] == 1

    r_del = dt_client.post(
        "/admin/api/lists/students/bulk",
        json={"action": "delete", "mode": "ids", "ids": ["STU034", "STU035"], "token": "tok_del_1"},
    )
    assert r_del.get_json()["done"] == 2
    assert dt_client.get("/admin/api/lists/students").get_json()["total"] == 33


def test_converted_pages_render_zero_cdn_and_legacy_fallback(dt_client):
    _login_admin(dt_client)

    pages_strict_zero_cdn = [
        "/admin/students",
        "/admin/questions",
        "/admin/reattempt_requests",
        "/admin/audit_logs",
        "/question-bank",
        "/admin/results",
        "/admin/results_filter",
        "/admin/test_register",
        "/admin/test_papers",
        "/admin/schedule_test",
        "/admin/test_history",
        "/admin/test_reset_log",
        "/admin/teachers",
        "/admin/test_settings",
        "/admin/monitoring",
        "/admin/current_test_sessions",
        "/admin/students/bulk_upload_page",
        "/question-bank/review/1",
    ]
    for url in pages_strict_zero_cdn:
        resp = dt_client.get(url)
        assert resp.status_code == 200, f"Failed GET {url}"
        html = resp.get_data(as_text=True)
        assert "shine-dt-" in html, f"DataTable markup missing on {url}"
        assert "cdnjs.cloudflare.com" not in html, f"CDN found on {url}"
        assert "fonts.googleapis.com" not in html, f"Google Fonts CDN found on {url}"

        # Verify legacy=1 fallback also works cleanly
        sep = "&" if "?" in url else "?"
        leg = dt_client.get(f"{url}{sep}legacy=1")
        assert leg.status_code == 200, f"Failed legacy fallback GET {url}?legacy=1"

    # Also verify datatable static assets themselves have zero external URLs
    css_txt = (ROOT_DIR / "static" / "css" / "datatable.css").read_text(encoding="utf-8")
    js_txt = (ROOT_DIR / "static" / "js" / "datatable.js").read_text(encoding="utf-8")
    css_no_ns = css_txt.replace("http://www.w3.org/2000/svg", "")
    js_no_ns = js_txt.replace("http://www.w3.org/2000/svg", "")
    assert "http://" not in css_no_ns and "https://" not in css_no_ns
    assert "http://" not in js_no_ns and "https://" not in js_no_ns


def test_unified_shine_theme_pagination_and_credit_unescaping(dt_client):
    _login_admin(dt_client)

    # All tool & table pages across admin/shared portals must load SHINE assets and theme vars
    unified_urls = [
        "/admin/dashboard",
        "/admin/bulletins",
        "/admin/exam_sessions",
        "/admin/create_test",
        "/admin/create_test?category=coding_test",
        "/admin/settings",
        "/admin/test_reset",
        "/admin/class_report",
        "/admin/curriculum_blueprints",
        "/admin/student/responses/STU001",
        "/admin/unmatched_answers/Test01",
        "/descriptive_paper",
    ]
    for url in unified_urls:
        resp = dt_client.get(url)
        assert resp.status_code == 200, f"Failed GET {url}"
        html = resp.get_data(as_text=True)
        # Never render double-escaped &amp; inside developer_credit text
        assert "Gaurav Shukla &amp;amp; Team" not in html, f"Double-escaped ampersand in {url}"
        if url != "/admin/dashboard":
            assert "shine-unified" in html, f"Unified SHINE body class missing on {url}"
            assert "datatable.css" in html, f"Unified SHINE stylesheet missing on {url}"
            assert "site-theme-vars" in html, f"Theme vars missing on {url}"

    # Verify newly converted static tables mount ShineDataTable cleanly
    for url, marker in [
        ("/admin/bulletins", "bulletinsTableMount"),
        ("/admin/curriculum_blueprints", "syllabusTableMount"),
        ("/admin/student/responses/STU001", "responsesTableMount"),
        ("/admin/unmatched_answers/Test01", "unmatchedMount"),
    ]:
        html = dt_client.get(url).get_data(as_text=True)
        assert marker in html, f"Expected ShineDataTable mount '{marker}' on {url}"
        assert "ShineDataTable.create" in html, f"Missing ShineDataTable.create on {url}"

    # Verify theme_style_tag does not turn .admin-banner dark with unreadable dark child text
    ct_html = dt_client.get("/admin/create_test").get_data(as_text=True)
    assert "div.topbar, .admin-banner" not in ct_html

    # Verify Teacher portal pages also carry unified SHINE tables & zero errors
    with dt_client.session_transaction() as sess:
        sess.clear()
        sess["teacher_logged_in"] = True
        sess["teacher_id"] = 1
        sess["teacher_name"] = "Test Teacher"

    for url, marker in [
        ("/teacher/students", "teacherStudentsMount"),
        ("/teacher/coding_review", "applyCodingPaging"),
        ("/teacher/unmatched_answers/Test01", "unmatchedMount"),
    ]:
        resp = dt_client.get(url)
        assert resp.status_code == 200, f"Teacher GET {url} failed"
        html = resp.get_data(as_text=True)
        assert "shine-unified" in html, f"Unified SHINE missing on {url}"
        assert marker in html, f"Expected pagination/datatable marker '{marker}' on {url}"

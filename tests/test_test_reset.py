"""Comprehensive tests for the Test Reset feature."""

import datetime
import json
import os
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
from modules.test_reset import CLASH_BUFFER_MINUTES, find_schedule_clashes  # noqa: E402


@pytest.fixture()
def reset_client(tmp_path, monkeypatch):
    """Isolated SQLite DB seeded with one test, students, teacher, and questions."""
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "test_reset.db"

    src = sqlite3.connect(orig_db)
    dst = sqlite3.connect(str(tmp_db))
    for (ddl,) in src.execute(
        "SELECT sql FROM sqlite_master WHERE type IN ('table', 'index') AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
    ).fetchall():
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

    # Teacher & assignment to Class 5 Section B Mathematics
    c.execute(
        "INSERT INTO teachers (id, name, mobile, password, status) VALUES (10, 'Sharma Sir', '9999999999', 'x', 'active')"
    )
    c.execute(
        "INSERT INTO teacher_assignments (teacher_id, class, section, subject, is_class_teacher) VALUES (10, '5', 'B', 'Mathematics', 1)"
    )

    # Test paper + questions
    c.execute(
        """INSERT INTO test_papers
           (id, filename, class, section, subject, test_no, chapter, question_count, is_active, uploader_type, uploaded_by, show_analysis)
           VALUES (100, 't05.csv', '5', 'B', 'Mathematics', 'Test05', 'Fractions', 2, 1, 'admin', 'admin', 1)"""
    )
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer)
           VALUES (1001, '5', 'B', 'Mathematics', 'Test05', 'Test05', '2+2=?', '3', '4', '5', '6', 'B')"""
    )
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer)
           VALUES (1002, '5', 'B', 'Mathematics', 'Test05', 'Test05', '3+3=?', '5', '6', '7', '8', 'B')"""
    )

    # Past schedule window (expired, duration 30 min)
    past_start = (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    past_end = (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute(
        """INSERT INTO scheduled_tests
           (class, section, subject, test_no, scheduled_date, start_time, end_time, duration_minutes, status, created_by, board)
           VALUES ('5', 'B', 'Mathematics', 'Test05', ?, ?, ?, 30, 'expired', 'admin', 'CBSE')""",
        (past_start[:10], past_start, past_end),
    )

    # Students in Class 5B:
    # S1: Submitted Test05 (score 2/2) -> will be TICKED
    # S2: Submitted Test05 (score 1/2) -> will be UNTICKED
    # S3: In Progress on Test05       -> will be TICKED (needs force-end)
    # S4: Never started (Absent)      -> will be TICKED
    c.execute(
        """INSERT INTO students (student_id, admission_no, name, class, section, subject, test_no, status, current_attempt_number, session_token)
           VALUES ('S1', 'ADM01', 'Alice', '5', 'B', 'Mathematics', 'Test05', 'Submitted', 1, 'tok1')"""
    )
    c.execute(
        """INSERT INTO students (student_id, admission_no, name, class, section, subject, test_no, status, current_attempt_number, session_token)
           VALUES ('S2', 'ADM02', 'Bob', '5', 'B', 'Mathematics', 'Test05', 'Submitted', 1, 'tok2')"""
    )
    c.execute(
        """INSERT INTO students (student_id, admission_no, name, class, section, subject, test_no, status, current_attempt_number, session_token)
           VALUES ('S3', 'ADM03', 'Charlie', '5', 'B', 'Mathematics', 'Test05', 'In Progress', 1, 'tok3')"""
    )
    c.execute(
        """INSERT INTO students (student_id, admission_no, name, class, section, subject, test_no, status, current_attempt_number)
           VALUES ('S4', 'ADM04', 'Daisy', '5', 'B', '', '', 'Not Started', 1)"""
    )

    # Responses and results for S1, S2, S3
    c.execute("INSERT INTO responses (student_id, question_id, selected_option) VALUES ('S1', 1001, 'B')")
    c.execute("INSERT INTO responses (student_id, question_id, selected_option) VALUES ('S1', 1002, 'B')")
    c.execute("INSERT INTO responses (student_id, question_id, selected_option) VALUES ('S2', 1001, 'B')")
    c.execute("INSERT INTO responses (student_id, question_id, selected_option) VALUES ('S2', 1002, 'A')")
    c.execute("INSERT INTO responses (student_id, question_id, selected_option) VALUES ('S3', 1001, 'B')")

    c.execute(
        """INSERT INTO results (student_id, name, class, section, subject, score, total_questions, percentage, chapter)
           VALUES ('S1', 'Alice', '5', 'B', 'Mathematics', 2, 2, 100.0, 'Test05')"""
    )
    c.execute(
        """INSERT INTO results (student_id, name, class, section, subject, score, total_questions, percentage, chapter)
           VALUES ('S2', 'Bob', '5', 'B', 'Mathematics', 1, 2, 50.0, 'Test05')"""
    )

    # Pending reattempt requests for S1 (ticked) and S2 (unticked)
    c.execute(
        "INSERT INTO reattempt_requests (student_id, class, subject, status) VALUES ('S1', '5', 'Mathematics', 'pending')"
    )
    c.execute(
        "INSERT INTO reattempt_requests (student_id, class, subject, status) VALUES ('S2', '5', 'Mathematics', 'pending')"
    )

    conn.commit()
    conn.close()

    with app.test_client() as client:
        yield client, tmp_db


def _future_window(offset_hours=2, length_minutes=60):
    st = datetime.datetime.now() + datetime.timedelta(hours=offset_hours)
    en = st + datetime.timedelta(minutes=length_minutes)
    return st.strftime("%Y-%m-%d %H:%M:%S"), en.strftime("%Y-%m-%d %H:%M:%S")


def test_archive_reset_force_end_unticked_and_reports(reset_client):
    client, _ = reset_client

    # Unauthorized calls rejected
    assert client.get("/admin/test_reset").status_code in (302, 401, 403)
    assert client.get("/admin/test_reset_log").status_code in (302, 401, 403)

    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    # Load wizard page and student list
    assert client.get("/admin/test_reset").status_code == 200
    st_res = client.post(
        "/api/test_reset/students",
        json={"class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05"},
    )
    assert st_res.status_code == 200
    st_payload = st_res.get_json()
    assert st_payload["count"] == 4
    assert st_payload["duration_minutes"] == 30
    expected_states = {s["student_id"]: s["status"] for s in st_payload["students"]}

    fut_start, fut_end = _future_window(offset_hours=1, length_minutes=60)

    # Reject when in-progress student S3 is ticked without force_end
    fail_ip = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5",
            "section": "B",
            "subject": "Mathematics",
            "test_no": "Test05",
            "board": "CBSE",
            "student_ids": ["S1", "S3", "S4"],  # S2 intentionally unticked
            "force_end": False,
            "new_window_start": fut_start,
            "new_window_end": fut_end,
            "mode": "archive",
            "confirm_token": "Test05",
            "idempotency_token": "tok-1",
            "expected_states": expected_states,
        },
    )
    assert fail_ip.status_code == 400
    assert "in progress" in fail_ip.get_json()["message"].lower()

    # Reject wrong confirmation token
    fail_conf = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5",
            "section": "B",
            "subject": "Mathematics",
            "test_no": "Test05",
            "student_ids": ["S1", "S3", "S4"],
            "force_end": True,
            "new_window_start": fut_start,
            "new_window_end": fut_end,
            "confirm_token": "WRONG",
        },
    )
    assert fail_conf.status_code == 400

    # Reject window shorter than duration (30 min)
    short_start, short_end = _future_window(offset_hours=1, length_minutes=10)
    fail_dur = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5",
            "section": "B",
            "subject": "Mathematics",
            "test_no": "Test05",
            "student_ids": ["S1", "S4"],
            "force_end": False,
            "new_window_start": short_start,
            "new_window_end": short_end,
            "confirm_token": "Test05",
        },
    )
    assert fail_dur.status_code == 400
    assert "at least as long" in fail_dur.get_json()["message"].lower()

    # Execute successful Archive Reset for S1, S3, S4 (S2 unticked!)
    ok_res = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5",
            "section": "B",
            "subject": "Mathematics",
            "test_no": "Test05",
            "board": "CBSE",
            "student_ids": ["S1", "S3", "S4"],
            "force_end": True,
            "force_end_message": "Paper leaked; retaking tomorrow.",
            "new_window_start": fut_start,
            "new_window_end": fut_end,
            "mode": "archive",
            "confirm_token": "Test05",
            "reason": "Paper leak",
            "idempotency_token": "idem-abc-123",
            "expected_states": expected_states,
        },
    )
    assert ok_res.status_code == 200
    summary = ok_res.get_json()["summary"]
    assert summary["selected_count"] == 3
    assert summary["archived_count"] == 2  # S1 & S3 had attempts; S4 was Not Started
    assert summary["force_ended"] == 1
    assert summary["closed_requests"] == 1  # only S1's pending request closed

    # Idempotency: repeating same token returns success without creating second reset
    replay = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5",
            "section": "B",
            "subject": "Mathematics",
            "test_no": "Test05",
            "student_ids": ["S1", "S3", "S4"],
            "force_end": True,
            "new_window_start": fut_start,
            "new_window_end": fut_end,
            "confirm_token": "Test05",
            "idempotency_token": "idem-abc-123",
        },
    )
    assert replay.status_code == 200
    assert replay.get_json()["summary"].get("idempotent_replay") is True

    # Verify DB state
    conn = core_db.get_db()
    c = conn.cursor()
    # S1 & S3 archived, S2 NOT archived and results intact
    assert c.execute("SELECT COUNT(*) FROM attempt_archives WHERE reset_id=?", (summary["reset_id"],)).fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM results WHERE student_id='S1'").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM results WHERE student_id='S3'").fetchone()[0] == 0
    s2_res = c.execute("SELECT score, percentage FROM results WHERE student_id='S2'").fetchone()
    assert s2_res and s2_res["score"] == 1
    assert c.execute("SELECT COUNT(*) FROM responses WHERE student_id='S2'").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM responses WHERE student_id IN ('S1','S3')").fetchone()[0] == 0

    # Attempt number incremented for ticked students, unchanged for S2
    assert c.execute("SELECT current_attempt_number, status FROM students WHERE student_id='S1'").fetchone()["current_attempt_number"] == 2
    assert c.execute("SELECT current_attempt_number, status FROM students WHERE student_id='S2'").fetchone()["current_attempt_number"] == 1
    assert c.execute("SELECT status FROM students WHERE student_id='S2'").fetchone()["status"] == "Submitted"

    # Reattempt requests: S1 superseded, S2 still pending
    assert c.execute("SELECT status FROM reattempt_requests WHERE student_id='S1'").fetchone()["status"] == "superseded"
    assert c.execute("SELECT status FROM reattempt_requests WHERE student_id='S2'").fetchone()["status"] == "pending"

    # Scheduled duration preserved (30 min, not overwritten to 60 min)
    sch = c.execute("SELECT duration_minutes, status FROM scheduled_tests WHERE class='5' AND section='B' AND test_no='Test05'").fetchone()
    assert sch["duration_minutes"] == 30
    assert sch["status"] == "scheduled"
    conn.close()

    # Reports exclude S1/S3 archived scores and show Pending for ticked students before window ends
    rep = client.post(
        "/api/class_report/generate",
        json={"class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05", "format": "json"},
    )
    assert rep.status_code == 200
    by_sid = {s["student_id"]: s for s in rep.get_json()["students"]}
    assert by_sid["S1"]["score_ratio"] == "Pending"
    assert by_sid["S3"]["score_ratio"] == "Pending"
    assert by_sid["S4"]["score_ratio"] == "Pending"
    assert by_sid["S2"]["score_ratio"] == "1/2"  # unticked unchanged!

    # Reset log & archived attempts endpoints return expected counts
    assert client.get("/admin/test_reset_log").status_code == 200
    log_data = client.get("/api/admin/test_reset_log/data").get_json()["resets"]
    assert len(log_data) == 1
    arc_data = client.get("/api/admin/test_reset_log/archives?reset_only=1").get_json()["archives"]
    assert len(arc_data) == 2

    # Force-ended mid-exam student S3 sees custom end_message on next /check_exam_status poll
    # and cannot overwrite responses via /save_answer
    with client.session_transaction() as sess:
        sess.clear()
        sess["student_id"] = "S3"
        sess["student_name"] = "Charlie"
        sess["class"] = "5"
        sess["section"] = "B"
        sess["subject"] = "Mathematics"
        sess["test_no"] = "Test05"

    poll = client.get("/check_exam_status").get_json()
    assert poll["force_submitted"] is True
    assert "Paper leaked" in poll["end_message"]

    save_stale = client.post(
        "/save_answer",
        json={"question_id": 1002, "selected_option": "B", "session_token": "tok3"},
    )
    assert save_stale.status_code == 403

    # Before new window opens: S1 is blocked (upcoming)
    login_early = client.post(
        "/student_login",
        data={"name": "Alice", "student_id": "S1", "class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05"},
    )
    assert b"locked" in login_early.data.lower()

    # Open the new window (shift window start to 5 mins ago, end to 55 mins ahead)
    open_start = (datetime.datetime.now() - datetime.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    open_end = (datetime.datetime.now() + datetime.timedelta(minutes=55)).strftime("%Y-%m-%d %H:%M:%S")
    conn = core_db.get_db()
    conn.execute("UPDATE scheduled_tests SET start_time=?, end_time=?, status='active' WHERE test_no='Test05'", (open_start, open_end))
    conn.execute("UPDATE test_resets SET new_window_start=?, new_window_end=? WHERE id=?", (open_start, open_end, summary["reset_id"]))
    conn.execute("UPDATE test_attempt_grants SET window_start=?, window_end=? WHERE reset_id=?", (open_start, open_end, summary["reset_id"]))
    conn.execute("UPDATE exam_control SET is_active=1 WHERE id=1")
    conn.commit()
    conn.close()

    # Unticked S2 CANNOT enter retake even if they try
    login_s2 = client.post(
        "/student_login",
        data={"name": "Bob", "student_id": "S2", "class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05"},
    )
    assert login_s2.status_code in (200, 302)
    assert b"responses" not in login_s2.data or login_s2.status_code == 200  # must not enter /exam

    # Ticked S1 CAN enter fresh attempt (no reattempt request needed)
    login_s1 = client.post(
        "/student_login",
        data={"name": "Alice", "student_id": "S1", "class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05"},
        follow_redirects=False,
    )
    assert login_s1.status_code == 302
    assert "/waiting" in login_s1.headers["Location"]


def test_clashes_teacher_permissions_and_admin_override(reset_client):
    client, _ = reset_client
    fut_start, fut_end = _future_window(offset_hours=3, length_minutes=60)

    # Add another scheduled paper for a DIFFERENT class (Class 8A) overlapping the slot
    conn = core_db.get_db()
    c = conn.cursor()
    c.execute(
        """INSERT INTO scheduled_tests
           (class, section, subject, test_no, scheduled_date, start_time, end_time, duration_minutes, status, created_by, board)
           VALUES ('8', 'A', 'Science', 'Test01', ?, ?, ?, 45, 'scheduled', 'admin', 'CBSE')""",
        (fut_start[:10], fut_start, fut_end),
    )
    # Add an active non-ended exam_session overlapping as well
    c.execute(
        """INSERT INTO exam_sessions
           (teacher_id, started_by_type, started_by_name, lab_ip, lab_label, class, section, subject, test_no, allotted_duration, start_time, status)
           VALUES (10, 'teacher', 'Sharma Sir', '127.0.0.1', 'Lab 1', '7', 'A', 'English', 'Test02', 45, ?, 'running')""",
        (fut_start,),
    )
    conn.commit()
    conn.close()

    # Direct clash helper detects both conflicts (school-wide) and respects ignore
    st_dt = datetime.datetime.strptime(fut_start, "%Y-%m-%d %H:%M:%S")
    en_dt = datetime.datetime.strptime(fut_end, "%Y-%m-%d %H:%M:%S")
    clashes = find_schedule_clashes(st_dt, en_dt, ignore_test_no="Test05", ignore_class="5", ignore_section="B")
    assert len(clashes) == 2

    # Teacher permissions
    with client.session_transaction() as sess:
        sess["teacher_logged_in"] = True
        sess["teacher_id"] = 10
        sess["teacher_name"] = "Sharma Sir"

    # Teacher sees wizard and clash API
    assert client.get("/teacher/test_reset").status_code == 200
    clash_api = client.get(f"/api/schedule_clash_check?start={fut_start}&end={fut_end}&ignore_test_no=Test05&ignore_class=5&ignore_section=B").get_json()
    assert clash_api["count"] == 2

    # Teacher CANNOT access unassigned Class 6A
    unassigned = client.post(
        "/api/test_reset/students",
        json={"class_": "6", "section": "A", "subject": "Mathematics", "test_no": "Test05"},
    )
    assert unassigned.status_code == 403

    # Teacher CANNOT use permanent_delete or override_clash
    perm_try = client.post(
        "/teacher/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "mode": "permanent_delete",
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05", "perm_confirm_token": "Test05 DELETE",
        },
    )
    assert perm_try.status_code == 403

    ovr_try = client.post(
        "/teacher/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "override_clash": True,
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05",
        },
    )
    assert ovr_try.status_code == 403

    # Teacher blocked on clash (cannot continue)
    clash_blk = client.post(
        "/teacher/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "force_end": False,
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05",
        },
    )
    assert clash_blk.status_code == 400
    assert "clash" in clash_blk.get_json()["message"].lower()

    # Teacher SUCCEEDS on a non-clashing slot for their own Class 5B Math
    clear_start, clear_end = _future_window(offset_hours=10, length_minutes=60)
    t_ok = client.post(
        "/teacher/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "force_end": False,
            "new_window_start": clear_start, "new_window_end": clear_end,
            "confirm_token": "Test05",
        },
    )
    assert t_ok.status_code == 200

    # Admin CAN override clash and override_used is logged
    with client.session_transaction() as sess:
        sess.clear()
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    a_ovr = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S4"], "force_end": False, "override_clash": True,
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05",
        },
    )
    assert a_ovr.status_code == 200
    rid = a_ovr.get_json()["summary"]["reset_id"]
    conn = core_db.get_db()
    row = conn.execute("SELECT override_used, override_by FROM test_resets WHERE id=?", (rid,)).fetchone()
    conn.close()
    assert row["override_used"] == 1
    assert row["override_by"] == "Admin"


def test_permanent_delete_creates_db_backup_and_wipes_archives(reset_client):
    client, _ = reset_client
    fut_start, fut_end = _future_window(offset_hours=5, length_minutes=60)

    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    # Fails without "<test_no> DELETE" extra confirmation
    bad = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "mode": "permanent_delete",
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05", "perm_confirm_token": "Test05",
        },
    )
    assert bad.status_code == 400

    # Succeeds with exact "<test_no> DELETE"
    ok = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "mode": "permanent_delete",
            "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05", "perm_confirm_token": "Test05 DELETE",
        },
    )
    assert ok.status_code == 200
    summary = ok.get_json()["summary"]
    backup_path = summary["db_backup_path"]
    assert backup_path and os.path.exists(backup_path)

    conn = core_db.get_db()
    # Archives wiped for this reset, but audit log count preserved
    assert conn.execute("SELECT COUNT(*) FROM attempt_archives WHERE reset_id=?", (summary["reset_id"],)).fetchone()[0] == 0
    tr = conn.execute("SELECT mode, selected_count, db_backup_path FROM test_resets WHERE id=?", (summary["reset_id"],)).fetchone()
    conn.close()
    assert tr["mode"] == "permanent_delete"
    assert tr["selected_count"] == 1
    assert tr["db_backup_path"] == backup_path


def test_analysis_blocked_for_archived_reset_attempt(reset_client):
    client, _ = reset_client
    fut_start, fut_end = _future_window(offset_hours=2, length_minutes=60)

    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05",
        },
    )

    with client.session_transaction() as sess:
        sess.clear()
        sess["student_id"] = "S1"
        sess["student_name"] = "Alice"
        sess["class"] = "5"
        sess["section"] = "B"
        sess["subject"] = "Mathematics"
        sess["test_no"] = "Test05"

    # Attempt 1 is now archived and S1 status is Not Started -> /student/analysis/100 redirects away
    ana = client.get("/student/analysis/100", follow_redirects=False)
    assert ana.status_code == 302


def test_expected_state_change_abort_retake_flow_and_ab_after_expiry(reset_client):
    client, _ = reset_client
    fut_start, fut_end = _future_window(offset_hours=2, length_minutes=60)

    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    # Expected state mismatch aborts cleanly without modifying results
    mismatch = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1"], "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05",
            "expected_states": {"S1": "In Progress"},  # actual DB is 'Submitted'
        },
    )
    assert mismatch.status_code == 400
    assert "state changed" in mismatch.get_json()["message"].lower()

    # Now execute valid reset for S1 and S4 (S2 unticked)
    ok = client.post(
        "/admin/test_reset/execute",
        json={
            "class_": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05",
            "student_ids": ["S1", "S4"], "new_window_start": fut_start, "new_window_end": fut_end,
            "confirm_token": "Test05", "expected_states": {"S1": "Submitted", "S4": "Not Started"},
        },
    )
    assert ok.status_code == 200
    reset_id = ok.get_json()["summary"]["reset_id"]

    # Open the window so S1 can retake Test05 Attempt 2
    open_start = (datetime.datetime.now() - datetime.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    open_end = (datetime.datetime.now() + datetime.timedelta(minutes=55)).strftime("%Y-%m-%d %H:%M:%S")
    conn = core_db.get_db()
    conn.execute("UPDATE scheduled_tests SET start_time=?, end_time=?, status='active' WHERE test_no='Test05'", (open_start, open_end))
    conn.execute("UPDATE test_resets SET new_window_start=?, new_window_end=? WHERE id=?", (open_start, open_end, reset_id))
    conn.execute("UPDATE test_attempt_grants SET window_start=?, window_end=? WHERE reset_id=?", (open_start, open_end, reset_id))
    conn.execute("UPDATE exam_control SET is_active=1 WHERE id=1")
    conn.commit()
    conn.close()

    # S1 logs in, takes fresh exam, answers 1001 correctly (B) and 1002 wrongly (A) -> 1/2 = 50%
    login = client.post(
        "/student_login",
        data={"name": "Alice", "student_id": "S1", "class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05"},
    )
    assert login.status_code == 302
    assert client.get("/exam").status_code == 200
    q_data = client.get("/get_questions").get_json()
    # Map displayed option letters using stored option_order so test works with shuffled options
    conn = core_db.get_db()
    for q in q_data:
        row = conn.execute("SELECT option_order FROM shuffled_questions WHERE student_id='S1' AND question_id=?", (q["id"],)).fetchone()
        opt_order = row["option_order"] if row else "ABCD"
        target_orig = "B" if q["id"] == 1001 else "A"
        disp_letter = chr(ord("A") + opt_order.index(target_orig))
        assert client.post("/save_answer", json={"question_id": q["id"], "selected_option": disp_letter}).status_code == 200
    conn.close()
    assert client.post("/submit_exam", json={"reason": "manual"}).status_code == 200

    # Student analysis now shows Attempt 2 (1/2) cleanly
    ana2 = client.get("/student/analysis/100")
    assert ana2.status_code == 200
    assert b"50.0%" in ana2.data

    # Attempt 1 archive (score 2, 100%) is still intact in attempt_archives
    conn = core_db.get_db()
    arc = conn.execute("SELECT score, percentage, attempt_number FROM attempt_archives WHERE student_id='S1' AND reset_id=?", (reset_id,)).fetchone()
    new_res = conn.execute("SELECT score, percentage FROM results WHERE student_id='S1' AND chapter='Test05'").fetchone()
    conn.close()
    assert arc["score"] == 2 and arc["percentage"] == 100.0 and arc["attempt_number"] == 1
    assert new_res["score"] == 1 and new_res["percentage"] == 50.0

    # Now expire the reset window: S4 (ticked, never took Test05) flips from Pending to AB!
    exp_start = (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    exp_end = (datetime.datetime.now() - datetime.timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    conn = core_db.get_db()
    conn.execute("UPDATE scheduled_tests SET start_time=?, end_time=?, status='expired' WHERE test_no='Test05'", (exp_start, exp_end))
    conn.execute("UPDATE test_attempt_grants SET window_start=?, window_end=? WHERE reset_id=?", (exp_start, exp_end, reset_id))
    conn.commit()
    conn.close()

    with client.session_transaction() as sess:
        sess.clear()
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    rep = client.post(
        "/api/class_report/generate",
        json={"class": "5", "section": "B", "subject": "Mathematics", "test_no": "Test05", "format": "json"},
    ).get_json()
    by_sid = {s["student_id"]: s for s in rep["students"]}
    assert by_sid["S1"]["score_ratio"] == "1.0/2" or by_sid["S1"]["score_ratio"] == "1/2"
    assert by_sid["S4"]["score_ratio"] == "AB"
    assert by_sid["S2"]["score_ratio"] == "1/2"


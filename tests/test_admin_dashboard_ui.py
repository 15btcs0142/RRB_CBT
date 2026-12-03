"""Verification tests for the restored original Admin Dashboard UI and Branding theme."""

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
def admin_client(tmp_path, monkeypatch):
    """Isolated SQLite DB Flask test client for Admin Dashboard verification."""
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "admin_dashboard_ui.db"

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
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["admin_logged_in"] = True
            sess["admin_username"] = "admin"
        yield client


def test_admin_dashboard_renders_original_ui_and_branding_theme(admin_client):
    """Ensure /admin/dashboard renders cleanly with the original UI and dynamic Branding theme vars."""
    # Empty state render
    res_empty = admin_client.get("/admin/dashboard")
    assert res_empty.status_code == 200
    html_empty = res_empty.data.decode("utf-8")
    assert "No students enrolled yet" in html_empty
    assert "No tests created yet" in html_empty

    # Populate sample students & tests
    conn = core_db.get_db()
    conn.execute(
        "INSERT INTO students (student_id, name, class, section) VALUES ('1001', 'Asha', '10', 'A')"
    )
    conn.execute(
        "INSERT INTO students (student_id, name, class, section) VALUES ('1002', 'Ravi', '10', 'B')"
    )
    conn.execute(
        "INSERT INTO students (student_id, name, class, section) VALUES ('1003', 'Neha', '12', 'A')"
    )
    conn.execute(
        """INSERT INTO test_papers
           (filename, class, section, subject, test_no, chapter, question_count, is_active, uploader_type, uploaded_by)
           VALUES ('p1.pdf', '10', 'A', 'Physics', 'T01', 'Optics', 10, 1, 'admin', 'admin')"""
    )
    conn.execute(
        """INSERT INTO test_papers
           (filename, class, section, subject, test_no, chapter, question_count, is_active, uploader_type, uploaded_by)
           VALUES ('p2.pdf', '12', 'A', 'Chemistry', 'T02', 'Acids', 15, 1, 'admin', 'admin')"""
    )
    conn.commit()
    conn.close()

    res = admin_client.get("/admin/dashboard")
    assert res.status_code == 200
    html = res.data.decode("utf-8")

    # Original UI + Branding theme bindings preserved
    expected_fragments = [
        'id="site-theme-vars"',
        "var(--theme-sidebar-bg",
        'class="break-item"',
        'id="pageTitle"',
        'id="notifBell"',
        'id="notifBadge"',
        'id="notifPanel"',
        'id="reattemptBadgeSide"',
        'id="dashboardSummaryBody"',
        'id="dashboardTotalRegistered"',
        'id="startExamForm"',
        'id="adminExamStatusText"',
        'id="adminExamDuration"',
        'id="negValRow"',
        'id="btnSaveMaintenance"',
        'id="maintenanceToggle"',
        "Class 10",
        "Physics",
    ]
    for frag in expected_fragments:
        assert frag in html, f"Missing expected fragment: {frag}"

    # Verify Adminator-specific redesign markup is absent
    assert 'id="panelQuickSearch"' not in html
    assert "initCardTilt3D" not in html

    # Verify all existing navigation panels remain intact
    expected_panels = [
        'data-panel="dashboard"',
        'data-panel="exam-control"',
        'data-panel="exam-sessions"',
        'data-panel="questions"',
        'data-panel="reattempts"',
        'data-panel="teachers"',
        'data-panel="notice"',
        'data-panel="test-register"',
        'data-panel="test-papers"',
        'data-panel="test-settings"',
        'data-panel="curriculum-blueprints"',
        'data-panel="test-generator"',
        'data-panel="coding-generator"',
        'data-panel="test-scheduler"',
        'data-panel="students"',
        'data-panel="class-report"',
        'data-panel="current-test-sessions"',
        'data-panel="monitoring"',
        'data-panel="evaluation"',
        'data-panel="advanced-filter"',
        'data-panel="descriptive-paper"',
        'data-panel="test-history"',
        'data-panel="branding"',
        'data-panel="audit-logs"',
    ]
    for panel_attr in expected_panels:
        assert panel_attr in html, f"Missing nav panel: {panel_attr}"


def test_admin_login_split_screen_ui_and_auth(admin_client):
    """Verify split-screen admin login UI renders and authenticates cleanly."""
    with admin_client.session_transaction() as sess:
        sess.clear()

    res = admin_client.get("/admin")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    for frag in [
        'class="split-shell"',
        'class="brand-panel"',
        'class="form-panel"',
        'class="hero-wordmark"',
        'CONVENT',
        'SCHOOL',
        '#000000',
        'class="btn-signin"',
        'name="username"',
        'name="password"',
    ]:
        assert frag in html

    # Invalid password renders error alert cleanly
    bad = admin_client.post("/admin", data={"username": "admin", "password": "wrong"})
    assert bad.status_code == 200
    assert b"Invalid credentials" in bad.data

    # Valid credentials redirect to /admin/dashboard
    ok = admin_client.post("/admin", data={"username": "admin", "password": "admin123"}, follow_redirects=False)
    assert ok.status_code == 302
    assert "/admin/dashboard" in ok.headers["Location"]


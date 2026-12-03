"""Tests for Admin Test Settings screen fit, persistence, and allow_student_pause / show_analysis toggles."""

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
def settings_client(tmp_path, monkeypatch):
    """Isolated 0-row SQLite DB client for Admin Test Settings verification."""
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "test_settings.db"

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
        yield client


def test_admin_test_settings_ui_layout_and_toggle_persistence(settings_client):
    """Verify responsive layout markup, iframe chrome hiding, and saving show_analysis + allow_student_pause."""
    conn = core_db.get_db()
    c = conn.cursor()
    c.execute(
        """INSERT INTO test_papers
           (filename, class, section, subject, test_no, chapter, question_count, is_active, uploader_type, uploaded_by)
           VALUES ('paper1.pdf', '10', 'A', 'Physics', 'T01', 'Optics', 25, 1, 'admin', 'admin')"""
    )
    paper_id = c.lastrowid
    conn.commit()
    conn.close()

    # Unauthorized API call returns 401
    assert settings_client.post(f"/api/admin/test_settings/{paper_id}", json={"show_analysis": 1}).status_code == 401

    with settings_client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "admin"

    # Page renders cleanly with responsive workspace & both toggles
    res = settings_client.get(f"/admin/test_settings/{paper_id}")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "workspace-grid" in html
    assert "is-iframe" in html
    assert "overflow-x: auto" in html
    assert 'id="showAnalysisToggle"' in html
    assert 'id="allowPauseToggle"' in html
    assert "selectPaperInPlace" in html

    # Persist both show_analysis and allow_student_pause
    save_res = settings_client.post(
        f"/api/admin/test_settings/{paper_id}",
        json={"show_analysis": 1, "allow_student_pause": 1},
    )
    assert save_res.status_code == 200
    payload = save_res.get_json()
    assert payload["show_analysis"] is True
    assert payload["allow_student_pause"] is True

    # Reload from DB and verify persisted flags
    conn = core_db.get_db()
    row = conn.execute("SELECT show_analysis, allow_student_pause FROM test_settings WHERE test_paper_id=?", (paper_id,)).fetchone()
    tp = conn.execute("SELECT show_analysis, allow_student_pause FROM test_papers WHERE id=?", (paper_id,)).fetchone()
    conn.close()
    assert row["show_analysis"] == 1 and row["allow_student_pause"] == 1
    assert tp["show_analysis"] == 1 and tp["allow_student_pause"] == 1

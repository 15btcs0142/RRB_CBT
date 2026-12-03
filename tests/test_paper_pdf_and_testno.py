"""Tests for Test No dropdown menus and unified Image 2 Paper Review / PDF format."""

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
def paper_client(tmp_path, monkeypatch):
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "paper_pdf_test.db"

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

    c.execute("INSERT INTO teachers (id, name, mobile, password, status) VALUES (1, 'Anita Sharma', '9876543210', 'pw', 'active')")
    c.execute("INSERT INTO teacher_assignments (teacher_id, class, section, subject, is_class_teacher) VALUES (1, '5', 'A', 'Mathematics', 1)")

    c.execute(
        "INSERT INTO students (student_id, admission_no, name, class, section, subject, test_no, status) VALUES ('STU001', 'ADM101', 'Aarav', '5', 'A', 'Mathematics', 'Test01', 'Submitted')"
    )

    # Multiple Test Nos to check natural sorting and exact matching
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, question_type, approved, board)
           VALUES (1, '5', 'A', 'Mathematics', 'Test01', 'Numbers', 'What is 2 + 2?', '3', '4', '5', '6', 'B', 'MCQ', 1, 'CBSE')"""
    )
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, question_type, approved, board)
           VALUES (2, '5', 'A', 'Mathematics', 'Test10', 'Algebra', 'Solve x+1=3', '1', '2', '3', '4', 'B', 'MCQ', 1, 'CBSE')"""
    )
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, question_type, approved, board)
           VALUES (3, '6', 'B', 'Science', 'Test02', 'Plants', 'Leaves make food?', 'True', 'False', '', '', 'True', 'true_false', 1, 'CBSE')"""
    )
    c.execute(
        """INSERT INTO questions (id, class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, question_type, approved, board)
           VALUES (4, '5', 'A', 'Mathematics', 'Test010', 'Decimals', '0.5 + 0.5 = ?', '0', '1', '2', '3', 'B', 'MCQ', 1, 'CBSE')"""
    )

    c.execute(
        """INSERT INTO test_papers (id, filename, class, section, subject, test_no, canonical_test_no, chapter, question_count, is_active, status, uploaded_by, uploader_type, board)
           VALUES (1, '5A_Mathematics_Test01', '5', 'A', 'Mathematics', 'Test01', 'Test01', 'Numbers', 1, 1, 'active', 'admin', 'admin', 'CBSE')"""
    )

    c.execute(
        """INSERT INTO results (id, student_id, name, class, section, subject, chapter, score, total_questions, percentage, test_date)
           VALUES (1, 'STU001', 'Aarav', '5', 'A', 'Mathematics', 'Test01', 1, 1, 100.0, '2026-12-01 10:00:00')"""
    )

    c.execute(
        """INSERT INTO test_generation_history (id, teacher_id, class, section, subject, chapter, test_no, output_mode, total_questions, mcq_count, remark)
           VALUES (1, '1', '5', 'A', 'Mathematics', 'Numbers', 'Test01', 'cbt', 1, 1, 'Unit test')"""
    )
    desc_snap = json.dumps({
        "meta": {"school_name": "RRB Test School", "class": "5", "section": "A", "subject": "Mathematics", "topic": "Fractions", "paper_type": "Descriptive Paper", "duration": "2 Hours", "max_marks": "10", "is_graded": True},
        "paper": {"sections": [{"section_label": "Section A", "section_title": "Short Questions", "marks_per_question": 2, "questions": [{"number": 1, "question": "Define a proper fraction."}]}]},
    })
    c.execute(
        """INSERT INTO test_generation_history (id, teacher_id, class, section, subject, chapter, test_no, output_mode, total_questions, short_count, paper_json, remark)
           VALUES (2, '1', '5', 'A', 'Mathematics', 'Fractions', '', 'print', 1, 1, ?, 'Descriptive')""",
        (desc_snap,),
    )

    conn.commit()
    conn.close()

    with app.test_client() as client:
        yield client


def _login_admin(client):
    with client.session_transaction() as sess:
        sess.clear()
        sess["admin_logged_in"] = True


def _login_teacher(client, tid=1):
    with client.session_transaction() as sess:
        sess.clear()
        sess["teacher_logged_in"] = True
        sess["teacher_id"] = tid
        sess["teacher_name"] = "Anita Sharma"


def test_test_numbers_dropdown_api_and_ui_elements(paper_client):
    # Unauthenticated blocked
    assert paper_client.get("/api/questions/test_numbers").status_code == 401

    # Teacher only sees assigned Class 5 Mathematics Test Nos
    _login_teacher(paper_client)
    r_t = paper_client.get("/api/questions/test_numbers")
    assert r_t.status_code == 200
    t_nos = r_t.get_json()["test_numbers"]
    assert "Test01" in t_nos and "Test10" in t_nos
    assert "Test02" not in t_nos  # Class 6 Science excluded for Teacher 1

    # Admin sees all sorted naturally
    _login_admin(paper_client)
    r_all = paper_client.get("/api/questions/test_numbers")
    assert r_all.status_code == 200
    all_nos = r_all.get_json()["test_numbers"]
    assert all_nos == ["Test01", "Test02", "Test10", "Test010"]

    # Class/subject filter on dropdown API
    r_flt = paper_client.get("/api/questions/test_numbers?class=6&subject=Science")
    assert r_flt.get_json()["test_numbers"] == ["Test02"]

    # Questions DataTable facets & exact test_no filtering (Test01 does not leak Test010)
    r_q_facets = paper_client.get("/admin/api/lists/questions?include_facets=1&test_no=Test01").get_json()
    assert r_q_facets["total"] == 1
    assert r_q_facets["items"][0]["test_no"] == "Test01"
    assert r_q_facets["facets"]["tests"] == ["Test01", "Test02", "Test10", "Test010"]

    # UI renders <select id="paperTestNo"> and <select name="test_no" id="schedTestNo">
    q_html = paper_client.get("/admin/questions").get_data(as_text=True)
    assert '<select id="paperTestNo">' in q_html
    assert 'list="qTestNoList"' in q_html
    assert "refreshPaperTestNos()" in q_html

    sch_html = paper_client.get("/admin/schedule_test").get_data(as_text=True)
    assert '<select name="test_no" id="schedTestNo"' in sch_html


def test_unified_image2_paper_views_and_pdfs_across_panel(paper_client):
    _login_admin(paper_client)

    # 1. Questions modal -> Open Paper View (/admin/generate_question_paper) uses Image 2 paper_review.html
    v1 = paper_client.get("/admin/generate_question_paper?class=5&section=A&subject=Mathematics&test_no=Test01")
    assert v1.status_code == 200
    html1 = v1.get_data(as_text=True)
    assert "paper-sheet" in html1
    assert "meta-grid" in html1
    assert "SECTION A" in html1
    assert "Show Answers &amp; Solutions" in html1
    assert "Print QP (Student)" in html1
    assert "Print with Answers" in html1
    assert "/api/paper/1/pdf?with_answers=0" in html1

    # Dynamic params with no matching test_papers row (paper.id == 0) links cleanly to /api/paper/pdf?...
    v_dyn = paper_client.get("/admin/paper/review?class=6&section=B&subject=Science&test_no=Test02")
    assert v_dyn.status_code == 200
    html_dyn = v_dyn.get_data(as_text=True)
    assert "/api/paper/0/pdf" not in html_dyn
    assert "/api/paper/pdf?" in html_dyn

    # Direct PDF downloads in Image 2 format
    for pdf_url in [
        "/admin/generate_question_paper?class=5&section=A&subject=Mathematics&test_no=Test01&format=download_pdf",
        "/api/test_papers/1/pdf?format=download_pdf",
        "/api/paper/1/pdf?with_answers=0",
        "/api/paper/1/pdf?with_answers=1",
        "/api/paper/pdf?class=6&section=B&subject=Science&test_no=Test02&with_answers=0",
        "/api/test_generation_history/1/pdf",
        "/api/test_generation_history/2/pdf",
    ]:
        rp = paper_client.get(pdf_url)
        assert rp.status_code == 200, f"Failed PDF GET {pdf_url}"
        assert rp.mimetype == "application/pdf"
        assert rp.data.startswith(b"%PDF")

    # 2. Test Papers PDF button view & Test History print_preview view render Image 2
    for view_url in [
        "/api/test_papers/1/pdf",
        "/api/test_generation_history/1/print_preview",
        "/api/test_generation_history/2/print_preview",
    ]:
        rv = paper_client.get(view_url)
        assert rv.status_code == 200, f"Failed view GET {view_url}"
        vh = rv.get_data(as_text=True)
        assert "paper-sheet" in vh or "sheet" in vh
        assert "meta-grid" in vh

    # 3. Report PDFs share Image 2 header/table theme and return valid PDFs
    rep_view = paper_client.get("/admin/export/results?class=5&subject=Mathematics&format=pdf")
    assert rep_view.status_code == 200
    assert "paper-sheet" in rep_view.get_data(as_text=True)

    rep_exp = paper_client.get("/admin/export/results?class=5&subject=Mathematics&format=pdf&download=pdf")
    assert rep_exp.status_code == 200 and rep_exp.data.startswith(b"%PDF")

    rep_cls_html = paper_client.post(
        "/api/class_report/generate",
        json={"class": "5", "section": "A", "subject": "Mathematics", "format": "pdf"},
    )
    assert rep_cls_html.status_code == 200
    assert "paper-sheet" in rep_cls_html.get_data(as_text=True)

    rep_cls = paper_client.post(
        "/api/class_report/generate",
        json={"class": "5", "section": "A", "subject": "Mathematics", "format": "download_pdf"},
    )
    assert rep_cls.status_code == 200 and rep_cls.data.startswith(b"%PDF")

    _login_teacher(paper_client)
    t_print = paper_client.get("/teacher/print_test/1")
    assert t_print.status_code == 200
    assert "paper-sheet" in t_print.get_data(as_text=True)

    t_stu_pdf = paper_client.get("/teacher/generate_student_report/STU001")
    assert t_stu_pdf.status_code == 200 and t_stu_pdf.data.startswith(b"%PDF")

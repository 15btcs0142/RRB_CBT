"""Tests for Board Curriculum loading, Blueprint CRUD, Question repository CRUD, and PDF/DOCX/DOC exports."""

import io
import json
import sqlite3
import sys
from pathlib import Path

import docx
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import core.database as core_db  # noqa: E402
import core.extensions as core_ext  # noqa: E402
import curriculum_blueprints  # noqa: E402
import curriculum_data  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture()
def isolated_client(tmp_path, monkeypatch):
    """Run every test against a fresh 0-row temporary SQLite DB with full schema + official seeds."""
    orig_db = str(core_ext.DB_PATH)
    tmp_db = tmp_path / "test_curriculum.db"

    # Copy schema DDL only (no production rows) so ALTER/migration assumptions hold cleanly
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
    monkeypatch.setattr(curriculum_data, "_get_curriculum_db_conn", lambda: core_db.get_db())

    app.config["TESTING"] = True
    core_db.init_db()
    with app.test_client() as client:
        yield client


def _login_admin(client):
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True
        sess["admin_username"] = "test_admin"


def test_curriculum_loaders_handle_all_boards_and_non_numeric_classes(isolated_client):
    """Verify board normalization for ICSE / ISC, State Board, and string class labels."""
    icse_classes = curriculum_data.get_classes_for_board("ICSE / ISC")
    state_classes = curriculum_data.get_classes_for_board("State / Other Board")
    cbse_classes = curriculum_data.get_classes_for_board("CBSE")
    assert "10" in cbse_classes
    assert "10" in icse_classes
    assert "10" in state_classes

    # Subjects and topics load cleanly across boards even with 'Class 10' / '10th'
    icse_subjs = curriculum_data.get_subjects_for_class("10th", "ICSE / ISC")
    assert len(icse_subjs) > 0
    state_chs = curriculum_data.get_chapters_and_topics("Class 10", "Science", "State / Other Board")
    assert len(state_chs) > 0

    # Non-numeric classes never crash blueprint lookup
    bp_icse = curriculum_blueprints.get_official_blueprint("ICSE / ISC", "10th", "Physics")
    bp_isc = curriculum_blueprints.get_official_blueprint("ICSE / ISC", "Class 12", "Physics")
    bp_state = curriculum_blueprints.get_official_blueprint("State / Other Board", "10th", "Mathematics")
    assert bp_icse and bp_icse["max_marks"] == 80
    assert bp_isc and bp_isc["max_marks"] == 70
    assert bp_state and bp_state["max_marks"] == 80


def test_admin_auth_enforced_on_curriculum_admin_routes(isolated_client):
    """Unauthenticated requests must be rejected with 401/302."""
    r_api = isolated_client.get("/api/admin/blueprints")
    assert r_api.status_code == 401

    r_page = isolated_client.get("/admin/curriculum_blueprints")
    assert r_page.status_code in (302, 401)


def test_admin_blueprint_crud_reflects_in_generator_api(isolated_client):
    """Admin edits/creations in board_blueprints immediately drive /api/curriculum/blueprint."""
    _login_admin(isolated_client)

    # Seeded official blueprints exist right after init_db()
    list_resp = isolated_client.get("/api/admin/blueprints?board=CBSE&class_level=10&subject=Science")
    assert list_resp.status_code == 200
    data = list_resp.get_json()
    assert data["status"] == "success"
    assert len(data["blueprints"]) >= 1

    # Create a custom State Board Class 10 blueprint
    create_payload = {
        "board": "State / Other Board",
        "class_level": "10",
        "subject": "Science",
        "exam_type": "Pre-Board",
        "title": "State Board Class 10 Science Custom Blueprint",
        "duration": "2.5 Hours",
        "max_marks": 60,
        "sections": [
            {"label": "Section A", "type": "mcq", "title": "MCQs", "count": 10, "marks": 1},
            {"label": "Section B", "type": "vs", "title": "Very Short", "count": 5, "marks": 2},
            {"label": "Section C", "type": "sh", "title": "Short Answer", "count": 5, "marks": 4},
            {"label": "Section D", "type": "lg", "title": "Long Answer", "count": 4, "marks": 5},
        ],
    }
    cr = isolated_client.post("/api/admin/blueprints", json=create_payload)
    assert cr.status_code == 200
    bp_id = cr.get_json()["id"]

    # Paper generator /api/curriculum/blueprint returns the admin-configured counts & marks
    gen_resp = isolated_client.get("/api/curriculum/blueprint?board=State+%2F+Other+Board&class=10th&subject=Science&exam=Pre-Board")
    assert gen_resp.status_code == 200
    gen_data = gen_resp.get_json()
    assert gen_data["blueprint"]["source"] in ("db", "database")
    assert gen_data["form_counts"]["mcq_count"] == 10
    assert gen_data["form_counts"]["vs_count"] == 5
    assert gen_data["form_counts"]["sh_marks"] == 4
    assert gen_data["form_counts"]["max_marks"] == 60
    assert gen_data["form_counts"]["duration"] == "2.5 Hours"

    # Update blueprint
    create_payload["id"] = bp_id
    create_payload["duration"] = "3 Hours"
    create_payload["sections"][0]["count"] = 12
    upd = isolated_client.post("/api/admin/blueprints", json=create_payload)
    assert upd.status_code == 200
    assert upd.get_json()["blueprint"]["total_questions"] == 26

    # Delete custom blueprint
    d_resp = isolated_client.delete(f"/api/admin/blueprints/{bp_id}")
    assert d_resp.status_code == 200

    # Reset defaults succeeds cleanly
    rst = isolated_client.post("/api/admin/blueprints/reset_defaults")
    assert rst.status_code == 200


def test_admin_syllabus_chapters_add_edit_hide_restore(isolated_client):
    """Admin can add custom chapters, hide built-in chapters, and restore them, synced with /api/curriculum/topics."""
    _login_admin(isolated_client)

    # Add a custom chapter
    add_res = isolated_client.post(
        "/api/admin/curriculum_chapters",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": "Custom Optics Lab Module",
            "topics": ["Lens Maker Formula", "Prism Dispersion"],
            "sort_order": 99,
        },
    )
    assert add_res.status_code == 200
    chapters = add_res.get_json()["chapters"]
    names = [c["chapter"] for c in chapters if c["is_active"]]
    assert "Custom Optics Lab Module" in names

    # Check public /api/curriculum/topics returns the added chapter
    pub = isolated_client.get("/api/curriculum/topics?board=CBSE&class=10&subject=Science")
    assert pub.status_code == 200
    pub_names = [c["chapter"] for c in pub.get_json()["chapters"]]
    assert "Custom Optics Lab Module" in pub_names

    # Hide a built-in chapter if present
    builtin = next((c for c in chapters if c["source"] == "builtin"), None)
    assert builtin is not None
    hide_res = isolated_client.post(
        "/api/admin/curriculum_chapters/delete",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": builtin["chapter"],
            "action": "delete",
        },
    )
    assert hide_res.status_code == 200
    pub_after_hide = [c["chapter"] for c in isolated_client.get("/api/curriculum/topics?board=CBSE&class=10&subject=Science").get_json()["chapters"]]
    assert builtin["chapter"] not in pub_after_hide

    # Restore built-in chapter
    rest_res = isolated_client.post(
        "/api/admin/curriculum_chapters/delete",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": builtin["chapter"],
            "action": "restore",
        },
    )
    assert rest_res.status_code == 200
    pub_after_restore = [c["chapter"] for c in isolated_client.get("/api/curriculum/topics?board=CBSE&class=10&subject=Science").get_json()["chapters"]]
    assert builtin["chapter"] in pub_after_restore


def test_admin_questions_crud_and_view_pdf_docx_doc_exports(isolated_client):
    """Admin can add/delete questions with 2D offline diagrams and export customizable View, PDF, DOCX, and DOC."""
    _login_admin(isolated_client)

    # Pick an existing CBSE Class 10 Science blueprint
    bps = isolated_client.get("/api/admin/blueprints?board=CBSE&class_level=10&subject=Science").get_json()["blueprints"]
    bp_id = bps[0]["id"]

    # Invalid diagram JSON must return HTTP 400 clearly
    bad_q = isolated_client.post(
        "/api/admin/curriculum_questions/add",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": "Light - Reflection and Refraction",
            "question_type": "MCQ",
            "question": "Bad diagram question",
            "options": ["A", "B", "C", "D"],
            "answer": "A",
            "diagram": {"type": "nonexistent_diagram_type"},
        },
    )
    assert bad_q.status_code == 400

    # Valid question with offline triangle diagram in `questions` table
    add_mcq = isolated_client.post(
        "/api/admin/curriculum_questions/add",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": "Light - Reflection and Refraction",
            "question_type": "MCQ",
            "question": "Find the hypotenuse of a right triangle with legs 3 cm and 4 cm.",
            "options": ["5 cm", "6 cm", "7 cm", "12 cm"],
            "answer": "5 cm",
            "explanation": "By Pythagoras theorem: sqrt(3^2 + 4^2) = 5.",
            "diagram": {"type": "triangle", "sides": [3, 4, 5], "caption": "Right triangle ABC"},
        },
    )
    assert add_mcq.status_code == 200
    mcq_id = add_mcq.get_json()["id"]

    # Valid descriptive SA question in `question_bank_items`
    add_sa = isolated_client.post(
        "/api/admin/curriculum_questions/add",
        json={
            "board": "CBSE",
            "class_level": "10",
            "subject": "Science",
            "chapter": "Carbon and its Compounds",
            "question_type": "SA",
            "question": "Draw the structural ring diagram of benzene ($C_6H_6$).",
            "answer": "Alternating single and double bonds in a hexagonal 6-carbon ring.",
            "diagram": {"type": "benzene", "caption": "Benzene ring"},
        },
    )
    assert add_sa.status_code == 200
    sa_id = add_sa.get_json()["id"]

    # List questions via Admin API
    qlist = isolated_client.get("/api/admin/curriculum_questions?board=CBSE&class_level=10&subject=Science")
    assert qlist.status_code == 200
    items = qlist.get_json()["questions"]
    assert any(q["source"] == "questions" and q["id"] == mcq_id for q in items)
    assert any(q["source"] == "bank" and q["id"] == sa_id for q in items)

    qs = "include_chapters=1&include_questions=1&include_answers=1&match_blueprint=1"

    # 1. Printable HTML View
    r_view = isolated_client.get(f"/admin/curriculum_blueprint/{bp_id}/view?{qs}")
    assert r_view.status_code == 200
    assert b"Right triangle ABC" in r_view.data

    # 2. PDF Export
    r_pdf = isolated_client.get(f"/admin/curriculum_blueprint/{bp_id}/export/pdf?{qs}")
    assert r_pdf.status_code == 200
    assert r_pdf.mimetype == "application/pdf"
    assert r_pdf.data.startswith(b"%PDF")

    # 3. DOCX Export with embedded 300 DPI inline diagrams
    r_docx = isolated_client.get(f"/admin/curriculum_blueprint/{bp_id}/export/docx?{qs}")
    assert r_docx.status_code == 200
    doc = docx.Document(io.BytesIO(r_docx.data))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "hypon" not in full_text.lower()  # sanity
    assert "pythagoras" in full_text.lower() or "hypotenuse" in full_text.lower()
    assert len(doc.inline_shapes) >= 2  # triangle + benzene both rendered cleanly

    # 4. DOC Export (MS Word HTML)
    r_doc = isolated_client.get(f"/admin/curriculum_blueprint/{bp_id}/export/doc?{qs}")
    assert r_doc.status_code == 200
    assert "application/msword" in r_doc.mimetype

    # Delete both created questions cleanly
    assert isolated_client.delete(f"/api/admin/curriculum_questions/{mcq_id}?source=questions").status_code == 200
    assert isolated_client.delete(f"/api/admin/curriculum_questions/{sa_id}?source=bank").status_code == 200


def test_descriptive_paper_has_loadCurriculumSubjects_and_blueprint_sync():
    """Static regression check verifying loadCurriculumSubjects, server blueprint sync, and custom Other type in descriptive_paper.html."""
    tpl = (ROOT_DIR / "templates" / "descriptive_paper.html").read_text(encoding="utf-8")
    assert "async function loadCurriculumSubjects(cls, board)" in tpl
    assert "/api/curriculum/subjects" in tpl
    assert "/api/curriculum/blueprint" in tpl
    assert 'id="customQTypeSelect"' in tpl
    assert 'value="__other__"' in tpl
    assert 'id="customQTypeManual"' in tpl


def test_blueprint_attempt_any_choice_math_and_custom_question_type(isolated_client):
    """Out of 6 Q attempt any 4 calculates 100 marks (not 130) and custom Question Types round-trip cleanly."""
    _login_admin(isolated_client)

    # Case 1: Explicit attempt=4 + Instruction="Attempt Any Four", Count=6, Marks=15 -> 20 + 20 + 60 = 100 (NOT 130)
    # Also includes a manual Question Type ("Program Output Tracing")
    payload = {
        "board": "ICSE",
        "class_level": "10",
        "subject": "Computer Applications",
        "exam_type": "Board Exam",
        "title": "ICSE Class 10 Computer Applications (Attempt Any 4 in Sec B)",
        "duration": "2 Hours",
        "max_marks": 100,
        "sections": [
            {"label": "Section A (Compulsory)", "type": "mcq", "title": "Question 1: Java Theory", "count": 20, "attempt": 20, "marks": 1},
            {"label": "Section A (Compulsory)", "type": "custom", "custom_type": "Code Tracing & Output", "type_label": "Code Tracing & Output", "title": "Question 2: Code Tracing", "count": 10, "attempt": 10, "marks": 2},
            {"label": "Section B", "type": "lg", "title": "Complete Java Programs", "count": 6, "marks": 15, "instruction": "Attempt Any Four"},
        ],
    }
    resp = isolated_client.post("/api/admin/blueprints", json=payload)
    assert resp.status_code == 200
    bp = resp.get_json()["blueprint"]
    assert bp["total_questions"] == 36
    assert bp["attempt_questions"] == 34
    assert bp["total_marks"] == 100
    assert bp["printed_marks"] == 130
    assert bp["sections"][1]["type"] == "custom"
    assert bp["sections"][1]["type_label"] == "Code Tracing & Output"
    assert bp["sections"][2]["attempt"] == 4
    assert bp["sections"][2]["subtotal"] == 60

    # Verify /api/curriculum/blueprint passes effective marks (100), attempt_counts, and custom_sections
    gen = isolated_client.get("/api/curriculum/blueprint?board=ICSE&class=10&subject=Computer+Applications&exam=Board+Exam").get_json()
    fc = gen["form_counts"]
    assert fc["lg_count"] == 6
    assert fc["attempt_counts"]["lg"] == 4
    assert fc["effective_marks"] == 100
    assert len(fc["custom_sections"]) == 1
    assert fc["custom_sections"][0]["type"] == "Code Tracing & Output"

    # Verify Admin Add Question accepts a custom manual question type and exports preserve 100 Marks
    q_add = isolated_client.post(
        "/api/admin/curriculum_questions/add",
        json={
            "board": "ICSE / ISC",
            "class_level": "10",
            "subject": "Computer Applications",
            "chapter": "Constructors",
            "question_type": "Code Tracing & Output",
            "question": "Predict the output of Math.ceil(-4.6).",
            "answer": "-4.0",
        },
    )
    assert q_add.status_code == 200
    q_list = isolated_client.get("/api/admin/curriculum_questions?board=ICSE+%2F+ISC&class_level=10&subject=Computer+Applications&question_type=Code+Tracing+%26+Output").get_json()["questions"]
    assert len(q_list) == 1
    assert q_list[0]["question_type"] == "CODE TRACING & OUTPUT"

    # Check View & DOCX export preserve custom type label & Grand Total = 100 (not 130)
    r_view = isolated_client.get(f"/admin/curriculum_blueprint/{bp['id']}/view?include_questions=1")
    assert r_view.status_code == 200
    assert b"Code Tracing &amp; Output" in r_view.data or b"Code Tracing & Output" in r_view.data

    r_docx = isolated_client.get(f"/admin/curriculum_blueprint/{bp['id']}/export/docx")
    assert r_docx.status_code == 200
    doc = docx.Document(io.BytesIO(r_docx.data))
    tbl_texts = [c.text.strip() for row in doc.tables[0].rows for c in row.cells]
    assert "Code Tracing & Output" in tbl_texts
    assert doc.tables[0].rows[-1].cells[-1].text.strip() == "100"
    assert doc.tables[0].rows[-1].cells[3].text.strip() == "36"
    assert doc.tables[0].rows[-1].cells[4].text.strip() == "34"

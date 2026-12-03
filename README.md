# RRB CBT — Unified SHINE Edition (v1.22)

**On-Premise & LAN-First Computer-Based Test (CBT), AI Paper Studio, and School Examination Platform**

RRB CBT is a Flask + SQLite examination and assessment platform built for schools (**Admin**, **Teacher**, and **Student** portals). It runs reliably over local school Wi-Fi/LAN **without internet or CDN dependencies** during exams, while supporting multi-provider AI paper synthesis, offline 2D diagram generation, printable PDF/Word papers, live lab proctoring, and fast paginated administration across thousands of records.

---

## ✨ Key Features & Capabilities

### 1. Unified SHINE Admin & Teacher UI + Zero-CDN DataTable Engine
Every large table and review queue across Admin and Teacher portals uses one unified, offline-safe UI component (`static/js/datatable.js`, `static/css/datatable.css`, `templates/_datatable.html`, `core/list_engine.py`, `modules/admin_lists.py`):
- **Server-Side Pagination (`/admin/api/lists/<name>`)**: Loads only the current page (`10 / 15 / 20 / 25 / 50 / 100` rows, default `15`) so tables with thousands of questions, students, logs, or results open smoothly.
- **Fast Search & Filtering**: SQLite **FTS5** full-text search on `questions` and `question_bank` with safe fallback, whitelisted multi-filter dropdowns + date ranges, sortable columns, DB indexes, and `AbortController` race-condition protection.
- **Columns & Details Drawer**: Toggle visible columns per list (remembered in browser storage), keep filters/page/sort in URL query parameters across refreshes, and click the eye icon or any row to open an on-demand **Detail Drawer** (`/admin/api/lists/<name>/<id>`).
- **Bulk Selection & Safe Batch Actions (`/admin/api/lists/<name>/bulk`)**: Per-page selection, Shift-click range selection, cross-page **"Select all N matching rows"** filter mode, idempotency tokens, and per-item partial-skip summaries (`Reattempts`, `Questions`, `Students`, `Results`, `Test Settings`, `Bulk Student Upload`, `Question Bank Review`, `Test Reset`).
- **One-Screen Fit & Unified Chrome**: Wrapped multi-line cells (`.shine-dt-wrap-cell`) prevent horizontal overflow on dense multi-column screens, redundant nested headers auto-hide inside the Admin dashboard iframe (`is-iframe`), contrast & developer credit (`&`) rendering are normalized, and `?legacy=1` fallback views (`templates/legacy/`) remain intact.
- **Zero External CDNs**: All table icons (inline SVG), scripts, and CSS run 100% offline.

**Converted & Paginated Pages:**
- **Admin**: Dashboard Summary (`admin_dashboard.html`), Students (`manage_students.html`), Bulk Student Upload Review (`bulk_upload_students.html`), Questions (`questions.html`), Question Bank (`question_bank.html`) & Upload Review (`question_bank_review.html`), Reattempt Requests (`reattempt_requests.html`), Teachers (`admin_teachers.html`), Notice Board (`admin_bulletins.html`), Official Test Register (`admin_test_register.html`), Test Papers & Shared Docs (`test_papers.html`), Test Settings (`admin_test_settings.html`), Board Blueprints & Syllabus (`admin_curriculum_blueprints.html`), Test Scheduler (`scheduled_tests.html`), Test Reset Wizard (`admin_test_reset.html`), Reset Log & Archived Attempts (`admin_reset_log.html`), Live Monitoring (`monitoring.html`), Current Test Sessions (`current_test_sessions.html`), Results (`results.html`), Advanced Filter (`results_filter.html`), Student Response Viewer (`student_responses.html`), Audit Logs (`admin_audit_logs.html`), Paper & Test History (`teacher_test_history.html`).
- **Teacher**: My Students & Analytics Modal (`teacher_students.html`), Coding Draft Review (`coding_review.html`), Unmatched Typed Answers Review (`unmatched_answers.html`), Questions, Reattempts, Test Papers, Test Scheduler, and Paper History.

---

### 2. Board Blueprints, Curriculum Syllabus Manager & Descriptive Paper Studio
- **Board Blueprints Manager (`/admin/curriculum_blueprints`)**: Create, edit, clone, hide, or restore official **CBSE**, **ICSE / ISC**, and **State Board** blueprints (`curriculum_blueprints.py`, `modules/curriculum_admin.py`).
- **Live Syllabus & Chapter Editor**: Add, customize, or hide syllabus chapters & topic chips per board/class/subject; edits sync immediately into Question Bank and Paper Generators.
- **Attempt-Any Choice Math & Custom Question Types**: Supports internal choices (`Printed Qs` vs `Attempt Qs`) and manual *"Other"* section types cleanly in mark totals and exports.
- **Descriptive Paper & Worksheet Studio (`/descriptive_paper`)**: Generate structured Descriptive Papers, DPPs, Practice Sets, Worksheets, and Question Banks using AI or the NCERT Exemplar Extractor (`exemplar_extractor.py`), with live preview and `.docx` / `.doc` / PDF export.

---

### 3. Unified Printable Paper & PDF Engine + Test No Dropdowns
- **Unified Image-2 Print & PDF Layout (`templates/paper_review.html`)**: Clean school letterhead, metadata grid, section dividers, toggle between **Student Question Paper** and **Answer Key & Solutions**, inline editing, and print-ready WeasyPrint PDF downloads across Question Bank (`/admin/generate_question_paper`), Test Papers (`/api/test_papers/<id>/pdf`), Paper Viewer (`/api/paper/<id>/pdf`), Paper History (`/api/test_generation_history/<id>/pdf`), Class Reports (`/api/class_report/generate`), and Export Results (`export_results_pdf.html`).
- **Searchable Test No Dropdowns**: Dynamically populated from `/api/questions/test_numbers` inside Questions printable paper modals (`questions.html`) and Test Scheduler (`scheduled_tests.html`).

---

### 4. Offline Programmatic 2D Diagram Engine & Multi-Provider AI Failover
- **300-DPI Offline 2D Diagrams (`diagrams/`, `docx_diagrams.py`, `DIAGRAMS.md`)**: Deterministically renders crisp technical figures straight into HTML, PDF, and Word `.docx` papers with zero internet:
  - **Physics**: Electric circuits (Schemdraw), ray/lens optics, kinematics/graphs, pulleys & mechanics.
  - **Chemistry**: 2D molecular structures from SMILES (RDKit), atomic/orbital schematics.
  - **Mathematics**: Function plots powered by an AST-safe math expression evaluator (`diagrams/safe_expr.py`), triangles, circles, coordinate geometry, Venn diagrams.
  - **Computer Science**: Logic gates and flowcharts.
  - **Biology**: Labelled diagrams from bundled local assets.
- **Multi-Provider AI Text & Vision Failover (`core/ai_providers.py`, `ai_tool_advisor.py`)**: Cascading fallback across **Google Gemini**, **Hugging Face**, **OpenRouter**, **DeepSeek**, **OpenAI**, and **Claude**, including vision fallback for extracting textbook/PDF questions and diagrams.

---

### 5. Live Lab Control, Test Register, Scheduler & 5-Step Test Reset Wizard
- **Official Test Register (`/admin/test_register`)**: Central registry tracking test numbers, boards, classes/sections, paper types, creators, approvals, active/deleted status, student attempt counts, Excel export, and **Sequence Gap View** (`test_register_manager.py`, `modules/test_register.py`).
- **Live Lab Sessions & Exam Control (`/admin/exam_sessions`)**: Per-teacher isolated exam labs with live student counters, duration extension, end controls, and Emergency Global Stop (`modules/admin_core.py`).
- **Test Scheduler & Clash Detection (`/admin/schedule_test`)**: Schedule timed exam windows per class/section/subject with automatic clash checks and reschedule/cancel controls (`modules/scheduler.py`).
- **5-Step Test Reset Wizard & Archives (`/admin/test_reset`, `/admin/test_reset_log`)**:
  - Archive attempts before reset or perform Permanent Delete (with automated SQLite database backup).
  - Safely force-ends active attempts, supports teacher permission scoping + admin overrides, schedules fresh windows, and marks unsubmitted students as `AB` (Absent) after scheduled window expiry (`modules/test_reset.py`, `exam_lifecycle.py`).
- **Test Settings (`/admin/test_settings`)**: Per-paper toggles for post-exam analysis visibility and student pause permissions, individually or in bulk.

---

### 6. Expanded Question Types, Coding Exams, Scientific Calculator & Answer Safety Net
- **Question Types & Auto-Evaluation (`evaluation.py`, `excel_question_manager.py`, `static/js/question_types_creation.js`)**: MCQ, Assertion-Reason, True/False, Fill-in-the-Blank, and One-Word typed answers with flexible normalization and fuzzy matching, plus Excel/CSV import (`validators.py`).
- **Post-Exam Unmatched Answer Safety Net (`/admin/unmatched_answers/<test_no>`, `/teacher/unmatched_answers/<test_no>`)**: Review unmatched typed student responses and click **Accept as Alternate** to add alternate keys and automatically re-evaluate scores for affected students.
- **Coding Test Generator & Review (`/admin/create_test?category=coding_test`, `/teacher/coding_review`, `/coding_exam_list`, `/coding_editor/<id>`)**: AI-generated coding problems with sample and hidden test cases, inline draft editor/approver, and live code runner (`coding_runner.py`, `modules/coding_exams.py`).
- **Exam Integrity & Student Tools**: Option shuffling that pins referential choices like *"All of the above"* / *"Both A and B"* (`_shuffle_options_safe`), copy/paste & tab-switch protection (`static/js/exam.js`), in-exam scientific calculator (`static/js/exam_calculator.js`), and detailed Student Analysis (`student_analysis.html`).

---

### 7. White-Label Branding, Notice Board, Maintenance Mode & Security
- **Dynamic Branding & Theming (`/admin/settings`, `/theme.css`)**: Customize school name (`RRB CONVENT SCHOOL` / custom school), address, session, logo, sidebar/primary/button/text colors, typography, developer footer credit, and bilingual English/Hindi interface strings (`ui_strings.py`).
- **Notice Board (`/admin/bulletins`, `/announcement/<id>`)**: Publish class-specific or school-wide announcements with shareable permalinks.
- **Maintenance Mode (`/api/admin/maintenance`, `maintenance.html`)**: Pause student logins with a custom maintenance message and ETA while Admins and Teachers continue working uninterrupted.
- **Access Control & Security**: Session + JWT role decorators (`@admin_required`, `@teacher_required`, `@student_required`), student class-lock protection, IP rate limiting, audit event logs (`/admin/audit_logs`), and themed error views (`403.html`, `404.html`, `500.html`).

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Backend** | Python 3.9+, Flask 3.0+, PyJWT, Flask-Limiter, Waitress/Werkzeug |
| **Database** | SQLite 3 (WAL mode, busy timeout, FTS5 full-text indexes) |
| **Async / Workers** | Python background threads + optional Redis + RQ (`rq_worker.py`) |
| **Documents & Exports** | WeasyPrint (PDF), python-docx (`.docx`/`.doc`), openpyxl (`.xlsx`) |
| **Diagrams & Science** | Matplotlib, Schemdraw, RDKit, Pillow, PyMuPDF (`fitz`) |
| **Frontend** | Jinja2, Vanilla JS, Vanilla CSS (`datatable.js` / `datatable.css`, zero CDN core) |

---

## 🚀 Quick Start

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
2. **Configure environment (optional for AI generation):**
   - Copy `.env.example` → `.env` and set `JWT_SECRET_KEY` / Redis options.
   - Copy `apikey.env.example` → `apikey.env` and add keys for Gemini, OpenRouter, Hugging Face, DeepSeek, OpenAI, or Claude as needed.
3. **Run the server:**
   - **Windows:** Double-click `RRB_CBT_Manager.bat`
   - **Command line:**
     ```bash
     python app.py
     ```
4. **Access the portals (LAN or localhost on port `5000`):**
   - **Student Portal:** `http://localhost:5000/`
   - **Admin Panel:** `http://localhost:5000/admin`
   - **Teacher Portal:** `http://localhost:5000/teacher`

---

## 🧪 Running Tests

Run the automated test suite inside `RRB_v110/`:
```bash
python -m pytest tests
```
Test suites in `tests/` cover:
- `test_admin_dashboard_ui.py` — Admin login & dashboard branding
- `test_ai_providers.py` — Multi-provider & OpenRouter vision failover
- `test_curriculum_blueprints.py` — Blueprint CRUD, syllabus chapters, attempt-any math, Word/PDF exports
- `test_datatable_system.py` — Server/local DataTables, FTS5 search, bulk actions, zero-CDN checks, unified SHINE UI
- `test_diagrams.py` — Offline 2D diagram renderers, caching, DOCX embedding, AST safety
- `test_paper_pdf_and_testno.py` — Unified Image-2 PDF views and Test No dropdown APIs
- `test_test_reset.py` — Test reset archiving, permanent delete backups, clashes, AB marking
- `test_test_settings.py` — Post-exam analysis & pause settings persistence

---

## 📂 Project Structure

```text
RRB_v110/
├── app.py                      # Slim Flask entrypoint & route bootstrap
├── core/                       # Auth, DB, theme branding, AI failover, ListConfig engine, utils
├── modules/                    # Modular Flask routes (admin, lists, teacher, exam, AI, reset, etc.)
├── diagrams/                   # 300-DPI offline 2D diagram engine & renderers
├── templates/                  # Unified SHINE Jinja2 templates (+ templates/legacy/ fallbacks)
├── static/                     # Zero-CDN datatable.js/css, exam.js, exam_calculator.js/css, assets
├── tests/                      # Automated pytest suite (8 test modules, 59 tests)
├── curriculum_blueprints.py    # CBSE & ICSE/ISC blueprint definitions
├── curriculum_data.py          # Board syllabus & chapters dataset
├── evaluation.py               # MCQ / AR / FIB / TF / One-Word normalized evaluation
├── exam_lifecycle.py           # Session expiry, reset snapshots, AB marking
├── test_register_manager.py    # Test Register canonical sequence manager
├── coding_runner.py            # Sandboxed coding problem evaluation
├── excel_question_manager.py   # Multi-type Excel question import/export
├── exemplar_extractor.py       # NCERT Exemplar bank extractor
├── CHANGELOG.md                # Release notes & version history
├── DIAGRAMS.md                 # Offline 2D diagram specification catalog
├── PROJECT_SNAPSHOT.md         # Architecture snapshot
└── requirements.txt            # Python dependencies
```

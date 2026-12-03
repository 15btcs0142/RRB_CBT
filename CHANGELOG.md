# Changelog

All notable changes and features added to the **RRB CBT** platform are documented here so administrators, teachers, and developers can easily review every capability in each release.

---

## [v1.22] — Unified SHINE UI, DataTable Architecture, Diagrams & Lifecycle Release

### UI, Theme Unification & Reusable SHINE DataTable System
- **Reusable Zero-CDN DataTable Component** (`core/list_engine.py`, `modules/admin_lists.py`, `static/js/datatable.js`, `static/css/datatable.css`, `templates/_datatable.html`):
  - Unified `/admin/api/lists/<list_name>`, `/admin/api/lists/<list_name>/<record_id>`, and `/admin/api/lists/<list_name>/bulk` endpoints with strict column whitelisting, parameterized queries, and role/scope enforcement.
  - SQLite **FTS5** full-text search for large `questions` and `question_bank` tables plus supporting database indexes on search/filter/sort columns.
  - Built-in debounce search, combinable filters + date ranges, `Rows` selector (`10/15/20/25/50/100`), `Columns` visibility menu (persisted in browser), URL state synchronization, `AbortController` race safety, skeleton/empty/error states, inline SVG icons (zero CDNs), and slide-over Record Detail Drawers.
  - Multi-row selection with header checkbox, Shift-click range selection, cross-page **"Select all N matching rows"** filter mode, and idempotent bulk operations (`Reattempts`, `Questions`, `Students`, `Results`, `Test Settings`, `Bulk Student Upload Review`, `Question Bank Review`, `Test Reset`).
  - Added `?legacy=1` classic template backups inside `templates/legacy/`.
- **Panel-Wide Theme & Fit Consistency**:
  - Updated split-screen Admin Login (`RRB CONVENT SCHOOL`) and Admin Dashboard theme tokens.
  - Converted previously unpaginated Admin & Teacher tables into paginated SHINE DataTables / paginated views: Notice Board (`admin_bulletins.html`), Syllabus Chapters Tab (`admin_curriculum_blueprints.html`), Student Response Viewer (`student_responses.html`), Unmatched Typed Answers (`unmatched_answers.html`), Teacher Students + Analytics Modal (`teacher_students.html`), Coding Review drafts (`coding_review.html`), and Dashboard Test-wise Performance Summary (`admin_dashboard.html`).
  - Applied `.shine-dt-wrap-cell` and compact table sizing across all dense tables (`Test Register`, `Students`, `Test Settings`, `Audit Logs`, `Reset Log`, `Bulk Student Upload`, `Scheduled Tests`, `Current Test Sessions`, `Teachers`, `Results Filter`, `Test Papers`, `Question Bank Review`) so columns stay readable and fit in one desktop screen without horizontal scrolling.
  - Fixed dark-on-dark contrast on `.admin-banner` (`admin_create_test.html`), normalized HTML-escaped `&amp;` inside `developer_credit` (`&`), added static asset cache-busting (`?v=20261202`), and unified `.shine-unified` headers/cards across all Admin tool pages (`admin_exam_sessions.html`, `admin_create_test.html`, `admin_test_reset.html`, `class_report.html`, `settings.html`, `descriptive_paper.html`).

### Paper Formats, Blueprints & Question Workflows
- **Board Blueprints & Syllabus Manager** (`curriculum_blueprints.py`, `modules/curriculum_admin.py`, `templates/admin_curriculum_blueprints.html`):
  - Full CBSE, ICSE/ISC, and State Board blueprint management, customizable syllabus chapters & topics synced with generators, *"Attempt Any"* choice math, custom *"Other"* question types, and `.docx`/`.doc`/PDF exports.
- **Unified Question Paper & PDF Format + Test No Dropdowns**:
  - Standardized all Question Paper previews and PDF exports across Question Bank, Test Papers, Test History, Class Report, and Export Results into the formal **Image-2 Paper Format** (`paper_review.html`, `descriptive_history_print.html`, `export_results_pdf.html`, `current_test_results.html`).
  - Added searchable Test No dropdowns (`/api/questions/test_numbers`) in Question Bank print modals and Test Scheduler.

### Offline 2D Diagrams & AI Providers
- **Programmatic 300-DPI Offline 2D Diagram Engine** (`diagrams/`, `docx_diagrams.py`, `DIAGRAMS.md`):
  - Offline renderers for Physics (Schemdraw circuits, optics, mechanics, graphs), Chemistry (RDKit molecules, orbitals), Maths (Matplotlib plots with AST-safe `safe_expr.py`, geometry, Venn diagrams), Computer (logic gates, flowcharts), and Biology labelled diagrams.
- **AI Text & Vision Failover** (`core/ai_providers.py`, `ai_tool_advisor.py`):
  - Cascading failover across Gemini, Hugging Face, OpenRouter (including Vision PDF/diagram extraction), DeepSeek, OpenAI, and Claude.

### Exam Lifecycle, Coding Exams & Architecture
- **5-Step Test Reset Wizard & Official Test Register** (`modules/test_reset.py`, `modules/test_register.py`, `test_register_manager.py`, `exam_lifecycle.py`):
  - Archive/Permanent Delete resets with DB backups, force-ending active attempts, schedule clash detection, admin override, reset logs/archives, `AB` absent marking on expired windows, and blocked analysis on archived attempts.
- **Coding Exams, Scientific Calculator & Typed Answer Review** (`modules/coding_exams.py`, `coding_runner.py`, `evaluation.py`, `static/js/exam_calculator.js`, `templates/unmatched_answers.html`, `templates/student_analysis.html`):
  - Coding test authoring/execution with hidden test cases, scientific exam calculator, referential option shuffle pinning, typed Fill-in-Blank / One-Word evaluation, and *"Accept as Alternate"* post-exam re-evaluation.
- **Codebase Modularization & Test Suite**:
  - Refactored monolithic `app.py` into `core/` and `modules/` packages with 59 automated pytest tests across 8 modules (`tests/`).

---

## [v1.21] — Blueprint & LaTeX Updates
- Fixed chapter suggestions, official blueprint auto-population, math LaTeX rendering, and Flask template auto-reload.

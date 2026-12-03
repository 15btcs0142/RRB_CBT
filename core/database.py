"""Auto-modularized from app.py -> core/database.py"""

import base64
import datetime
import html
import os
import sqlite3
import threading
import time
from flask import request, session
from test_register_manager import ensure_test_register_schema
from core.extensions import DB_PATH, app


def init_db():
    """
    Initialize the SQLite database with all required tables and schema. Handles migrations from old schemas.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    c = conn.cursor()
    c.execute("PRAGMA busy_timeout = 30000")
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous = NORMAL")
    c.execute('''CREATE TABLE IF NOT EXISTS students
                 (student_id TEXT PRIMARY KEY, name TEXT, class TEXT, subject TEXT, ip TEXT,
                  status TEXT DEFAULT 'Not Started', exam_started_at TIMESTAMP,
                  admission_no TEXT, section TEXT, dob TEXT, house TEXT, 
                  parents_name TEXT, address TEXT, picture TEXT)''')
    c.execute("PRAGMA table_info(students)")
    columns = [col[1] for col in c.fetchall()]
    if 'exam_started_at' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN exam_started_at TIMESTAMP")
    if 'admission_no' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN admission_no TEXT")
    if 'section' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN section TEXT")
    if 'dob' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN dob TEXT")
    if 'house' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN house TEXT")
    if 'parents_name' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN parents_name TEXT")
    if 'address' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN address TEXT")
    if 'picture' not in columns:
        c.execute("ALTER TABLE students ADD COLUMN picture TEXT")
    # Add test_no and system_name columns to students if not exists
    c.execute("PRAGMA table_info(students)")
    cols = [col[1] for col in c.fetchall()]
    if 'test_no' not in cols:
        c.execute("ALTER TABLE students ADD COLUMN test_no TEXT DEFAULT ''")
    if 'system_name' not in cols:
        c.execute("ALTER TABLE students ADD COLUMN system_name TEXT DEFAULT ''")
    c.execute('''CREATE TABLE IF NOT EXISTS questions
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, class TEXT, subject TEXT, question TEXT,
                  option_a TEXT, option_b TEXT, option_c TEXT, option_d TEXT, correct_answer TEXT,
                  image_path TEXT, chapter TEXT)''')
        # Add chapter column if not exists
    c.execute("PRAGMA table_info(questions)")
    columns = [col[1] for col in c.fetchall()]
    if 'chapter' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN chapter TEXT")
    if 'class' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN class TEXT")
    if 'subject' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN subject TEXT")
    if 'image_path' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN image_path TEXT")
    if 'section' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN section TEXT")
    if 'test_no' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN test_no TEXT")
    for hi_col in ['question_hi', 'option_a_hi', 'option_b_hi', 'option_c_hi', 'option_d_hi']:
        if hi_col not in columns:
            c.execute(f"ALTER TABLE questions ADD COLUMN {hi_col} TEXT")
    for opt_img_col in ['option_a_image', 'option_b_image', 'option_c_image', 'option_d_image']:
        if opt_img_col not in columns:
            c.execute(f"ALTER TABLE questions ADD COLUMN {opt_img_col} TEXT DEFAULT ''")
    if 'diagram_json' not in columns:
        c.execute("ALTER TABLE questions ADD COLUMN diagram_json TEXT DEFAULT ''")

    # ── ATTEMPT LIFECYCLE TABLES ─────────────────────────────────────────────
    c.execute('''CREATE TABLE IF NOT EXISTS attempt_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id TEXT NOT NULL,
        attempt_number INTEGER NOT NULL DEFAULT 1,
        test_paper_id INTEGER,
        class TEXT,
        subject TEXT,
        test_no TEXT,
        event_type TEXT NOT NULL,
        actor TEXT NOT NULL,
        actor_id TEXT,
        remaining_seconds INTEGER,
        details TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS attempt_archives (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id TEXT NOT NULL,
        attempt_number INTEGER NOT NULL,
        class TEXT,
        section TEXT,
        subject TEXT,
        test_no TEXT,
        test_paper_id INTEGER,
        responses_json TEXT,
        shuffled_questions_json TEXT,
        score REAL,
        total_questions INTEGER,
        percentage REAL,
        submission_reason TEXT,
        submitted_at TIMESTAMP,
        superseded_by_attempt INTEGER,
        archived_by TEXT,
        archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS student_pause_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id TEXT NOT NULL,
        class TEXT,
        section TEXT,
        subject TEXT,
        test_no TEXT,
        reason TEXT,
        status TEXT DEFAULT 'pending',
        requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        reviewed_at TIMESTAMP,
        reviewed_by TEXT,
        review_note TEXT
    )''')
    # Add attempt lifecycle columns to students if missing
    c.execute("PRAGMA table_info(students)")
    st_cols = [col[1] for col in c.fetchall()]
    new_st_cols = {
        'current_attempt_number': 'INTEGER DEFAULT 1',
        'remaining_seconds': 'INTEGER DEFAULT NULL',
        'running_since': 'TIMESTAMP DEFAULT NULL',
        'last_heartbeat_at': 'TIMESTAMP DEFAULT NULL',
        'session_token': 'TEXT DEFAULT NULL',
        'disconnect_count': 'INTEGER DEFAULT 0',
        'total_disconnect_seconds': 'INTEGER DEFAULT 0',
        'pause_status': "TEXT DEFAULT 'none'",
        'marked_for_review_json': "TEXT DEFAULT '[]'",
        'current_question_index': 'INTEGER DEFAULT 0',
        'last_saved_seq': 'INTEGER DEFAULT 0',
        'submission_reason': 'TEXT DEFAULT NULL'
    }
    for col_n, col_d in new_st_cols.items():
        if col_n not in st_cols:
            c.execute(f"ALTER TABLE students ADD COLUMN {col_n} {col_d}")
    # Add allow_student_pause to test_settings & test_papers
    c.execute("PRAGMA table_info(test_settings)")
    ts_cols = [col[1] for col in c.fetchall()]
    if 'allow_student_pause' not in ts_cols:
        c.execute("ALTER TABLE test_settings ADD COLUMN allow_student_pause INTEGER DEFAULT 0")
    c.execute("PRAGMA table_info(test_papers)")
    tp_cols = [col[1] for col in c.fetchall()]
    if 'allow_student_pause' not in tp_cols:
        c.execute("ALTER TABLE test_papers ADD COLUMN allow_student_pause INTEGER DEFAULT 0")
    # Add columns to reattempt_requests if missing
    c.execute("PRAGMA table_info(reattempt_requests)")
    rr_cols = [col[1] for col in c.fetchall()]
    if 'approval_mode' not in rr_cols:
        c.execute("ALTER TABLE reattempt_requests ADD COLUMN approval_mode TEXT DEFAULT 'fresh'")
    if 'extra_minutes' not in rr_cols:
        c.execute("ALTER TABLE reattempt_requests ADD COLUMN extra_minutes INTEGER DEFAULT 0")
    if 'submission_reason' not in rr_cols:
        c.execute("ALTER TABLE reattempt_requests ADD COLUMN submission_reason TEXT DEFAULT NULL")
    if 'answered_count' not in rr_cols:
        c.execute("ALTER TABLE reattempt_requests ADD COLUMN answered_count INTEGER DEFAULT 0")
    if 'frozen_remaining_seconds' not in rr_cols:
        c.execute("ALTER TABLE reattempt_requests ADD COLUMN frozen_remaining_seconds INTEGER DEFAULT NULL")
    c.execute('''CREATE TABLE IF NOT EXISTS responses
                 (student_id TEXT, question_id INTEGER, selected_option TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  PRIMARY KEY (student_id, question_id))''')
    c.execute("PRAGMA table_info(responses)")
    resp_columns = [col[1] for col in c.fetchall()]
    if 'created_at' not in resp_columns:
        c.execute("ALTER TABLE responses ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
    c.execute('''CREATE TABLE IF NOT EXISTS results
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT, name TEXT, 
                  class TEXT, subject TEXT, score INTEGER, total_questions INTEGER,
                  percentage REAL, test_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  chapter TEXT)''')
    # Migrate old results table if it has the old schema (student_id was PRIMARY KEY)
    c.execute("PRAGMA table_info(results)")
    res_columns = [col[1] for col in c.fetchall()]
    if 'id' not in res_columns:
        # Old schema – rename and recreate
        c.execute("ALTER TABLE results RENAME TO results_old")
        c.execute('''CREATE TABLE results
                     (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT, name TEXT,
                      class TEXT, section TEXT, subject TEXT, score INTEGER, total_questions INTEGER,
                      percentage REAL, test_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                      chapter TEXT)''')
        c.execute("""INSERT INTO results (student_id, name, class, subject, score, total_questions, percentage)
                     SELECT student_id, name, class, subject, score, score, 0 FROM results_old""")
        c.execute("DROP TABLE results_old")
    elif 'section' not in res_columns:
        c.execute("ALTER TABLE results ADD COLUMN section TEXT")
    c.execute('''CREATE TABLE IF NOT EXISTS exam_control
                 (id INTEGER PRIMARY KEY CHECK (id=1), is_active INTEGER DEFAULT 0,
                  start_time TIMESTAMP, duration INTEGER DEFAULT 60,
                  negative_marking INTEGER DEFAULT 0,
                  negative_value REAL DEFAULT 0.33)''')
    c.execute("INSERT OR IGNORE INTO exam_control (id, is_active, start_time, duration, negative_marking, negative_value) VALUES (1, 0, NULL, 60, 0, 0.33)")
    # Add columns if upgrading from older schema
    c.execute("PRAGMA table_info(exam_control)")
    ec_cols = [r[1] for r in c.fetchall()]
    if 'negative_marking' not in ec_cols:
        c.execute("ALTER TABLE exam_control ADD COLUMN negative_marking INTEGER DEFAULT 0")
    if 'negative_value' not in ec_cols:
        c.execute("ALTER TABLE exam_control ADD COLUMN negative_value REAL DEFAULT 0.33")
    c.execute('''CREATE TABLE IF NOT EXISTS settings
                 (key TEXT PRIMARY KEY, value TEXT)''')
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('school_name', 'RRB Group of Schools')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('logo_path', '')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('school_address', '')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('academic_session', '')")
    # Theme settings
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_primary',    '#1a237e')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_secondary',  '#3949ab')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_accent',     '#10b981')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_student',    '#1b5e20')")
    # Extended theme color settings
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_icon_color',     '#4f46e5')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('maintenance_mode',     '0')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('maintenance_message',  'The exam portal is temporarily under maintenance. Please wait a few minutes.')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('maintenance_eta',      '')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_btn_bg',          '#1a237e')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_btn_text',         '#ffffff')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_heading_color',    '#1e1b4b')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_body_text',        '#1e293b')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_muted_text',       '#64748b')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_page_bg',          '#f0f4f8')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_card_bg',          '#ffffff')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_sidebar_bg',       '#1a237e')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_link_color',       '#3949ab')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_hover_color',      '#4f46e5')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_border_color',     '#e2e8f0')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_success_color',    '#16a34a')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_warning_color',    '#f59e0b')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_danger_color',     '#dc2626')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_font_web',   'Poppins')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme_font_export','Arial')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('developer_credit', 'Developed by Gaurav Shukla & Team')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('active_language',  'en')")
    # Translation cache for language switcher
    c.execute('''CREATE TABLE IF NOT EXISTS translation_cache
                 (lang_code  TEXT NOT NULL,
                  string_key TEXT NOT NULL,
                  translated TEXT NOT NULL,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  PRIMARY KEY (lang_code, string_key))''')
    c.execute('''CREATE TABLE IF NOT EXISTS translation_meta
                 (lang_code        TEXT PRIMARY KEY,
                  source_hash      TEXT,
                  status           TEXT DEFAULT 'pending',
                  progress         INTEGER DEFAULT 0,
                  total_strings    INTEGER DEFAULT 0,
                  translated_count INTEGER DEFAULT 0,
                  last_updated     TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS reattempt_requests
                (id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL,
                class TEXT NOT NULL,
                subject TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TIMESTAMP,
                admin_note TEXT)''')
    # Table for storing shuffled question order and option mapping per student
    c.execute('''CREATE TABLE IF NOT EXISTS shuffled_questions
                 (student_id TEXT,
                  question_id INTEGER,
                  shuffled_index INTEGER,
                  option_order TEXT,
                  PRIMARY KEY (student_id, question_id))''')
    # Teachers table
    c.execute('''CREATE TABLE IF NOT EXISTS teachers
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  name TEXT NOT NULL,
                  mobile TEXT UNIQUE NOT NULL,
                  password TEXT NOT NULL,
                  email TEXT,
                  address TEXT,
                  picture TEXT,
                  status TEXT DEFAULT 'active',
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Teacher assignments (class and subject assignments)
    c.execute('''CREATE TABLE IF NOT EXISTS teacher_assignments
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  teacher_id INTEGER NOT NULL,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  is_class_teacher INTEGER DEFAULT 0,
                  FOREIGN KEY (teacher_id) REFERENCES teachers(id))''')
    c.execute("PRAGMA table_info(teacher_assignments)")
    ta_cols = [col[1] for col in c.fetchall()]
    if 'section' not in ta_cols:
        c.execute("ALTER TABLE teacher_assignments ADD COLUMN section TEXT DEFAULT ''")
    # Test papers table (CSV uploads with naming convention)
    c.execute('''CREATE TABLE IF NOT EXISTS test_papers
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  filename TEXT NOT NULL,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  test_no TEXT NOT NULL,
                  uploaded_by TEXT NOT NULL,
                  uploader_type TEXT DEFAULT 'admin',
                  is_active INTEGER DEFAULT 0,
                  question_count INTEGER DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Bulletins / Announcements (Admin + Teacher can post; shown on student login page)
    c.execute('''CREATE TABLE IF NOT EXISTS bulletins
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  title TEXT NOT NULL,
                  content TEXT NOT NULL,
                  posted_by TEXT NOT NULL,
                  poster_type TEXT DEFAULT 'admin',
                  target_class TEXT DEFAULT '',
                  is_active INTEGER DEFAULT 1,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Test Generation History (for AI-generated tests)
    c.execute('''CREATE TABLE IF NOT EXISTS test_generation_history
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  teacher_id TEXT NOT NULL,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  chapter TEXT NOT NULL,
                  test_no TEXT NOT NULL,
                  output_mode TEXT DEFAULT 'cbt',
                  total_questions INTEGER DEFAULT 0,
                  mcq_count INTEGER DEFAULT 0,
                  assertion_count INTEGER DEFAULT 0,
                  very_short_count INTEGER DEFAULT 0,
                  short_count INTEGER DEFAULT 0,
                  long_count INTEGER DEFAULT 0,
                  case_study_count INTEGER DEFAULT 0,
                  remark TEXT DEFAULT '',
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Ensure paper_type exists in test_papers and test_generation_history
    c.execute("PRAGMA table_info(test_papers)")
    tp_cols = [col[1] for col in c.fetchall()]
    if 'paper_type' not in tp_cols:
        c.execute("ALTER TABLE test_papers ADD COLUMN paper_type TEXT DEFAULT 'Descriptive Paper'")
    # Test Settings table & columns
    c.execute('''CREATE TABLE IF NOT EXISTS test_settings
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  test_paper_id INTEGER NOT NULL UNIQUE,
                  show_analysis INTEGER DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (test_paper_id) REFERENCES test_papers(id) ON DELETE CASCADE)''')
    if 'show_analysis' not in tp_cols:
        c.execute("ALTER TABLE test_papers ADD COLUMN show_analysis INTEGER DEFAULT 0")
    c.execute("PRAGMA table_info(questions)")
    q_cols = [col[1] for col in c.fetchall()]
    if 'explanation' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN explanation TEXT DEFAULT ''")
    c.execute("PRAGMA table_info(test_generation_history)")
    tgh_cols = [col[1] for col in c.fetchall()]
    if 'paper_type' not in tgh_cols:
        c.execute("ALTER TABLE test_generation_history ADD COLUMN paper_type TEXT DEFAULT 'Descriptive Paper'")
    if 'paper_json' not in tgh_cols:
        c.execute("ALTER TABLE test_generation_history ADD COLUMN paper_json TEXT DEFAULT ''")
    if 'doc_rel_path' not in tgh_cols:
        c.execute("ALTER TABLE test_generation_history ADD COLUMN doc_rel_path TEXT DEFAULT ''")
    if 'docx_rel_path' not in tgh_cols:
        c.execute("ALTER TABLE test_generation_history ADD COLUMN docx_rel_path TEXT DEFAULT ''")
    # Board Blueprints & Customizable Board Curriculum Chapters
    c.execute('''CREATE TABLE IF NOT EXISTS board_blueprints
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  board TEXT NOT NULL,
                  class_level TEXT NOT NULL,
                  subject TEXT NOT NULL,
                  exam_type TEXT DEFAULT 'Board Exam',
                  title TEXT NOT NULL,
                  duration TEXT DEFAULT '3 Hours',
                  max_marks INTEGER DEFAULT 80,
                  sections_json TEXT NOT NULL DEFAULT '[]',
                  is_default INTEGER DEFAULT 0,
                  is_active INTEGER DEFAULT 1,
                  updated_by TEXT DEFAULT 'system',
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS curriculum_chapters
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  board TEXT NOT NULL,
                  class TEXT NOT NULL,
                  subject TEXT NOT NULL,
                  chapter TEXT NOT NULL,
                  topics_json TEXT DEFAULT '[]',
                  sort_order INTEGER DEFAULT 0,
                  is_active INTEGER DEFAULT 1,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Seed default official board blueprints once when table is empty
    try:
        bp_cnt = c.execute("SELECT COUNT(*) FROM board_blueprints").fetchone()[0]
        if bp_cnt == 0:
            import json as _json_bp
            from curriculum_blueprints import OFFICIAL_BLUEPRINTS
            for (bp_b, bp_c, bp_s, bp_m), bp_data in OFFICIAL_BLUEPRINTS.items():
                c.execute(
                    """INSERT INTO board_blueprints
                       (board, class_level, subject, exam_type, title, duration, max_marks, sections_json, is_default, is_active, updated_by)
                       VALUES (?, ?, ?, 'Board Exam', ?, ?, ?, ?, 1, 1, 'system')""",
                    (bp_b, bp_c, bp_s.title(), bp_data.get('title', 'Official Blueprint'),
                     bp_data.get('duration', '3 Hours'), int(bp_data.get('max_marks', bp_m) or bp_m),
                     _json_bp.dumps(bp_data.get('sections', [])))
                )
    except Exception:
        pass
    # MCQ Test History (for tracking generated MCQ tests)
    c.execute('''CREATE TABLE IF NOT EXISTS mcq_test_history
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  teacher_id INTEGER,
                  teacher_name TEXT,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  test_no TEXT DEFAULT '',
                  question_count INTEGER DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Teacher Notifications table (for background job completion alerts)
    c.execute('''CREATE TABLE IF NOT EXISTS teacher_notifications
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  teacher_id INTEGER NOT NULL,
                  title TEXT NOT NULL,
                  message TEXT NOT NULL,
                  link TEXT DEFAULT '',
                  is_read INTEGER DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    # Audit Logs table (for security and action monitoring)
    c.execute('''CREATE TABLE IF NOT EXISTS audit_logs
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  user_type TEXT NOT NULL,
                  user_id TEXT NOT NULL,
                  action TEXT NOT NULL,
                  target_table TEXT DEFAULT '',
                  target_id TEXT DEFAULT '',
                  timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  ip_address TEXT DEFAULT '')''')
    # Add question_type column to questions if not exists
    c.execute("PRAGMA table_info(questions)")
    q_cols = [col[1] for col in c.fetchall()]
    if 'question_type' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN question_type TEXT DEFAULT 'MCQ'")
    if 'test_no' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN test_no TEXT DEFAULT ''")
    if 'section' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN section TEXT DEFAULT ''")
    if 'approved' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN approved INTEGER DEFAULT 1")
    c.execute('''CREATE TABLE IF NOT EXISTS question_answers
                 (id              INTEGER PRIMARY KEY AUTOINCREMENT,
                  question_id     INTEGER NOT NULL,
                  blank_index     INTEGER NOT NULL DEFAULT 0,
                  answer_text     TEXT NOT NULL,
                  normalized_text TEXT NOT NULL,
                  is_primary      INTEGER NOT NULL DEFAULT 1,
                  created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute("CREATE INDEX IF NOT EXISTS idx_qa_qid ON question_answers(question_id)")
    # Student class lock: once registered, class/section is locked
    c.execute('''CREATE TABLE IF NOT EXISTS student_class_lock
                 (student_id TEXT PRIMARY KEY,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  locked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    try:
        c.execute("UPDATE student_class_lock SET section=UPPER(TRIM(section)) WHERE section IS NOT NULL AND section != UPPER(TRIM(section))")
        c.execute('''
            UPDATE student_class_lock
            SET class = (SELECT s.class FROM students s WHERE s.student_id = student_class_lock.student_id),
                section = (SELECT UPPER(TRIM(s.section)) FROM students s WHERE s.student_id = student_class_lock.student_id)
            WHERE EXISTS (
                SELECT 1 FROM students s
                WHERE s.student_id = student_class_lock.student_id
                  AND s.class IS NOT NULL AND s.class != ''
                  AND (s.class != student_class_lock.class OR UPPER(TRIM(s.section)) != student_class_lock.section)
            )
        ''')
    except Exception:
        pass
    # Combined / Multi-Subject Test entities
    c.execute('''CREATE TABLE IF NOT EXISTS combined_tests
                 (id           INTEGER PRIMARY KEY AUTOINCREMENT,
                  test_no      TEXT NOT NULL,
                  class        TEXT NOT NULL,
                  section      TEXT DEFAULT '',
                  title        TEXT DEFAULT '',
                  created_by   TEXT NOT NULL,
                  creator_type TEXT DEFAULT 'teacher',
                  is_active    INTEGER DEFAULT 1,
                  created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS combined_test_subjects
                 (id               INTEGER PRIMARY KEY AUTOINCREMENT,
                  combined_test_id INTEGER NOT NULL,
                  subject          TEXT NOT NULL,
                  question_count   INTEGER DEFAULT 0,
                  FOREIGN KEY (combined_test_id) REFERENCES combined_tests(id) ON DELETE CASCADE)''')
    # Scheduled Tests table (for scheduling test windows & duration control)
    c.execute('''CREATE TABLE IF NOT EXISTS scheduled_tests
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  test_no TEXT NOT NULL,
                  scheduled_date TEXT NOT NULL,
                  start_time TEXT NOT NULL,
                  end_time TEXT NOT NULL,
                  duration_minutes INTEGER NOT NULL,
                  status TEXT DEFAULT 'scheduled',
                  created_by TEXT DEFAULT 'admin',
                  board TEXT DEFAULT 'CBSE',
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute("PRAGMA table_info(scheduled_tests)")
    sched_cols = [col[1] for col in c.fetchall()]
    if 'board' not in sched_cols:
        c.execute("ALTER TABLE scheduled_tests ADD COLUMN board TEXT DEFAULT 'CBSE'")

    # ── Per-Session Exam Control ────────────────────────────────────────
    # Each teacher/admin start_exam call creates ONE row here, allowing
    # multiple independent sessions to run simultaneously on the same server.
    c.execute('''CREATE TABLE IF NOT EXISTS exam_sessions
                 (id                INTEGER PRIMARY KEY AUTOINCREMENT,
                  teacher_id        INTEGER,
                  started_by_type   TEXT DEFAULT 'teacher',
                  started_by_name   TEXT,
                  lab_ip            TEXT NOT NULL,
                  lab_label         TEXT,
                  class             TEXT NOT NULL,
                  section           TEXT DEFAULT '',
                  subject           TEXT NOT NULL,
                  test_no           TEXT DEFAULT '',
                  allotted_duration INTEGER NOT NULL,
                  start_time        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  pause_started_at  TIMESTAMP,
                  total_paused_secs INTEGER DEFAULT 0,
                  status            TEXT DEFAULT 'running',
                  end_time          TIMESTAMP,
                  end_reason        TEXT,
                  end_message       TEXT,
                  negative_marking  INTEGER DEFAULT 0,
                  negative_value    REAL DEFAULT 0.33,
                  created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')

    # ── Coding Test Module Schema ──────────────────────────────────────
    c.execute('''CREATE TABLE IF NOT EXISTS coding_questions
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  test_no TEXT NOT NULL,
                  class TEXT NOT NULL,
                  section TEXT DEFAULT '',
                  subject TEXT NOT NULL,
                  title TEXT NOT NULL,
                  problem_statement TEXT NOT NULL,
                  allowed_languages TEXT DEFAULT 'python,java,c,cpp',
                  sample_input TEXT DEFAULT '',
                  sample_output TEXT DEFAULT '',
                  total_marks INTEGER DEFAULT 10,
                  created_by TEXT DEFAULT 'admin',
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute("PRAGMA table_info(coding_questions)")
    cq_cols = [col[1] for col in c.fetchall()]
    for col_name, col_def in [
        ('topic', "TEXT DEFAULT ''"),
        ('difficulty', "TEXT DEFAULT 'medium'"),
        ('input_format', "TEXT DEFAULT ''"),
        ('output_format', "TEXT DEFAULT ''"),
        ('constraints', "TEXT DEFAULT ''"),
        ('ai_generated', "INTEGER DEFAULT 0"),
        ('approved', "INTEGER DEFAULT 0")
    ]:
        if col_name not in cq_cols:
            c.execute(f"ALTER TABLE coding_questions ADD COLUMN {col_name} {col_def}")
    c.execute('''CREATE TABLE IF NOT EXISTS coding_test_cases
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  question_id INTEGER NOT NULL,
                  input TEXT DEFAULT '',
                  expected_output TEXT DEFAULT '',
                  is_hidden INTEGER DEFAULT 0,
                  marks_weight REAL DEFAULT 1.0,
                  FOREIGN KEY(question_id) REFERENCES coding_questions(id) ON DELETE CASCADE)''')
    c.execute('''CREATE TABLE IF NOT EXISTS coding_submissions
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  student_id TEXT NOT NULL,
                  question_id INTEGER NOT NULL,
                  code TEXT NOT NULL,
                  language TEXT NOT NULL,
                  test_cases_passed INTEGER DEFAULT 0,
                  total_test_cases INTEGER DEFAULT 0,
                  marks_awarded REAL DEFAULT 0.0,
                  status TEXT DEFAULT 'Pending',
                  stdout_output TEXT DEFAULT '',
                  stderr_output TEXT DEFAULT '',
                  submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY(question_id) REFERENCES coding_questions(id) ON DELETE CASCADE)''')
    c.execute('''CREATE TABLE IF NOT EXISTS coding_drafts
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  student_id TEXT NOT NULL,
                  question_id INTEGER NOT NULL,
                  language TEXT NOT NULL,
                  code TEXT NOT NULL,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  UNIQUE(student_id, question_id, language))''')
    # Ensure board column exists in questions, test_generation_history, and test_papers
    for tbl in ('questions', 'test_generation_history', 'test_papers'):
        try:
            c.execute(f"ALTER TABLE {tbl} ADD COLUMN board TEXT DEFAULT 'CBSE'")
        except Exception:
            pass

    # ── Question Bank Module Tables ───────────────────────────────────────
    c.execute('''CREATE TABLE IF NOT EXISTS question_bank_papers
                 (id               INTEGER PRIMARY KEY AUTOINCREMENT,
                  uploaded_by      TEXT NOT NULL,
                  uploader_type    TEXT DEFAULT 'teacher',
                  original_filename TEXT NOT NULL,
                  board            TEXT NOT NULL,
                  class            TEXT NOT NULL,
                  subject          TEXT NOT NULL,
                  chapter          TEXT NOT NULL,
                  question_type    TEXT NOT NULL,
                  upload_date      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  status           TEXT DEFAULT 'pending')''')
    c.execute("""CREATE TABLE IF NOT EXISTS question_bank_items
                 (id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                  paper_id           INTEGER,
                  board              TEXT NOT NULL,
                  class              TEXT NOT NULL,
                  subject            TEXT NOT NULL,
                  chapter            TEXT NOT NULL,
                  question_type      TEXT NOT NULL,
                  raw_question_text  TEXT NOT NULL,
                  raw_options        TEXT DEFAULT '[]',
                  raw_answer         TEXT DEFAULT '',
                  image_path         TEXT DEFAULT '',
                  ai_generated       INTEGER DEFAULT 0,
                  approved           INTEGER DEFAULT 0,
                  approved_by        TEXT DEFAULT '',
                  approved_at        TIMESTAMP,
                  source_page        INTEGER DEFAULT 0,
                  diagram_json       TEXT DEFAULT '',
                  created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (paper_id) REFERENCES question_bank_papers(id) ON DELETE SET NULL)""")
    c.execute("PRAGMA table_info(question_bank_items)")
    qbi_cols = [col[1] for col in c.fetchall()]
    if 'diagram_json' not in qbi_cols:
        c.execute("ALTER TABLE question_bank_items ADD COLUMN diagram_json TEXT DEFAULT ''")

    # ── Multi-Section Test Tables & Migrations ──────────────────────────────
    c.execute("""CREATE TABLE IF NOT EXISTS test_sections
                 (id               INTEGER PRIMARY KEY AUTOINCREMENT,
                  test_paper_id    INTEGER NOT NULL,
                  section_name     TEXT NOT NULL,
                  subject          TEXT NOT NULL,
                  question_count   INTEGER NOT NULL,
                  positive_marks   REAL DEFAULT 1.0,
                  negative_marks   REAL DEFAULT 0.0,
                  duration_minutes INTEGER DEFAULT 0,
                  order_index      INTEGER DEFAULT 0,
                  generation_mode  TEXT DEFAULT 'ai',
                  FOREIGN KEY (test_paper_id) REFERENCES test_papers(id) ON DELETE CASCADE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS test_section_config
                 (id                     INTEGER PRIMARY KEY AUTOINCREMENT,
                  test_paper_id          INTEGER NOT NULL UNIQUE,
                  timing_mode            TEXT DEFAULT 'disabled',
                  shuffle_sections       INTEGER DEFAULT 0,
                  two_stage_instructions INTEGER DEFAULT 1,
                  FOREIGN KEY (test_paper_id) REFERENCES test_papers(id) ON DELETE CASCADE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS student_section_progress
                 (id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                  student_id         TEXT NOT NULL,
                  test_paper_id      INTEGER NOT NULL,
                  current_section_id INTEGER,
                  locked_sections    TEXT DEFAULT '[]',
                  section_time_left  TEXT DEFAULT '{}',
                  updated_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  UNIQUE(student_id, test_paper_id))""")
    # Column migrations
    c.execute("PRAGMA table_info(results)")
    res_cols = [r[1] for r in c.fetchall()]
    if 'section_breakdown' not in res_cols:
        c.execute("ALTER TABLE results ADD COLUMN section_breakdown TEXT DEFAULT ''")
    c.execute("PRAGMA table_info(students)")
    stu_cols = [r[1] for r in c.fetchall()]
    if 'current_section' not in stu_cols:
        c.execute("ALTER TABLE students ADD COLUMN current_section TEXT DEFAULT ''")
    c.execute("PRAGMA table_info(questions)")
    q_cols = [r[1] for r in c.fetchall()]
    if 'section_id' not in q_cols:
        c.execute("ALTER TABLE questions ADD COLUMN section_id INTEGER DEFAULT NULL")
    try:
        ensure_test_register_schema(conn)
    except Exception as _e_tr:
        app.logger.warning(f"ensure_test_register_schema notice: {_e_tr}")

    # ── Test Reset Feature Tables ───────────────────────────────────────────
    # attempt_archives: add reset_id column to link archives to a test reset
    c.execute("PRAGMA table_info(attempt_archives)")
    arc_cols = [r[1] for r in c.fetchall()]
    if 'reset_id' not in arc_cols:
        c.execute("ALTER TABLE attempt_archives ADD COLUMN reset_id INTEGER DEFAULT NULL")

    # test_resets: log of every reset action performed
    c.execute("""CREATE TABLE IF NOT EXISTS test_resets (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        test_no           TEXT NOT NULL,
        class             TEXT NOT NULL,
        section           TEXT NOT NULL,
        subject           TEXT NOT NULL,
        board             TEXT DEFAULT '',
        performed_by      TEXT NOT NULL,
        performer_id      TEXT NOT NULL,
        performer_role    TEXT NOT NULL,
        performed_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        selected_count    INTEGER DEFAULT 0,
        force_ended_count INTEGER DEFAULT 0,
        mode              TEXT DEFAULT 'archive',
        new_window_start  TIMESTAMP,
        new_window_end    TIMESTAMP,
        override_used     INTEGER DEFAULT 0,
        override_by       TEXT DEFAULT '',
        reason            TEXT DEFAULT '',
        db_backup_path    TEXT DEFAULT '',
        idempotency_token TEXT DEFAULT ''
    )""")
    c.execute("PRAGMA table_info(test_resets)")
    tr_cols = [r[1] for r in c.fetchall()]
    if 'idempotency_token' not in tr_cols:
        c.execute("ALTER TABLE test_resets ADD COLUMN idempotency_token TEXT DEFAULT ''")

    # test_reset_students: which students were included in each reset
    c.execute("""CREATE TABLE IF NOT EXISTS test_reset_students (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        reset_id          INTEGER NOT NULL,
        student_id        TEXT NOT NULL,
        student_name      TEXT DEFAULT '',
        archive_id        INTEGER,
        was_in_progress   INTEGER DEFAULT 0,
        force_end_message TEXT DEFAULT '',
        notice_seen       INTEGER DEFAULT 0,
        FOREIGN KEY (reset_id) REFERENCES test_resets(id)
    )""")
    c.execute("PRAGMA table_info(test_reset_students)")
    trs_cols = [r[1] for r in c.fetchall()]
    if 'force_end_message' not in trs_cols:
        c.execute("ALTER TABLE test_reset_students ADD COLUMN force_end_message TEXT DEFAULT ''")
    if 'notice_seen' not in trs_cols:
        c.execute("ALTER TABLE test_reset_students ADD COLUMN notice_seen INTEGER DEFAULT 0")

    # test_attempt_grants: per-student grant to allow a fresh attempt after a reset.
    # Unticked students do NOT get a grant, so they cannot re-enter.
    # Also used by reports to show 'Pending' instead of 'AB' during the new window.
    c.execute("""CREATE TABLE IF NOT EXISTS test_attempt_grants (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id   TEXT NOT NULL,
        class        TEXT NOT NULL,
        section      TEXT NOT NULL,
        subject      TEXT NOT NULL,
        test_no      TEXT NOT NULL,
        reset_id     INTEGER,
        window_start TIMESTAMP,
        window_end   TIMESTAMP,
        attempt_no   INTEGER DEFAULT 1,
        is_active    INTEGER DEFAULT 1,
        created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(student_id, test_no, class, section, subject, reset_id)
    )""")

    _ensure_performance_indexes_and_fts(c)
    conn.commit()
    conn.close()


def _ensure_performance_indexes_and_fts(c):
    """Create composite B-Tree indexes and FTS5 search tables/triggers (idempotent)."""
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_students_cls_sec_st_name ON students(class, section, status, name)",
        "CREATE INDEX IF NOT EXISTS idx_students_name ON students(name)",
        "CREATE INDEX IF NOT EXISTS idx_students_adm ON students(admission_no)",
        "CREATE INDEX IF NOT EXISTS idx_students_exam_started ON students(exam_started_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_students_status_name ON students(status, name)",
        "CREATE INDEX IF NOT EXISTS idx_results_cls_sec_subj_ch_dt ON results(class, section, subject, chapter, test_date DESC)",
        "CREATE INDEX IF NOT EXISTS idx_results_sid_dt ON results(student_id, test_date DESC)",
        "CREATE INDEX IF NOT EXISTS idx_results_dt ON results(test_date DESC)",
        "CREATE INDEX IF NOT EXISTS idx_results_latest_dedup ON results(student_id, LOWER(subject), COALESCE(chapter, ''), id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_results_dt_cls_name ON results(test_date DESC, class ASC, name ASC)",
        "CREATE INDEX IF NOT EXISTS idx_questions_cls_subj_tno ON questions(class, subject, test_no, id)",
        "CREATE INDEX IF NOT EXISTS idx_questions_approved_id ON questions(approved, id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_questions_board_cls_subj ON questions(board, class, subject)",
        "CREATE INDEX IF NOT EXISTS idx_qbi_filters ON question_bank_items(board, class, subject, chapter, approved, id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(timestamp DESC)",
        "CREATE INDEX IF NOT EXISTS idx_audit_type_action_ts ON audit_logs(user_type, action, timestamp DESC)",
        "CREATE INDEX IF NOT EXISTS idx_reattempt_status_req ON reattempt_requests(status, requested_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_reattempt_sid ON reattempt_requests(student_id)",
        "CREATE INDEX IF NOT EXISTS idx_attempt_events_sid_ts ON attempt_events(student_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_attempt_archives_sid_ts ON attempt_archives(student_id, archived_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_attempt_archives_reset_id ON attempt_archives(reset_id)",
        "CREATE INDEX IF NOT EXISTS idx_test_papers_status_created ON test_papers(status, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_test_papers_cls_subj ON test_papers(class, subject)",
        "CREATE INDEX IF NOT EXISTS idx_sched_date_status ON scheduled_tests(scheduled_date DESC, status)",
        "CREATE INDEX IF NOT EXISTS idx_sched_cls_sec ON scheduled_tests(class, section)",
        "CREATE INDEX IF NOT EXISTS idx_tgh_created ON test_generation_history(created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_test_resets_performed ON test_resets(performed_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_scl_cls_sec ON student_class_lock(class, section)",
    ]
    for idx_sql in indexes:
        try:
            c.execute(idx_sql)
        except Exception as _idx_err:
            app.logger.warning(f"Index notice ({idx_sql[:48]}): {_idx_err}")

    try:
        q_fts_existed = c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='questions_fts'"
        ).fetchone() is not None
        c.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS questions_fts USING fts5(
                question, question_hi, chapter, test_no, subject, option_a, option_b, option_c, option_d,
                content='questions', content_rowid='id', tokenize='unicode61 remove_diacritics 1'
            )
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_questions_fts_ai AFTER INSERT ON questions BEGIN
                INSERT INTO questions_fts(rowid, question, question_hi, chapter, test_no, subject, option_a, option_b, option_c, option_d)
                VALUES (new.id, COALESCE(new.question,''), COALESCE(new.question_hi,''), COALESCE(new.chapter,''),
                        COALESCE(new.test_no,''), COALESCE(new.subject,''), COALESCE(new.option_a,''),
                        COALESCE(new.option_b,''), COALESCE(new.option_c,''), COALESCE(new.option_d,''));
            END
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_questions_fts_ad AFTER DELETE ON questions BEGIN
                INSERT INTO questions_fts(questions_fts, rowid, question, question_hi, chapter, test_no, subject, option_a, option_b, option_c, option_d)
                VALUES ('delete', old.id, COALESCE(old.question,''), COALESCE(old.question_hi,''), COALESCE(old.chapter,''),
                        COALESCE(old.test_no,''), COALESCE(old.subject,''), COALESCE(old.option_a,''),
                        COALESCE(old.option_b,''), COALESCE(old.option_c,''), COALESCE(old.option_d,''));
            END
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_questions_fts_au AFTER UPDATE ON questions BEGIN
                INSERT INTO questions_fts(questions_fts, rowid, question, question_hi, chapter, test_no, subject, option_a, option_b, option_c, option_d)
                VALUES ('delete', old.id, COALESCE(old.question,''), COALESCE(old.question_hi,''), COALESCE(old.chapter,''),
                        COALESCE(old.test_no,''), COALESCE(old.subject,''), COALESCE(old.option_a,''),
                        COALESCE(old.option_b,''), COALESCE(old.option_c,''), COALESCE(old.option_d,''));
                INSERT INTO questions_fts(rowid, question, question_hi, chapter, test_no, subject, option_a, option_b, option_c, option_d)
                VALUES (new.id, COALESCE(new.question,''), COALESCE(new.question_hi,''), COALESCE(new.chapter,''),
                        COALESCE(new.test_no,''), COALESCE(new.subject,''), COALESCE(new.option_a,''),
                        COALESCE(new.option_b,''), COALESCE(new.option_c,''), COALESCE(new.option_d,''));
            END
        """)
        if not q_fts_existed:
            c.execute("INSERT INTO questions_fts(questions_fts) VALUES('rebuild')")

        qb_fts_existed = c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_bank_fts'"
        ).fetchone() is not None
        c.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS question_bank_fts USING fts5(
                raw_question_text, chapter, topic, subject, raw_answer,
                content='question_bank_items', content_rowid='id', tokenize='unicode61 remove_diacritics 1'
            )
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_qbi_fts_ai AFTER INSERT ON question_bank_items BEGIN
                INSERT INTO question_bank_fts(rowid, raw_question_text, chapter, topic, subject, raw_answer)
                VALUES (new.id, COALESCE(new.raw_question_text,''), COALESCE(new.chapter,''),
                        COALESCE(new.topic,''), COALESCE(new.subject,''), COALESCE(new.raw_answer,''));
            END
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_qbi_fts_ad AFTER DELETE ON question_bank_items BEGIN
                INSERT INTO question_bank_fts(question_bank_fts, rowid, raw_question_text, chapter, topic, subject, raw_answer)
                VALUES ('delete', old.id, COALESCE(old.raw_question_text,''), COALESCE(old.chapter,''),
                        COALESCE(old.topic,''), COALESCE(old.subject,''), COALESCE(old.raw_answer,''));
            END
        """)
        c.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_qbi_fts_au AFTER UPDATE ON question_bank_items BEGIN
                INSERT INTO question_bank_fts(question_bank_fts, rowid, raw_question_text, chapter, topic, subject, raw_answer)
                VALUES ('delete', old.id, COALESCE(old.raw_question_text,''), COALESCE(old.chapter,''),
                        COALESCE(old.topic,''), COALESCE(old.subject,''), COALESCE(old.raw_answer,''));
                INSERT INTO question_bank_fts(rowid, raw_question_text, chapter, topic, subject, raw_answer)
                VALUES (new.id, COALESCE(new.raw_question_text,''), COALESCE(new.chapter,''),
                        COALESCE(new.topic,''), COALESCE(new.subject,''), COALESCE(new.raw_answer,''));
            END
        """)
        if not qb_fts_existed:
            c.execute("INSERT INTO question_bank_fts(question_bank_fts) VALUES('rebuild')")
    except Exception as _fts_err:
        app.logger.warning(f"FTS5 setup skipped/fallback: {_fts_err}")



_last_schedule_update_time = 0.0



_schedule_update_lock = threading.Lock()



def update_scheduled_tests_status(force=False):
    """
    Evaluates and updates scheduled_tests status based on current datetime (scheduled -> active -> expired).
    Throttled to run at most once every 15 seconds to eliminate SQLite lock contention across multiple lab computers.
    """
    global _last_schedule_update_time
    now = time.time()
    if not force and (now - _last_schedule_update_time < 15.0):
        return
    with _schedule_update_lock:
        if not force and (now - _last_schedule_update_time < 15.0):
            return
        _last_schedule_update_time = now
        try:
            now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            conn = get_db()
            c = conn.cursor()
            c.execute("""UPDATE scheduled_tests
                         SET status='active'
                         WHERE status='scheduled' AND start_time <= ? AND end_time >= ?""", (now_str, now_str))
            c.execute("""UPDATE scheduled_tests
                         SET status='expired'
                         WHERE status IN ('scheduled', 'active') AND end_time < ?""", (now_str,))
            conn.commit()
            conn.close()
        except Exception as e:
            app.logger.error(f"Error updating scheduled tests status: {e}")



def get_student_schedule_status(class_, section, subject, test_no, student_id=None):
    """
    Check if a test schedule exists for given class, section, subject, test_no.
    Returns dict with state ('none', 'upcoming', 'active', 'expired'), schedule info, and effective duration.
    """
    update_scheduled_tests_status()
    conn = get_db()
    c = conn.cursor()
    clean_cls = str(class_ or '').strip()
    sec = str(section or '').strip()
    subj = str(subject or '').strip()
    tno = str(test_no or '').strip()
    student_board = None
    if student_id:
        try:
            c.execute("SELECT board FROM students WHERE student_id=?", (student_id,))
            st_b = c.fetchone()
            if st_b and st_b['board']:
                student_board = st_b['board'].strip()
        except Exception:
            pass
    sql_sch = """SELECT * FROM scheduled_tests
                 WHERE class=? AND (? = '' OR section=? OR section='') 
                   AND LOWER(subject)=LOWER(?) AND test_no=?
                   AND status != 'cancelled'"""
    params_sch = [clean_cls, sec, sec, subj, tno]
    if student_board:
        sql_sch += " AND (LOWER(board)=LOWER(?) OR board IS NULL OR board='')"
        params_sch.append(student_board)
    sql_sch += " ORDER BY id DESC LIMIT 1"
    c.execute(sql_sch, tuple(params_sch))
    row = c.fetchone()
    conn.close()
    if not row:
        return {'state': 'none', 'schedule': None}
    sch = dict(row)
    now = datetime.datetime.now()
    try:
        if len(sch['start_time']) == 5:
            st_dt = datetime.datetime.strptime(f"{sch['scheduled_date']} {sch['start_time']}", '%Y-%m-%d %H:%M')
        else:
            st_dt = datetime.datetime.strptime(sch['start_time'][:19], '%Y-%m-%d %H:%M:%S')
    except Exception:
        st_dt = now
    try:
        if len(sch['end_time']) == 5:
            end_dt = datetime.datetime.strptime(f"{sch['scheduled_date']} {sch['end_time']}", '%Y-%m-%d %H:%M')
        else:
            end_dt = datetime.datetime.strptime(sch['end_time'][:19], '%Y-%m-%d %H:%M:%S')
    except Exception:
        end_dt = now
    sch['start_dt_str'] = st_dt.strftime('%d/%m/%Y %I:%M %p')
    sch['end_dt_str'] = end_dt.strftime('%d/%m/%Y %I:%M %p')
    if now < st_dt:
        return {
            'state': 'upcoming',
            'schedule': sch,
            'message': f"This test is locked. Scheduled for {st_dt.strftime('%d %b %Y')} at {st_dt.strftime('%I:%M %p')}."
        }
    elif st_dt <= now <= end_dt:
        rem_seconds = (end_dt - now).total_seconds()
        rem_minutes = max(1, int(rem_seconds // 60))
        effective_duration = min(sch['duration_minutes'], rem_minutes)
        return {
            'state': 'active',
            'schedule': sch,
            'effective_duration': effective_duration,
            'message': f"Available Now (Window closes at {end_dt.strftime('%I:%M %p')})"
        }
    else:
        return {
            'state': 'expired',
            'schedule': sch,
            'message': "This test window has closed and is now permanently locked. Contact admin for rescheduling."
        }



class EnhancedRow(sqlite3.Row):
    """
    Enhanced sqlite3.Row that supports dict-like .get(key, default=None).
    Fully backwards-compatible with sqlite3.Row.
    """

    def get(self, key, default=None):
        try:
            val = self[key]
            return default if val is None and default is not None else val
        except (IndexError, KeyError):
            return default



def get_db():
    """
    Get a database connection with Row factory enabled for dict-like access.
    Configured with timeout and busy_timeout to prevent lock conflicts.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = EnhancedRow
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn



def reset_exam_on_startup():
    """Do not forcibly terminate active exam sessions on application reloads."""
    pass



def parse_session_dt(val):
    """Safely parse SQLite timestamp strings or datetime objects."""
    if isinstance(val, datetime.datetime):
        return val
    if not val:
        return datetime.datetime.now()
    s = str(val).strip().replace('T', ' ')
    for fmt in ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'):
        try:
            return datetime.datetime.strptime(s[:19] if fmt != '%Y-%m-%d %H:%M:%S.%f' else s, fmt)
        except Exception:
            pass
    return datetime.datetime.now()



def get_session_remaining_seconds(sess):
    """
    Calculate remaining time in seconds for an exam session, accounting for
    allotted_duration, start_time, pause_started_at, and total_paused_secs.
    """
    if not sess:
        return 0
    if sess.get('status') == 'ended':
        return 0
    now = datetime.datetime.now()
    st = parse_session_dt(sess.get('start_time'))
    total_paused = int(sess.get('total_paused_secs') or 0)
    allotted_secs = int(sess.get('allotted_duration') or 60) * 60
    if sess.get('status') == 'paused':
        pause_st = parse_session_dt(sess.get('pause_started_at')) if sess.get('pause_started_at') else now
        elapsed = (pause_st - st).total_seconds() - total_paused
    else:  # 'running'
        elapsed = (now - st).total_seconds() - total_paused
    rem = allotted_secs - max(0, elapsed)
    return max(0, int(rem))



def get_active_session_for_student(student_id=None, class_=None, section=None, subject=None, test_no=None, conn=None):
    """
    Find the most recent running or paused exam session matching the student's scope.
    """
    close_conn = False
    if conn is None:
        conn = get_db()
        close_conn = True
    try:
        c = conn.cursor()
        if student_id and not (class_ and subject):
            c.execute("SELECT class, section, subject, test_no FROM students WHERE student_id=?", (student_id,))
            st = c.fetchone()
            if st:
                class_ = class_ or st['class']
                section = section if section is not None else st['section']
                subject = subject or st['subject']
                test_no = test_no if test_no is not None else (st['test_no'] if 'test_no' in st.keys() else '')
        if not (class_ and subject):
            return None
        clean_cls = str(class_).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        sec = str(section or '').strip()
        subj = str(subject or '').strip()
        tno = str(test_no or '').strip()
        query = """
            SELECT * FROM exam_sessions
            WHERE status IN ('running', 'paused')
              AND (class = ? OR class = ? OR ? LIKE '%' || class || '%')
              AND (section = '' OR section IS NULL OR LOWER(section) = LOWER(?))
              AND LOWER(subject) = LOWER(?)
              AND (test_no = '' OR test_no IS NULL OR test_no = ?)
            ORDER BY id DESC LIMIT 1
        """
        c.execute(query, (class_, clean_cls, class_, sec, subj, tno))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        if close_conn:
            conn.close()



def get_latest_session_for_student(student_id=None, class_=None, section=None, subject=None, test_no=None, conn=None):
    """
    Find the most recent session for the student within the last 24h regardless of status.
    Useful for checking if a session was ended by admin/teacher with an end_message.
    """
    close_conn = False
    if conn is None:
        conn = get_db()
        close_conn = True
    try:
        c = conn.cursor()
        if student_id and not (class_ and subject):
            c.execute("SELECT class, section, subject, test_no FROM students WHERE student_id=?", (student_id,))
            st = c.fetchone()
            if st:
                class_ = class_ or st['class']
                section = section if section is not None else st['section']
                subject = subject or st['subject']
                test_no = test_no if test_no is not None else (st['test_no'] if 'test_no' in st.keys() else '')
        if not (class_ and subject):
            return None
        clean_cls = str(class_).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        sec = str(section or '').strip()
        subj = str(subject or '').strip()
        tno = str(test_no or '').strip()
        query = """
            SELECT * FROM exam_sessions
            WHERE (class = ? OR class = ? OR ? LIKE '%' || class || '%')
              AND (section = '' OR section IS NULL OR LOWER(section) = LOWER(?))
              AND LOWER(subject) = LOWER(?)
              AND (test_no = '' OR test_no IS NULL OR test_no = ?)
              AND created_at >= datetime('now', '-24 hours')
            ORDER BY id DESC LIMIT 1
        """
        c.execute(query, (class_, clean_cls, class_, sec, subj, tno))
        row = c.fetchone()
        return dict(row) if row else None
    finally:
        if close_conn:
            conn.close()



def get_session_student_counts(sess, conn=None):
    """
    Returns counts of In Progress, Submitted, and Total students matching session scope.
    """
    close_conn = False
    if conn is None:
        conn = get_db()
        close_conn = True
    try:
        c = conn.cursor()
        cls = sess.get('class', '')
        clean_cls = str(cls).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        sec = sess.get('section', '')
        subj = sess.get('subject', '')
        tno = sess.get('test_no', '')
        # Base filter
        where = "(class = ? OR class = ? OR ? LIKE '%' || class || '%') AND LOWER(subject) = LOWER(?)"
        params = [cls, clean_cls, cls, subj]
        if sec:
            where += " AND LOWER(section) = LOWER(?)"
            params.append(sec)
        if tno:
            where += " AND (test_no = ? OR test_no = '' OR test_no IS NULL)"
            params.append(tno)
        c.execute(f"SELECT COUNT(*) FROM students WHERE status='In Progress' AND {where}", params)
        in_prog = c.fetchone()[0]
        c.execute(f"SELECT COUNT(*) FROM students WHERE status='Submitted' AND {where}", params)
        submitted = c.fetchone()[0]
        c.execute(f"SELECT COUNT(*) FROM students WHERE {where}", params)
        total = c.fetchone()[0]
        return {'in_progress': in_prog, 'submitted': submitted, 'total': total}
    finally:
        if close_conn:
            conn.close()



_SETTINGS_CACHE = {}
_SETTINGS_CACHE_TTL = 5.0


def _load_all_settings_cached():
    """Fetch all settings rows in one SQLite query with a short per-DB TTL cache."""
    db_key = str(DB_PATH)
    now = time.time()
    cached = _SETTINGS_CACHE.get(db_key)
    if cached and (now - cached[0]) < _SETTINGS_CACHE_TTL:
        return cached[1]
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT key, value FROM settings")
    kv = {row['key']: row['value'] for row in c.fetchall()}
    conn.close()
    _SETTINGS_CACHE[db_key] = (now, kv)
    return kv


def get_setting(key, default=''):
    """
    Retrieve a setting value from the settings table by key.
    """
    kv = _load_all_settings_cached()
    val = kv.get(key)
    return val if val is not None else default



def set_setting(key, value):
    """
    Save or update a setting in the settings table.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()
    _SETTINGS_CACHE.pop(str(DB_PATH), None)



# ---------------------------------------------------------------------------
_GOOGLE_FONTS_MAP = {
    'Poppins':           'Poppins:wght@400;500;600;700',
    'Plus Jakarta Sans': 'Plus+Jakarta+Sans:wght@400;500;600;700;800',
    'Inter':             'Inter:wght@300;400;500;600;700',
    'Roboto':            'Roboto:wght@300;400;500;700',
    'Nunito':            'Nunito:wght@400;600;700;800',
}



_FALLBACK_CREDIT = 'Developed by Gaurav Shukla &amp; Team'



def get_site_config() -> dict:
    """
    Returns all white-label config values with safe defaults.
    Callable from Python routes, export functions, and context processor.
    """
    return {
        # Branding
        'school_name':       get_setting('school_name',       'RRB Group of Schools'),
        'school_address':    get_setting('school_address',    ''),
        'academic_session':  get_setting('academic_session',  ''),
        'logo_path':         get_setting('logo_path',         ''),
        # Theme colors - Brand
        'theme_primary':     get_setting('theme_primary',     '#1a237e'),
        'theme_secondary':   get_setting('theme_secondary',   '#3949ab'),
        'theme_accent':      get_setting('theme_accent',      '#10b981'),
        'theme_student':     get_setting('theme_student',     '#1b5e20'),
        # Theme colors - Extended
        'theme_icon_color':  get_setting('theme_icon_color',  '#4f46e5'),
        'theme_btn_bg':      get_setting('theme_btn_bg',      '#1a237e'),
        'theme_btn_text':    get_setting('theme_btn_text',    '#ffffff'),
        'theme_heading_color':   get_setting('theme_heading_color',  '#1e1b4b'),
        'theme_body_text':       get_setting('theme_body_text',      '#1e293b'),
        'theme_muted_text':      get_setting('theme_muted_text',     '#64748b'),
        'theme_page_bg':         get_setting('theme_page_bg',        '#f0f4f8'),
        'theme_card_bg':         get_setting('theme_card_bg',        '#ffffff'),
        'theme_sidebar_bg':      get_setting('theme_sidebar_bg',     '#1a237e'),
        'theme_link_color':      get_setting('theme_link_color',     '#3949ab'),
        'theme_hover_color':     get_setting('theme_hover_color',    '#4f46e5'),
        'theme_border_color':    get_setting('theme_border_color',   '#e2e8f0'),
        'theme_success_color':   get_setting('theme_success_color',  '#16a34a'),
        'theme_warning_color':   get_setting('theme_warning_color',  '#f59e0b'),
        'theme_danger_color':    get_setting('theme_danger_color',   '#dc2626'),
        # Fonts
        'theme_font_web':    get_setting('theme_font_web',    'Poppins'),
        'theme_font_export': get_setting('theme_font_export', 'Arial'),
        # Developer credit (normalized plain text; Jinja autoescapes in templates)
        'developer_credit':  html.unescape(get_setting('developer_credit',  'Developed by Gaurav Shukla & Team')),
        # Language
        'active_language':   get_setting('active_language',   'en'),
    }



_LOGO_B64_CACHE = {}


@app.context_processor


def inject_branding():
    """
    Injects all white-label + theme variables into every Jinja template.
    Also provides the `t()` translation helper and a `theme_style_tag` for CSS overrides.
    Falls back to safe defaults if the settings table is missing any key.
    """
    cfg = get_site_config()

    # ── Logo base64 (cached by mtime) ────────────────────────────────────
    logo_path = cfg['logo_path']
    logo_base64 = None
    if logo_path:
        try:
            abs_path = os.path.join(app.static_folder, logo_path)
            if os.path.exists(abs_path):
                mtime = os.path.getmtime(abs_path)
                cached_logo = _LOGO_B64_CACHE.get(abs_path)
                if cached_logo and cached_logo[0] == mtime:
                    logo_base64 = cached_logo[1]
                else:
                    with open(abs_path, 'rb') as _f:
                        _lb   = _f.read()
                        _ext  = os.path.splitext(abs_path)[1].lower()
                        _mime = 'image/png' if _ext == '.png' else 'image/jpeg'
                        logo_base64 = f"data:{_mime};base64,{base64.b64encode(_lb).decode('utf-8')}"
                    _LOGO_B64_CACHE[abs_path] = (mtime, logo_base64)
        except Exception:
            logo_base64 = None

    # ── Google Fonts <link> tag (non-render-blocking) ────────────────────
    font_web = cfg['theme_font_web']
    gf_param = _GOOGLE_FONTS_MAP.get(font_web)
    if gf_param:
        font_link_tag = (
            f'<link href="https://fonts.googleapis.com/css2?family={gf_param}&display=swap" '
            f'rel="stylesheet" media="print" onload="this.media=\'all\'">'
        )
    else:
        font_link_tag = ''  # Custom / system font — no Google Fonts link needed
    # Compute darkened shade of primary for --primary-dark

    def _darken(hex_col, factor=0.75):
        hex_col = hex_col.lstrip('#')
        try:
            r, g, b = int(hex_col[0:2], 16), int(hex_col[2:4], 16), int(hex_col[4:6], 16)
            return '#{:02x}{:02x}{:02x}'.format(int(r*factor), int(g*factor), int(b*factor))
        except Exception:
            return '#0d1457'
    primary     = cfg['theme_primary']
    secondary   = cfg['theme_secondary']
    accent      = cfg['theme_accent']
    student_col = cfg['theme_student']
    icon_color  = cfg.get('theme_icon_color',  '#4f46e5')
    btn_bg      = cfg.get('theme_btn_bg',      '#1a237e')
    btn_text    = cfg.get('theme_btn_text',    '#ffffff')
    heading_col = cfg.get('theme_heading_color','#1e1b4b')
    body_text   = cfg.get('theme_body_text',   '#1e293b')
    muted_text  = cfg.get('theme_muted_text',  '#64748b')
    page_bg     = cfg.get('theme_page_bg',     '#f0f4f8')
    card_bg     = cfg.get('theme_card_bg',     '#ffffff')
    sidebar_bg  = cfg.get('theme_sidebar_bg',  '#1a237e')
    link_color  = cfg.get('theme_link_color',  '#3949ab')
    hover_color = cfg.get('theme_hover_color', '#4f46e5')
    border_color= cfg.get('theme_border_color','#e2e8f0')
    success_col = cfg.get('theme_success_color','#16a34a')
    warning_col = cfg.get('theme_warning_color','#f59e0b')
    danger_col  = cfg.get('theme_danger_color', '#dc2626')
    primary_dark = _darken(primary)
    student_dark = _darken(student_col)

    # ── Injected <style> block (overrides per-template :root definitions) ─
    css_font_family = f"'{font_web}', sans-serif" if font_web in _GOOGLE_FONTS_MAP else f'{font_web}, sans-serif'
    vars_css = f""":root {{
  /* Brand Colors */
  --primary:        {primary};
  --primary-light:  {secondary};
  --primary-lighter:{secondary};
  --primary-dark:   {primary_dark};
  --accent:         {accent};
  --green-dk:       {student_dark};
  --green:          {student_col};
  /* Extended Theme Colors */
  --theme-icon-color:    {icon_color};
  --theme-btn-bg:        {btn_bg};
  --theme-btn-text:      {btn_text};
  --theme-heading-color: {heading_col};
  --theme-body-text:     {body_text};
  --theme-muted-text:    {muted_text};
  --theme-page-bg:       {page_bg};
  --theme-card-bg:       {card_bg};
  --theme-sidebar-bg:    {sidebar_bg};
  --theme-link-color:    {link_color};
  --theme-hover-color:   {hover_color};
  --theme-border-color:  {border_color};
  --theme-success:       {success_col};
  --theme-warning:       {warning_col};
  --theme-danger:        {danger_col};
  --theme-font:     {css_font_family};
  --brand-gradient: linear-gradient(135deg, {sidebar_bg} 0%, {primary} 50%, {primary_dark} 100%);
  --brand-gradient-h: linear-gradient(90deg, {sidebar_bg} 0%, {primary} 100%);
}}"""
    theme_vars_tag = f'<style id="site-theme-vars">\n{vars_css}\n</style>'
    theme_style_tag = f"""{font_link_tag}
<style id="site-theme-vars">
{vars_css}
body {{ font-family: {css_font_family}; background: {page_bg}; color: {body_text}; }}
/* Universal Dynamic Theme Bindings */
div.topbar, .header-bar, .test-settings-header {{
  background: linear-gradient(135deg, {sidebar_bg} 0%, {primary} 50%, {primary_dark} 100%) !important;
  color: #ffffff !important;
}}
div.topbar h1, div.topbar p, div.topbar small, .header-bar h1, .header-bar p {{
  color: #ffffff !important;
}}
header.topbar {{
  background: #ffffff !important;
}}
.login-btn, .btn-primary, .btn-submit, .btn-action-primary {{
  background: {btn_bg} !important;
  color: {btn_text} !important;
  border-color: {btn_bg} !important;
}}
.logo-icon {{
  background: linear-gradient(135deg, {sidebar_bg} 0%, {primary} 100%) !important;
  color: #ffffff !important;
}}
.school-name {{
  color: {heading_col} !important;
}}
.data-table thead th, table.data-table thead th, .modern-table thead th, .table thead th {{
  background: linear-gradient(90deg, {sidebar_bg} 0%, {primary} 100%) !important;
  color: #ffffff !important;
}}
</style>"""

    # ── t() translation helper ───────────────────────────────────────────
    active_lang = session.get('student_lang') or cfg['active_language']

    def t(key, fallback=None):
        """Return translated string for given key, falling back to English."""
        if active_lang != 'en':
            try:
                conn = get_db()
                cur  = conn.cursor()
                cur.execute(
                    'SELECT translated FROM translation_cache WHERE lang_code=? AND string_key=?',
                    (active_lang, key)
                )
                row = cur.fetchone()
                conn.close()
                if row and row[0]:
                    return row[0]
            except Exception:
                pass
        # Fallback: English
        try:
            from ui_strings import UI_STRINGS
            return UI_STRINGS.get(key, fallback or key)
        except Exception:
            return fallback or key
    return dict(
        school_name=cfg['school_name'],
        school_address=cfg['school_address'],
        academic_session=cfg['academic_session'],
        logo_path=logo_path,
        logo_base64=logo_base64,
        theme_primary=primary,
        theme_secondary=secondary,
        theme_accent=accent,
        theme_student=student_col,
        theme_icon_color=icon_color,
        theme_btn_bg=btn_bg,
        theme_btn_text=btn_text,
        theme_heading_color=heading_col,
        theme_body_text=body_text,
        theme_muted_text=muted_text,
        theme_page_bg=page_bg,
        theme_card_bg=card_bg,
        theme_sidebar_bg=sidebar_bg,
        theme_link_color=link_color,
        theme_hover_color=hover_color,
        theme_border_color=border_color,
        theme_success_color=success_col,
        theme_warning_color=warning_col,
        theme_danger_color=danger_col,
        theme_font_web=font_web,
        theme_font_export=cfg['theme_font_export'],
        developer_credit=cfg['developer_credit'],
        active_language=active_lang,
        theme_style_tag=theme_style_tag,
        theme_vars_tag=theme_vars_tag,
        t=t,
    )



def log_audit_event(user_type, user_id, action, target_table='', target_id='', ip_address=''):
    """
    Inserts record into audit_logs table for audit tracking.
    """
    try:
        if not ip_address and request:
            ip_address = request.remote_addr or ''
        conn = get_db()
        c = conn.cursor()
        c.execute("""INSERT INTO audit_logs (user_type, user_id, action, target_table, target_id, ip_address)
                     VALUES (?, ?, ?, ?, ?, ?)""",
                  (str(user_type or 'system'), str(user_id or 'anon'), str(action),
                   str(target_table or ''), str(target_id or ''), str(ip_address or '')))
        conn.commit()
        conn.close()
    except Exception as e:
        app.logger.error(f"Failed to record audit log: {e}")



def _get_class_subject_map():
    """
    Helper function to get a mapping of classes to their available subjects.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT DISTINCT class, subject FROM questions WHERE class IS NOT NULL AND class != ''
                 UNION
                 SELECT DISTINCT class, subject FROM coding_questions WHERE class IS NOT NULL AND class != ''
                 UNION
                 SELECT DISTINCT class, subject FROM test_papers WHERE class IS NOT NULL AND class != ''
                 ORDER BY class, subject""")
    rows = c.fetchall()
    conn.close()
    csmap = {}
    for r in rows:
        csmap.setdefault(r['class'], []).append(r['subject'])
    return csmap



# ---------------------------------------------------------------------------
_DEFAULT_SETTINGS = {
    'school_name':       'RRB Group of Schools',
    'school_address':    '',
    'academic_session':  '',
    'logo_path':         '',
    # Brand Colors
    'theme_primary':     '#1a237e',
    'theme_secondary':   '#3949ab',
    'theme_accent':      '#10b981',
    'theme_student':     '#1b5e20',
    # Extended Colors
    'theme_icon_color':  '#4f46e5',
    'theme_btn_bg':      '#1a237e',
    'theme_btn_text':    '#ffffff',
    'theme_heading_color':   '#1e1b4b',
    'theme_body_text':       '#1e293b',
    'theme_muted_text':      '#64748b',
    'theme_page_bg':         '#f0f4f8',
    'theme_card_bg':         '#ffffff',
    'theme_sidebar_bg':      '#1a237e',
    'theme_link_color':      '#3949ab',
    'theme_hover_color':     '#4f46e5',
    'theme_border_color':    '#e2e8f0',
    'theme_success_color':   '#16a34a',
    'theme_warning_color':   '#f59e0b',
    'theme_danger_color':    '#dc2626',
    # Fonts
    'theme_font_web':    'Poppins',
    'theme_font_export': 'Arial',
    'developer_credit':  'Developed by Gaurav Shukla & Team',
    'active_language':   'en',
}



_DEFAULT_THEME_SETTINGS = {
    # Brand Colors
    'theme_primary':         '#1a237e',
    'theme_secondary':       '#3949ab',
    'theme_accent':          '#10b981',
    'theme_student':         '#1b5e20',
    # Extended Colors
    'theme_icon_color':      '#4f46e5',
    'theme_btn_bg':          '#1a237e',
    'theme_btn_text':        '#ffffff',
    'theme_heading_color':   '#1e1b4b',
    'theme_body_text':       '#1e293b',
    'theme_muted_text':      '#64748b',
    'theme_page_bg':         '#f0f4f8',
    'theme_card_bg':         '#ffffff',
    'theme_sidebar_bg':      '#1a237e',
    'theme_link_color':      '#3949ab',
    'theme_hover_color':     '#4f46e5',
    'theme_border_color':    '#e2e8f0',
    'theme_success_color':   '#16a34a',
    'theme_warning_color':   '#f59e0b',
    'theme_danger_color':    '#dc2626',
    # Fonts
    'theme_font_web':        'Poppins',
    'theme_font_export':     'Arial',
    'developer_credit':      'Developed by Gaurav Shukla & Team',
}



def get_maintenance_state():
    """Fetch live maintenance settings from SQLite settings table."""
    state = {
        'maintenance': False,
        'message': 'The exam portal is temporarily under maintenance. Please wait a few minutes.',
        'eta': ''
    }
    try:
        conn = get_db()
        rows = conn.execute(
            "SELECT key, value FROM settings WHERE key IN ('maintenance_mode', 'maintenance_message', 'maintenance_eta')"
        ).fetchall()
        conn.close()
        kv = {r['key']: (r['value'] or '') for r in rows}
        state['maintenance'] = kv.get('maintenance_mode', '0').strip().lower() in ('1', 'true', 'yes', 'on')
        if kv.get('maintenance_message', '').strip():
            state['message'] = kv['maintenance_message'].strip()
        state['eta'] = kv.get('maintenance_eta', '').strip() or None
    except Exception:
        pass
    return state

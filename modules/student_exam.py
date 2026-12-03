"""Auto-modularized from app.py -> modules/student_exam.py"""

import curriculum_data
import datetime
import json
import os
import random
import sqlite3
import time
import uuid
from ai_tool_advisor import determine_exam_tools
from exam_lifecycle import archive_student_attempt, check_disconnect_safeguards, get_authoritative_remaining_seconds, log_attempt_event, parse_iso_dt
from flask import g, jsonify, redirect, render_template, request, session, url_for
from test_register_manager import canonical_test_no
from validators import SAVE_ANSWER_SCHEMA, STUDENT_LOGIN_SCHEMA, validate_schema
from core.ai_providers import _get_gemini_key
from core.auth import generate_jwt_token, jwt_required, student_required, verify_password
from core.database import _get_class_subject_map, get_active_session_for_student, get_db, get_latest_session_for_student, get_session_remaining_seconds, get_setting, get_student_schedule_status, log_audit_event, update_scheduled_tests_status
from core.extensions import JWT_EXPIRATION_HOURS, app, limiter
from core.utils import _get_multi_section_info, _save_or_update_result, _shuffle_options_safe, auto_submit_expired_exams, is_language_subject, score_student_question


@app.route('/')


@app.route('/login')


def index():
    """
    Render the student login page with available classes, subjects, bulletins, and class teachers.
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
    class_subject_map = {}
    for row in rows:
        cls = row['class']
        sub = row['subject']
        if cls not in class_subject_map:
            class_subject_map[cls] = []
        class_subject_map[cls].append(sub)
    # Get active bulletins for the student login page bulletin board
    c.execute("""SELECT b.title, b.content, b.poster_type, b.target_class, b.created_at,
                        COALESCE(t.name, 'Admin') as poster_name
                 FROM bulletins b
                 LEFT JOIN teachers t ON b.posted_by = t.id AND b.poster_type = 'teacher'
                 WHERE b.is_active = 1
                 ORDER BY b.created_at DESC LIMIT 10""")
    bulletins = [dict(r) for r in c.fetchall()]
    # Get class teachers for display
    c.execute("""SELECT ta.class, ta.section, t.name, t.picture
                 FROM teacher_assignments ta
                 JOIN teachers t ON ta.teacher_id = t.id
                 WHERE ta.is_class_teacher = 1
                 ORDER BY ta.class, ta.section""")
    class_teachers = [dict(r) for r in c.fetchall()]
    # Get active & upcoming test schedules to flash on Notice Board
    update_scheduled_tests_status()
    c.execute("""SELECT * FROM scheduled_tests 
                 WHERE status IN ('scheduled', 'active') 
                 ORDER BY scheduled_date ASC, start_time ASC LIMIT 10""")
    scheduled_tests = [dict(r) for r in c.fetchall()]
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path = get_setting('logo_path', '')
    conn.close()
    return render_template('index.html',
                           class_subject_map=class_subject_map,
                           bulletins=bulletins,
                           scheduled_tests=scheduled_tests,
                           class_teachers=class_teachers,
                           school_name=school_name,
                           logo_path=logo_path)



@app.route('/student_login', methods=['POST'])


@validate_schema(STUDENT_LOGIN_SCHEMA)


def student_login():
    """
    Handle student login and exam registration. Validates class lock, manages reattempt requests.
    """
    auto_submit_expired_exams()
    name        = request.form.get('name', '').strip()
    student_id  = request.form.get('student_id', '').strip()
    class_      = request.form.get('class', '').strip()
    section     = request.form.get('section', '').strip()
    subject     = request.form.get('subject', '').strip()
    test_no     = request.form.get('test_no', '').strip()   # Feature #4
    ip          = request.remote_addr
    if not all([name, student_id, class_, section, subject]):
        return "All fields required (Name, Admission No, Class, Section, Subject)", 400
    conn = get_db()
    c = conn.cursor()
    # Auto-select active or scheduled test if no specific test_no was selected by student
    if not test_no:
        clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        c.execute("""SELECT test_no FROM scheduled_tests
                     WHERE (class=? OR class LIKE ?) AND (? = '' OR section=? OR section='' OR section IS NULL)
                       AND LOWER(subject)=LOWER(?) AND status != 'cancelled'
                     ORDER BY CASE WHEN status='active' THEN 0 WHEN status='scheduled' THEN 1 ELSE 2 END, id DESC
                     LIMIT 1""",
                  (class_, f"%{clean_cls}%", section, section, subject))
        sch_row = c.fetchone()
        if sch_row and sch_row['test_no']:
            test_no = sch_row['test_no']
        else:
            conn.close()
            return render_template('index.html',
                                   error=f"No test is currently scheduled for Class {class_} ({section}) - {subject}. Students can only take scheduled tests.",
                                   class_subject_map=_get_class_subject_map(),
                                   bulletins=[], scheduled_tests=[], class_teachers=[],
                                   school_name=get_setting('school_name','RRB Group of Schools'),
                                   logo_path=get_setting('logo_path',''))

    # ── INACTIVE TEST PAPER CHECK ─────────────────────────────────
    if class_ and subject and test_no:
        clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        inact_query = """SELECT id FROM test_papers 
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=0"""
        inact_params = [class_, f"%{clean_cls}%", subject, test_no]
        if section:
            inact_query += " AND (section=? OR section='' OR section IS NULL)"
            inact_params.append(section)
        c.execute(inact_query, inact_params)
        if c.fetchone():
            conn.close()
            return render_template('index.html',
                                   error=f"Test '{test_no}' is currently inactive and not available. Please contact your teacher or administrator.",
                                   class_subject_map=_get_class_subject_map(),
                                   bulletins=[], scheduled_tests=[], class_teachers=[],
                                   school_name=get_setting('school_name','RRB Group of Schools'),
                                   logo_path=get_setting('logo_path',''))

    # ── SCHEDULE EXISTENCE & LOCK CHECK ───────────────────────────
    _has_reset_grant = False
    if class_ and subject and test_no:
        # Check if student has an active per-student fresh-attempt grant from Test Reset
        c.execute("""
            SELECT id, window_start, window_end FROM test_attempt_grants
            WHERE student_id=? AND class=? AND UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?))
              AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=1
            ORDER BY id DESC LIMIT 1
        """, (student_id, class_, section, subject, test_no))
        _has_reset_grant = bool(c.fetchone())

        # Check if student is reconnecting to an ongoing exam or has an approved reattempt
        c.execute("SELECT status FROM students WHERE student_id=?", (student_id,))
        _cur_st = c.fetchone()
        _is_reconnecting = bool(_cur_st and _cur_st['status'] == 'In Progress')
        c.execute("SELECT id FROM reattempt_requests WHERE student_id=? AND class=? AND subject=? AND status='approved'",
                  (student_id, class_, subject))
        _has_approved_reattempt = bool(c.fetchone())
        ms_info = _get_multi_section_info(class_, subject, test_no, conn)
        sch_res = {'state': 'active'} if (_is_reconnecting or _has_approved_reattempt) else get_student_schedule_status(class_, section, subject, test_no, student_id)
        if sch_res['state'] in ('upcoming', 'expired'):
            conn.close()
            return render_template('index.html',
                                   error=f"Test '{test_no}' is locked. {sch_res['message']}",
                                   class_subject_map=_get_class_subject_map(),
                                   bulletins=[], scheduled_tests=[], class_teachers=[],
                                   school_name=get_setting('school_name','RRB Group of Schools'),
                                   logo_path=get_setting('logo_path',''))
        elif sch_res['state'] == 'none' and not ms_info:
            conn.close()
            return render_template('index.html',
                                   error=f"Test '{test_no}' is not scheduled. Students can only take scheduled tests.",
                                   class_subject_map=_get_class_subject_map(),
                                   bulletins=[], scheduled_tests=[], class_teachers=[],
                                   school_name=get_setting('school_name','RRB Group of Schools'),
                                   logo_path=get_setting('logo_path',''))
        # If the current active schedule window was created by a Test Reset,
        # unticked students (without a grant and without an approved reattempt) must NOT gain a retake.
        if sch_res['state'] == 'active' and not _has_reset_grant and not _has_approved_reattempt and not _is_reconnecting:
            _sch_row = sch_res.get('schedule') or {}
            c.execute("""
                SELECT id FROM test_resets
                WHERE test_no=? AND class=? AND UPPER(TRIM(section))=UPPER(TRIM(?))
                  AND LOWER(subject)=LOWER(?)
                  AND new_window_start=? AND new_window_end=?
                ORDER BY id DESC LIMIT 1
            """, (test_no, class_, section, subject,
                  _sch_row.get('start_time', ''), _sch_row.get('end_time', '')))
            if c.fetchone():
                conn.close()
                return render_template('index.html',
                                       error=f"You are not included in the reset window for Test '{test_no}'. Contact your teacher or administrator.",
                                       class_subject_map=_get_class_subject_map(),
                                       bulletins=[], scheduled_tests=[], class_teachers=[],
                                       school_name=get_setting('school_name','RRB Group of Schools'),
                                       logo_path=get_setting('logo_path',''))

    # ── CLASS LOCK CHECK (WITH MANAGE STUDENTS SYNCHRONIZATION) ───
    form_cls = (class_ or '').strip()
    form_clean_cls = form_cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip().lower()
    form_sec = (section or '').strip().upper()
    # Check authoritative record in students table (Manage Students)
    c.execute('''SELECT student_id, admission_no, class, section FROM students
                 WHERE LOWER(TRIM(COALESCE(student_id, ''))) = LOWER(TRIM(?))
                    OR LOWER(TRIM(COALESCE(admission_no, ''))) = LOWER(TRIM(?))
                 ORDER BY CASE WHEN admission_no IS NOT NULL AND admission_no != '' THEN 0 ELSE 1 END, rowid DESC
                 LIMIT 1''', (student_id, student_id))
    reg_student = c.fetchone()
    if reg_student and reg_student['class']:
        reg_cls = (reg_student['class'] or '').strip()
        reg_clean_cls = reg_cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip().lower()
        reg_sec = (reg_student['section'] or '').strip().upper()
        # Synchronize student_class_lock so it always matches authoritative Manage Students data
        c.execute('''INSERT OR REPLACE INTO student_class_lock (student_id, class, section, locked_at)
                     VALUES (?, ?, ?, CURRENT_TIMESTAMP)''', (student_id, reg_cls, reg_sec))
        conn.commit()
        # Check for class or section mismatch against authoritative record
        if form_clean_cls != reg_clean_cls or (reg_sec and form_sec != reg_sec):
            conn.close()
            return render_template('index.html',
                                   error=f"You are registered to Class {reg_cls} Section {reg_sec}. Please select Class {reg_cls} Section {reg_sec} or contact Admin.",
                                   class_subject_map=_get_class_subject_map(),
                                   bulletins=[], scheduled_tests=[], class_teachers=[],
                                   school_name=get_setting('school_name','RRB Group of Schools'),
                                   logo_path=get_setting('logo_path',''))
    else:
        # Fallback check against student_class_lock with case-insensitive section comparison
        c.execute("SELECT class, section FROM student_class_lock WHERE student_id=?", (student_id,))
        lock = c.fetchone()
        if lock:
            lock_cls = (lock['class'] or '').strip()
            lock_clean_cls = lock_cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip().lower()
            lock_sec = (lock['section'] or '').strip().upper()
            if form_clean_cls != lock_clean_cls or (lock_sec and form_sec != lock_sec):
                conn.close()
                return render_template('index.html',
                                       error=f"You are locked to Class {lock_cls} Section {lock_sec}. Contact Admin to change.",
                                       class_subject_map=_get_class_subject_map(),
                                       bulletins=[], scheduled_tests=[], class_teachers=[],
                                       school_name=get_setting('school_name','RRB Group of Schools'),
                                       logo_path=get_setting('logo_path',''))
            else:
                if lock['section'] != form_sec:
                    c.execute("UPDATE student_class_lock SET section=? WHERE student_id=?", (form_sec, student_id))
                    conn.commit()
        else:
            c.execute("INSERT OR REPLACE INTO student_class_lock (student_id, class, section) VALUES (?,?,?)",
                      (student_id, form_cls, form_sec))
            conn.commit()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    # BUG-001 FIX: Only block if student submitted THIS specific test (same subject+test_no)
    # Different test_no = new exam, must never be blocked by a previous test's submission
    if student and student['status'] == 'Submitted':
        prev_subject = student['subject'] or ''
        # Check if student has an APPROVED reattempt request!
        c.execute("""
            SELECT id, approval_mode, extra_minutes, frozen_remaining_seconds
            FROM reattempt_requests
            WHERE student_id=? AND class=? AND subject=? AND status='approved'
            ORDER BY id DESC LIMIT 1
        """, (student_id, class_, subject))
        approved_req = c.fetchone()
        if approved_req:
            app_mode = approved_req['approval_mode'] or 'fresh'
            req_id = approved_req['id']
            extra_m = int(approved_req['extra_minutes'] or 0)
            now_dt = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            now_str = now_dt.strftime('%Y-%m-%d %H:%M:%S')
            new_token = str(uuid.uuid4())
            session['session_token'] = new_token
            _sn = request.headers.get('User-Agent', 'Unknown')[:255]
            if app_mode == 'resume':
                # Resume mode: keep all responses, restore frozen remaining seconds + extra minutes
                frozen_sec = approved_req['frozen_remaining_seconds'] or student.get('remaining_seconds') or 300
                restored_sec = max(60, int(frozen_sec) + (extra_m * 60))
                c.execute("""
                    UPDATE students
                    SET status='In Progress',
                        pause_status='none',
                        remaining_seconds=?,
                        running_since=?,
                        session_token=?,
                        submission_reason=NULL,
                        name=?, ip=?, system_name=?
                    WHERE student_id=?
                """, (restored_sec, now_str, new_token, name, ip, _sn, student_id))
                c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE id=?", (req_id,))
                conn.commit()
                log_attempt_event(conn, student_id, 'resumed', actor='student',
                                  remaining_seconds=restored_sec,
                                  details=f"Approved reattempt started in Resume mode. Restored {restored_sec}s.")
                session.update({'student_id': student_id, 'student_name': name,
                                'class': class_, 'subject': subject, 'section': section, 'test_no': test_no,
                                'test_type': 'MCQ', 'resume_mode': True})
                conn.close()
                return redirect(url_for('waiting'))
            else:
                # Fresh mode: archive attempt, reset responses & shuffled_questions, increment attempt number
                archive_student_attempt(conn, student_id, reason='approved_fresh_reattempt')
                c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE id=?", (req_id,))
                c.execute("DELETE FROM responses WHERE student_id=?", (student_id,))
                c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
                c.execute("DELETE FROM results WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)", (student_id, class_, subject))
                c.execute("""UPDATE students
                             SET status='Not Started', exam_started_at=NULL,
                                 remaining_seconds=NULL, running_since=NULL,
                                 submission_reason=NULL, pause_status='none',
                                 disconnect_count=0, total_disconnect_seconds=0,
                                 current_attempt_number=COALESCE(current_attempt_number, 1) + 1,
                                 class=?, subject=?, section=?, ip=?, system_name=?
                             WHERE student_id=?""",
                          (class_, subject, section, ip, _sn, student_id))
                conn.commit()
        # Check if previous submission was for the SAME test
        c.execute("""SELECT id FROM results
                     WHERE student_id=? AND LOWER(subject)=LOWER(?) AND (
                         (? != '' AND chapter=?) OR
                         (? = '' AND LOWER(subject)=LOWER(?))
                     ) LIMIT 1""",
                  (student_id, subject,
                   test_no, test_no,
                   test_no, subject))
        same_test_result = c.fetchone()
        if same_test_result and (prev_subject.lower() == subject.lower() or (test_no and not _has_reset_grant)):
            # Same test attempted again — show reattempt prompt
            conn.commit()
            conn.close()
            session.update({'student_id': student_id, 'student_name': name,
                            'class': class_, 'subject': subject, 'section': section, 'test_no': test_no})
            return redirect(url_for('submitted'))
        else:
            # Different test (new test_no or different subject) — reset status and allow
            c.execute("""UPDATE students SET status='Not Started', exam_started_at=NULL,
                          class=?, subject=?, section=?, ip=? WHERE student_id=?""",
                      (class_, subject, section, ip, student_id))
            c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
            conn.commit()

    # ── RESUME-ON-RECONNECT ─────────────────────────────────────────────────
    # If a student is 'In Progress' on the SAME test (same subject + test_no),
    # this is a reconnect after a power cut / browser crash — NOT a fresh start.
    # We must NOT delete or reshuffle their questions; their saved answers in the
    # `responses` table are intact and will be pre-filled by /get_questions.
    # The timer in /get_exam_time already deducts elapsed time from exam_started_at,
    # so the remaining time shown on reconnect is automatically correct.
    if student and student['status'] == 'In Progress':
        prev_subject = (student['subject'] or '').strip()
        prev_test_no = ((student['test_no'] if 'test_no' in student.keys() else '') or '').strip()
        if prev_subject.lower() == subject.lower() and prev_test_no == test_no:
            # Check Disconnect Safeguards (max 3 reconnects, max 15 mins total offline)
            allowed, guard_msg = check_disconnect_safeguards(student, max_reconnects=3, max_disconnect_minutes=15)
            if not allowed:
                conn.close()
                return render_template('index.html',
                                       error=guard_msg,
                                       class_subject_map=_get_class_subject_map(),
                                       bulletins=[], scheduled_tests=[], class_teachers=[],
                                       school_name=get_setting('school_name','RRB Group of Schools'),
                                       logo_path=get_setting('logo_path',''))
            # Single active device: issue new session_token
            new_token = str(uuid.uuid4())
            session['session_token'] = new_token
            _sn = request.headers.get('User-Agent', 'Unknown')[:255]
            now_dt = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            now_str = now_dt.strftime('%Y-%m-%d %H:%M:%S')
            # Accumulate offline seconds
            tot_disc = int(student.get('total_disconnect_seconds') or 0)
            if student.get('last_heartbeat_at'):
                try:
                    gap = max(0, int((now_dt - parse_iso_dt(student['last_heartbeat_at'])).total_seconds()))
                    tot_disc += gap
                except Exception:
                    pass
            disc_count = int(student.get('disconnect_count') or 0) + 1
            c.execute("""UPDATE students
                         SET name=?, ip=?, system_name=?, session_token=?,
                             running_since=?, disconnect_count=?, total_disconnect_seconds=?
                         WHERE student_id=?""",
                      (name, ip, _sn, new_token, now_str, disc_count, tot_disc, student_id))
            conn.commit()
            log_attempt_event(conn, student_id, 'resumed', actor='student',
                              details=f"Student reconnected. Reconnect #{disc_count}, total offline {tot_disc}s.")
            # Determine test type for correct routing (coding vs MCQ)
            _clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            c.execute("""SELECT paper_type FROM test_papers
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?)
                           AND test_no=? AND paper_type='Coding Test' LIMIT 1""",
                      (class_, f"%{_clean_cls}%", subject, test_no))
            _is_coding_resume = bool(c.fetchone())
            # Detect combined test
            _comb_id, _comb_subjs = None, []
            _ms = None
            if not _is_coding_resume and test_no:
                _ms = _get_multi_section_info(class_, subject, test_no, conn)
                if not _ms:
                    c.execute("""SELECT ct.id FROM combined_tests ct
                                 WHERE ct.test_no=? AND ct.class=? AND ct.is_active=1""",
                              (test_no, class_))
                    _ct = c.fetchone()
                    if _ct:
                        _comb_id = _ct['id']
                        c.execute("""SELECT subject FROM combined_test_subjects
                                     WHERE combined_test_id=? ORDER BY id""", (_comb_id,))
                        _comb_subjs = [r['subject'] for r in c.fetchall()]
            conn.commit()
            conn.close()
            session.update({
                'student_id': student_id, 'student_name': name,
                'class': class_, 'subject': subject, 'section': section, 'test_no': test_no,
                'test_type': 'Coding Test' if _is_coding_resume else 'MCQ',
                'combined_test_id': _comb_id,
                'combined_subjects': _comb_subjs,
                'is_multi_section': bool(_ms),
                'test_paper_id': _ms['tp_id'] if _ms else None,
                'timing_mode': _ms['timing_mode'] if _ms else 'disabled',
                'resume_mode': True
            })
            return redirect(url_for('waiting'))

    # ── END RESUME-ON-RECONNECT ─────────────────────────────────────────────
    system_name = request.headers.get('User-Agent', 'Unknown')[:255]  # limit length
    if student:
        c.execute("""UPDATE students 
                     SET name=?, class=?, subject=?, section=?, ip=?, 
                         test_no=?, system_name=?
                     WHERE student_id=?""",
                  (name, class_, subject, section, ip, test_no, system_name, student_id))
    else:
        c.execute("""INSERT INTO students 
                     (student_id, name, class, subject, section, ip, test_no, system_name, status)
                     VALUES (?,?,?,?,?,?,?,?,'Not Started')""",
                  (student_id, name, class_, subject, section, ip, test_no, system_name))
    conn.commit()
    c.execute("SELECT status, subject FROM students WHERE student_id=?", (student_id,))
    updated_status = c.fetchone()
    if updated_status and updated_status['status'] == 'Submitted' and updated_status['subject'] == subject:
        conn.close()
        session.update({'student_id': student_id, 'student_name': name,
                        'class': class_, 'subject': subject, 'section': section, 'test_no': test_no})
        return redirect(url_for('submitted'))

    # ── CODING TEST DETECTION & ROUTING ────────────────────────────
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    c.execute("""SELECT paper_type FROM test_papers 
                 WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND paper_type='Coding Test' LIMIT 1""",
              (class_, f"%{clean_cls}%", subject, test_no))
    is_coding = bool(c.fetchone())
    if not is_coding and test_no:
        c.execute("""SELECT id FROM coding_questions 
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? LIMIT 1""",
                  (class_, f"%{clean_cls}%", subject, test_no))
        is_coding = bool(c.fetchone())
    if is_coding:
        c.execute("""SELECT id FROM coding_questions
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR topic=?)
                     ORDER BY id""",
                  (class_, f"%{clean_cls}%", subject, test_no, test_no))
        cqids = [r['id'] for r in c.fetchall()]
        if not cqids:
            c.execute("""SELECT id FROM coding_questions
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?)
                         ORDER BY id""",
                      (class_, f"%{clean_cls}%", subject))
            cqids = [r['id'] for r in c.fetchall()]
        random.shuffle(cqids)
        c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
        for idx, qid in enumerate(cqids):
            c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                       (student_id, qid, idx, ''))
        conn.commit()
        conn.close()
        session.update({'student_id': student_id, 'student_name': name,
                        'class': class_, 'subject': subject, 'section': section, 'test_no': test_no,
                        'test_type': 'Coding Test',
                        'combined_test_id': None,
                        'combined_subjects': []})
        return redirect(url_for('waiting'))

    # ── MULTI-SECTION TEST HANDLING ──────────────────────────────────────────
    ms_info = _get_multi_section_info(class_, subject, test_no, conn)
    if ms_info:
        tp_id = ms_info['tp_id']
        timing_mode = ms_info['timing_mode']
        shuffle_secs = bool(ms_info['shuffle_sections'])
        c.execute("""SELECT id, section_name, subject, question_count, duration_minutes, order_index
                     FROM test_sections
                     WHERE test_paper_id=?
                     ORDER BY order_index ASC""", (tp_id,))
        sec_rows = [dict(r) for r in c.fetchall()]
        if shuffle_secs:
            random.shuffle(sec_rows)
        c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
        global_q_idx = 0
        first_sec_id = None
        first_sec_name = ''
        first_sec_dur = 0
        for s_idx, sec in enumerate(sec_rows):
            sec_display_name = sec['section_name']
            if sec.get('subject') and sec.get('subject').lower() not in sec_display_name.lower():
                sec_display_name = f"{sec['section_name']} - {sec['subject']}"
            if s_idx == 0:
                first_sec_id = sec['id']
                first_sec_name = sec_display_name
                first_sec_dur = sec['duration_minutes'] or 0
            c.execute("""SELECT id FROM questions 
                         WHERE section_id=? ORDER BY id""", (sec['id'],))
            s_qids = [r['id'] for r in c.fetchall()]
            if not s_qids:
                c.execute("""SELECT id FROM questions 
                             WHERE class=? AND subject=? AND test_no=? 
                             ORDER BY id""", (class_, sec['subject'], test_no))
                s_qids = [r['id'] for r in c.fetchall()]
            random.shuffle(s_qids)
            for qid in s_qids:
                opt_order = _shuffle_options_safe(qid, c)
                c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                          (student_id, qid, global_q_idx, opt_order))
                global_q_idx += 1
        c.execute("""INSERT OR REPLACE INTO student_section_progress
                     (id, student_id, test_paper_id, current_section_id, locked_sections, section_time_left, updated_at)
                     VALUES (
                         (SELECT id FROM student_section_progress WHERE student_id=? AND test_paper_id=?),
                         ?, ?, ?, '[]', ?, CURRENT_TIMESTAMP
                     )""",
                  (student_id, tp_id, student_id, tp_id, first_sec_id, first_sec_dur * 60))
        if first_sec_name:
            c.execute("UPDATE students SET current_section=? WHERE student_id=?", (first_sec_name, student_id))
        conn.commit()
        conn.close()
        session.update({
            'student_id': student_id, 'student_name': name,
            'class': class_, 'subject': subject, 'section': section, 'test_no': test_no,
            'test_type': 'MCQ',
            'combined_test_id': None,
            'combined_subjects': [],
            'is_multi_section': True,
            'test_paper_id': tp_id,
            'timing_mode': timing_mode
        })
        return redirect(url_for('waiting'))

    # ── END MULTI-SECTION TEST HANDLING ──────────────────────────────────────
    # Shuffle questions — filter by test_no if provided
    # For combined tests, detect and load ALL subjects
    combined_test_id = None
    combined_subjects = []
    if test_no:
        # Check if this test_no is a combined test for this class
        c.execute("""SELECT ct.id FROM combined_tests ct
                      WHERE ct.test_no=? AND ct.class=? AND ct.is_active=1""",
                   (test_no, class_))
        ct_row = c.fetchone()
        if ct_row:
            combined_test_id = ct_row['id']
            c.execute("""SELECT subject FROM combined_test_subjects
                          WHERE combined_test_id=? ORDER BY id""", (combined_test_id,))
            combined_subjects = [r['subject'] for r in c.fetchall()]
            # Load ALL questions across all subjects for this combined test
            placeholders = ','.join(['?']*len(combined_subjects))
            c.execute(f"""SELECT id FROM questions
                           WHERE class=? AND test_no=? AND subject IN ({placeholders})
                           ORDER BY subject, id""",
                       [class_, test_no] + combined_subjects)
            qids = [r['id'] for r in c.fetchall()]
        else:
            c.execute("PRAGMA table_info(questions)")
            q_cols = [col[1] for col in c.fetchall()]
            if 'chapter' in q_cols:
                c.execute("SELECT id FROM questions WHERE class=? AND subject=? AND (test_no=? OR chapter=?) ORDER BY id",
                           (class_, subject, test_no, test_no))
            else:
                c.execute("SELECT id FROM questions WHERE class=? AND subject=? AND test_no=? ORDER BY id",
                           (class_, subject, test_no))
            qids = [r['id'] for r in c.fetchall()]
    else:
        c.execute("SELECT id FROM questions WHERE class=? AND subject=? ORDER BY id", (class_, subject))
        qids = [r['id'] for r in c.fetchall()]
    random.shuffle(qids)
    c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
    for idx, qid in enumerate(qids):
        opt_order = _shuffle_options_safe(qid, c)
        c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                   (student_id, qid, idx, opt_order))
    conn.commit()
    conn.close()
    session.update({'student_id': student_id, 'student_name': name,
                    'class': class_, 'subject': subject, 'section': section, 'test_no': test_no,
                    'test_type': 'MCQ',
                    'combined_test_id': combined_test_id,
                    'combined_subjects': combined_subjects})
    return redirect(url_for('waiting'))



@app.route('/api/get_subjects_for_class')


def api_get_subjects_for_class():
    """Return distinct subjects available for a given class across questions, QB, test papers, and curriculum."""
    class_ = request.args.get('class', '').strip()
    board = (request.args.get('board') or 'CBSE').strip() or 'CBSE'
    if not class_:
        return jsonify({'subjects': []})
    conn = get_db()
    c = conn.cursor()
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    c.execute("""SELECT DISTINCT subject FROM questions WHERE class=? OR class LIKE ?
                 UNION
                 SELECT DISTINCT subject FROM question_bank_items WHERE class=? OR class LIKE ?
                 UNION
                 SELECT DISTINCT subject FROM test_papers WHERE class=? OR class LIKE ?
                 ORDER BY subject""", (class_, f"%{clean_cls}%", class_, f"%{clean_cls}%", class_, f"%{clean_cls}%"))
    db_subjs = [r['subject'] for r in c.fetchall() if r['subject']]
    conn.close()
    curr_subjs = []
    try:
        curr_subjs = curriculum_data.get_subjects_for_class(clean_cls, board) or []
    except Exception:
        pass
    seen = set()
    all_subjs = []
    for s in db_subjs + curr_subjs:
        s_clean = s.strip()
        if s_clean and s_clean.lower() not in seen:
            seen.add(s_clean.lower())
            all_subjs.append(s_clean)
    all_subjs.sort()
    return jsonify({'subjects': all_subjs})



@app.route('/api/student_lookup')


@app.route('/api/student/lookup')


def api_student_lookup():
    """
    Look up a student by admission number (or student_id) for instant login autofill.
    Searches both admission_no and student_id fields.
    """
    admission_no = request.args.get('admission_no', '').strip() or request.args.get('student_id', '').strip()
    if not admission_no:
        return jsonify({'status': 'error', 'found': False, 'message': 'Admission number is required'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT student_id, admission_no, name, class, section, house, dob, parents_name
        FROM students
        WHERE LOWER(TRIM(COALESCE(admission_no, ''))) = LOWER(TRIM(?))
           OR LOWER(TRIM(COALESCE(student_id, ''))) = LOWER(TRIM(?))
        ORDER BY CASE WHEN admission_no IS NOT NULL AND admission_no != '' THEN 0 ELSE 1 END, rowid DESC
        LIMIT 1
    """, (admission_no, admission_no))
    row = c.fetchone()
    conn.close()
    if not row:
        return jsonify({'status': 'success', 'found': False, 'message': 'Student not found in registry'})
    st = dict(row)
    return jsonify({
        'status': 'success',
        'found': True,
        'student': {
            'student_id': st.get('student_id') or admission_no,
            'admission_no': st.get('admission_no') or st.get('student_id') or admission_no,
            'name': st.get('name') or '',
            'class': st.get('class') or '',
            'section': (st.get('section') or '').strip().upper(),
            'house': st.get('house') or '',
            'dob': st.get('dob') or '',
            'parents_name': st.get('parents_name') or ''
        }
    })



@app.route('/api/test_numbers')


def api_test_numbers():
    """Return distinct test_no values for a class+subject combo with schedule lock status."""
    class_   = request.args.get('class','').strip()
    section  = request.args.get('section','').strip()
    subject  = request.args.get('subject','').strip()
    for_student = request.args.get('for_student', '').strip()
    is_student = (for_student == '1') or (not session.get('admin_logged_in') and not session.get('teacher_logged_in'))
    if not class_:
        return jsonify({'test_numbers': [], 'test_details': [], 'combined_tests': []})
    conn = get_db()
    c = conn.cursor()
    if subject:
        clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        # Identify all test_no values that are explicitly marked inactive (is_active=0)
        inact_query = """SELECT DISTINCT test_no FROM test_papers 
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND is_active=0 AND test_no IS NOT NULL AND test_no != ''"""
        inact_params = [class_, f"%{clean_cls}%", subject]
        if section:
            inact_query += " AND (section=? OR section='' OR section IS NULL)"
            inact_params.append(section)
        c.execute(inact_query, inact_params)
        inactive_test_nos = set(r[0] for r in c.fetchall() if r[0])
        # Active test_papers
        act_query = """SELECT DISTINCT test_no FROM test_papers 
                       WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND is_active=1 AND test_no IS NOT NULL AND test_no != ''"""
        act_params = [class_, f"%{clean_cls}%", subject]
        if section:
            act_query += " AND (section=? OR section='' OR section IS NULL)"
            act_params.append(section)
        c.execute(act_query, act_params)
        active_tp_nos = set(r[0] for r in c.fetchall() if r[0])
        # Questions table test numbers
        c.execute("""SELECT DISTINCT COALESCE(NULLIF(test_no,''), chapter) as tno FROM questions 
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no IS NOT NULL AND test_no != '' OR chapter IS NOT NULL AND chapter != '')""",
                  (class_, f"%{clean_cls}%", subject))
        q_nos = set(r[0] for r in c.fetchall() if r[0])
        # Coding questions table test numbers
        c.execute("""SELECT DISTINCT test_no FROM coding_questions
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no IS NOT NULL AND test_no != ''""",
                  (class_, f"%{clean_cls}%", subject))
        cq_nos = set(r[0] for r in c.fetchall() if r[0])
        # Also get any test numbers defined in scheduled_tests directly
        c.execute("""SELECT DISTINCT test_no FROM scheduled_tests
                     WHERE (class=? OR class LIKE ?) AND (? = '' OR section=? OR section='' OR section IS NULL)
                       AND LOWER(subject)=LOWER(?) AND status != 'cancelled' AND test_no IS NOT NULL AND test_no != ''""",
                  (class_, f"%{clean_cls}%", section, section, subject))
        sched_nos = set(r[0] for r in c.fetchall() if r[0])
        # Combine active and subtract any inactive test papers
        valid_nos = (active_tp_nos | q_nos | cq_nos | sched_nos) - inactive_test_nos
        test_numbers = sorted(list(valid_nos))
    else:
        test_numbers = []
    # Calculate schedule lock status for each test_no
    update_scheduled_tests_status()
    test_details = []
    for tn in test_numbers:
        sch_res = get_student_schedule_status(class_, section, subject, tn)
        state = sch_res.get('state', 'none')
        # When serving student view, only show scheduled tests!
        if is_student and state == 'none':
            continue
        is_locked = False
        status_label = ""
        msg = sch_res.get('message', '')
        if state == 'upcoming':
            is_locked = True
            sch_info = sch_res.get('schedule', {})
            st_time = sch_info.get('start_dt_str', sch_info.get('start_time', ''))
            status_label = f"🔒 Locked (Scheduled for {st_time})"
        elif state == 'expired':
            is_locked = True
            status_label = "🔴 Locked (Window Expired)"
        elif state == 'active':
            status_label = "🟢 Available Now"
        test_details.append({
            'test_no': tn,
            'is_locked': is_locked,
            'state': state,
            'status_label': status_label,
            'message': msg
        })
    # For students, test_numbers list only contains the scheduled tests
    if is_student:
        test_numbers = [d['test_no'] for d in test_details]
        combined = []
    else:
        # Combined (multi-subject) tests for this class (admin/teacher view)
        c.execute("""SELECT ct.id, ct.test_no, ct.title,
                            GROUP_CONCAT(cts.subject || '(' || cts.question_count || 'Q)', ', ') as subjects_info
                     FROM combined_tests ct
                     JOIN combined_test_subjects cts ON cts.combined_test_id = ct.id
                     WHERE ct.class=? AND ct.is_active=1
                     GROUP BY ct.id ORDER BY ct.created_at DESC""", (class_,))
        combined = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'test_numbers': test_numbers, 'test_details': test_details, 'combined_tests': combined})



@app.route('/waiting')


@student_required


def waiting():
    """
    Render the waiting page for students to wait for exam to start.
    """
    student_id = session.get('student_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_active FROM exam_control WHERE id=1")
    row = c.fetchone()
    c.execute("SELECT status, class, section, subject, test_no FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    active_sess = get_active_session_for_student(student_id=student_id, conn=conn)
    is_active = (active_sess is not None and active_sess.get('status') in ('running', 'paused')) or (row and bool(row['is_active']))
    lock_info = None
    if student and student['class'] and student['subject']:
        tno = student['test_no'] or session.get('test_no', '')
        # Check if test paper is inactive (only if exam session is NOT actively running)
        if tno and not is_active:
            clean_cls = student['class'].replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            c.execute("""SELECT id FROM test_papers 
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=0""",
                      (student['class'], f"%{clean_cls}%", student['subject'], tno))
            if c.fetchone():
                lock_info = {
                    'title': 'Test Inactive',
                    'message': f"Test '{tno}' is currently marked inactive by the faculty/admin and cannot be attempted at this time.",
                    'icon': 'fa-pause-circle',
                    'color': '#d97706',
                    'state': 'inactive'
                }
        if not lock_info:
            sch_res = get_student_schedule_status(student['class'], student['section'], student['subject'], tno, student_id)
            if sch_res['state'] == 'upcoming':
                lock_info = {'title': 'Exam Locked', 'message': sch_res['message'], 'icon': 'fa-lock', 'color': '#eab308', 'state': 'upcoming'}
            elif sch_res['state'] == 'expired' and student['status'] == 'Not Started':
                lock_info = {'title': 'Exam Window Closed', 'message': sch_res['message'], 'icon': 'fa-times-circle', 'color': '#ef4444', 'state': 'expired'}
            elif sch_res['state'] == 'none':
                ms_info = _get_multi_section_info(student['class'], student['subject'], tno, conn)
                if not ms_info:
                    lock_info = {'title': 'Test Not Scheduled', 'message': f"Test '{tno}' is not scheduled. Students can only take scheduled tests.", 'icon': 'fa-calendar-times', 'color': '#ef4444', 'state': 'none'}
    active_sess = get_active_session_for_student(student_id=student_id, conn=conn)
    is_active = (active_sess is not None and active_sess.get('status') in ('running', 'paused')) or (row and bool(row['is_active']))
    conn.close()
    if not lock_info and is_active:
        if session.get('resume_mode'):
            return redirect(url_for('exam'))
        if session.get('is_multi_section'):
            return redirect(url_for('instructions_stage1'))
        return redirect(url_for('guidelines'))
    return render_template('waiting.html', lock_info=lock_info)



@app.route('/check_exam_status')


@student_required


def check_exam_status():
    """
    API endpoint to check if the exam has started.
    Returns session-specific state, paused status, and custom end_message if ended.
    """
    auto_submit_expired_exams()
    update_scheduled_tests_status()
    student_id = session.get('student_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_active, start_time, duration FROM exam_control WHERE id=1")
    row = c.fetchone()
    c.execute("SELECT status, class, section, subject, test_no FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    # Check if a mid-exam student was force-ended by a Test Reset
    c.execute("""
        SELECT id, force_end_message FROM test_reset_students
        WHERE student_id=? AND was_in_progress=1 AND COALESCE(notice_seen, 0)=0
        ORDER BY id DESC LIMIT 1
    """, (student_id,))
    _reset_notice = c.fetchone()
    if _reset_notice:
        c.execute("UPDATE test_reset_students SET notice_seen=1 WHERE id=?", (_reset_notice['id'],))
        conn.commit()
        end_message = _reset_notice['force_end_message'] or 'Exam ended by administrator for a test reset.'
        conn.close()
        return jsonify({'active': False, 'force_submitted': True, 'end_message': end_message, 'reset_ended': True})

    force_submitted = bool(student and student['status'] == 'Submitted')
    if force_submitted:
        # Check if the session ended with a custom message
        latest_sess = get_latest_session_for_student(student_id=student_id, conn=conn)
        end_message = latest_sess.get('end_message') if latest_sess else None
        conn.close()
        return jsonify({'active': False, 'force_submitted': True, 'end_message': end_message})
    if student and student['class'] and student['subject']:
        tno = student['test_no'] or session.get('test_no', '')
        if tno:
            clean_cls = student['class'].replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            c.execute("""SELECT id FROM test_papers 
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=0""",
                      (student['class'], f"%{clean_cls}%", student['subject'], tno))
            if c.fetchone():
                conn.close()
                return jsonify({'active': False, 'force_submitted': False, 'test_inactive': True, 'message': f"Test '{tno}' is currently inactive."})
        sch_res = get_student_schedule_status(student['class'], student['section'], student['subject'], tno, student_id)
        if sch_res['state'] == 'upcoming':
            conn.close()
            return jsonify({'active': False, 'force_submitted': False, 'schedule_locked': True, 'state': 'upcoming', 'message': sch_res['message']})
        elif sch_res['state'] == 'expired' and student['status'] == 'Not Started':
            conn.close()
            return jsonify({'active': False, 'force_submitted': False, 'schedule_locked': True, 'state': 'expired', 'message': sch_res['message']})
        elif sch_res['state'] == 'none':
            conn.close()
            return jsonify({'active': False, 'force_submitted': False, 'schedule_locked': True, 'state': 'none', 'message': f"Test '{tno}' is not scheduled."})
    # Check session-based control first
    active_sess = get_active_session_for_student(student_id=student_id, conn=conn)
    if active_sess:
        conn.close()
        is_paused = (active_sess.get('status') == 'paused')
        return jsonify({'active': True, 'paused': is_paused, 'force_submitted': False, 'session_id': active_sess['id']})
    # Fallback to global exam_control
    is_active = bool(row and row['is_active'])
    conn.close()
    return jsonify({'active': is_active, 'paused': False, 'force_submitted': False})



@app.route('/exam')


@student_required


def exam():
    """
    Render the exam page with shuffled questions for the student.
    """
    if session.get('test_type') == 'Coding Test':
        return redirect(url_for('coding_exam_list'))
    import random
    conn = get_db()
    c = conn.cursor()
    active_sess = get_active_session_for_student(student_id=session.get('student_id'), conn=conn)
    is_active = (active_sess is not None and active_sess.get('status') in ('running', 'paused'))
    if not is_active:
        c.execute("SELECT is_active FROM exam_control WHERE id=1")
        row = c.fetchone()
        if not row or not row['is_active']:
            conn.close()
            return redirect(url_for('waiting'))
    student_id = session['student_id']
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if student and student['status'] == 'Submitted':
        # Check if student has an APPROVED reattempt request!
        c.execute("""SELECT id, approval_mode, extra_minutes, frozen_remaining_seconds
                     FROM reattempt_requests
                     WHERE student_id=? AND status='approved'
                     ORDER BY id DESC LIMIT 1""", (student_id,))
        approved_req = c.fetchone()
        if approved_req:
            app_mode = approved_req['approval_mode'] or 'fresh'
            req_id = approved_req['id']
            extra_m = int(approved_req['extra_minutes'] or 0)
            now_dt = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            now_str = now_dt.strftime('%Y-%m-%d %H:%M:%S')
            new_token = str(uuid.uuid4())
            session['session_token'] = new_token
            if app_mode == 'resume':
                frozen_sec = approved_req['frozen_remaining_seconds'] or student.get('remaining_seconds') or 300
                restored_sec = max(60, int(frozen_sec) + (extra_m * 60))
                c.execute("""UPDATE students
                             SET status='In Progress', pause_status='none',
                                 remaining_seconds=?, running_since=?, session_token=?,
                                 submission_reason=NULL
                             WHERE student_id=?""", (restored_sec, now_str, new_token, student_id))
                c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE id=?", (req_id,))
                conn.commit()
                log_attempt_event(conn, student_id, 'resumed', actor='student',
                                  remaining_seconds=restored_sec,
                                  details=f"Approved reattempt started on exam page in Resume mode. Restored {restored_sec}s.")
                c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
                student = c.fetchone()
            else:
                archive_student_attempt(conn, student_id, reason='approved_fresh_reattempt')
                c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE id=?", (req_id,))
                c.execute("DELETE FROM responses WHERE student_id=?", (student_id,))
                c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
                c.execute("""UPDATE students
                             SET status='Not Started', exam_started_at=NULL,
                                 remaining_seconds=NULL, running_since=NULL,
                                 submission_reason=NULL, pause_status='none',
                                 disconnect_count=0, total_disconnect_seconds=0,
                                 current_attempt_number=COALESCE(current_attempt_number, 1) + 1
                             WHERE student_id=?""", (student_id,))
                conn.commit()
                c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
                student = c.fetchone()
        else:
            conn.close()
            return redirect(url_for('submitted'))
    if student and student['status'] == 'Not Started':
        tno = (student['test_no'] if ('test_no' in student.keys() and student['test_no']) else session.get('test_no', '') or '').strip()
        if tno:
            clean_cls = student['class'].replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            c.execute("""SELECT id FROM test_papers 
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=0""",
                      (student['class'], f"%{clean_cls}%", student['subject'], tno))
            if c.fetchone():
                conn.close()
                return redirect(url_for('waiting'))
        ms_info = _get_multi_section_info(student['class'], student['subject'], tno, conn)
        sch_res = get_student_schedule_status(student['class'], student['section'], student['subject'], tno, student_id)
        if sch_res['state'] in ('upcoming', 'expired'):
            conn.close()
            return redirect(url_for('waiting'))
        elif sch_res['state'] == 'none' and not ms_info:
            conn.close()
            return redirect(url_for('waiting'))
    if student:
        tno = (student['test_no'] if ('test_no' in student.keys() and student['test_no']) else session.get('test_no', '') or '').strip()
        ms_info = _get_multi_section_info(student['class'], student['subject'], tno, conn)
        if ms_info:
            c.execute("""SELECT COUNT(q.id) FROM questions q
                         JOIN test_sections ts ON q.section_id = ts.id
                         WHERE ts.test_paper_id = ?""", (ms_info['tp_id'],))
            q_count = c.fetchone()[0]
        else:
            c.execute("SELECT COUNT(*) FROM questions WHERE class=? AND subject=?",
                      (student['class'], student['subject']))
            q_count = c.fetchone()[0]
        if q_count == 0:
            conn.close()
            return "No questions available for this subject/class. Please contact admin.", 404
        c.execute("SELECT COUNT(*) FROM shuffled_questions WHERE student_id=?", (student_id,))
        count = c.fetchone()[0]
        if count == 0:
            test_no = (student['test_no'] if ('test_no' in student.keys() and student['test_no']) else session.get('test_no', '') or '').strip()
            if ms_info:
                # Multi-section: populate across all sections
                c.execute("""SELECT id, section_name, subject, duration_minutes, order_index
                             FROM test_sections WHERE test_paper_id=? ORDER BY order_index ASC""", (ms_info['tp_id'],))
                sec_rows = [dict(r) for r in c.fetchall()]
                global_q_idx = 0
                first_sec_id = None
                first_sec_name = ''
                first_sec_dur = 0
                for s_idx, sec in enumerate(sec_rows):
                    sec_display_name = sec['section_name']
                    if sec.get('subject') and sec.get('subject').lower() not in sec_display_name.lower():
                        sec_display_name = f"{sec['section_name']} - {sec['subject']}"
                    if s_idx == 0:
                        first_sec_id = sec['id']
                        first_sec_name = sec_display_name
                        first_sec_dur = sec['duration_minutes'] or 0
                    c.execute("SELECT id FROM questions WHERE section_id=? ORDER BY id", (sec['id'],))
                    s_qids = [r['id'] for r in c.fetchall()]
                    if not s_qids:
                        c.execute("SELECT id FROM questions WHERE class=? AND subject=? AND test_no=? ORDER BY id",
                                  (student['class'], sec['subject'], test_no))
                        s_qids = [r['id'] for r in c.fetchall()]
                    random.shuffle(s_qids)
                    for qid in s_qids:
                        opt_order = _shuffle_options_safe(qid, c)
                        c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                                  (student_id, qid, global_q_idx, opt_order))
                        global_q_idx += 1
                c.execute("""INSERT OR REPLACE INTO student_section_progress
                             (id, student_id, test_paper_id, current_section_id, locked_sections, section_time_left, updated_at)
                             VALUES (
                                 (SELECT id FROM student_section_progress WHERE student_id=? AND test_paper_id=?),
                                 ?, ?, ?, '[]', ?, CURRENT_TIMESTAMP
                             )""",
                          (student_id, ms_info['tp_id'], student_id, ms_info['tp_id'], first_sec_id, first_sec_dur * 60))
                if first_sec_name:
                    c.execute("UPDATE students SET current_section=? WHERE student_id=?", (first_sec_name, student_id))
            elif test_no:
                c.execute("SELECT id FROM questions WHERE class=? AND subject=? AND (test_no=? OR chapter=?) ORDER BY id",
                          (student['class'], student['subject'], test_no, test_no))
                qids = [row['id'] for row in c.fetchall()]
                random.shuffle(qids)
                for idx, qid in enumerate(qids):
                    opt_order = _shuffle_options_safe(qid, c)
                    c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                              (student_id, qid, idx, opt_order))
            else:
                c.execute("SELECT id FROM questions WHERE class=? AND subject=? ORDER BY id",
                          (student['class'], student['subject']))
                qids = [row['id'] for row in c.fetchall()]
                random.shuffle(qids)
                for idx, qid in enumerate(qids):
                    opt_order = _shuffle_options_safe(qid, c)
                    c.execute("INSERT INTO shuffled_questions (student_id, question_id, shuffled_index, option_order) VALUES (?,?,?,?)",
                              (student_id, qid, idx, opt_order))
            conn.commit()
        if student['exam_started_at'] is None or student['status'] == 'Not Started':
            now_str = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S')
            new_token = session.get('session_token') or str(uuid.uuid4())
            session['session_token'] = new_token
            # Calculate initial remaining seconds based on duration
            init_dur_mins = 60
            _act_sess = get_active_session_for_student(student_id=student_id, conn=conn)
            if _act_sess and _act_sess.get('allotted_duration'):
                init_dur_mins = int(_act_sess['allotted_duration'])
            else:
                if tno:
                    try:
                        sch_res = get_student_schedule_status(student['class'], student.get('section', ''), student['subject'], tno, student_id)
                        if sch_res and sch_res.get('state') == 'active' and 'effective_duration' in sch_res:
                            init_dur_mins = int(sch_res['effective_duration'])
                        elif sch_res and sch_res.get('schedule') and sch_res['schedule'].get('duration_minutes'):
                            init_dur_mins = int(sch_res['schedule']['duration_minutes'])
                    except Exception:
                        pass
                if init_dur_mins == 60:
                    c.execute("SELECT duration FROM exam_control WHERE id=1")
                    _ctrl_row = c.fetchone()
                    if _ctrl_row and _ctrl_row['duration']:
                        init_dur_mins = int(_ctrl_row['duration'])
            init_rem_sec = max(60, init_dur_mins * 60)
            c.execute("""UPDATE students
                         SET status='In Progress', exam_started_at=?,
                             remaining_seconds=?, running_since=?, session_token=?,
                             disconnect_count=0, total_disconnect_seconds=0, pause_status='none'
                         WHERE student_id=?""",
                      (now_str, init_rem_sec, now_str, new_token, student_id))
            conn.commit()
            log_attempt_event(conn, student_id, 'started', actor='student', remaining_seconds=init_rem_sec)
            c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE student_id=? AND status='approved'", (student_id,))
        elif student['status'] == 'In Progress':
            if not session.get('session_token') and student.get('session_token'):
                session['session_token'] = student['session_token']
            c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE student_id=? AND status='approved'", (student_id,))
    # Get chapter/test_no for header
    c.execute("SELECT DISTINCT chapter FROM questions WHERE class=? AND subject=? AND chapter IS NOT NULL AND chapter!='' LIMIT 1",
              (student['class'], student['subject']))
    chapter_row = c.fetchone()
    test_no = chapter_row['chapter'] if chapter_row else ''
    # Determine assistive tools (GATE Scientific Calculator, Symbol Palette) via AI Tool Advisor
    c.execute('''SELECT question, option_a, option_b, option_c, option_d, correct_answer 
                 FROM questions WHERE class=? AND subject=? LIMIT 20''', (student['class'], student['subject']))
    q_samples = [dict(r) for r in c.fetchall()]
    try:
        exam_tools = determine_exam_tools(
            class_name=student['class'],
            subject=student['subject'],
            test_no=test_no,
            questions_sample=q_samples,
            gemini_key=_get_gemini_key()
        )
    except Exception as _e_tools:
        app.logger.warning(f"determine_exam_tools fallback notice: {_e_tools}")
        exam_tools = {
            'calculator': 'scientific' if any(k in str(student.get('subject','')).lower() for k in ('math', 'physic', 'chem', 'gate')) else 'none',
            'symbol_palette': True,
            'periodic_table': 'chem' in str(student.get('subject','')).lower(),
            'ai_reason': 'Standard exam tools enabled',
            'tool_label': 'Exam Assistive Tools'
        }
    session['exam_tools'] = exam_tools
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path   = get_setting('logo_path', '')
    now = datetime.datetime.now()
    combined_subjects = session.get('combined_subjects', [])
    is_combined       = bool(session.get('combined_test_id'))
    is_multi_section  = bool(session.get('is_multi_section') or ms_info)
    timing_mode       = ms_info['timing_mode'] if ms_info else session.get('timing_mode', 'disabled')
    test_paper_id     = ms_info['tp_id'] if ms_info else session.get('test_paper_id')
    # Check allow_student_pause setting
    allow_student_pause = False
    if test_paper_id:
        c.execute("""SELECT COALESCE(ts.allow_student_pause, tp.allow_student_pause, 0) as allow_pause
                     FROM test_papers tp
                     LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
                     WHERE tp.id=?""", (test_paper_id,))
        _p_row = c.fetchone()
        if _p_row:
            allow_student_pause = bool(_p_row['allow_pause'])
    elif test_no:
        clean_cls = student['class'].replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        c.execute("""SELECT COALESCE(ts.allow_student_pause, tp.allow_student_pause, 0) as allow_pause
                     FROM test_papers tp
                     LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
                     WHERE (tp.class=? OR tp.class LIKE ?) AND LOWER(tp.subject)=LOWER(?) AND tp.test_no=? LIMIT 1""",
                  (student['class'], f"%{clean_cls}%", student['subject'], test_no))
        _p_row = c.fetchone()
        if _p_row:
            allow_student_pause = bool(_p_row['allow_pause'])
    conn.close()
    return render_template('exam.html',
                           allow_student_pause=allow_student_pause,
                           session_token=session.get('session_token', student.get('session_token', '')),
                           initial_question_index=student.get('current_question_index') or 0,
                           initial_marked_review=student.get('marked_for_review_json') or '[]',
                           pause_status=student.get('pause_status') or 'none',
                           school_name=school_name,
                           logo_path=logo_path,
                           gemini_key=_get_gemini_key(),
                           student_name=session.get('student_name',''),
                           student_id=student_id,
                           student_class=student['class'],
                           student_section=student['section'] if student['section'] else session.get('section', ''),
                           student_subject=student['subject'],
                           test_no=test_no,
                           exam_date=now.strftime('%d/%m/%Y'),
                           exam_day=now.strftime('%A'),
                           is_combined=is_combined,
                           combined_subjects=combined_subjects,
                           is_multi_section=is_multi_section,
                           timing_mode=timing_mode,
                           test_paper_id=test_paper_id,
                           exam_tools=exam_tools)



@app.route('/get_questions')


@student_required


def get_questions():
    """
    API endpoint to retrieve exam questions with shuffled options for display.
    """
    student_id = session.get('student_id')
    class_     = session.get('class')
    subject    = session.get('subject')
    conn = get_db()
    c    = conn.cursor()
    c.execute('''
        SELECT q.id, q.question, q.option_a, q.option_b, q.option_c, q.option_d,
               q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image,
               q.question_hi, q.option_a_hi, q.option_b_hi, q.option_c_hi, q.option_d_hi,
               q.image_path, q.subject, q.question_type, q.section_id,
               COALESCE(sq.option_order, 'ABCD') as option_order,
               r.selected_option,
               ts.section_name, ts.positive_marks, ts.negative_marks, ts.duration_minutes, ts.order_index
        FROM questions q
        LEFT JOIN shuffled_questions sq ON q.id = sq.question_id AND sq.student_id = ?
        LEFT JOIN responses r           ON q.id = r.question_id  AND r.student_id = ?
        LEFT JOIN test_sections ts      ON q.section_id = ts.id
        WHERE sq.student_id = ?
        ORDER BY COALESCE(sq.shuffled_index, q.id)
    ''', (student_id, student_id, student_id))
    rows = c.fetchall()
    conn.close()
    if not rows:
        return jsonify([])
    questions = []
    for row in rows:
        opt_order     = row['option_order']
        original_opts = {'A': row['option_a'], 'B': row['option_b'],
                         'C': row['option_c'], 'D': row['option_d']}
        original_opts_hi = {'A': row['option_a_hi'] or '', 'B': row['option_b_hi'] or '',
                            'C': row['option_c_hi'] or '', 'D': row['option_d_hi'] or ''}
        original_opts_img = {'A': row['option_a_image'] or '', 'B': row['option_b_image'] or '',
                             'C': row['option_c_image'] or '', 'D': row['option_d_image'] or ''}
        shuffled_options = {}
        shuffled_options_hi = {}
        shuffled_options_img = {}
        for display_idx, orig_letter in enumerate(opt_order):
            display_letter = chr(ord('A') + display_idx)
            shuffled_options[display_letter] = original_opts[orig_letter]
            shuffled_options_hi[display_letter] = original_opts_hi[orig_letter]
            shuffled_options_img[display_letter] = original_opts_img[orig_letter]
        raw_image = row['image_path'] or ''
        if raw_image.startswith('__smiles__'):
            smiles_val   = raw_image[len('__smiles__'):]
            actual_image = None
        else:
            smiles_val   = ''
            actual_image = raw_image if raw_image else None
        q_subj = row['subject'] or ''
        is_lang = is_language_subject(q_subj)
        is_pure_hindi = any(h in q_subj.lower() for h in ['hindi', 'हिन्दी', 'हिंदी'])
        # Language subjects other than pure Hindi MUST NEVER have Hindi translation fields
        if is_lang and not is_pure_hindi:
            q_hi = ''
            opt_a_hi = ''
            opt_b_hi = ''
            opt_c_hi = ''
            opt_d_hi = ''
        else:
            q_hi = row['question_hi'] or ''
            opt_a_hi = shuffled_options_hi['A']
            opt_b_hi = shuffled_options_hi['B']
            opt_c_hi = shuffled_options_hi['C']
            opt_d_hi = shuffled_options_hi['D']
        questions.append({
            'id':               row['id'],
            'question':         row['question'],
            'question_hi':      q_hi,
            'option_a':         shuffled_options['A'],
            'option_b':         shuffled_options['B'],
            'option_c':         shuffled_options['C'],
            'option_d':         shuffled_options['D'],
            'option_a_image':   shuffled_options_img['A'],
            'option_b_image':   shuffled_options_img['B'],
            'option_c_image':   shuffled_options_img['C'],
            'option_d_image':   shuffled_options_img['D'],
            'option_a_hi':      opt_a_hi,
            'option_b_hi':      opt_b_hi,
            'option_c_hi':      opt_c_hi,
            'option_d_hi':      opt_d_hi,
            'image_path':       actual_image,
            'smiles':           smiles_val,
            'subject':          row['subject'],       # for tab grouping
            'question_type':    row['question_type'] or 'MCQ',
            'selected':         (
                chr(ord('A') + opt_order.index(row['selected_option'].upper()))
                if ((row['question_type'] or 'MCQ').strip().lower().replace('-', '_') in ('mcq', 'assertion_reason')
                    and row['selected_option'] and len(row['selected_option']) == 1 and row['selected_option'].upper() in opt_order)
                else (row['selected_option'] or '')
            ),
            'section_id':       row['section_id'] or None,
            'section_name':     row['section_name'] or '',
            'positive_marks':   float(row['positive_marks']) if row['positive_marks'] is not None else 1.0,
            'negative_marks':   float(row['negative_marks']) if row['negative_marks'] is not None else 0.0,
            'duration_minutes': int(row['duration_minutes']) if row['duration_minutes'] is not None else 0,
            'order_index':      row['order_index'] if row['order_index'] is not None else 0,
        })
    return jsonify(questions)



@app.route('/api/section_progress', methods=['GET', 'POST'])


@student_required


def api_section_progress():
    """Retrieve or update student section progress, locks, and timing."""
    student_id = session.get('student_id')
    test_paper_id = session.get('test_paper_id')
    timing_mode = session.get('timing_mode', 'disabled')
    conn = get_db()
    c = conn.cursor()
    if not test_paper_id:
        c.execute("SELECT class, subject, test_no FROM students WHERE student_id=?", (student_id,))
        st = c.fetchone()
        if st:
            ms_info = _get_multi_section_info(st['class'], st['subject'], st['test_no'], conn)
            if ms_info:
                test_paper_id = ms_info['tp_id']
                timing_mode = ms_info['timing_mode']
                session['test_paper_id'] = test_paper_id
                session['timing_mode'] = timing_mode
    if not test_paper_id:
        conn.close()
        return jsonify({'status': 'none', 'message': 'Not a multi-section test'}), 200
    if request.method == 'POST':
        data = request.get_json() or {}
        curr_sec_id = data.get('current_section_id')
        lock_sec_id = data.get('lock_section_id')
        sec_time_left = data.get('section_time_left')
        c.execute("SELECT * FROM student_section_progress WHERE student_id=? AND test_paper_id=?",
                  (student_id, test_paper_id))
        prog = c.fetchone()
        locked = []
        if prog and prog['locked_sections']:
            try:
                locked = json.loads(prog['locked_sections'])
            except Exception:
                locked = []
        if lock_sec_id and lock_sec_id not in locked:
            locked.append(lock_sec_id)
        locked_json = json.dumps(locked)
        time_left_val = int(sec_time_left) if sec_time_left is not None else (prog['section_time_left'] if prog else 0)
        new_curr_id = curr_sec_id if curr_sec_id is not None else (prog['current_section_id'] if prog else None)
        c.execute("""INSERT OR REPLACE INTO student_section_progress
                     (id, student_id, test_paper_id, current_section_id, locked_sections, section_time_left, updated_at)
                     VALUES (
                         (SELECT id FROM student_section_progress WHERE student_id=? AND test_paper_id=?),
                         ?, ?, ?, ?, ?, CURRENT_TIMESTAMP
                     )""",
                  (student_id, test_paper_id, student_id, test_paper_id, new_curr_id, locked_json, time_left_val))
        if new_curr_id:
            c.execute("SELECT section_name, subject FROM test_sections WHERE id=?", (new_curr_id,))
            sec_name_row = c.fetchone()
            if sec_name_row:
                s_name = sec_name_row['section_name']
                s_subj = sec_name_row['subject']
                if s_subj and s_subj.lower() not in s_name.lower():
                    s_name = f"{s_name} - {s_subj}"
                c.execute("UPDATE students SET current_section=? WHERE student_id=?", (s_name, student_id))
        conn.commit()
        conn.close()
        return jsonify({'status': 'ok', 'locked_sections': locked, 'current_section_id': new_curr_id})
    # GET
    c.execute("SELECT * FROM student_section_progress WHERE student_id=? AND test_paper_id=?",
              (student_id, test_paper_id))
    prog = c.fetchone()
    locked = []
    curr_sec_id = None
    time_left = 0
    if prog:
        curr_sec_id = prog['current_section_id']
        time_left = prog['section_time_left']
        try:
            locked = json.loads(prog['locked_sections'] or '[]')
        except Exception:
            locked = []
    c.execute("""SELECT id, section_name, subject, question_count, positive_marks, negative_marks, duration_minutes, order_index
                 FROM test_sections WHERE test_paper_id=? ORDER BY order_index ASC""", (test_paper_id,))
    secs = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({
        'status': 'ok',
        'is_multi_section': True,
        'timing_mode': timing_mode,
        'current_section_id': curr_sec_id,
        'locked_sections': locked,
        'section_time_left': time_left,
        'sections': secs
    })



@app.route('/save_answer', methods=['POST'])


@student_required


@validate_schema(SAVE_ANSWER_SCHEMA, is_json=True)


def save_answer():
    """
    API endpoint to save a student's answer to a question.
    Includes session token validation, client sequence protection, and state tracking.
    """
    data = request.get_json(silent=True) or {}
    question_id = data.get('question_id')
    displayed_option = data.get('selected_option')
    student_id = session.get('student_id')
    client_seq = data.get('client_seq')
    cur_idx = data.get('current_index')
    marked_json = data.get('marked_for_review')
    token = data.get('session_token') or request.headers.get('X-Session-Token')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Not logged in'}), 401
    conn = get_db()
    c = conn.cursor()
    # Check student state and token
    c.execute("""SELECT session_token, last_saved_seq, status, pause_status
                 FROM students WHERE student_id=?""", (student_id,))
    st_row = c.fetchone()
    if st_row:
        if st_row['status'] == 'Submitted':
            conn.close()
            return jsonify({'status': 'error', 'message': 'Exam already submitted', 'code': 'ALREADY_SUBMITTED'}), 403
        if token and not st_row['session_token'] and st_row['status'] == 'Not Started':
            conn.close()
            return jsonify({'status': 'error', 'message': 'Exam session was ended or reset', 'code': 'ALREADY_SUBMITTED'}), 403
        if token and st_row['session_token'] and token != st_row['session_token']:
            conn.close()
            return jsonify({'status': 'conflict', 'message': 'Active session on another device', 'code': 'SESSION_INVALIDATED'}), 409
        if client_seq is not None and st_row['last_saved_seq'] is not None:
            if client_seq < st_row['last_saved_seq']:
                # Stale write, ignore
                conn.close()
                return jsonify({'status': 'stale_ignored', 'seq': st_row['last_saved_seq']})
    # Save answer with automatic retry on transient SQLite lock
    max_retries = 5
    for attempt in range(max_retries):
        try:
            if question_id:
                # Get question type
                c.execute("SELECT question_type FROM questions WHERE id=?", (question_id,))
                q_info = c.fetchone()
                q_type = (q_info['question_type'] or 'MCQ').strip().lower().replace('-', '_').replace(' ', '_') if q_info else 'mcq'
                final_selected = displayed_option or ''
                # Only map option order for standard MCQ / Assertion-Reason with single letter A-D
                if q_type in ('mcq', 'assertion_reason') and displayed_option and len(displayed_option) == 1 and displayed_option.upper() in ('A', 'B', 'C', 'D'):
                    c.execute("SELECT option_order FROM shuffled_questions WHERE student_id=? AND question_id=?",
                              (student_id, question_id))
                    row = c.fetchone()
                    if row and row['option_order']:
                        opt_order = row['option_order']
                        display_index = ord(displayed_option.upper()) - ord('A')
                        if display_index < len(opt_order):
                            final_selected = opt_order[display_index]
                c.execute("INSERT OR REPLACE INTO responses (student_id, question_id, selected_option, created_at) VALUES (?,?,?, CURRENT_TIMESTAMP)",
                          (student_id, question_id, final_selected))
            # Update student state
            update_parts = ["status='In Progress'", "last_heartbeat_at=CURRENT_TIMESTAMP"]
            params = []
            if client_seq is not None:
                update_parts.append("last_saved_seq=?")
                params.append(client_seq)
            if cur_idx is not None:
                update_parts.append("current_question_index=?")
                params.append(int(cur_idx))
            if marked_json is not None:
                if isinstance(marked_json, list):
                    marked_json = json.dumps(marked_json)
                update_parts.append("marked_for_review_json=?")
                params.append(marked_json)
            params.append(student_id)
            c.execute(f"UPDATE students SET {', '.join(update_parts)} WHERE student_id=?", tuple(params))
            conn.commit()
            break
        except sqlite3.OperationalError as e:
            if 'locked' in str(e).lower() and attempt < max_retries - 1:
                time.sleep(0.05 * (2 ** attempt))
                continue
            conn.close()
            raise
    conn.close()
    return jsonify({'status': 'ok', 'seq': client_seq})



@app.route('/submit_exam', methods=['POST'])


@student_required


def submit_exam():
    """
    API endpoint to submit the exam and calculate results.
    Accepts optional submission reason (e.g. 'tab_switch', 'fullscreen_exit').
    """
    student_id        = session['student_id']
    class_            = session.get('class')
    subject           = session.get('subject')
    name              = session.get('student_name')
    combined_subjects = session.get('combined_subjects', [])
    test_no           = session.get('test_no', '')
    reason = 'manual'
    if request.is_json:
        reason = request.json.get('reason', 'manual')
    elif request.form.get('reason'):
        reason = request.form.get('reason', 'manual')
    session['submission_reason'] = reason
    conn = get_db()
    c    = conn.cursor()
    c.execute("SELECT negative_marking, negative_value FROM exam_control WHERE id=1")
    ec          = c.fetchone()
    neg_enabled = bool(ec['negative_marking']) if ec else False
    neg_value   = float(ec['negative_value'])  if ec else 0.33

    def _score_subject(subj):
        c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option, q.subject
                     FROM shuffled_questions sq
                     JOIN questions q   ON q.id = sq.question_id
                     LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                     WHERE sq.student_id = ? AND q.subject = ?""",
                  (student_id, student_id, subj))
        rows  = c.fetchall()
        total = len(rows)
        raw   = 0.0
        for r in rows:
            is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
                r, r['selected_option'], conn, pos_m=1.0, neg_m=neg_value, neg_enabled=neg_enabled
            )
            raw += marks_awarded
        score = max(0.0, raw)
        pct   = round((score / total * 100), 2) if total > 0 else 0.0
        return score, total, pct
    c.execute("SELECT section, test_no FROM students WHERE student_id=?", (student_id,))
    st_row = c.fetchone()
    section_val = (st_row['section'] if st_row and st_row['section'] else session.get('section', ''))
    test_no_val = (st_row['test_no'] if st_row and st_row['test_no'] else session.get('test_no', ''))
    ms_info = _get_multi_section_info(class_, subject, test_no_val, conn)
    if ms_info:
        tp_id = ms_info['tp_id']
        c.execute("""SELECT id, section_name, subject, question_count, positive_marks, negative_marks, duration_minutes, order_index
                     FROM test_sections WHERE test_paper_id=? ORDER BY order_index ASC""", (tp_id,))
        sections = [dict(r) for r in c.fetchall()]
        total_exam_questions = 0
        total_exam_score = 0.0
        max_possible_marks = 0.0
        section_breakdowns = []
        for sec in sections:
            sec_id = sec['id']
            pos_m = float(sec['positive_marks'] if sec['positive_marks'] is not None else 1.0)
            neg_m = float(sec['negative_marks'] if sec['negative_marks'] is not None else 0.0)
            c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option
                         FROM shuffled_questions sq
                         JOIN questions q ON q.id = sq.question_id
                         LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                         WHERE sq.student_id = ? AND q.section_id = ?""",
                      (student_id, student_id, sec_id))
            q_rows = c.fetchall()
            sec_total = len(q_rows)
            sec_attempted = 0
            sec_correct = 0
            sec_incorrect = 0
            sec_score = 0.0
            sec_max = sec_total * pos_m
            for qr in q_rows:
                is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
                    qr, qr['selected_option'], conn, pos_m=pos_m, neg_m=neg_m, neg_enabled=bool(neg_m > 0)
                )
                if is_att:
                    sec_attempted += 1
                    if is_cor:
                        sec_correct += 1
                    else:
                        sec_incorrect += 1
                    sec_score += marks_awarded
            sec_score_final = max(0.0, sec_score)
            total_exam_questions += sec_total
            total_exam_score += sec_score_final
            max_possible_marks += sec_max
            section_breakdowns.append({
                'section_id': sec_id,
                'section_name': sec['section_name'],
                'subject': sec['subject'],
                'total': sec_total,
                'attempted': sec_attempted,
                'correct': sec_correct,
                'incorrect': sec_incorrect,
                'marks_obtained': round(sec_score_final, 2),
                'max_marks': round(sec_max, 2),
                'positive_marks': pos_m,
                'negative_marks': neg_m
            })
        overall_pct = round((total_exam_score / max_possible_marks * 100), 2) if max_possible_marks > 0 else (
            round((total_exam_score / total_exam_questions * 100), 2) if total_exam_questions > 0 else 0.0
        )
        breakdown_json = json.dumps(section_breakdowns)
        _save_or_update_result(c, student_id, name, class_, section_val, subject,
                               round(total_exam_score, 2), total_exam_questions, overall_pct, test_no_val,
                               section_breakdown=breakdown_json)
    elif combined_subjects:
        for subj in combined_subjects:
            score, total, pct = _score_subject(subj)
            _save_or_update_result(c, student_id, name, class_, section_val, subj, score, total, pct, test_no_val)
    else:
        score, total, pct = _score_subject(subject)
        _save_or_update_result(c, student_id, name, class_, section_val, subject, score, total, pct, test_no_val)
    # Compute remaining seconds before freezing
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    _st_curr = c.fetchone()
    _rem_at_sub = get_authoritative_remaining_seconds(_st_curr) if _st_curr else 0
    c.execute("""UPDATE students
                 SET status='Submitted',
                     submission_reason=?,
                     remaining_seconds=?,
                     running_since=NULL,
                     pause_status='none'
                 WHERE student_id=?""", (reason, _rem_at_sub, student_id))
    log_attempt_event(conn, student_id, 'submitted', actor='student',
                      remaining_seconds=_rem_at_sub, details=f"Submitted via {reason}")
    c.execute("UPDATE reattempt_requests SET status='fulfilled' WHERE student_id=? AND status='approved'", (student_id,))
    conn.commit()
    conn.close()
    if reason in ('tab_switch', 'fullscreen_exit'):
        log_audit_event('student', student_id, f'EXAM_AUTO_SUBMIT_{reason.upper()}', 'students', student_id, request.remote_addr)
    return jsonify({'status': 'submitted', 'redirect': url_for('submitted')})



@app.route('/submitted')


@student_required


def submitted():
    """
    Render the page shown after exam submission with reattempt option and security reason display.
    """
    student_id = session.get('student_id')
    class_ = session.get('class')
    subject = session.get('subject')
    reason = session.get('submission_reason', 'manual')
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT id, approval_mode, status 
                 FROM reattempt_requests 
                 WHERE student_id=? AND status='approved' 
                 ORDER BY id DESC LIMIT 1""", (student_id,))
    approved_req = c.fetchone()
    c.execute("""SELECT status 
                 FROM reattempt_requests 
                 WHERE student_id=? AND status='pending' 
                 ORDER BY id DESC LIMIT 1""", (student_id,))
    pending = c.fetchone()
    # Check if student's test has show_analysis enabled
    show_analysis = False
    test_paper_id = None
    try:
        c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
        student = c.fetchone()
        if student and student['status'] == 'Submitted':
            s_class = student['class']
            s_subj = student['subject']
            s_test_no = (student['test_no'] or '').strip()
            c_no = canonical_test_no(s_test_no) if s_test_no else ''
            c.execute("""
                SELECT tp.id, COALESCE(ts.show_analysis, tp.show_analysis, 0) as show_analysis, COALESCE(ts.allow_student_pause, tp.allow_student_pause, 0) as allow_student_pause
                FROM test_papers tp
                LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
                WHERE tp.class = ? AND tp.subject = ?
                  AND (tp.canonical_test_no = ? OR tp.test_no = ? OR ? = '')
                ORDER BY tp.id DESC LIMIT 1
            """, (s_class, s_subj, c_no, s_test_no, s_test_no))
            t_row = c.fetchone()
            if t_row and t_row['show_analysis']:
                show_analysis = True
                test_paper_id = t_row['id']
    except Exception as e:
        app.logger.error(f"Error checking show_analysis in submitted route: {e}")
        show_analysis = False
    conn.close()
    return render_template('submitted.html',
                           pending=bool(pending and not approved_req),
                           approved=bool(approved_req),
                           approval_mode=(approved_req['approval_mode'] if approved_req else None),
                           reason=reason,
                           show_analysis=show_analysis,
                           test_paper_id=test_paper_id)



@app.route('/get_exam_time')


@student_required


def get_exam_time():
    """
    API endpoint to retrieve the remaining time for an exam.
    Server-authoritative: accounts for pauses, disconnect freeze, and session controls.
    """
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'remaining': 0, 'duration': 0, 'paused': False})
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT class, section, subject, test_no, exam_started_at, status,
                        remaining_seconds, running_since, pause_status, last_heartbeat_at
                 FROM students WHERE student_id=?""", (student_id,))
    student = c.fetchone()
    # 1. Check if student belongs to an active exam session
    sess = get_active_session_for_student(student_id=student_id, conn=conn)
    if sess:
        duration = int(sess.get('allotted_duration') or 60)
        is_sess_paused = (sess.get('status') == 'paused')
        sess_remaining = get_session_remaining_seconds(sess)
        if student and student['status'] == 'Submitted':
            conn.close()
            return jsonify({'remaining': 0, 'duration': duration, 'paused': False, 'session_id': sess['id']})
        # Check student level pause
        is_student_paused = bool(student and student.get('pause_status') == 'paused')
        if is_sess_paused or is_student_paused:
            rem = student['remaining_seconds'] if (student and student.get('remaining_seconds') is not None) else sess_remaining
            conn.close()
            return jsonify({
                'remaining': rem,
                'duration': duration,
                'paused': True,
                'pause_status': 'paused',
                'session_id': sess['id'],
                'message': 'Exam is currently paused.'
            })
        # Running session: student countdown
        if student and student.get('remaining_seconds') is not None:
            remaining = get_authoritative_remaining_seconds(student)
            remaining = min(remaining, sess_remaining)
        else:
            remaining = sess_remaining
        conn.close()
        return jsonify({'remaining': remaining, 'duration': duration, 'paused': False, 'session_id': sess['id']})
    # 2. Fallback to scheduled tests & global exam_control
    c.execute("SELECT duration, is_active FROM exam_control WHERE id=1")
    ctrl = c.fetchone()
    if not ctrl or not ctrl['is_active']:
        conn.close()
        return jsonify({'remaining': 0, 'duration': 0, 'paused': False})
    duration = ctrl['duration']
    if student and student['class'] and student['subject']:
        tno = student['test_no'] or session.get('test_no', '')
        sch_res = get_student_schedule_status(student['class'], student['section'], student['subject'], tno, student_id)
        if sch_res['state'] == 'active' and 'effective_duration' in sch_res:
            duration = sch_res['effective_duration']
        elif sch_res.get('schedule'):
            duration = sch_res['schedule']['duration_minutes']
    if not student or not student['exam_started_at']:
        conn.close()
        return jsonify({'remaining': duration * 60, 'duration': duration, 'paused': False})
    if student['status'] == 'Submitted':
        conn.close()
        return jsonify({'remaining': 0, 'duration': duration, 'paused': False})
    if student.get('pause_status') == 'paused':
        conn.close()
        return jsonify({
            'remaining': student.get('remaining_seconds') or (duration * 60),
            'duration': duration,
            'paused': True,
            'pause_status': 'paused',
            'message': 'Exam is currently paused.'
        })
    remaining = get_authoritative_remaining_seconds(student)
    conn.close()
    return jsonify({'remaining': remaining, 'duration': duration, 'paused': False})



@app.route('/api/available_test_numbers', methods=['GET'])


def get_available_test_numbers():
    """
    Returns both a list of test_numbers and a list of detailed test metadata (question_count, paper_type, board, subject)
    filtered by class, subject, and board.
    """
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    board = request.args.get('board', '').strip()
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    where_tp = ["is_active=1", "test_no IS NOT NULL", "trim(test_no) != ''"]
    params_tp = []
    where_q = ["test_no IS NOT NULL", "trim(test_no) != ''"]
    params_q = []
    if class_:
        where_tp.append("(class=? OR class=? OR class LIKE ?)")
        params_tp.extend([class_, clean_cls, f"%{clean_cls}%"])
        where_q.append("(class=? OR class=? OR class LIKE ?)")
        params_q.extend([class_, clean_cls, f"%{clean_cls}%"])
    if subject:
        where_tp.append("LOWER(subject)=LOWER(?)")
        params_tp.append(subject)
        where_q.append("LOWER(subject)=LOWER(?)")
        params_q.append(subject)
    if board:
        where_tp.append("(LOWER(board)=LOWER(?) OR board IS NULL OR board='')")
        params_tp.append(board)
        where_q.append("(LOWER(board)=LOWER(?) OR board IS NULL OR board='')")
        params_q.append(board)
    # 1. Fetch from test_papers
    c.execute(f"""SELECT DISTINCT test_no, subject, board, question_count, paper_type
                 FROM test_papers 
                 WHERE {' AND '.join(where_tp)}
                 ORDER BY id DESC""", params_tp)
    tp_rows = [dict(r) for r in c.fetchall()]
    # 2. Fetch from questions
    c.execute(f"""SELECT test_no, subject, board, COUNT(*) as question_count, 'CBT Paper' as paper_type
                 FROM questions
                 WHERE {' AND '.join(where_q)}
                 GROUP BY test_no, subject, board
                 ORDER BY id DESC""", params_q)
    q_rows = [dict(r) for r in c.fetchall()]
    combined_tests = []
    seen = set()
    for r in tp_rows:
        key = ((r['test_no'] or '').strip().lower(), (r.get('subject') or '').strip().lower(), (r.get('board') or '').strip().lower())
        if key not in seen:
            seen.add(key)
            combined_tests.append(r)
    for r in q_rows:
        key = ((r['test_no'] or '').strip().lower(), (r.get('subject') or '').strip().lower(), (r.get('board') or '').strip().lower())
        if key not in seen:
            seen.add(key)
            combined_tests.append(r)
    test_numbers = []
    for t in combined_tests:
        if t['test_no'] not in test_numbers:
            test_numbers.append(t['test_no'])
    conn.close()
    return jsonify({
        'status': 'success',
        'test_numbers': test_numbers,
        'tests': combined_tests
    })



@app.route('/guidelines')


@student_required


def guidelines():
    # Mark that the student has not yet accepted guidelines for this session
    session['guidelines_accepted'] = False
    # Clear resume_mode after it has been displayed on the waiting page;
    # it should not persist beyond the guidelines screen.
    session.pop('resume_mode', None)
    return render_template('guidelines.html')



@app.route('/accept_guidelines', methods=['POST'])


@student_required


def accept_guidelines():
    session['guidelines_accepted'] = True
    if session.get('test_type') == 'Coding Test':
        return redirect(url_for('coding_exam_list'))
    return redirect(url_for('exam'))



@app.route('/exam/instructions/stage1')


@student_required


def instructions_stage1():
    """Render Stage 1: General CBT instructions and palette legend."""
    session['guidelines_accepted'] = False
    session.pop('resume_mode', None)
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path = get_setting('logo_path', '')
    return render_template('instructions_stage1.html', school_name=school_name, logo_path=logo_path)



@app.route('/exam/instructions/stage2')


@student_required


def instructions_stage2():
    """Render Stage 2: Test structure table, marking schemes, language selector, and declaration."""
    student_id = session.get('student_id')
    test_paper_id = session.get('test_paper_id')
    timing_mode = session.get('timing_mode', 'disabled')
    subject = session.get('subject', '')
    test_no = session.get('test_no', '')
    class_ = session.get('class', '')
    conn = get_db()
    c = conn.cursor()
    if not test_paper_id:
        clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        c.execute("""SELECT tp.id, tsc.timing_mode FROM test_papers tp
                     JOIN test_section_config tsc ON tp.id = tsc.test_paper_id
                     WHERE (tp.class=? OR tp.class LIKE ?) AND LOWER(tp.subject)=LOWER(?) AND tp.test_no=?
                     LIMIT 1""", (class_, f"%{clean_cls}%", subject, test_no))
        tp_row = c.fetchone()
        if tp_row:
            test_paper_id = tp_row['id']
            timing_mode = tp_row['timing_mode']
            session['test_paper_id'] = test_paper_id
            session['timing_mode'] = timing_mode
    sections = []
    if test_paper_id:
        c.execute("""SELECT id, section_name, subject, question_count, positive_marks, negative_marks, duration_minutes, order_index
                     FROM test_sections
                     WHERE test_paper_id=?
                     ORDER BY order_index ASC""", (test_paper_id,))
        sections = [dict(r) for r in c.fetchall()]
    conn.close()
    total_questions = sum(s.get('question_count', 0) for s in sections)
    if timing_mode == 'fixed':
        total_duration = sum(s.get('duration_minutes', 0) for s in sections)
    else:
        total_duration = int(get_setting('exam_duration', '60') or 60)
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path = get_setting('logo_path', '')
    return render_template('instructions_stage2.html',
                           sections=sections,
                           timing_mode=timing_mode,
                           test_title=subject,
                           test_no=test_no,
                           total_questions=total_questions,
                           total_duration=total_duration,
                           school_name=school_name,
                           logo_path=logo_path)



@app.route('/exam/instructions/accept', methods=['POST'])


@student_required


def instructions_accept():
    """Accept declaration, save language preference, and start exam."""
    session['guidelines_accepted'] = True
    exam_lang = (request.form.get('exam_language') or 'English').strip()
    session['exam_language'] = exam_lang
    lang_code = 'hi' if 'hindi' in exam_lang.lower() or exam_lang.lower() == 'hi' else ('en' if 'english' in exam_lang.lower() or exam_lang.lower() == 'en' else exam_lang.lower())
    session['student_lang'] = lang_code
    return redirect(url_for('exam'))



@app.route('/api/token', methods=['POST'])


@limiter.limit("20 per minute")


def api_issue_token():
    """
    Issue JWT access token for Admin, Teacher, or Student API authentication.
    Accepts JSON or Form Data payload with:
      - role: 'admin', 'teacher', or 'student'
      - username / mobile / student_id / roll_no
      - password (for admin & teacher)
      - name, class, section (for student)
    """
    data = request.get_json(silent=True) or request.form or {}
    role = (data.get('role') or 'admin').strip().lower()
    if role == 'admin':
        username = (data.get('username') or data.get('identity') or 'admin').strip()
        password = data.get('password') or ''
        admin_pass = os.environ.get('ADMIN_PASSWORD', 'admin123').strip()
        if password == admin_pass:
            token, exp_ts = generate_jwt_token(identity=username, role='admin', name='System Admin')
            return jsonify({
                'status': 'success',
                'access_token': token,
                'token_type': 'Bearer',
                'expires_in': JWT_EXPIRATION_HOURS * 3600,
                'user': {'id': username, 'name': 'System Admin', 'role': 'admin'}
            })
        else:
            return jsonify({'status': 'error', 'message': 'Invalid admin credentials'}), 401
    elif role == 'teacher':
        mobile = (data.get('mobile') or data.get('username') or data.get('identity') or '').strip()
        password = data.get('password') or ''
        if not mobile or not password:
            return jsonify({'status': 'error', 'message': 'Mobile and password required'}), 400
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT * FROM teachers WHERE mobile=? AND status='active'", (mobile,))
        teacher = c.fetchone()
        conn.close()
        if teacher and verify_password(password, teacher['password']):
            token, exp_ts = generate_jwt_token(identity=teacher['id'], role='teacher', name=teacher['name'])
            return jsonify({
                'status': 'success',
                'access_token': token,
                'token_type': 'Bearer',
                'expires_in': JWT_EXPIRATION_HOURS * 3600,
                'user': {'id': teacher['id'], 'name': teacher['name'], 'role': 'teacher', 'mobile': teacher['mobile']}
            })
        else:
            return jsonify({'status': 'error', 'message': 'Invalid teacher mobile or password'}), 401
    elif role == 'student':
        student_id = (data.get('student_id') or data.get('roll_no') or data.get('username') or data.get('identity') or '').strip()
        name = (data.get('name') or 'Student').strip()
        class_ = (data.get('class') or '').strip()
        section = (data.get('section') or '').strip()
        if not student_id:
            return jsonify({'status': 'error', 'message': 'Student ID / Roll No required'}), 400
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
        student = c.fetchone()
        conn.close()
        student_name = student['name'] if student else name
        token, exp_ts = generate_jwt_token(identity=student_id, role='student', name=student_name)
        return jsonify({
            'status': 'success',
            'access_token': token,
            'token_type': 'Bearer',
            'expires_in': JWT_EXPIRATION_HOURS * 3600,
            'user': {
                'id': student_id,
                'name': student_name,
                'role': 'student',
                'class': student['class'] if student else class_,
                'section': student['section'] if student else section
            }
        })
    else:
        return jsonify({'status': 'error', 'message': f'Invalid role: {role}. Must be admin, teacher, or student.'}), 400



@app.route('/api/user/me', methods=['GET'])


@jwt_required()


def api_get_current_user():
    """Returns details of the currently authenticated JWT user context."""
    return jsonify({
        'status': 'success',
        'user': g.jwt_user,
        'payload': g.jwt_payload
    })



@app.route('/api/set_language', methods=['POST'])


def api_set_language():
    """Sets student language in session for instant UI switching."""
    data = request.get_json(silent=True) or request.form or {}
    lang = (data.get('lang_code') or 'en').strip().lower()[:10]
    session['student_lang'] = lang
    return jsonify({'status': 'success', 'active_language': lang})

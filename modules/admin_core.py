"""Auto-modularized from app.py -> modules/admin_core.py"""

import csv
import datetime
import os
from flask import jsonify, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename
from core.auth import admin_required
from core.database import get_db, get_session_remaining_seconds, get_session_student_counts, get_setting, log_audit_event, parse_session_dt, set_setting
from core.extensions import app
from core.utils import _save_or_update_result, auto_submit_expired_exams, process_coding_auto_submissions, score_student_question


@app.route('/admin', methods=['GET', 'POST'])
@app.route('/admin/login', methods=['GET', 'POST'])


def admin_login():
    """
    Handle admin login and render admin login page.
    Supports /admin and /admin/login routes with environment-configured credentials.
    """
    if session.get('admin_logged_in'):
        return redirect(url_for('admin_dashboard'))
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        admin_user = os.environ.get('ADMIN_USERNAME', 'admin').strip()
        admin_pass = os.environ.get('ADMIN_PASSWORD', 'admin123').strip()
        # If username is omitted in the login form, default to configured admin_user
        if not username:
            username = admin_user
        if (username.lower() == admin_user.lower() or username.lower() == 'admin') and password == admin_pass:
            session['admin_logged_in'] = True
            session['admin_username'] = username
            log_audit_event('admin', 'admin', 'LOGIN_SUCCESS', 'admin', 'admin', request.remote_addr)
            return redirect(url_for('admin_dashboard'))
        else:
            log_audit_event('admin', username or 'unknown', 'LOGIN_FAILED', 'admin', 'admin', request.remote_addr)
            return render_template('admin_login.html', error='Invalid credentials')
    return render_template('admin_login.html')



@app.route('/admin/dashboard')


@admin_required


def admin_dashboard():
    """
    Render the admin dashboard with statistics.
    """
    conn = get_db()
    c = conn.cursor()

    # ── Existing stats ──────────────────────────────────────────────
    c.execute("SELECT COUNT(*) FROM students WHERE status='In Progress'")
    active_students = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM teachers WHERE status='active'")
    active_teachers = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM reattempt_requests WHERE status='pending'")
    pending_reattempts = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM students")
    total_students = c.fetchone()[0]

    # ── NEW: Class, Subject, Test counts ──────────────────────────
    c.execute("SELECT COUNT(DISTINCT class) FROM questions WHERE class IS NOT NULL AND class != ''")
    total_classes = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(DISTINCT subject) FROM questions WHERE subject IS NOT NULL AND subject != ''")
    total_subjects = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM test_papers")
    total_tests = c.fetchone()[0] or 0

    # ── Breakdowns ──────────────────────────────────────────────────
    c.execute("""
        SELECT class, COUNT(*) 
        FROM students 
        WHERE class IS NOT NULL AND class != '' 
        GROUP BY class 
        ORDER BY class
    """)
    class_student_counts = {row[0]: row[1] for row in c.fetchall()}
    c.execute("""
        SELECT subject, COUNT(*) 
        FROM test_papers 
        GROUP BY subject 
        ORDER BY subject
    """)
    subject_test_counts = {row[0]: row[1] for row in c.fetchall()}

    # ── Class → Subject map (for dropdowns) ──────────────────────
    c.execute("SELECT DISTINCT class, subject FROM questions WHERE class IS NOT NULL AND class != '' ORDER BY class, subject")
    rows = c.fetchall()
    class_subject_map = {}
    for row in rows:
        class_subject_map.setdefault(row['class'], []).append(row['subject'])
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path = get_setting('logo_path', '')
    conn.close()
    return render_template('admin_dashboard.html',
                           active_students=active_students,
                           active_teachers=active_teachers,
                           pending_reattempts=pending_reattempts,
                           total_students=total_students,
                           total_classes=total_classes,
                           total_subjects=total_subjects,
                           total_tests=total_tests,
                           class_student_counts=class_student_counts,
                           subject_test_counts=subject_test_counts,
                           class_subject_map=class_subject_map,
                           school_name=school_name,
                           logo_path=logo_path)



@app.route('/admin/exam_status')


@admin_required


def exam_status():
    """
    Render the exam status page showing all students and their progress.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_active FROM exam_control WHERE id=1")
    row = c.fetchone()
    conn.close()
    return jsonify({'is_active': bool(row['is_active']) if row else False})



@app.route('/admin/exam_has_started')


@admin_required


def exam_has_started():
    """Check if exam has ever been started (start_time is set)."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT start_time FROM exam_control WHERE id=1")
    row = c.fetchone()
    conn.close()
    has_started = row and row['start_time'] is not None
    return jsonify({'has_started': has_started})



@app.route('/admin/start_exam', methods=['POST'])


@admin_required


def start_exam():
    """
    API endpoint for admin to start the exam.
    Creates an exam_sessions record and updates exam_control for backward compatibility.
    """
    duration         = request.form.get('duration', 60, type=int)
    negative_marking = 1 if request.form.get('negative_marking') == 'yes' else 0
    negative_value   = request.form.get('negative_value', 0.33, type=float)
    cls              = request.form.get('class', '').strip()
    sec              = request.form.get('section', '').strip()
    subj             = request.form.get('subject', '').strip()
    tno              = request.form.get('test_no', '').strip()
    lab_label        = request.form.get('lab_label', '').strip() or 'Admin Console'
    lab_ip           = request.remote_addr
    conn = get_db()
    c = conn.cursor()
    start_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    c.execute("""
        INSERT INTO exam_sessions 
        (teacher_id, started_by_type, started_by_name, lab_ip, lab_label,
         class, section, subject, test_no, allotted_duration, start_time,
         status, negative_marking, negative_value)
        VALUES (NULL, 'admin', 'Admin', ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)
    """, (lab_ip, lab_label, cls, sec, subj, tno, duration, start_time, negative_marking, negative_value))
    if tno:
        clean_cls = cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip() if cls else ''
        c.execute("""UPDATE test_papers SET is_active=1 WHERE test_no=?""", (tno,))
        if clean_cls and subj:
            c.execute("""UPDATE test_papers SET is_active=1 WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?)""",
                      (cls, f"%{clean_cls}%", subj))
    c.execute("""UPDATE exam_control
                 SET is_active=1, start_time=?, duration=?,
                     negative_marking=?, negative_value=?
                 WHERE id=1""",
              (start_time, duration, negative_marking, negative_value))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'EXAM_START', 'exam_sessions', 1, request.remote_addr)
    return redirect(url_for('admin_dashboard'))



@app.route('/admin/exam_sessions')


@admin_required


def admin_exam_sessions():
    """
    Render dedicated Exam Control & Live Lab Sessions Panel for Admin.
    """
    return render_template('admin_exam_sessions.html')



@app.route('/admin/exam_sessions/data')


@admin_required


def admin_exam_sessions_data():
    """
    Return JSON list of all active (running/paused) and recent (last 24h) exam sessions.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM exam_sessions 
        WHERE status IN ('running', 'paused') 
           OR created_at >= datetime('now', '-24 hours')
        ORDER BY 
            CASE status WHEN 'running' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END,
            id DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    sessions_data = []
    for s in rows:
        counts = get_session_student_counts(s, conn=conn)
        rem_secs = get_session_remaining_seconds(s)
        s_data = dict(s)
        s_data['remaining_seconds'] = rem_secs
        s_data['in_progress_count'] = counts['in_progress']
        s_data['submitted_count'] = counts['submitted']
        s_data['total_students'] = counts['total']
        sessions_data.append(s_data)
    conn.close()
    return jsonify({'status': 'success', 'sessions': sessions_data})



@app.route('/admin/exam_sessions/<int:session_id>/end', methods=['POST'])


@admin_required


def admin_end_exam_session(session_id):
    """
    Admin ends a specific running or paused exam session, optionally attaching a custom message.
    Force-submits all students scoped to that session.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM exam_sessions WHERE id=?", (session_id,))
    sess = c.fetchone()
    if not sess:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Session not found'}), 404
    sess = dict(sess)
    data = request.get_json(silent=True) or request.form
    end_msg = (data.get('message') or '').strip() or 'Exam ended by Administrator.'
    c.execute("""UPDATE exam_sessions 
                 SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='ended_by_admin', end_message=?
                 WHERE id=?""", (end_msg, session_id))
    # Force submit all in-progress students in this session scope
    cls = sess['class']
    clean_cls = str(cls).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    sec = sess['section']
    subj = sess['subject']
    tno = sess['test_no']
    where = "status='In Progress' AND (class=? OR class=? OR ? LIKE '%' || class || '%') AND LOWER(subject)=LOWER(?)"
    params = [cls, clean_cls, cls, subj]
    if sec:
        where += " AND LOWER(section)=LOWER(?)"
        params.append(sec)
    if tno:
        where += " AND (test_no=? OR test_no='' OR test_no IS NULL)"
        params.append(tno)
    c.execute(f"SELECT student_id FROM students WHERE {where}", params)
    ended_sids = [r['student_id'] for r in c.fetchall()]
    c.execute(f"UPDATE students SET status='Submitted' WHERE {where}", params)
    if ended_sids:
        process_coding_auto_submissions(ended_sids, conn=conn)
    # Check if other running/paused sessions remain in system
    c.execute("SELECT COUNT(*) FROM exam_sessions WHERE status IN ('running', 'paused')")
    if c.fetchone()[0] == 0:
        c.execute("UPDATE exam_control SET is_active=0 WHERE id=1")
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'EXAM_SESSION_END', 'exam_sessions', session_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': f'Session #{session_id} ended successfully.'})



@app.route('/admin/exam_sessions/<int:session_id>/extend', methods=['POST'])


@admin_required


def admin_extend_exam_session(session_id):
    """
    Adjust allotted duration for a session (+ or - N minutes).
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM exam_sessions WHERE id=?", (session_id,))
    sess = c.fetchone()
    if not sess:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Session not found'}), 404
    data = request.get_json(silent=True) or request.form
    minutes = int(data.get('minutes', 5))
    curr_dur = int(sess['allotted_duration'] or 60)
    new_dur = max(1, curr_dur + minutes)
    c.execute("UPDATE exam_sessions SET allotted_duration=? WHERE id=?", (new_dur, session_id))
    conn.commit()
    c.execute("SELECT * FROM exam_sessions WHERE id=?", (session_id,))
    updated_sess = dict(c.fetchone())
    conn.close()
    rem = get_session_remaining_seconds(updated_sess)
    log_audit_event('admin', 'admin', 'EXAM_SESSION_EXTEND', 'exam_sessions', session_id, request.remote_addr)
    return jsonify({'status': 'success', 'new_duration': new_dur, 'remaining_seconds': rem})



@app.route('/admin/exam_sessions/<int:session_id>/resume', methods=['POST'])


@admin_required


def admin_resume_exam_session(session_id):
    """
    Resume a paused session, accumulating paused duration.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM exam_sessions WHERE id=?", (session_id,))
    sess = c.fetchone()
    if not sess:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Session not found'}), 404
    if sess['status'] == 'paused' and sess['pause_started_at']:
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        p_start = parse_session_dt(sess['pause_started_at'])
        p_secs = max(0, int((now - p_start).total_seconds()))
        curr_paused = int(sess['total_paused_secs'] or 0)
        new_paused = curr_paused + p_secs
        c.execute("""UPDATE exam_sessions 
                     SET status='running', pause_started_at=NULL, total_paused_secs=?
                     WHERE id=?""", (new_paused, session_id))
        conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'EXAM_SESSION_RESUME', 'exam_sessions', session_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': f'Session #{session_id} resumed.'})



@app.route('/admin/exam_sessions/<int:session_id>/label', methods=['POST', 'PATCH'])


@admin_required


def admin_label_exam_session(session_id):
    """
    Update friendly lab label (e.g. 'Lab 204 - Computer Science') for a session.
    """
    data = request.get_json(silent=True) or request.form
    label = (data.get('label') or '').strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE exam_sessions SET lab_label=? WHERE id=?", (label, session_id))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'lab_label': label})



@app.route('/admin/student/force_submit/<student_id>', methods=['POST'])


@admin_required


def admin_force_submit_student(student_id):
    """Feature #3: Force-submit an individual student from monitoring page."""
    conn = get_db()
    c = conn.cursor()
    # Only act if student is In Progress
    c.execute("SELECT name, class, section, subject, status, test_no FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    if student['status'] not in ('In Progress', 'Not Started'):
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student already submitted'}), 400
    name    = student['name']
    class_  = student['class']
    subject = student['subject']
    test_no = (student['test_no'] if ('test_no' in student.keys() and student['test_no']) else '').strip()
    # Calculate score with negative marking
    c.execute("SELECT negative_marking, negative_value FROM exam_control WHERE id=1")
    ec = c.fetchone()
    neg_enabled = bool(ec['negative_marking']) if ec else False
    neg_value   = float(ec['negative_value'])  if ec else 0.33
    if test_no:
        c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option
                     FROM questions q
                     LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                     WHERE q.class = ? AND q.subject = ? AND (q.test_no = ? OR q.chapter = ?)""",
                  (student_id, class_, subject, test_no, test_no))
    else:
        c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option
                     FROM questions q
                     LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                     WHERE q.class = ? AND q.subject = ?""",
                  (student_id, class_, subject))
    rows  = c.fetchall()
    total = len(rows)
    raw = 0.0
    for r in rows:
        is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
            r, r['selected_option'], conn, pos_m=1.0, neg_m=neg_value, neg_enabled=neg_enabled
        )
        raw += marks_awarded
    score      = max(0.0, raw)
    percentage = round((score / total * 100), 2) if total > 0 else 0.0
    # Save result
    _save_or_update_result(c, student_id, name, class_, student['section'] if 'section' in student.keys() else '', subject, score, total, percentage, test_no)
    c.execute("UPDATE students SET status='Submitted' WHERE student_id=?", (student_id,))
    process_coding_auto_submissions([student_id], conn=conn)
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': f'{name} submitted. Score: {round(score,2)}/{total}'})



@app.route('/admin/stop_exam')


@admin_required


def stop_exam():
    """
    API endpoint for admin to stop all exams globally (Master Kill Switch).
    Marks all running/paused sessions as ended and sets exam_control.is_active=0.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE exam_control SET is_active=0 WHERE id=1")
    c.execute("""UPDATE exam_sessions 
                 SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='ended_by_admin', end_message='Exam stopped globally by Administrator.'
                 WHERE status IN ('running', 'paused')""")
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'EXAM_STOP_GLOBAL', 'exam_control', 1, request.remote_addr)
    return redirect(url_for('admin_dashboard'))



@app.route('/admin/questions')


@admin_required


def questions():
    """
    Render the admin questions management page.
    """
    return render_template('questions.html', role='admin', api_base='/admin')



@app.route('/admin/questions/data')


@admin_required


def questions_data():
    """
    API endpoint to fetch questions data with filtering and pagination.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
               q.option_a, q.option_b, q.option_c, q.option_d,
               q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image, q.correct_answer,
               q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
               CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END as question_type,
               GROUP_CONCAT(qa.answer_text, ' | ') as alternate_answers
        FROM questions q
        LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0
        GROUP BY q.id
        ORDER BY q.class, q.subject, q.id
    """)
    questions = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(questions)



@app.route('/admin/questions/delete_by_class_subject', methods=['POST'])


@admin_required


def delete_questions_by_class_subject():
    """
    API endpoint to delete all questions for a specific class and subject.
    """
    data = request.get_json()
    class_ = data.get('class')
    subject = data.get('subject')
    if not class_ or not subject:
        return jsonify({'status': 'error', 'message': 'Class and subject required'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT image_path FROM questions WHERE class=? AND subject=?", (class_, subject))
    images = c.fetchall()
    for img in images:
        if img['image_path']:
            img_path = os.path.join('static', img['image_path'])
            if os.path.exists(img_path):
                try:
                    os.remove(img_path)
                except:
                    pass
    c.execute("DELETE FROM questions WHERE class=? AND subject=?", (class_, subject))
    deleted_count = c.rowcount
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'PAPER_DELETE', 'questions', f"{class_}_{subject}", request.remote_addr)
    return jsonify({'status': 'success', 'deleted': deleted_count})



@app.route('/admin/upload_csv', methods=['POST'])


@admin_required


def upload_csv():
    """
    API endpoint to upload questions from a CSV file.
    """
    if 'csv_file' not in request.files:
        return redirect(request.url)
    file = request.files['csv_file']
    if file.filename == '':
        return redirect(request.url)
    if file and file.filename.endswith('.csv'):
        filename = secure_filename(file.filename)
        base = os.path.splitext(filename)[0]
        parts = base.split('_')
        # Parse class, subject, and optional test_no
        if len(parts) >= 3:
            class_ = parts[0].strip()
            subject = parts[1].strip()
            test_no = parts[2].strip()
        elif len(parts) == 2:
            class_ = parts[0].strip()
            subject = parts[1].strip()
            test_no = ''
        else:
            class_ = "Unknown"
            subject = base.strip()
            test_no = ''
        if not class_:
            class_ = "Unknown"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        conn = get_db()
        c = conn.cursor()
        try:
            with open(filepath, newline='', encoding='utf-8') as csvfile:
                reader = csv.reader(csvfile)
                header = next(reader)
                normalized = [h.strip().lower().replace(' ', '_') for h in header]
                try:
                    idx_q = normalized.index('question')
                    idx_a = normalized.index('option_a')
                    idx_b = normalized.index('option_b')
                    idx_c = normalized.index('option_c')
                    idx_d = normalized.index('option_d')
                    idx_correct = normalized.index('correct_answer')
                except ValueError as e:
                    return f"Missing required column: {e}. Headers found: {header}", 400
                inserted_count = 0
                for row in reader:
                    if not row or all(cell.strip() == '' for cell in row):
                        continue
                    if len(row) <= max(idx_q, idx_a, idx_b, idx_c, idx_d, idx_correct):
                        continue
                    question = row[idx_q].strip()
                    opt_a = row[idx_a].strip()
                    opt_b = row[idx_b].strip()
                    opt_c = row[idx_c].strip()
                    opt_d = row[idx_d].strip()
                    correct_value = row[idx_correct].strip()
                    correct_letter = None
                    if correct_value == opt_a:
                        correct_letter = 'A'
                    elif correct_value == opt_b:
                        correct_letter = 'B'
                    elif correct_value == opt_c:
                        correct_letter = 'C'
                    elif correct_value == opt_d:
                        correct_letter = 'D'
                    else:
                        if correct_value.upper() in ('A', 'B', 'C', 'D'):
                            correct_letter = correct_value.upper()
                        elif correct_value.lower() == 'option_a':
                            correct_letter = 'A'
                        elif correct_value.lower() == 'option_b':
                            correct_letter = 'B'
                        elif correct_value.lower() == 'option_c':
                            correct_letter = 'C'
                        elif correct_value.lower() == 'option_d':
                            correct_letter = 'D'
                        else:
                            print(f"Warning: Could not map correct_answer '{correct_value}' to any option. Skipping question.")
                            continue
                    if not question:
                        continue
                    # Insert with chapter (test_no)
                    c.execute("INSERT INTO questions (class, subject, question, option_a, option_b, option_c, option_d, correct_answer, chapter) VALUES (?,?,?,?,?,?,?,?,?)",
                              (class_, subject, question, opt_a, opt_b, opt_c, opt_d, correct_letter, test_no))
            conn.commit()
        except Exception as e:
            conn.rollback()
            return f"Error processing CSV: {e}", 500
        finally:
            conn.close()
            os.remove(filepath)
        return redirect(url_for('questions'))
    return "Invalid file", 400



@app.route('/admin/students')


@admin_required


def manage_students():
    """
    Render the admin students management page (supports ?legacy=1 fallback).
    """
    if request.args.get('legacy') == '1':
        return render_template('legacy/manage_students.html')
    return render_template('manage_students.html')



@app.route('/admin/students/data')


@admin_required


def students_data():
    """
    API endpoint to fetch students data with advanced filtering:
    q (search name, admission_no, student_id), class, section, subject, status, test_no, date.
    Also returns system_name (instead of IP) and exam_started_at.
    """
    filter_q       = request.args.get('q', '').strip()
    filter_class   = request.args.get('class', '').strip()
    filter_section = request.args.get('section', '').strip()
    filter_subject = request.args.get('subject', '').strip()
    filter_status  = request.args.get('status', '').strip()
    filter_test_no = request.args.get('test_no', '').strip()
    filter_date    = request.args.get('date', '').strip()
    conn = get_db()
    c = conn.cursor()
    query = """SELECT student_id, name, class, section, subject,
                      ip, system_name, status, exam_started_at,
                      test_no, admission_no, dob, house, parents_name, address, picture
               FROM students WHERE 1=1"""
    params = []
    if filter_q:
        query += " AND (name LIKE ? OR admission_no LIKE ? OR student_id LIKE ?)"
        q_wild = f"%{filter_q}%"
        params.extend([q_wild, q_wild, q_wild])
    if filter_class:
        query += " AND class = ?"
        params.append(filter_class)
    if filter_section:
        query += " AND section = ?"
        params.append(filter_section)
    if filter_subject:
        query += " AND subject = ?"
        params.append(filter_subject)
    if filter_status:
        query += " AND status = ?"
        params.append(filter_status)
    if filter_test_no:
        query += " AND test_no LIKE ?"
        params.append(f"%{filter_test_no}%")
    if filter_date:
        query += " AND DATE(exam_started_at) = ?"
        params.append(filter_date)
    query += " ORDER BY class, section, name"
    c.execute(query, params)
    students = [dict(row) for row in c.fetchall()]
    # Fetch distinct classes and sections across all students for filter options
    c.execute("SELECT DISTINCT class FROM students WHERE class IS NOT NULL AND class != '' ORDER BY class")
    classes = [r['class'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT section FROM students WHERE section IS NOT NULL AND section != '' ORDER BY section")
    sections = [r['section'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT subject FROM students WHERE subject IS NOT NULL AND subject != '' ORDER BY subject")
    subjects = [r['subject'] for r in c.fetchall()]
    conn.close()
    return jsonify({
        'status': 'success',
        'students': students,
        'classes': classes,
        'sections': sections,
        'subjects': subjects,
        'total': len(students)
    })



@app.route('/admin/student/edit/<student_id>', methods=['POST'])


@admin_required


def admin_edit_student(student_id):
    """
    API endpoint for Admin to edit student information.
    """
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    name = (data.get('name') or '').strip()
    admission_no = (data.get('admission_no') or '').strip()
    class_ = (data.get('class') or '').strip()
    section = (data.get('section') or '').strip()
    dob = (data.get('dob') or '').strip()
    house = (data.get('house') or '').strip()
    parents_name = (data.get('parents_name') or '').strip()
    address = (data.get('address') or '').strip()
    status = (data.get('status') or '').strip()
    if not name:
        return jsonify({'status': 'error', 'message': 'Student Name is required.'}), 400
    if not class_:
        return jsonify({'status': 'error', 'message': 'Class is required.'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    existing = c.fetchone()
    if not existing:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found.'}), 404
    # Check for duplicate admission number with another student
    if admission_no:
        c.execute("""SELECT student_id FROM students 
                     WHERE LOWER(TRIM(COALESCE(admission_no, '')))=LOWER(TRIM(?))
                       AND student_id != ?""", (admission_no, student_id))
        dup = c.fetchone()
        if dup:
            conn.close()
            return jsonify({'status': 'error', 'message': f'Admission Number "{admission_no}" is already used by another student.'}), 400
    valid_statuses = ('Not Started', 'In Progress', 'Submitted')
    if status and status not in valid_statuses:
        status = existing['status'] or 'Not Started'
    elif not status:
        status = existing['status'] or 'Not Started'
    clean_cls = (class_ or '').strip()
    clean_sec = (section or '').strip().upper()
    c.execute("""
        UPDATE students
        SET name=?, admission_no=?, class=?, section=?, dob=?, house=?, parents_name=?, address=?, status=?
        WHERE student_id=?
    """, (name, admission_no, clean_cls, clean_sec, dob, house, parents_name, address, status, student_id))
    # Synchronize student_class_lock so admin changes in Manage Students immediately reflect
    ex_dict = dict(existing) if existing else {}
    ids_to_sync = {student_id}
    if admission_no:
        ids_to_sync.add(admission_no)
    if ex_dict.get('admission_no'):
        ids_to_sync.add(ex_dict['admission_no'])
    if ex_dict.get('student_id'):
        ids_to_sync.add(ex_dict['student_id'])
    for sid in ids_to_sync:
        if sid:
            c.execute("""
                INSERT OR REPLACE INTO student_class_lock (student_id, class, section, locked_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (sid, clean_cls, clean_sec))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'STUDENT_EDIT', 'students', student_id, request.remote_addr)
    return jsonify({
        'status': 'success',
        'message': 'Student details updated successfully.'
    })



@app.route('/admin/student/delete/<student_id>', methods=['DELETE'])


@admin_required


def delete_student(student_id):
    """
    API endpoint to delete a student record.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM students WHERE student_id=?",           (student_id,))
    c.execute("DELETE FROM responses WHERE student_id=?",          (student_id,))
    c.execute("DELETE FROM results WHERE student_id=?",            (student_id,))
    c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
    c.execute("DELETE FROM student_class_lock WHERE student_id=?", (student_id,))  # Bug #3 fix
    c.execute("DELETE FROM reattempt_requests WHERE student_id=?", (student_id,))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'STUDENT_DELETE', 'students', student_id, request.remote_addr)
    return jsonify({'status': 'deleted', 'message': 'Student deleted successfully.'})



@app.route('/admin/students/bulk_upload_page')


@admin_required


def bulk_upload_students_page():
    """Render the bulk student upload review/edit page."""
    return render_template('bulk_upload_students.html')



@app.route('/admin/students/bulk_upload_template')


@admin_required


def bulk_upload_template():
    """
    Stream a downloadable .xlsx Excel template for bulk student upload.
    Headers: Admission No, Name, Class, Section, Date of Birth, House, Parent Name, Address
    """
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from flask import send_file
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Students"

    # ── column definitions ────────────────────────────────────────────────
    headers = [
        ("Admission No", 18, True,  "Login key — what student types at login (required)"),
        ("Name",         28, True,  "Full name of the student (required)"),
        ("Class",        10, True,  "Plain digit: 1 to 12 (required)"),
        ("Section",      12, True,  "A, B, C or D (required)"),
        ("Date of Birth",16, False, "Optional — e.g. 2010-05-15"),
        ("House",        14, False, "Optional — e.g. Red, Blue"),
        ("Parent Name",  24, False, "Optional — parent/guardian name"),
        ("Address",      32, False, "Optional — full address"),
    ]

    # ── header row styling ────────────────────────────────────────────────
    hdr_fill_req  = PatternFill("solid", fgColor="1A237E")   # dark blue   — required
    hdr_fill_opt  = PatternFill("solid", fgColor="3949AB")   # medium blue — optional
    hdr_font      = Font(bold=True, color="FFFFFF", size=11)
    centre        = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin          = Side(style="thin", color="CCCCCC")
    border        = Border(left=thin, right=thin, top=thin, bottom=thin)
    for col_idx, (label, width, required, note) in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font      = hdr_font
        cell.fill      = hdr_fill_req if required else hdr_fill_opt
        cell.alignment = centre
        cell.border    = border
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 30

    # ── instruction row (row 2) ───────────────────────────────────────────
    inst_notes = [h[3] for h in headers]
    inst_fill  = PatternFill("solid", fgColor="E8EAF6")
    inst_font  = Font(italic=True, color="555588", size=9)
    for col_idx, note in enumerate(inst_notes, start=1):
        cell = ws.cell(row=2, column=col_idx, value=note)
        cell.fill      = inst_fill
        cell.font      = inst_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border    = border
    ws.row_dimensions[2].height = 40

    # ── sample data row (row 3) — greyed out ─────────────────────────────
    sample = ["2024001", "Aarav Sharma", "10", "A", "2010-04-15", "Red", "Rajesh Sharma", "12 MG Road, Delhi"]
    sample_font = Font(color="999999", italic=True, size=10)
    sample_fill = PatternFill("solid", fgColor="F5F5F5")
    for col_idx, val in enumerate(sample, start=1):
        cell = ws.cell(row=3, column=col_idx, value=val)
        cell.font   = sample_font
        cell.fill   = sample_fill
        cell.border = border

    # ── freeze top 2 rows ────────────────────────────────────────────────
    ws.freeze_panes = "A3"

    # ── add a note tab ────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Instructions")
    instructions = [
        ["Field",        "Required?", "Valid Values / Notes"],
        ["Admission No", "YES",       "Unique per student. Students use this to log in. No spaces."],
        ["Name",         "YES",       "Full name, max ~100 chars."],
        ["Class",        "YES",       "Plain number only: 1, 2, 3 ... 12 (not 'Class 6' or 'VI')."],
        ["Section",      "YES",       "Exactly one letter: A, B, C, or D (uppercase)."],
        ["Date of Birth","No",        "YYYY-MM-DD format e.g. 2010-05-15. Leave blank if unknown."],
        ["House",        "No",        "House name e.g. Red, Blue, Green, Yellow."],
        ["Parent Name",  "No",        "Full name of parent/guardian."],
        ["Address",      "No",        "Full address string."],
    ]
    for r_idx, row_data in enumerate(instructions, start=1):
        for c_idx, val in enumerate(row_data, start=1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            if r_idx == 1:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1A237E")
            cell.border = border
    ws2.column_dimensions["A"].width = 18
    ws2.column_dimensions["B"].width = 12
    ws2.column_dimensions["C"].width = 55

    # ── stream to client ──────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="bulk_student_upload_template.xlsx"
    )



@app.route('/admin/students/bulk_upload', methods=['POST'])


@admin_required


def bulk_upload_students():
    """
    Parse an uploaded Excel file, validate every row, and return JSON
    describing each row's status — NOTHING is saved to the database here.

    Validation checks per row:
      (a) DB duplicate    — student_id already exists in students table
      (b) Batch duplicate — same student_id appears more than once in the file
      (c) Missing field   — name, class, or section is blank
      (d) Invalid class   — not in '1'..'12'
      (e) Invalid section — not in A/B/C/D
    """
    import openpyxl
    f = request.files.get('excel_file')
    if not f or not f.filename:
        return jsonify({'status': 'error', 'message': 'No file uploaded.'}), 400
    fn = f.filename.lower()
    if not fn.endswith('.xlsx') and not fn.endswith('.xls'):
        return jsonify({'status': 'error', 'message': 'Only .xlsx files are accepted.'}), 400
    try:
        wb = openpyxl.load_workbook(f, data_only=True)
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'Cannot read Excel file: {e}'}), 400
    ws = wb.active
    VALID_CLASSES  = {str(i) for i in range(1, 13)}
    VALID_SECTIONS = {'A', 'B', 'C', 'D'}
    EXPECTED_COLS  = ['Admission No', 'Name', 'Class', 'Section',
                      'Date of Birth', 'House', 'Parent Name', 'Address']

    # ── read header row ───────────────────────────────────────────────────
    rows_iter = ws.iter_rows(values_only=True)
    header_row = next(rows_iter, None)
    if header_row is None:
        return jsonify({'status': 'error', 'message': 'The Excel file is empty.'}), 400
    # Normalise header names (strip whitespace)
    headers = [str(h).strip() if h is not None else '' for h in header_row]
    # Skip instruction row if it looks like a note (second row)
    # We peek at the second row — if first cell doesn't look like an admission_no, skip it
    peek = next(rows_iter, None)
    if peek is not None:
        peek_val = str(peek[0]).strip() if peek[0] is not None else ''
        # If the "Admission No" cell of row 2 starts with lowercase or contains "optional/login/required"
        if peek_val.lower().startswith('login') or 'required' in peek_val.lower() or 'optional' in peek_val.lower():
            peek = None  # discard instruction row, read next

    # ── map column index from headers ─────────────────────────────────────

    def col(name):
        try:
            return headers.index(name)
        except ValueError:
            return -1
    idx_adm  = col('Admission No')
    idx_name = col('Name')
    idx_cls  = col('Class')
    idx_sec  = col('Section')
    idx_dob  = col('Date of Birth')
    idx_hse  = col('House')
    idx_par  = col('Parent Name')
    idx_adr  = col('Address')
    if idx_adm == -1 or idx_name == -1 or idx_cls == -1 or idx_sec == -1:
        return jsonify({
            'status': 'error',
            'message': (
                'Missing required columns. Expected: "Admission No", "Name", "Class", "Section". '
                'Please use the downloaded template.'
            )
        }), 400

    def cell_val(row, idx):
        if idx == -1 or idx >= len(row):
            return ''
        v = row[idx]
        return str(v).strip() if v is not None else ''

    # ── collect all data rows ─────────────────────────────────────────────
    raw_rows = []
    if peek is not None:
        raw_rows.append(peek)
    for row in rows_iter:
        if all((v is None or str(v).strip() == '') for v in row):
            continue  # skip fully blank rows
        raw_rows.append(row)
    if not raw_rows:
        return jsonify({'status': 'error', 'message': 'No data rows found in the file (only header was present).'}), 400

    # ── first pass: extract data + detect batch duplicates ───────────────
    parsed = []
    adm_seen = {}   # admission_no -> first row index (0-based)
    for i, row in enumerate(raw_rows):
        adm     = cell_val(row, idx_adm)
        name    = cell_val(row, idx_name)
        cls     = cell_val(row, idx_cls).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        sec     = cell_val(row, idx_sec).upper().strip()
        dob     = cell_val(row, idx_dob)
        house   = cell_val(row, idx_hse)
        par     = cell_val(row, idx_par)
        addr    = cell_val(row, idx_adr)
        parsed.append({
            'row_index':    i,
            'admission_no': adm,
            'name':         name,
            'class':        cls,
            'section':      sec,
            'dob':          dob,
            'house':        house,
            'parents_name': par,
            'address':      addr,
            'issues':       [],
            'status':       'ok',  # overwritten below
        })
        if adm:
            if adm in adm_seen:
                # mark both this row and the previous occurrence
                adm_seen[adm].append(i)
            else:
                adm_seen[adm] = [i]

    # ── fetch existing student_ids from DB ────────────────────────────────
    conn = get_db()
    c    = conn.cursor()
    batch_adm_list = [r['admission_no'] for r in parsed if r['admission_no']]
    existing_ids   = set()
    if batch_adm_list:
        placeholders = ','.join(['?'] * len(batch_adm_list))
        c.execute(f"SELECT student_id FROM students WHERE student_id IN ({placeholders})", batch_adm_list)
        existing_ids = {row[0] for row in c.fetchall()}
    conn.close()

    # ── second pass: assign issue flags ──────────────────────────────────
    batch_dup_indices = set()
    for adm, indices in adm_seen.items():
        if len(indices) > 1:
            for idx in indices:
                batch_dup_indices.add(idx)
    for r in parsed:
        issues = []
        adm = r['admission_no']
        if not adm:
            issues.append({'field': 'admission_no', 'type': 'missing', 'message': 'Admission No is required'})
        else:
            if adm in existing_ids:
                issues.append({'field': 'admission_no', 'type': 'db_duplicate',
                                'message': 'Already exists in database'})
            if r['row_index'] in batch_dup_indices:
                issues.append({'field': 'admission_no', 'type': 'batch_duplicate',
                                'message': 'Duplicate within this file'})
        if not r['name']:
            issues.append({'field': 'name', 'type': 'missing', 'message': 'Name is required'})
        if not r['class']:
            issues.append({'field': 'class', 'type': 'missing', 'message': 'Class is required'})
        elif r['class'] not in VALID_CLASSES:
            issues.append({'field': 'class', 'type': 'invalid',
                           'message': f'Invalid class "{r["class"]}" — must be 1 to 12'})
        if not r['section']:
            issues.append({'field': 'section', 'type': 'missing', 'message': 'Section is required'})
        elif r['section'] not in VALID_SECTIONS:
            issues.append({'field': 'section', 'type': 'invalid',
                           'message': f'Invalid section "{r["section"]}" — must be A, B, C or D'})
        r['issues'] = issues
        r['status'] = 'ok' if not issues else 'error'
    total_ok    = sum(1 for r in parsed if r['status'] == 'ok')
    total_error = sum(1 for r in parsed if r['status'] == 'error')
    return jsonify({
        'status':      'parsed',
        'rows':        parsed,
        'total':       len(parsed),
        'total_ok':    total_ok,
        'total_error': total_error,
        'existing_ids': list(existing_ids),   # sent to frontend for client-side re-validation
    })



@app.route('/admin/students/bulk_save', methods=['POST'])


@admin_required


def bulk_save_students():
    """
    Save only validated rows into the students table.
    Accepts JSON: { "rows": [ { admission_no, name, class, section, dob, house, parents_name, address }, ... ] }
    Performs a final server-side re-validation before inserting.
    Uses INSERT OR IGNORE so race conditions won't crash the batch.
    Returns counts of saved / skipped rows.
    """
    data = request.get_json(force=True, silent=True) or {}
    rows = data.get('rows', [])
    if not rows:
        return jsonify({'status': 'error', 'message': 'No rows provided.'}), 400
    VALID_CLASSES  = {str(i) for i in range(1, 13)}
    VALID_SECTIONS = {'A', 'B', 'C', 'D'}
    conn = get_db()
    c    = conn.cursor()

    # ── fetch existing IDs for server-side re-validation ─────────────────
    adm_list = [r.get('admission_no', '').strip() for r in rows if r.get('admission_no', '').strip()]
    existing_ids = set()
    if adm_list:
        placeholders = ','.join(['?'] * len(adm_list))
        c.execute(f"SELECT student_id FROM students WHERE student_id IN ({placeholders})", adm_list)
        existing_ids = {row[0] for row in c.fetchall()}

    # ── detect batch duplicates within this save request ─────────────────
    seen_in_batch = set()
    batch_dups    = set()
    for r in rows:
        adm = r.get('admission_no', '').strip()
        if adm:
            if adm in seen_in_batch:
                batch_dups.add(adm)
            else:
                seen_in_batch.add(adm)
    saved   = 0
    skipped = []
    for r in rows:
        adm  = r.get('admission_no', '').strip()
        name = r.get('name', '').strip()
        cls  = r.get('class', '').strip()
        sec  = r.get('section', '').strip().upper()
        dob  = r.get('dob', '').strip()
        house     = r.get('house', '').strip()
        par       = r.get('parents_name', '').strip()
        addr      = r.get('address', '').strip()
        # Final validation gate
        fail_reasons = []
        if not adm:
            fail_reasons.append('missing admission_no')
        if adm in existing_ids:
            fail_reasons.append('already exists in DB')
        if adm in batch_dups:
            fail_reasons.append('duplicate in batch')
        if not name:
            fail_reasons.append('missing name')
        if not cls or cls not in VALID_CLASSES:
            fail_reasons.append(f'invalid class "{cls}"')
        if not sec or sec not in VALID_SECTIONS:
            fail_reasons.append(f'invalid section "{sec}"')
        if fail_reasons:
            skipped.append({'admission_no': adm, 'reasons': fail_reasons})
            continue
        try:
            c.execute("""INSERT OR IGNORE INTO students
                         (student_id, name, class, section, admission_no, dob, house, parents_name, address, status)
                         VALUES (?,?,?,?,?,?,?,?,?,'Not Started')""",
                      (adm, name, cls, sec, adm, dob, house, par, addr))
            if c.rowcount > 0:
                saved += 1
            else:
                skipped.append({'admission_no': adm, 'reasons': ['INSERT OR IGNORE — already inserted by concurrent request']})
        except Exception as e:
            skipped.append({'admission_no': adm, 'reasons': [str(e)]})
    conn.commit()
    conn.close()
    return jsonify({
        'status':  'saved',
        'saved':   saved,
        'skipped': skipped,
    })



@app.route('/admin/monitoring')


@admin_required


def monitoring():
    """
    Render the exam monitoring page showing real-time student status.
    """
    return render_template('monitoring.html')



@app.route('/admin/monitoring/data')


@admin_required


def monitoring_data():
    """
    API endpoint to fetch real-time monitoring data.
    """
    auto_submit_expired_exams()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT name, class, subject, student_id, ip, status, exam_started_at, current_section FROM students ORDER BY status, name")
    students = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify({'students': students})



@app.route('/admin/evaluate')


@admin_required


def evaluate():
    """Auto-evaluate submitted objective CBT test responses and redirect to results."""
    conn = get_db()
    c = conn.cursor()
    # BUG-003 Fix: fetch negative marking settings FIRST
    c.execute("SELECT negative_marking, negative_value FROM exam_control WHERE id=1")
    ec = c.fetchone()
    neg_enabled = bool(ec['negative_marking']) if ec else False
    neg_value   = float(ec['negative_value'])  if ec else 0.33
    c.execute("SELECT student_id, name, class, section, subject, test_no FROM students WHERE status='Submitted'")
    students = c.fetchall()
    for student in students:
        student_id = student['student_id']
        name  = student['name']
        class_  = student['class']
        section_ = student['section'] or ''
        subject = student['subject']
        test_no = (student['test_no'] or '').strip() if ('test_no' in student.keys() and student['test_no']) else ''
        if test_no:
            c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option
                         FROM questions q
                         LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                         WHERE q.class=? AND q.subject=? AND (q.test_no=? OR q.chapter=?)""",
                      (student_id, class_, subject, test_no, test_no))
        else:
            c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, q.question, r.selected_option
                         FROM questions q
                         LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                         WHERE q.class=? AND q.subject=?""",
                      (student_id, class_, subject))
        rows = c.fetchall()
        raw_score = 0.0
        total     = len(rows)
        for r in rows:
            is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
                r, r['selected_option'], conn, pos_m=1.0, neg_m=neg_value, neg_enabled=neg_enabled
            )
            raw_score += marks_awarded
        score      = max(0.0, raw_score)
        percentage = round((score / total * 100), 2) if total > 0 else 0.0
        _save_or_update_result(c, student_id, name, class_, section_, subject, score, total, percentage, test_no)
    conn.commit()
    conn.close()
    return redirect(url_for('results_page'))



@app.route('/api/verify_admin_password', methods=['POST'])


def verify_admin_password():
    """Verify admin password for elevation from results page to admin dashboard."""
    data = request.get_json(silent=True) or request.form or {}
    password = data.get('password', '').strip()
    admin_pass = os.environ.get('ADMIN_PASSWORD', 'admin123').strip()
    if password == admin_pass:
        session['admin_logged_in'] = True
        return jsonify({'status': 'success', 'redirect': url_for('admin_dashboard')})
    return jsonify({'status': 'error', 'message': 'Incorrect admin password.'}), 401



@app.route('/admin/current_test_sessions')


@admin_required


def admin_current_test_sessions():
    """Page showing list of recent test sessions with generate buttons."""
    return render_template('current_test_sessions.html')



@app.route('/api/admin/recent_test_sessions')


@admin_required


def api_recent_test_sessions():
    """Return enriched list of completed and live test sessions with KPIs and filters."""
    conn = get_db()
    c = conn.cursor()

    # ── 1. Completed test sessions with full metrics ───────────────────
    c.execute("""
        SELECT 
            r.class,
            COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), '') as section,
            r.subject,
            COALESCE(NULLIF(r.chapter, ''), 'Test') as test_no,
            DATE(r.test_date) as session_date,
            MAX(r.test_date) as test_date,
            COUNT(DISTINCT r.student_id) as student_count,
            ROUND(AVG(r.score), 1) as avg_score,
            ROUND(AVG(r.percentage), 1) as avg_percentage,
            MAX(r.score) as max_score,
            MIN(r.score) as min_score,
            MAX(r.total_questions) as total_questions,
            SUM(CASE WHEN r.percentage >= 40 THEN 1 ELSE 0 END) as pass_count
        FROM results r
        LEFT JOIN students s ON r.student_id = s.student_id
        WHERE r.class IS NOT NULL AND r.class != ''
        GROUP BY r.class, COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), ''), r.subject, r.chapter, DATE(r.test_date)
        ORDER BY MAX(r.test_date) DESC
        LIMIT 100
    """)
    completed_sessions = []
    for row in c.fetchall():
        s_dict = dict(row)
        total_students = s_dict.get('student_count') or 0
        pass_count = s_dict.get('pass_count') or 0
        s_dict['pass_rate'] = round((pass_count / total_students * 100), 1) if total_students > 0 else 0.0
        completed_sessions.append(s_dict)

    # ── 2. Live active sessions (currently ongoing) ─────────────────────
    c.execute("""
        SELECT
            class,
            COALESCE(section, '') as section,
            subject,
            COALESCE(test_no, 'Test') as test_no,
            DATE(exam_started_at) as session_date,
            MIN(exam_started_at) as start_time,
            COUNT(*) as total_students,
            SUM(CASE WHEN status IN ('In Progress', 'Logged In', 'Started') THEN 1 ELSE 0 END) as active_count,
            SUM(CASE WHEN status = 'Submitted' THEN 1 ELSE 0 END) as submitted_count,
            SUM(CASE WHEN status = 'Not Started' OR status IS NULL THEN 1 ELSE 0 END) as pending_count
        FROM students
        WHERE exam_started_at IS NOT NULL AND status IN ('In Progress', 'Logged In', 'Started')
        GROUP BY class, COALESCE(section, ''), subject, COALESCE(test_no, 'Test')
        ORDER BY MIN(exam_started_at) DESC
    """)
    live_sessions = [dict(row) for row in c.fetchall()]

    # ── 3. Filters available in DB ─────────────────────────────────────
    c.execute("SELECT DISTINCT class FROM results WHERE class IS NOT NULL AND class != '' ORDER BY class")
    classes = [r['class'] for r in c.fetchall()]
    c.execute("""SELECT DISTINCT COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), '') as sec 
                 FROM results r LEFT JOIN students s ON r.student_id = s.student_id 
                 WHERE COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), '') != '' ORDER BY sec""")
    sections = [r['sec'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT subject FROM results WHERE subject IS NOT NULL AND subject != '' ORDER BY subject")
    subjects = [r['subject'] for r in c.fetchall()]

    # ── 4. Overall KPIs ────────────────────────────────────────────────
    total_students_tested = sum(s.get('student_count', 0) for s in completed_sessions)
    today_str = datetime.date.today().strftime('%Y-%m-%d')
    today_sessions = sum(1 for s in completed_sessions if s.get('session_date') == today_str)
    active_live_students = sum(s.get('active_count', 0) for s in live_sessions)
    avg_pass_rate = round(sum(s.get('pass_rate', 0.0) for s in completed_sessions) / len(completed_sessions), 1) if completed_sessions else 0.0
    conn.close()
    return jsonify({
        'sessions': completed_sessions,
        'live_sessions': live_sessions,
        'filters': {
            'classes': classes,
            'sections': sections,
            'subjects': subjects
        },
        'kpis': {
            'total_sessions': len(completed_sessions),
            'today_sessions': today_sessions,
            'total_students_tested': total_students_tested,
            'active_live_students': active_live_students,
            'avg_pass_rate': avg_pass_rate
        }
    })



@app.route('/api/admin/session_students')


@admin_required


def api_session_students():
    """API endpoint to get list of students and detailed scores for a single test session."""
    class_filter = request.args.get('class', '').strip()
    section_filter = request.args.get('section', '').strip()
    subject_filter = request.args.get('subject', '').strip()
    test_no_filter = request.args.get('test_no', '').strip()
    date_filter = request.args.get('date', '').strip()
    conn = get_db()
    c = conn.cursor()
    clean_cls = class_filter.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    query = """
        SELECT r.*, COALESCE(NULLIF(s.admission_no, ''), s.student_id) as admission_no,
               COALESCE(NULLIF(r.section, ''), s.section, '') as student_section
        FROM results r
        LEFT JOIN students s ON r.student_id = s.student_id
        WHERE 1=1
    """
    params = []
    if class_filter:
        query += " AND (r.class = ? OR r.class = ? OR r.class LIKE ?)"
        params.extend([class_filter, clean_cls, f"%{clean_cls}%"])
    if section_filter:
        query += " AND (r.section = ? OR s.section = ?)"
        params.extend([section_filter, section_filter])
    if subject_filter:
        query += " AND (LOWER(r.subject) = LOWER(?) OR r.subject LIKE ?)"
        params.extend([subject_filter, f"%{subject_filter}%"])
    if test_no_filter:
        query += " AND (r.chapter = ? OR r.chapter LIKE ?)"
        params.extend([test_no_filter, f"%{test_no_filter}%"])
    if date_filter:
        query += " AND DATE(r.test_date) = DATE(?)"
        params.append(date_filter)
    query += " ORDER BY r.score DESC, r.percentage DESC"
    c.execute(query, params)
    results = [dict(row) for row in c.fetchall()]
    conn.close()
    for i, res in enumerate(results):
        res['rank'] = i + 1
    return jsonify({'students': results, 'count': len(results)})



@app.route('/admin/student/<student_id>/unlock_class', methods=['POST'])


@admin_required


def admin_unlock_student_class(student_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM student_class_lock WHERE student_id=?", (student_id,))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'STUDENT_UNLOCK', 'student_class_lock', student_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': 'Class lock removed. Student can re-register.'})



@app.route('/admin/student_locks')


@admin_required


def admin_student_locks():
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT l.student_id, l.class, l.section, l.locked_at, s.name
                 FROM student_class_lock l
                 LEFT JOIN students s ON l.student_id=s.student_id
                 ORDER BY l.class, l.section, s.name""")
    locks = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'locks': locks})



@app.route('/admin/audit_logs', methods=['GET'])


@admin_required


def admin_audit_logs():
    """
    Render Admin Audit Logs monitoring dashboard with filters.
    Supports filtering by user_type, action, start_date, and end_date.
    """
    user_type = request.args.get('user_type', '').strip().lower()
    action = request.args.get('action', '').strip()
    start_date = request.args.get('start_date', '').strip()
    end_date = request.args.get('end_date', '').strip()
    conn = get_db()
    c = conn.cursor()
    query = "SELECT * FROM audit_logs WHERE 1=1"
    params = []
    if user_type:
        query += " AND LOWER(user_type) = ?"
        params.append(user_type)
    if action:
        query += " AND action = ?"
        params.append(action)
    if start_date:
        query += " AND timestamp >= ?"
        params.append(f"{start_date} 00:00:00")
    if end_date:
        query += " AND timestamp <= ?"
        params.append(f"{end_date} 23:59:59")
    query += " ORDER BY timestamp DESC LIMIT 500"
    c.execute(query, params)
    logs = [dict(r) for r in c.fetchall()]
    c.execute("SELECT COUNT(*) FROM audit_logs")
    total_count = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='admin'")
    admin_count = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='teacher'")
    teacher_count = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='student'")
    student_count = c.fetchone()[0] or 0
    conn.close()
    if request.args.get('format') == 'json':
        return jsonify({'status': 'success', 'logs': logs, 'total': total_count})
    return render_template(
        'admin_audit_logs.html',
        logs=logs,
        total_count=total_count,
        admin_count=admin_count,
        teacher_count=teacher_count,
        student_count=student_count,
        selected_user_type=user_type,
        selected_action=action,
        start_date=start_date,
        end_date=end_date
    )



@app.route('/admin/test_history')


@admin_required


def admin_test_history():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_generation_history ORDER BY created_at DESC")
    history = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('teacher_test_history.html', history=history, is_admin=True)



@app.route('/admin/check_class_teacher', methods=['GET'])


@admin_required


def admin_check_class_teacher():
    """Check if Class Teacher is already assigned for Class + Section."""
    cls = request.args.get('class', '').strip()
    sec = request.args.get('section', '').strip()
    t_id = request.args.get('teacher_id', type=int)
    if not cls:
        return jsonify({'has_ct': False})
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT ta.id, t.name FROM teacher_assignments ta
                 JOIN teachers t ON ta.teacher_id = t.id
                 WHERE ta.class=? AND (ta.section=? OR ta.section='') AND ta.is_class_teacher=1
                 AND (? IS NULL OR ta.teacher_id != ?)""",
              (cls, sec, t_id, t_id))
    ct = c.fetchone()
    conn.close()
    if ct:
        return jsonify({'has_ct': True, 'ct_name': ct['name']})
    return jsonify({'has_ct': False})



@app.route('/admin/translation_progress')


def admin_translation_progress():
    """Poll translation progress for a language."""
    if not session.get('admin_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    lang_code = request.args.get('lang', 'en')
    conn = get_db()
    row = conn.execute(
        "SELECT status, progress, total_strings, translated_count FROM translation_meta WHERE lang_code=?",
        (lang_code,)
    ).fetchone()
    conn.close()
    if not row:
        return jsonify({'status': 'pending', 'progress': 0, 'total': 0, 'done': 0})
    status, progress, total, done = row
    if status == 'done':
        set_setting('active_language', lang_code)
    return jsonify({'status': status, 'progress': progress, 'total': total, 'done': done})

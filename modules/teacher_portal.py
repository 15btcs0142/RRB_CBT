"""Auto-modularized from app.py -> modules/teacher_portal.py"""

import csv
import datetime
import os
from flask import jsonify, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename
from core.auth import admin_required, hash_password, teacher_required, verify_password
from core.database import get_db, get_session_remaining_seconds, get_session_student_counts, log_audit_event
from core.extensions import app
from core.utils import process_coding_auto_submissions, save_student_picture, save_teacher_picture


@app.route('/teacher/start_exam', methods=['POST'])


@teacher_required


def teacher_start_exam():
    """
    API endpoint for teacher to start an exam session.
    Isolates the session to this teacher's class/lab and prevents colliding with other teachers.
    """
    teacher_id       = session.get('teacher_id')
    duration         = request.form.get('duration', 60, type=int)
    negative_marking = 1 if request.form.get('negative_marking') == 'yes' else 0
    negative_value   = request.form.get('negative_value', 0.33, type=float)
    raw_assignment   = request.form.get('assignment', '').strip()
    cls              = request.form.get('class', '').strip()
    sec              = request.form.get('section', '').strip()
    subj             = request.form.get('subject', '').strip()
    tno              = request.form.get('test_no', '').strip()
    lab_label        = request.form.get('lab_label', '').strip()
    lab_ip           = request.remote_addr
    if raw_assignment and '|' in raw_assignment:
        parts = raw_assignment.split('|')
        if len(parts) >= 3:
            cls, sec, subj = parts[0].strip(), parts[1].strip(), parts[2].strip()
        elif len(parts) == 2:
            cls, subj = parts[0].strip(), parts[1].strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT name FROM teachers WHERE id=?", (teacher_id,))
    t_row = c.fetchone()
    teacher_name = t_row['name'] if t_row else f"Teacher #{teacher_id}"
    if not lab_label:
        lab_label = f"Lab ({lab_ip})"
    assignments_to_start = []
    if cls and subj:
        assignments_to_start.append({'class': cls, 'section': sec, 'subject': subj})
    else:
        c.execute("SELECT class, section, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
        ta_rows = c.fetchall()
        if ta_rows:
            assignments_to_start = [dict(r) for r in ta_rows]
        else:
            assignments_to_start.append({'class': 'General', 'section': '', 'subject': 'General'})
    start_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    for a in assignments_to_start:
        c.execute("""
            INSERT INTO exam_sessions 
            (teacher_id, started_by_type, started_by_name, lab_ip, lab_label,
             class, section, subject, test_no, allotted_duration, start_time,
             status, negative_marking, negative_value)
            VALUES (?, 'teacher', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?)
        """, (teacher_id, teacher_name, lab_ip, lab_label,
              a['class'], a.get('section', ''), a['subject'], tno, duration, start_time,
              negative_marking, negative_value))
    if tno:
        clean_cls = cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip() if cls else ''
        c.execute("""UPDATE test_papers SET is_active=1 WHERE test_no=?""", (tno,))
        if clean_cls and subj:
            c.execute("""UPDATE test_papers SET is_active=1 WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?)""",
                      (cls, f"%{clean_cls}%", subj))
    # Also keep exam_control active for backward compatibility
    c.execute("""UPDATE exam_control
                 SET is_active=1, start_time=?, duration=?,
                     negative_marking=?, negative_value=?
                 WHERE id=1""",
              (start_time, duration, negative_marking, negative_value))
    conn.commit()
    conn.close()
    log_audit_event('teacher', teacher_id or 'teacher', 'EXAM_START', 'exam_sessions', 1, request.remote_addr)
    return redirect(url_for('teacher_dashboard'))



@app.route('/teacher/stop_exam')


@teacher_required


def teacher_stop_exam():
    """
    API endpoint for teacher to stop their own exam session(s).
    Ends ONLY this teacher's active sessions! Does NOT affect any other lab/teacher!
    """
    teacher_id = session.get('teacher_id')
    session_id = request.args.get('session_id', type=int)
    conn = get_db()
    c = conn.cursor()
    if session_id:
        c.execute("""UPDATE exam_sessions 
                     SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='ended_by_teacher'
                     WHERE id=? AND teacher_id=?""", (session_id, teacher_id))
    else:
        c.execute("""UPDATE exam_sessions 
                     SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='ended_by_teacher'
                     WHERE teacher_id=? AND status IN ('running', 'paused')""", (teacher_id,))
    # Check if ANY running/paused sessions remain in the whole system
    c.execute("SELECT COUNT(*) FROM exam_sessions WHERE status IN ('running', 'paused')")
    remaining_active = c.fetchone()[0]
    if remaining_active == 0:
        # Only set global is_active=0 if no other teacher/admin sessions are running
        c.execute("UPDATE exam_control SET is_active=0 WHERE id=1")
    conn.commit()
    conn.close()
    log_audit_event('teacher', teacher_id or 'teacher', 'EXAM_STOP', 'exam_sessions', session_id or 0, request.remote_addr)
    return redirect(url_for('teacher_dashboard'))



@app.route('/teacher/exam_sessions/data')


@teacher_required


def teacher_exam_sessions_data():
    """
    Return JSON list of this teacher's active and recent exam sessions.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM exam_sessions 
        WHERE teacher_id=? 
          AND (status IN ('running', 'paused') OR created_at >= datetime('now', '-24 hours'))
        ORDER BY 
            CASE status WHEN 'running' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END,
            id DESC
    """, (teacher_id,))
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



@app.route('/teacher/exam_sessions/<int:session_id>/end', methods=['POST'])


@teacher_required


def teacher_end_specific_exam_session(session_id):
    """
    Teacher ends their own specific exam session.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM exam_sessions WHERE id=? AND teacher_id=?", (session_id, teacher_id))
    sess = c.fetchone()
    if not sess:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Session not found or unauthorized'}), 404
    sess = dict(sess)
    data = request.get_json(silent=True) or request.form
    end_msg = (data.get('message') or '').strip() or 'Exam ended by Teacher.'
    c.execute("""UPDATE exam_sessions 
                 SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='ended_by_teacher', end_message=?
                 WHERE id=?""", (end_msg, session_id))
    # Force submit students for this session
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
    # Check if other sessions are running before touching global is_active
    c.execute("SELECT COUNT(*) FROM exam_sessions WHERE status IN ('running', 'paused')")
    if c.fetchone()[0] == 0:
        c.execute("UPDATE exam_control SET is_active=0 WHERE id=1")
    conn.commit()
    conn.close()
    log_audit_event('teacher', teacher_id or 'teacher', 'EXAM_SESSION_END', 'exam_sessions', session_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': f'Session #{session_id} ended.'})



@app.route('/teacher/questions')


@teacher_required


def teacher_questions():
    """
    Render the teacher questions management page.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('questions.html', role='teacher', api_base='/teacher', assignments=assignments)



@app.route('/teacher/questions/data')


@teacher_required


def teacher_questions_data():
    """
    API endpoint to fetch questions data for teacher's allotted classes and subjects.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = c.fetchall()
    if assignments:
        where_clauses = []
        params = []
        for a in assignments:
            cls = str(a['class']).strip()
            clean_cls = cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            subj = str(a['subject']).strip()
            where_clauses.append("((class=? OR class=? OR class LIKE ?) AND (LOWER(subject)=LOWER(?) OR subject LIKE ?))")
            params.extend([cls, clean_cls, f"%{clean_cls}%", subj, f"%{subj}%"])
        sql = """
            SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
                   q.option_a, q.option_b, q.option_c, q.option_d,
                   q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image, q.correct_answer,
                   q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
                   CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END as question_type,
                   GROUP_CONCAT(qa.answer_text, ' | ') as alternate_answers
            FROM questions q
            LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0
            WHERE """ + " OR ".join(where_clauses) + """
            GROUP BY q.id
            ORDER BY q.class, q.subject, q.id
        """
        c.execute(sql, tuple(params))
    else:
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



@app.route('/teacher/questions/delete_by_class_subject', methods=['POST'])


@teacher_required


def teacher_delete_questions_by_class_subject():
    """
    API endpoint for teachers to delete all questions for a specific class and subject.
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
    teacher_id = str(session.get('teacher_id', 'teacher'))
    log_audit_event('teacher', teacher_id, 'PAPER_DELETE', 'questions', f"{class_}_{subject}", request.remote_addr)
    return jsonify({'status': 'success', 'deleted': deleted_count})



@app.route('/teacher', methods=['GET', 'POST'])


@app.route('/teacher/login', methods=['GET', 'POST'])


def teacher_login():
    """
    Handle teacher login.
    """
    if request.method == 'POST':
        mobile = request.form.get('mobile')
        password = request.form.get('password')
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT * FROM teachers WHERE mobile=? AND status='active'", (mobile,))
        teacher = c.fetchone()
        conn.close()
        if teacher and verify_password(password, teacher['password']):
            session['teacher_logged_in'] = True
            session['teacher_id'] = teacher['id']
            session['teacher_name'] = teacher['name']
            session['teacher_mobile'] = teacher['mobile']
            return redirect(url_for('teacher_dashboard'))
        else:
            return render_template('teacher_login.html', error="Invalid credentials")
    return render_template('teacher_login.html')



@app.route('/teacher/dashboard')


@teacher_required


def teacher_dashboard():
    """
    Render the teacher dashboard with allotted class stats, all-classes list,
    and same-subject teacher test counts.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    # Get teacher assignments
    c.execute("""SELECT class, subject, is_class_teacher 
                 FROM teacher_assignments 
                 WHERE teacher_id=?""", (teacher_id,))
    assignments = [dict(row) for row in c.fetchall()]
    # Get teacher info
    c.execute("SELECT * FROM teachers WHERE id=?", (teacher_id,))
    t_row = c.fetchone()
    teacher = dict(t_row) if t_row else {}
    # Compile Detailed Allotted Classes Data
    allotted_details = []
    total_assigned_students = 0
    total_my_tests_all = 0
    for a in assignments:
        cls = str(a['class'])
        subj = str(a['subject'])
        # Enrolled students count for class
        c.execute('SELECT COUNT(*) FROM students WHERE class=?', (cls,))
        st_count = c.fetchone()[0]
        total_assigned_students += st_count
        # Total tests conducted for class & subject
        c.execute('SELECT COUNT(DISTINCT test_no) FROM questions WHERE class=? AND subject=?', (cls, subj))
        q_tests = c.fetchone()[0]
        c.execute('SELECT COUNT(*) FROM test_papers WHERE class=? AND subject=?', (cls, subj))
        tp_tests = c.fetchone()[0]
        tot_tests = max(q_tests, tp_tests)
        # My tests created for class & subject
        c.execute('SELECT COUNT(*) FROM test_generation_history WHERE teacher_id=? AND class=? AND subject=?', (teacher_id, cls, subj))
        my_ai = c.fetchone()[0]
        c.execute('SELECT COUNT(*) FROM test_papers WHERE uploaded_by=? AND class=? AND subject=?', (str(teacher_id), cls, subj))
        my_up = c.fetchone()[0]
        my_tests_count = my_ai + my_up
        total_my_tests_all += my_tests_count
        # Same subject teachers breakdown (all teachers teaching this subject across school)
        c.execute('''SELECT DISTINCT t.id, t.name, t.mobile, t.picture 
                     FROM teacher_assignments ta 
                     JOIN teachers t ON ta.teacher_id = t.id 
                     WHERE ta.subject=?''', (subj,))
        s_teachers = [dict(r) for r in c.fetchall()]
        teachers_breakdown = []
        for st in s_teachers:
            tid = st['id']
            c.execute('SELECT COUNT(*) FROM test_generation_history WHERE teacher_id=? AND subject=?', (tid, subj))
            tai = c.fetchone()[0]
            c.execute('SELECT COUNT(*) FROM test_papers WHERE uploaded_by=? AND subject=?', (str(tid), subj))
            tup = c.fetchone()[0]
            st['tests_count'] = tai + tup
            st['is_me'] = (tid == teacher_id)
            teachers_breakdown.append(st)
        allotted_details.append({
            'class': cls,
            'subject': subj,
            'is_class_teacher': a['is_class_teacher'],
            'student_count': st_count,
            'total_tests': tot_tests,
            'my_tests': my_tests_count,
            'teachers_breakdown': teachers_breakdown
        })
    # Compile All Classes List across System
    c.execute('''
        SELECT class FROM students WHERE class IS NOT NULL AND class != ''
        UNION
        SELECT class FROM questions WHERE class IS NOT NULL AND class != ''
        UNION
        SELECT class FROM teacher_assignments WHERE class IS NOT NULL AND class != ''
    ''')
    class_names = sorted([r[0] for r in c.fetchall()], key=lambda x: int(x) if str(x).isdigit() else str(x))
    all_classes_data = []
    for cls in class_names:
        c.execute('SELECT COUNT(*) FROM students WHERE class=?', (str(cls),))
        st_cnt = c.fetchone()[0]
        c.execute('SELECT DISTINCT subject FROM questions WHERE class=? AND subject IS NOT NULL', (str(cls),))
        q_subjs = [r[0] for r in c.fetchall()]
        c.execute('SELECT DISTINCT subject FROM teacher_assignments WHERE class=? AND subject IS NOT NULL', (str(cls),))
        ta_subjs = [r[0] for r in c.fetchall()]
        all_subjs = sorted(list(set(q_subjs + ta_subjs)))
        c.execute('SELECT COUNT(DISTINCT test_no) FROM questions WHERE class=?', (str(cls),))
        q_tests = c.fetchone()[0]
        c.execute('SELECT COUNT(*) FROM test_papers WHERE class=?', (str(cls),))
        tp_tests = c.fetchone()[0]
        tot_tests = max(q_tests, tp_tests)
        all_classes_data.append({
            'class': str(cls),
            'student_count': st_cnt,
            'subjects': all_subjs,
            'total_tests': tot_tests
        })
    conn.close()
    return render_template('teacher_dashboard.html', 
                         assignments=assignments,
                         teacher=teacher,
                         allotted_details=allotted_details,
                         all_classes_data=all_classes_data,
                         total_assigned_students=total_assigned_students,
                         total_my_tests_all=total_my_tests_all)



@app.route('/teacher/students')


@teacher_required


def teacher_students():
    """
    Render the page showing teacher's assigned students with step-by-step Class -> Section -> Student navigation.
    """
    teacher_id = session.get('teacher_id')
    class_filter = request.args.get('class', '').strip()
    section_filter = request.args.get('section', '').strip()
    conn = get_db()
    c = conn.cursor()
    # 1. Get teacher assignments
    c.execute("""SELECT class, section, subject, is_class_teacher 
                 FROM teacher_assignments 
                 WHERE teacher_id=?""", (teacher_id,))
    assignments = [dict(row) for row in c.fetchall()]
    # Build assigned classes map
    assigned_classes_map = {}
    for a in assignments:
        cls = str(a['class'])
        if not cls: continue
        if cls not in assigned_classes_map:
            assigned_classes_map[cls] = {
                'class_name': cls,
                'sections': set(),
                'subjects': [],
                'is_class_teacher': False,
                'total_students': 0
            }
        if a.get('section'):
            assigned_classes_map[cls]['sections'].add(str(a['section']))
        if a.get('subject') and a['subject'] not in assigned_classes_map[cls]['subjects']:
            assigned_classes_map[cls]['subjects'].append(a['subject'])
        if a.get('is_class_teacher'):
            assigned_classes_map[cls]['is_class_teacher'] = True
    for cls, cdata in assigned_classes_map.items():
        c.execute("SELECT DISTINCT section FROM students WHERE class=? AND section IS NOT NULL AND section!=''", (cls,))
        for r in c.fetchall():
            cdata['sections'].add(r[0])
        cdata['sections'] = sorted(list(cdata['sections']))
        c.execute("SELECT COUNT(*) FROM students WHERE class=?", (cls,))
        cdata['total_students'] = c.fetchone()[0]
    assigned_classes_list = sorted(list(assigned_classes_map.values()), key=lambda x: int(x['class_name']) if x['class_name'].isdigit() else x['class_name'])
    # 2. Build Student Query
    query = """SELECT DISTINCT s.student_id, s.name, s.admission_no, s.class, s.section, 
                      s.dob, s.house, s.parents_name, s.picture
               FROM students s
               WHERE 1=1"""
    params = []
    if class_filter:
        query += " AND s.class = ?"
        params.append(class_filter)
        if section_filter:
            query += " AND s.section = ?"
            params.append(section_filter)
    else:
        all_t_classes = list(set([str(a['class']) for a in assignments if a.get('class')]))
        if all_t_classes:
            placeholders = ','.join(['?'] * len(all_t_classes))
            query += f" AND s.class IN ({placeholders})"
            params.extend(all_t_classes)
    query += " ORDER BY s.class, s.section, s.name"
    c.execute(query, params)
    raw_students = [dict(row) for row in c.fetchall()]
    # 3. Compute student test metrics
    students = []
    for st in raw_students:
        sid = st['student_id']
        c.execute("SELECT COUNT(*) FROM results WHERE student_id=?", (sid,))
        t_count = c.fetchone()[0]
        c.execute("SELECT AVG(percentage) FROM results WHERE student_id=? AND percentage IS NOT NULL", (sid,))
        avg_perc = c.fetchone()[0]
        avg_perc = round(avg_perc, 1) if avg_perc is not None else 0.0
        st['tests_appeared'] = t_count
        st['avg_percentage'] = avg_perc
        students.append(st)
    conn.close()
    return render_template('teacher_students.html', 
                         assigned_classes=assigned_classes_list,
                         students=students,
                         assignments=assignments,
                         class_filter=class_filter,
                         section_filter=section_filter)



@app.route('/teacher/student/<student_id>')


@teacher_required


def teacher_student_profile(student_id):
    """
    Render the profile page of a student (teacher view).
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    # Get student info
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return "Student not found", 404
    student = dict(student)
    log_audit_event('teacher', session.get('teacher_id') or 'teacher', 'STUDENT_RESULT_VIEW', 'students', student_id, request.remote_addr)
    # Get teacher assignments
    c.execute("SELECT class, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(row) for row in c.fetchall()]
    # Check if teacher is class teacher for this student
    is_class_teacher = any(a['class'] == student['class'] and a['is_class_teacher'] for a in assignments)
    # Get test history with safe numeric values
    if is_class_teacher:
        # Class teacher sees all subjects
        c.execute("""
            SELECT 
                r.id, r.subject, r.chapter, r.score, r.test_date,
                COALESCE(NULLIF(r.total_questions, 0), 
                    (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter))) AS total_questions,
                COALESCE(r.percentage,
                    CASE 
                        WHEN (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter)) > 0 
                        THEN ROUND((r.score * 100.0 / (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter))), 2)
                        ELSE 0.0 
                    END) AS percentage
            FROM results r
            WHERE r.student_id = ?
            ORDER BY r.test_date DESC
        """, (student_id,))
    else:
        # Subject teacher sees only their subjects
        teacher_subjects = [a['subject'] for a in assignments if a['class'] == student['class']]
        if teacher_subjects:
            placeholders = ','.join(['?'] * len(teacher_subjects))
            c.execute(f"""
                SELECT 
                    r.id, r.subject, r.chapter, r.score, r.test_date,
                    COALESCE(NULLIF(r.total_questions, 0), 
                        (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter))) AS total_questions,
                    COALESCE(r.percentage,
                        CASE 
                            WHEN (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter)) > 0 
                            THEN ROUND((r.score * 100.0 / (SELECT COUNT(*) FROM questions WHERE class = r.class AND subject = r.subject AND (r.chapter IS NULL OR r.chapter = '' OR test_no = r.chapter OR chapter = r.chapter))), 2)
                            ELSE 0.0 
                        END) AS percentage
                FROM results r
                WHERE r.student_id = ? AND r.subject IN ({placeholders})
                ORDER BY r.test_date DESC
            """, [student_id] + teacher_subjects)
        else:
            c.execute("""
                SELECT 
                    r.id, r.subject, r.chapter, r.score, r.test_date,
                    COALESCE(r.total_questions, 0) AS total_questions,
                    COALESCE(r.percentage, 0.0) AS percentage
                FROM results r
                WHERE 1=0
            """)
    test_history = [dict(row) for row in c.fetchall()]
    # Generate chart data for progress
    chart_data = {}
    for test in test_history:
        subj = test['subject']
        if subj not in chart_data:
            chart_data[subj] = {'dates': [], 'percentages': [], 'marks': []}
        chart_data[subj]['dates'].append(test['test_date'][:10] if test['test_date'] else '')
        chart_data[subj]['percentages'].append(test['percentage'] or 0)
        chart_data[subj]['marks'].append(f"{test['score']}/{test['total_questions']}")
    conn.close()
    return render_template('teacher_student_profile.html',
                         student=student,
                         test_history=test_history,
                         chart_data=chart_data,
                         is_class_teacher=is_class_teacher)



@app.route('/teacher/student/<student_id>/edit', methods=['POST'])


@teacher_required


def teacher_edit_student(student_id):
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    # Get student class
    c.execute("SELECT class FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    # Both class teachers AND subject teachers in that class can edit
    c.execute("""SELECT id FROM teacher_assignments
                 WHERE teacher_id=? AND class=?""", (teacher_id, student['class']))
    assignment = c.fetchone()
    if not assignment:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Access denied'}), 403
    name = request.form.get('name')
    admission_no = request.form.get('admission_no')
    class_ = request.form.get('class')
    section = request.form.get('section')
    dob = request.form.get('dob')
    house = request.form.get('house')
    parents_name = request.form.get('parents_name')
    address = request.form.get('address')
    picture_path = save_student_picture(request.files.get('picture'), student_id)
    clean_cls = (class_ or '').strip()
    clean_sec = (section or '').strip().upper()
    if picture_path:
        c.execute("""UPDATE students
                     SET name=?, admission_no=?, class=?, section=?, dob=?, house=?,
                         parents_name=?, address=?, picture=?
                     WHERE student_id=?""",
                 (name, admission_no, clean_cls, clean_sec, dob, house, parents_name, address,
                  picture_path, student_id))
    else:
        c.execute("""UPDATE students
                     SET name=?, admission_no=?, class=?, section=?, dob=?, house=?,
                         parents_name=?, address=?
                     WHERE student_id=?""",
                 (name, admission_no, clean_cls, clean_sec, dob, house, parents_name, address, student_id))
    st_dict = dict(student) if student else {}
    ids_to_sync = {student_id}
    if admission_no:
        ids_to_sync.add(admission_no)
    if st_dict.get('admission_no'):
        ids_to_sync.add(st_dict['admission_no'])
    if st_dict.get('student_id'):
        ids_to_sync.add(st_dict['student_id'])
    for sid in ids_to_sync:
        if sid:
            c.execute("""
                INSERT OR REPLACE INTO student_class_lock (student_id, class, section, locked_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (sid, clean_cls, clean_sec))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Student details updated'})



@app.route('/teacher/student/add', methods=['POST'])


@teacher_required


def teacher_add_student():
    teacher_id = session.get('teacher_id')
    name = request.form.get('name', '').strip()
    student_id = request.form.get('student_id', '').strip()
    class_ = request.form.get('class', '').strip()
    section = request.form.get('section', '').strip()
    subject = request.form.get('subject', '').strip()
    admission_no = request.form.get('admission_no', '').strip()
    dob = request.form.get('dob', '').strip()
    house = request.form.get('house', '').strip()
    parents_name = request.form.get('parents_name', '').strip()
    address = request.form.get('address', '').strip()
    if not name or not student_id or not class_:
        return jsonify({'status': 'error', 'message': 'Name, Student ID and Class are required'}), 400
    # Verify teacher has access to this class
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM teacher_assignments WHERE teacher_id=? AND class=?", (teacher_id, class_))
    if not c.fetchone():
        conn.close()
        return jsonify({'status': 'error', 'message': 'You are not assigned to this class'}), 403
    # Check duplicate
    c.execute("SELECT student_id FROM students WHERE student_id=?", (student_id,))
    if c.fetchone():
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student ID already exists'}), 400
    picture_path = save_student_picture(request.files.get('picture'), student_id)
    c.execute("""INSERT INTO students
                 (student_id, name, class, subject, section, admission_no, dob, house, parents_name, address, picture, status)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,'Not Started')""",
             (student_id, name, class_, subject, section, admission_no, dob, house, parents_name, address, picture_path))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': f'Student {name} added successfully'})



@app.route('/teacher/student/<student_id>/delete', methods=['DELETE'])


@teacher_required


def teacher_delete_student(student_id):
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT class FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    c.execute("SELECT id FROM teacher_assignments WHERE teacher_id=? AND class=?", (teacher_id, student['class']))
    if not c.fetchone():
        conn.close()
        return jsonify({'status': 'error', 'message': 'Access denied'}), 403
    c.execute("DELETE FROM students WHERE student_id=?",           (student_id,))
    c.execute("DELETE FROM responses WHERE student_id=?",          (student_id,))
    c.execute("DELETE FROM results WHERE student_id=?",            (student_id,))
    c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
    c.execute("DELETE FROM student_class_lock WHERE student_id=?", (student_id,))  # Bug #3 fix
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Student deleted'})



@app.route('/teacher/profile', methods=['GET', 'POST'])


@teacher_required


def teacher_profile():
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        address = request.form.get('address', '').strip()
        new_password = request.form.get('new_password', '').strip()
        pic_path = save_teacher_picture(request.files.get('picture'), teacher_id)
        if new_password:
            hashed = hash_password(new_password)
            if pic_path:
                c.execute("UPDATE teachers SET name=?, email=?, address=?, password=?, picture=? WHERE id=?",
                         (name, email, address, hashed, pic_path, teacher_id))
            else:
                c.execute("UPDATE teachers SET name=?, email=?, address=?, password=? WHERE id=?",
                         (name, email, address, hashed, teacher_id))
        else:
            if pic_path:
                c.execute("UPDATE teachers SET name=?, email=?, address=?, picture=? WHERE id=?",
                         (name, email, address, pic_path, teacher_id))
            else:
                c.execute("UPDATE teachers SET name=?, email=?, address=? WHERE id=?",
                         (name, email, address, teacher_id))
        conn.commit()
        session['teacher_name'] = name
        conn.close()
        return jsonify({'status': 'success', 'message': 'Profile updated'})
    c.execute("SELECT * FROM teachers WHERE id=?", (teacher_id,))
    teacher = dict(c.fetchone())
    c.execute("SELECT class, section, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('teacher_profile.html', teacher=teacher, assignments=assignments)



@app.route('/admin/teachers')


@admin_required


def admin_teachers():
    return render_template('admin_teachers.html')



@app.route('/admin/teachers/data')


@admin_required


def admin_teachers_data():
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT t.id, t.name, t.mobile, t.email, t.status, t.created_at,
                        GROUP_CONCAT(DISTINCT ta.class || ' - ' || ta.subject) as assignments
                 FROM teachers t
                 LEFT JOIN teacher_assignments ta ON t.id = ta.teacher_id
                 GROUP BY t.id
                 ORDER BY t.name""")
    teachers = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify({'teachers': teachers})



@app.route('/admin/teacher/add', methods=['POST'])


@admin_required


def admin_add_teacher():
    name = request.form.get('name')
    mobile = request.form.get('mobile')
    password = request.form.get('password')
    email = request.form.get('email')
    address = request.form.get('address')
    conn = get_db()
    c = conn.cursor()
    # Check if mobile exists
    c.execute("SELECT id FROM teachers WHERE mobile=?", (mobile,))
    if c.fetchone():
        conn.close()
        return jsonify({'status': 'error', 'message': 'Mobile number already exists'}), 400
    hashed_pw = hash_password(password)
    c.execute("""INSERT INTO teachers (name, mobile, password, email, address)
                 VALUES (?,?,?,?,?)""",
             (name, mobile, hashed_pw, email, address))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Teacher added successfully'})



@app.route('/admin/teacher/<int:teacher_id>/assign', methods=['POST'])


@admin_required


def admin_assign_teacher(teacher_id):
    class_ = request.form.get('class', '').strip()
    section = request.form.get('section', '').strip()
    subject = request.form.get('subject', '').strip()
    is_class_teacher = request.form.get('is_class_teacher') == 'true'
    if not class_ or not subject:
        return jsonify({'status': 'error', 'message': 'Class and subject are required'}), 400
    conn = get_db()
    c = conn.cursor()
    # Enforce 1:1 class teacher constraint
    if is_class_teacher:
        c.execute("""SELECT ta.id, t.name FROM teacher_assignments ta
                     JOIN teachers t ON ta.teacher_id = t.id
                     WHERE ta.class=? AND ta.section=? AND ta.is_class_teacher=1
                     AND ta.teacher_id != ?""",
                 (class_, section, teacher_id))
        existing_ct = c.fetchone()
        if existing_ct:
            conn.close()
            return jsonify({'status': 'error',
                           'message': f"Class {class_} {section} already has a Class Teacher: {existing_ct['name']}"}), 400
    # Check if this exact assignment already exists
    c.execute("""SELECT id FROM teacher_assignments
                 WHERE teacher_id=? AND class=? AND section=? AND subject=?""",
             (teacher_id, class_, section, subject))
    existing = c.fetchone()
    if existing:
        c.execute("""UPDATE teacher_assignments
                     SET is_class_teacher=?
                     WHERE id=?""", (1 if is_class_teacher else 0, existing['id']))
    else:
        c.execute("""INSERT INTO teacher_assignments (teacher_id, class, section, subject, is_class_teacher)
                     VALUES (?,?,?,?,?)""",
                 (teacher_id, class_, section, subject, 1 if is_class_teacher else 0))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Assignment saved successfully'})



@app.route('/admin/teacher/<int:teacher_id>/remove_assignment/<int:assign_id>', methods=['DELETE'])


@admin_required


def admin_remove_assignment(teacher_id, assign_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM teacher_assignments WHERE id=? AND teacher_id=?", (assign_id, teacher_id))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})



@app.route('/admin/teacher/<int:teacher_id>', methods=['GET'])


@admin_required


def admin_get_teacher(teacher_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, name, mobile, email, address, picture, status FROM teachers WHERE id=?", (teacher_id,))
    teacher = c.fetchone()
    if not teacher:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Teacher not found'}), 404
    c.execute("SELECT id, class, section, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify({'teacher': dict(teacher), 'assignments': assignments})



@app.route('/admin/teacher/<int:teacher_id>/update', methods=['POST'])


@admin_required


def admin_update_teacher(teacher_id):
    conn = get_db()
    c = conn.cursor()
    name = request.form.get('name', '').strip()
    mobile = request.form.get('mobile', '').strip()
    email = request.form.get('email', '').strip()
    address = request.form.get('address', '').strip()
    status = request.form.get('status', 'active').strip()
    new_password = request.form.get('password', '').strip()
    if not name:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Teacher name cannot be empty'}), 400
    if mobile:
        c.execute("SELECT id FROM teachers WHERE mobile=? AND id != ?", (mobile, teacher_id))
        if c.fetchone():
            conn.close()
            return jsonify({'status': 'error', 'message': f'Mobile number {mobile} is already registered to another teacher'}), 400
    pic_file = request.files.get('picture')
    pic_path = save_teacher_picture(pic_file, teacher_id)
    if new_password:
        hashed = hash_password(new_password)
        if pic_path:
            c.execute("UPDATE teachers SET name=?, mobile=?, email=?, address=?, status=?, password=?, picture=? WHERE id=?",
                     (name, mobile, email, address, status, hashed, pic_path, teacher_id))
        else:
            c.execute("UPDATE teachers SET name=?, mobile=?, email=?, address=?, status=?, password=? WHERE id=?",
                     (name, mobile, email, address, status, hashed, teacher_id))
    else:
        if pic_path:
            c.execute("UPDATE teachers SET name=?, mobile=?, email=?, address=?, status=?, picture=? WHERE id=?",
                     (name, mobile, email, address, status, pic_path, teacher_id))
        else:
            c.execute("UPDATE teachers SET name=?, mobile=?, email=?, address=?, status=? WHERE id=?",
                     (name, mobile, email, address, status, teacher_id))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Teacher updated successfully'})



@app.route('/admin/teacher/<int:teacher_id>/delete', methods=['POST', 'DELETE'])


@admin_required


def admin_delete_teacher(teacher_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    c.execute("DELETE FROM teachers WHERE id=?", (teacher_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Teacher removed successfully'})



@app.route('/admin/teacher/upload_csv', methods=['POST'])


@admin_required


def admin_upload_teachers_csv():
    file = request.files.get('file')
    if not file or not file.filename.endswith('.csv'):
        return jsonify({'status': 'error', 'message': 'Invalid file'}), 400
    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)
    conn = get_db()
    c = conn.cursor()
    added = 0
    with open(filepath, 'r', encoding='utf-8') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row.get('name', '').strip()
            mobile = row.get('mobile', '').strip()
            password = row.get('password', 'teacher123')  # Default password
            email = row.get('email', '').strip()
            if not name or not mobile:
                continue
            # Check if exists
            c.execute("SELECT id FROM teachers WHERE mobile=?", (mobile,))
            if c.fetchone():
                continue
            hashed_pw = hash_password(password)
            c.execute("""INSERT INTO teachers (name, mobile, password, email)
                         VALUES (?,?,?,?)""",
                     (name, mobile, hashed_pw, email))
            added += 1
    conn.commit()
    conn.close()
    os.remove(filepath)
    return jsonify({'status': 'success', 'message': f'{added} teachers added successfully'})



@app.route('/teacher/monitoring')


@teacher_required


def teacher_monitoring():
    """
    Render the teacher monitoring page for their assigned students.
    """
    return render_template('teacher_monitoring.html')



@app.route('/teacher/monitoring/data')


@teacher_required


def teacher_monitoring_data():
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    # Get teacher's assigned classes
    c.execute("SELECT DISTINCT class FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    classes = [r['class'] for r in c.fetchall()]
    if not classes:
        conn.close()
        return jsonify({'students': [], 'exam_is_active': False})
    placeholders = ','.join(['?'] * len(classes))
    c.execute(f"""SELECT s.student_id, s.name, s.class, s.subject, s.section, s.picture,
                         s.status, s.exam_started_at, s.current_section,
                         (SELECT COUNT(*) FROM responses r WHERE r.student_id=s.student_id) as answered
                  FROM students s
                  WHERE s.class IN ({placeholders})
                  ORDER BY s.class, s.name""", classes)
    students = [dict(r) for r in c.fetchall()]
    c.execute("SELECT is_active FROM exam_control WHERE id=1")
    exam_row = c.fetchone()
    conn.close()
    return jsonify({'students': students, 'exam_is_active': bool(exam_row['is_active']) if exam_row else False})



@app.route('/teacher/test_history')


@teacher_required


def teacher_test_history():
    """
    Render the page showing test history for teacher's classes.
    """
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT * FROM test_generation_history
                 WHERE teacher_id=? ORDER BY created_at DESC""", (str(teacher_id),))
    history = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('teacher_test_history.html', history=history)



@app.route('/api/teacher/mcq_history', methods=['GET'])


def get_teacher_mcq_history():
    """Get MCQ test generation history for teachers, including pre-existing test papers."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    # 1. Fetch from mcq_test_history
    if teacher_id:
        c.execute("""SELECT * FROM mcq_test_history WHERE teacher_id=? ORDER BY id DESC""", (teacher_id,))
    else:
        c.execute("""SELECT * FROM mcq_test_history ORDER BY id DESC""")
    rows = [dict(r) for r in c.fetchall()]
    # 2. Also fetch pre-existing tests from test_papers table
    if teacher_id:
        c.execute("""SELECT tp.id, tp.uploaded_by as teacher_id, COALESCE(t.name, 'Faculty') as teacher_name, 
                            tp.class, tp.section, tp.subject, tp.test_no, tp.question_count, tp.created_at
                     FROM test_papers tp
                     LEFT JOIN teachers t ON tp.uploaded_by = CAST(t.id AS TEXT)
                     WHERE tp.uploaded_by = ? OR tp.uploader_type='admin'
                     ORDER BY tp.created_at DESC""", (str(teacher_id),))
    else:
        c.execute("""SELECT tp.id, tp.uploaded_by as teacher_id, COALESCE(t.name, 'Admin') as teacher_name, 
                            tp.class, tp.section, tp.subject, tp.test_no, tp.question_count, tp.created_at
                     FROM test_papers tp
                     LEFT JOIN teachers t ON tp.uploaded_by = CAST(t.id AS TEXT)
                     ORDER BY tp.created_at DESC""")
    tp_rows = [dict(r) for r in c.fetchall()]
    # Combine & deduplicate by (class, section, subject, test_no)
    seen_keys = set()
    combined = []
    for r in rows:
        key = (str(r.get('class')), str(r.get('section')), str(r.get('subject')).lower(), str(r.get('test_no')))
        seen_keys.add(key)
        combined.append(r)
    for r in tp_rows:
        key = (str(r.get('class')), str(r.get('section')), str(r.get('subject')).lower(), str(r.get('test_no')))
        if key not in seen_keys:
            seen_keys.add(key)
            combined.append(r)
    conn.close()
    return jsonify({'status': 'success', 'history': combined})

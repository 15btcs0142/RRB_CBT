"""Auto-modularized from app.py -> modules/scheduler.py"""

import datetime
from flask import jsonify, render_template, request, session
from core.auth import admin_required, teacher_required
from core.database import _get_class_subject_map, get_db, get_student_schedule_status, log_audit_event, update_scheduled_tests_status
from core.extensions import app


@app.route('/admin/schedule_test')


@admin_required


def admin_schedule_test():
    update_scheduled_tests_status()
    class_subject_map = _get_class_subject_map()
    return render_template('scheduled_tests.html', is_admin=True, class_subject_map=class_subject_map)



@app.route('/teacher/schedule_test')


@teacher_required


def teacher_schedule_test():
    update_scheduled_tests_status()
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, section, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    conn.close()
    class_subject_map = _get_class_subject_map()
    return render_template('scheduled_tests.html', is_admin=False, assignments=assignments, class_subject_map=class_subject_map)



@app.route('/api/scheduled_test/create', methods=['POST'])


def create_scheduled_test():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    board = request.form.get('board', 'CBSE').strip()
    class_ = request.form.get('class', '').strip()
    section = request.form.get('section', '').strip()
    subject = request.form.get('subject', '').strip()
    test_no = request.form.get('test_no', '').strip()
    scheduled_date = request.form.get('scheduled_date', '').strip()
    start_time_raw = request.form.get('start_time', '').strip()
    end_time_raw = request.form.get('end_time', '').strip()
    duration_minutes = int(request.form.get('duration_minutes', 30) or 30)
    if not class_ or not subject or not test_no or not scheduled_date or not start_time_raw or not end_time_raw:
        return jsonify({'status': 'error', 'message': 'Class, Subject, Test No, Date, Start Time, and End Time are required'}), 400
    full_start_str = f"{scheduled_date} {start_time_raw}:00" if len(start_time_raw) == 5 else f"{scheduled_date} {start_time_raw}"
    full_end_str = f"{scheduled_date} {end_time_raw}:00" if len(end_time_raw) == 5 else f"{scheduled_date} {end_time_raw}"
    try:
        st_dt = datetime.datetime.strptime(full_start_str, '%Y-%m-%d %H:%M:%S')
        end_dt = datetime.datetime.strptime(full_end_str, '%Y-%m-%d %H:%M:%S')
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'Invalid Date or Time format: {e}'}), 400
    if end_dt <= st_dt:
        return jsonify({'status': 'error', 'message': 'End time must be after Start time'}), 400
    now = datetime.datetime.now()
    if st_dt <= now <= end_dt:
        init_status = 'active'
    elif now > end_dt:
        init_status = 'expired'
    else:
        init_status = 'scheduled'
    created_by = 'admin' if session.get('admin_logged_in') else str(session.get('teacher_id', 'teacher'))
    conn = get_db()
    c = conn.cursor()
        # Check if a schedule already exists for this Class, Section, Subject, Test No, and Board
    c.execute("""SELECT id FROM scheduled_tests
                 WHERE class=? AND section=? AND LOWER(subject)=LOWER(?) AND test_no=?
                   AND (LOWER(board)=LOWER(?) OR board IS NULL OR board='')""",
              (class_, section, subject, test_no, board))
    existing = c.fetchone()
    if existing:
        c.execute("""UPDATE scheduled_tests
                     SET scheduled_date=?, start_time=?, end_time=?, duration_minutes=?, status=?, created_by=?, board=?
                     WHERE id=?""",
                  (scheduled_date, full_start_str, full_end_str, duration_minutes, init_status, created_by, board, existing['id']))
        conn.commit()
        conn.close()
        msg = f'Test schedule updated successfully ({init_status.capitalize()})'
    else:
        c.execute("""INSERT INTO scheduled_tests
                     (class, section, subject, test_no, scheduled_date, start_time, end_time, duration_minutes, status, created_by, board)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (class_, section, subject, test_no, scheduled_date, full_start_str, full_end_str, duration_minutes, init_status, created_by, board))
        conn.commit()
        conn.close()
        msg = f'Test scheduled successfully ({init_status.capitalize()})'
    u_type = 'admin' if session.get('admin_logged_in') else 'teacher'
    u_id = session.get('teacher_id') if session.get('teacher_logged_in') else 'admin'
    log_audit_event(u_type, u_id, 'TEST_SCHEDULE_SAVE', 'scheduled_tests', f"{class_}_{subject}_{test_no}", request.remote_addr)
    return jsonify({'status': 'success', 'message': msg})



@app.route('/api/scheduled_tests', methods=['GET'])


def get_scheduled_tests():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    update_scheduled_tests_status()
    board_filter = request.args.get('board', '').strip()
    class_ = request.args.get('class', '').strip()
    section = request.args.get('section', '').strip()
    date_filter = request.args.get('date', '').strip()
    status_filter = request.args.get('status', '').strip()
    conn = get_db()
    c = conn.cursor()
    query = "SELECT * FROM scheduled_tests WHERE 1=1"
    params = []
    if board_filter:
        query += " AND (LOWER(board)=LOWER(?) OR board IS NULL OR board='')"
        params.append(board_filter)
    if class_:
        query += " AND class=?"
        params.append(class_)
    if section:
        query += " AND section=?"
        params.append(section)
    if date_filter:
        query += " AND scheduled_date=?"
        params.append(date_filter)
    if status_filter:
        query += " AND status=?"
        params.append(status_filter)
    query += " ORDER BY id DESC"
    c.execute(query, params)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'status': 'success', 'scheduled_tests': rows})



@app.route('/api/scheduled_test/<int:sid>/cancel', methods=['POST'])


def cancel_scheduled_test(sid):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE scheduled_tests SET status='cancelled' WHERE id=?", (sid,))
    conn.commit()
    conn.close()
    u_type = 'admin' if session.get('admin_logged_in') else 'teacher'
    u_id = session.get('teacher_id') if session.get('teacher_logged_in') else 'admin'
    log_audit_event(u_type, u_id, 'TEST_SCHEDULE_CANCEL', 'scheduled_tests', sid, request.remote_addr)
    return jsonify({'status': 'success', 'message': 'Scheduled test cancelled'})



@app.route('/api/scheduled_test/<int:sid>/reopen', methods=['POST'])


def reopen_scheduled_test(sid):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    scheduled_date = request.form.get('scheduled_date', '').strip()
    start_time_raw = request.form.get('start_time', '').strip()
    end_time_raw = request.form.get('end_time', '').strip()
    duration_minutes = int(request.form.get('duration_minutes', 30) or 30)
    if not scheduled_date or not start_time_raw or not end_time_raw:
        return jsonify({'status': 'error', 'message': 'Date, Start Time, and End Time are required'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM scheduled_tests WHERE id=?", (sid,))
    orig = c.fetchone()
    if not orig:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Schedule entry not found'}), 404
    full_start_str = f"{scheduled_date} {start_time_raw}:00" if len(start_time_raw) == 5 else f"{scheduled_date} {start_time_raw}"
    full_end_str = f"{scheduled_date} {end_time_raw}:00" if len(end_time_raw) == 5 else f"{scheduled_date} {end_time_raw}"
    try:
        st_dt = datetime.datetime.strptime(full_start_str, '%Y-%m-%d %H:%M:%S')
        end_dt = datetime.datetime.strptime(full_end_str, '%Y-%m-%d %H:%M:%S')
    except Exception as e:
        conn.close()
        return jsonify({'status': 'error', 'message': f'Invalid Date or Time format: {e}'}), 400
    if end_dt <= st_dt:
        conn.close()
        return jsonify({'status': 'error', 'message': 'End time must be after Start time'}), 400
    now = datetime.datetime.now()
    if st_dt <= now <= end_dt:
        init_status = 'active'
    elif now > end_dt:
        init_status = 'expired'
    else:
        init_status = 'scheduled'
    created_by = 'admin' if session.get('admin_logged_in') else str(session.get('teacher_id', 'teacher'))
    # Update existing schedule row directly — status changes to active/scheduled/expired without creating duplicate row
    c.execute("""UPDATE scheduled_tests
                 SET scheduled_date=?, start_time=?, end_time=?, duration_minutes=?, status=?, created_by=?
                 WHERE id=?""",
              (scheduled_date, full_start_str, full_end_str, duration_minutes, init_status, created_by, sid))
    conn.commit()
    conn.close()
    u_type = 'admin' if session.get('admin_logged_in') else 'teacher'
    u_id = session.get('teacher_id') if session.get('teacher_logged_in') else 'admin'
    log_audit_event(u_type, u_id, 'TEST_SCHEDULE_RESCHEDULE', 'scheduled_tests', sid, request.remote_addr)
    return jsonify({'status': 'success', 'message': f'Test rescheduled successfully ({init_status.capitalize()})'})



@app.route('/api/scheduled_test/check_student', methods=['GET'])


def check_student_scheduled_test():
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Not logged in'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT class, section, subject, test_no, status FROM students WHERE student_id=?", (student_id,))
    st = c.fetchone()
    conn.close()
    if not st:
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    sch_res = get_student_schedule_status(st['class'], st['section'], st['subject'], st['test_no'], student_id)
    return jsonify({'status': 'success', 'schedule_info': sch_res})



@app.route('/api/available_scheduled_subjects', methods=['GET'])


def get_available_scheduled_subjects():
    """
    Returns distinct subjects available in test_papers and questions for a specific board and class.
    """
    class_ = request.args.get('class', '').strip()
    board = request.args.get('board', '').strip()
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    where_tp = ["is_active=1", "subject IS NOT NULL", "trim(subject) != ''"]
    params_tp = []
    where_q = ["subject IS NOT NULL", "trim(subject) != ''"]
    params_q = []
    if class_:
        where_tp.append("(class=? OR class=? OR class LIKE ?)")
        params_tp.extend([class_, clean_cls, f"%{clean_cls}%"])
        where_q.append("(class=? OR class=? OR class LIKE ?)")
        params_q.extend([class_, clean_cls, f"%{clean_cls}%"])
    if board:
        where_tp.append("(LOWER(board)=LOWER(?) OR board IS NULL OR board='')")
        params_tp.append(board)
        where_q.append("(LOWER(board)=LOWER(?) OR board IS NULL OR board='')")
        params_q.append(board)
    sql_tp = f"SELECT DISTINCT subject FROM test_papers WHERE {' AND '.join(where_tp)}"
    sql_q = f"SELECT DISTINCT subject FROM questions WHERE {' AND '.join(where_q)}"
    full_sql = f"{sql_tp} UNION {sql_q} ORDER BY subject"
    c.execute(full_sql, params_tp + params_q)
    subjects = [r[0] for r in c.fetchall() if r[0]]
    conn.close()
    return jsonify({'status': 'success', 'subjects': subjects})

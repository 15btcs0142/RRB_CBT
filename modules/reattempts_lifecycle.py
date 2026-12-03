"""Auto-modularized from app.py -> modules/reattempts_lifecycle.py"""

import datetime
from exam_lifecycle import archive_student_attempt, get_authoritative_remaining_seconds, get_student_attempt_history, log_attempt_event, process_bulk_reattempt, process_reattempt_approval
from flask import jsonify, render_template, request, session
from validators import REATTEMPT_REQUEST_SCHEMA, validate_schema
from core.auth import admin_required, student_required, teacher_required
from core.database import get_db, log_audit_event
from core.extensions import app


@app.route('/request_reattempt', methods=['POST'])


@student_required


@validate_schema(REATTEMPT_REQUEST_SCHEMA, is_json=True)


def request_reattempt():
    """
    API endpoint for students to request reattempt of an exam.
    """
    student_id = session.get('student_id')
    class_ = session.get('class')
    subject = session.get('subject')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM reattempt_requests WHERE student_id=? AND class=? AND subject=? AND status='pending'",
              (student_id, class_, subject))
    if c.fetchone():
        conn.close()
        return jsonify({'status': 'error', 'message': 'You already have a pending request.'}), 400
        # Get student current attempt info
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    _st_row = c.fetchone()
    _sub_reason = _st_row.get('submission_reason') if _st_row else session.get('submission_reason', 'manual')
    _frozen_rem = _st_row.get('remaining_seconds') if _st_row else None
    c.execute("SELECT COUNT(*) FROM responses WHERE student_id=? AND selected_option IS NOT NULL AND selected_option!=''", (student_id,))
    _ans_cnt = c.fetchone()[0]
    c.execute("""INSERT INTO reattempt_requests
                 (student_id, class, subject, status, submission_reason, answered_count, frozen_remaining_seconds)
                 VALUES (?,?,?, 'pending', ?, ?, ?)""",
              (student_id, class_, subject, _sub_reason, _ans_cnt, _frozen_rem))
    log_attempt_event(conn, student_id, 'reattempt_requested', actor='student',
                      remaining_seconds=_frozen_rem, details=f"Reattempt requested after {_sub_reason}")
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Request sent to admin.'})



@app.route('/check_reattempt_status')


@student_required


def check_reattempt_status():
    """
    API endpoint to check the status of a reattempt request.
    Returns whether admin approved it, the mode (resume vs fresh), and can_start.
    """
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'approved': False, 'can_start': False, 'mode': None})
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT id, approval_mode, status 
                 FROM reattempt_requests 
                 WHERE student_id=? AND status='approved' 
                 ORDER BY id DESC LIMIT 1""", (student_id,))
    approved = c.fetchone()
    c.execute("SELECT status FROM students WHERE student_id=?", (student_id,))
    student_row = c.fetchone()
    student_status = student_row['status'] if student_row else 'Unknown'
    conn.close()
    mode = (approved['approval_mode'] or 'resume') if approved else None
    can_start = bool(approved)
    return jsonify({
        'approved': bool(approved),
        'mode': mode,
        'exam_active': True,
        'student_status': student_status,
        'can_start': can_start
    })



@app.route('/admin/exam_sessions/<int:session_id>/pause', methods=['POST'])


@admin_required


def admin_pause_exam_session(session_id):
    """
    Pause a running session and freeze countdown.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM exam_sessions WHERE id=?", (session_id,))
    sess = c.fetchone()
    if not sess:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Session not found'}), 404
    if sess['status'] == 'running':
        now_str = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S')
        c.execute("UPDATE exam_sessions SET status='paused', pause_started_at=? WHERE id=?", (now_str, session_id))
        conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'EXAM_SESSION_PAUSE', 'exam_sessions', session_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': f'Session #{session_id} paused.'})



@app.route('/admin/reattempt_requests')


@admin_required


def admin_reattempt_requests():
    return render_template('reattempt_requests.html', role='admin', api_base='/admin')



@app.route('/admin/reattempt_requests/data')


@admin_required


def reattempt_requests_data():
    filter_status = request.args.get('status', '')
    conn = get_db()
    c = conn.cursor()
    query = """

        SELECT r.id, r.student_id, s.name, r.class, r.subject, r.status, r.requested_at, r.reviewed_at, r.admin_note,
               r.submission_reason, r.answered_count, r.frozen_remaining_seconds, r.approval_mode, r.extra_minutes,
               s.current_attempt_number, s.disconnect_count, s.remaining_seconds as current_remaining_seconds

        FROM reattempt_requests r

        JOIN students s ON r.student_id = s.student_id

        WHERE 1=1

    """
    params = []
    if filter_status:
        query += " AND r.status = ?"
        params.append(filter_status)
    query += " ORDER BY r.requested_at DESC"
    c.execute(query, params)
    requests = [dict(row) for row in c.fetchall()]
    c.execute("SELECT is_active FROM exam_control WHERE id=1")
    exam_row = c.fetchone()
    exam_is_active = bool(exam_row['is_active']) if exam_row else False
    conn.close()
    return jsonify({'requests': requests, 'exam_is_active': exam_is_active})



@app.route('/teacher/reattempt_requests')


@teacher_required


def teacher_reattempt_requests():
    """
    Render the teacher reattempt requests management page.
    """
    return render_template('reattempt_requests.html', role='teacher', api_base='/teacher')



@app.route('/teacher/reattempt_requests/data')


@teacher_required


def teacher_reattempt_requests_data():
    """
    Fetch reattempt requests for students in the teacher's allotted classes and subjects.
    """
    filter_status = request.args.get('status', '')
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = c.fetchall()
    query = """

        SELECT r.id, r.student_id, s.name, r.class, r.subject, r.status, r.requested_at, r.reviewed_at, r.admin_note,
               r.submission_reason, r.answered_count, r.frozen_remaining_seconds, r.approval_mode, r.extra_minutes,
               s.current_attempt_number, s.disconnect_count, s.remaining_seconds as current_remaining_seconds

        FROM reattempt_requests r

        JOIN students s ON r.student_id = s.student_id

        WHERE 1=1

    """
    params = []
    if filter_status:
        query += " AND r.status = ?"
        params.append(filter_status)
    if assignments:
        where_clauses = []
        for a in assignments:
            cls = str(a['class']).strip()
            clean_cls = cls.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            subj = str(a['subject']).strip()
            where_clauses.append("((r.class=? OR r.class=? OR r.class LIKE ?) AND (LOWER(r.subject)=LOWER(?) OR r.subject LIKE ?))")
            params.extend([cls, clean_cls, f"%{clean_cls}%", subj, f"%{subj}%"])
        query += " AND (" + " OR ".join(where_clauses) + ")"
    query += " ORDER BY r.requested_at DESC"
    c.execute(query, params)
    requests = [dict(row) for row in c.fetchall()]
    c.execute("SELECT is_active FROM exam_control WHERE id=1")
    exam_row = c.fetchone()
    exam_is_active = bool(exam_row['is_active']) if exam_row else False
    conn.close()
    return jsonify({'requests': requests, 'exam_is_active': exam_is_active})



@app.route('/admin/reattempt_request/<int:req_id>/<action>', methods=['POST'])


@admin_required


def handle_reattempt_request(req_id, action):
    """
    Approve or reject a student reattempt request.
    Supports Resume mode (keep responses) or Fresh mode (archive old responses).
    """
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action'}), 400
    data = request.get_json(silent=True) or {}
    admin_note = (data.get('note') or '').strip()
    mode = data.get('mode', 'fresh')
    extra_minutes = int(data.get('extra_minutes') or 0)
    conn = get_db()
    ok, msg = process_reattempt_approval(
        conn, req_id, action,
        mode=mode, extra_minutes=extra_minutes, admin_note=admin_note,
        reviewer_type='admin', reviewer_id='admin'
    )
    conn.close()
    if not ok:
        return jsonify({'status': 'error', 'message': msg}), 400
    log_audit_event('admin', 'admin', f'REATTEMPT_{action.upper()}_{mode.upper()}', 'reattempt_requests', req_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': msg})



@app.route('/admin/reattempt_requests/bulk_action', methods=['POST'])


@admin_required


def admin_bulk_reattempt_action():
    """
    Approve or reject all (or specified) pending reattempt requests as Admin.
    Approve All supports mode (resume vs fresh) and optional extra minutes.
    Reject All processes all requests with optional common note (NO per-request popup).
    """
    data = request.get_json(silent=True) or {}
    action = data.get('action', '').strip().lower()
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action. Must be approve or reject.'}), 400
    note = (data.get('note') or '').strip()
    request_ids = data.get('request_ids', [])
    mode = data.get('mode', 'fresh')
    extra_minutes = int(data.get('extra_minutes') or 0)
    conn = get_db()
    count, msg = process_bulk_reattempt(
        conn, action, request_ids=request_ids,
        mode=mode, extra_minutes=extra_minutes, note=note,
        reviewer_type='admin', reviewer_id='admin'
    )
    conn.close()
    log_audit_event('admin', 'admin', f'BULK_REATTEMPT_{action.upper()}', 'reattempt_requests', f'count={count}', request.remote_addr)
    return jsonify({'status': 'success', 'processed_count': count, 'message': msg})



@app.route('/teacher/reattempt_request/<int:req_id>/<action>', methods=['POST'])


@teacher_required


def teacher_handle_reattempt_request(req_id, action):
    """
    API endpoint for teachers to approve or reject student reattempt requests.
    Supports Resume or Fresh mode with extra minutes.
    """
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action'}), 400
    data = request.get_json(silent=True) or {}
    teacher_note = (data.get('note') or '').strip()
    mode = data.get('mode', 'fresh')
    extra_minutes = int(data.get('extra_minutes') or 0)
    teacher_id = session.get('teacher_id') or 'teacher'
    conn = get_db()
    ok, msg = process_reattempt_approval(
        conn, req_id, action,
        mode=mode, extra_minutes=extra_minutes, admin_note=teacher_note,
        reviewer_type='teacher', reviewer_id=str(teacher_id)
    )
    conn.close()
    if not ok:
        return jsonify({'status': 'error', 'message': msg}), 400
    log_audit_event('teacher', str(teacher_id), f'TEACHER_REATTEMPT_{action.upper()}', 'reattempt_requests', req_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': msg})



@app.route('/teacher/reattempt_requests/bulk_action', methods=['POST'])


@teacher_required


def teacher_bulk_reattempt_action():
    """
    Approve or reject all (or filtered) pending reattempt requests as Teacher.
    Approve All supports mode (resume vs fresh) and optional extra minutes.
    Reject All processes without per-request popups.
    """
    data = request.get_json(silent=True) or {}
    action = data.get('action', '').strip().lower()
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action. Must be approve or reject.'}), 400
    note = (data.get('note') or '').strip()
    request_ids = data.get('request_ids', [])
    mode = data.get('mode', 'fresh')
    extra_minutes = int(data.get('extra_minutes') or 0)
    teacher_id = session.get('teacher_id') or 'teacher'
    conn = get_db()
    count, msg = process_bulk_reattempt(
        conn, action, request_ids=request_ids,
        mode=mode, extra_minutes=extra_minutes, note=note,
        reviewer_type='teacher', reviewer_id=str(teacher_id)
    )
    conn.close()
    log_audit_event('teacher', str(teacher_id), f'TEACHER_BULK_REATTEMPT_{action.upper()}', 'reattempt_requests', f'count={count}', request.remote_addr)
    return jsonify({'status': 'success', 'processed_count': count, 'message': msg})



@app.route('/admin/student/<student_id>/allow_reattempt', methods=['POST'])


@admin_required


def admin_allow_student_reattempt(student_id):
    """
    Directly allow a student to reattempt the exam by resetting their responses and status.
    """
    conn = get_db()
    c = conn.cursor()
    archive_student_attempt(conn, student_id, reason='direct_reset_admin')
    c.execute("SELECT class, subject FROM students WHERE student_id=?", (student_id,))
    st = c.fetchone()
    if st:
        c.execute("""DELETE FROM responses WHERE student_id=? AND question_id IN (
                     SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)
                  )""", (student_id, st['class'], st['subject']))
        c.execute("DELETE FROM results WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)",
                  (student_id, st['class'], st['subject']))
        c.execute("""DELETE FROM shuffled_questions WHERE student_id=? AND question_id IN (
                     SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)
                  )""", (student_id, st['class'], st['subject']))
    else:
        c.execute("DELETE FROM responses WHERE student_id=?", (student_id,))
        c.execute("DELETE FROM results WHERE student_id=?", (student_id,))
        c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (student_id,))
    c.execute("UPDATE students SET status='Not Started', exam_started_at=NULL WHERE student_id=?", (student_id,))
    c.execute("UPDATE reattempt_requests SET status='approved', reviewed_at=CURRENT_TIMESTAMP, admin_note='Direct reset by Admin' WHERE student_id=? AND status='pending'", (student_id,))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'REATTEMPT_DIRECT_ALLOW', 'students', student_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': 'Student reset and allowed to reattempt exam'})



@app.route('/teacher/student/<student_id>/allow_reattempt', methods=['POST'])


@teacher_required


def teacher_allow_student_reattempt(student_id):
    """
    Directly allow a student to reattempt the exam from the teacher panel.
    """
    teacher_id = session.get('teacher_id')
    teacher_name = session.get('teacher_name', 'Teacher')
    conn = get_db()
    c = conn.cursor()
    archive_student_attempt(conn, student_id, reason='direct_reset_teacher')
    c.execute("SELECT class, subject FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    c.execute("""DELETE FROM responses WHERE student_id=? AND question_id IN (
                 SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)
              )""", (student_id, student['class'], student['subject']))
    c.execute("DELETE FROM results WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)",
              (student_id, student['class'], student['subject']))
    c.execute("""DELETE FROM shuffled_questions WHERE student_id=? AND question_id IN (
                 SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)
              )""", (student_id, student['class'], student['subject']))
    c.execute("UPDATE students SET status='Not Started', exam_started_at=NULL WHERE student_id=?", (student_id,))
    c.execute("UPDATE reattempt_requests SET status='approved', reviewed_at=CURRENT_TIMESTAMP, admin_note=? WHERE student_id=? AND status='pending'",
              (f"Direct reset by {teacher_name}", student_id))
    conn.commit()
    conn.close()
    log_audit_event('teacher', str(teacher_id), 'REATTEMPT_DIRECT_ALLOW', 'students', student_id, request.remote_addr)
    return jsonify({'status': 'success', 'message': 'Student reset and allowed to reattempt exam'})



@app.route('/api/exam/heartbeat', methods=['POST'])


def api_exam_heartbeat():
    """
    10-second client heartbeat.
    Updates last_heartbeat_at, validates active session token, returns authoritative remaining seconds.
    Resilient to missing session cookies by self-healing from session_token or payload student_id.
    """
    data = request.get_json(silent=True) or {}
    token = data.get('session_token') or request.headers.get('X-Session-Token')
    student_id = session.get('student_id') or data.get('student_id')
    client_seq = data.get('client_seq')
    cur_idx = data.get('current_index')
    conn = get_db()
    c = conn.cursor()
    # Self-heal student identity from session_token if cookie was dropped
    if not student_id and token:
        c.execute("SELECT student_id FROM students WHERE session_token=? LIMIT 1", (token,))
        _tok_st = c.fetchone()
        if _tok_st:
            student_id = _tok_st['student_id']
            session['student_id'] = student_id
    if not student_id:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student session not found'}), 401
    c.execute("""SELECT session_token, status, pause_status, remaining_seconds, running_since, last_saved_seq
                 FROM students WHERE student_id=?""", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    # Single-device check: invalidates stale tab
    if token and student['session_token'] and token != student['session_token']:
        conn.close()
        return jsonify({'status': 'conflict', 'code': 'SESSION_INVALIDATED', 'message': 'Your test is active on another device/window.'}), 409
    if student['status'] == 'Submitted':
        conn.close()
        return jsonify({'status': 'submitted', 'remaining': 0})
    if student['pause_status'] == 'paused':
        conn.close()
        return jsonify({
            'status': 'paused',
            'pause_status': 'paused',
            'remaining': student['remaining_seconds'] or 0
        })
    # Update heartbeat and cursor
    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    c.execute("""UPDATE students
                 SET last_heartbeat_at=?,
                     current_question_index=COALESCE(?, current_question_index)
                 WHERE student_id=?""", (now_str, cur_idx, student_id))
    conn.commit()
    rem = get_authoritative_remaining_seconds(student)
    conn.close()
    return jsonify({
        'status': 'ok',
        'pause_status': student['pause_status'] or 'none',
        'remaining': rem
    })



@app.route('/api/exam/beacon_sync', methods=['POST'])


def api_exam_beacon_sync():
    """
    Navigator sendBeacon endpoint on unload/visibility hidden.
    Syncs cursor position, marked review questions, and client sequence.
    """
    data = request.get_json(silent=True)
    if not data and request.data:
        try:
            import json as _j
            data = _j.loads(request.data.decode('utf-8'))
        except Exception:
            data = {}
    data = data or {}
    student_id = data.get('student_id') or session.get('student_id')
    token = data.get('session_token')
    conn = get_db()
    c = conn.cursor()
    if not student_id and token:
        c.execute("SELECT student_id FROM students WHERE session_token=? LIMIT 1", (token,))
        _tok_st = c.fetchone()
        if _tok_st:
            student_id = _tok_st['student_id']
    if not student_id:
        conn.close()
        return '', 204
    cur_idx = data.get('current_index')
    marked_json = data.get('marked_for_review')
    client_seq = data.get('client_seq')
    c.execute("""SELECT session_token, status, last_saved_seq FROM students WHERE student_id=?""", (student_id,))
    st = c.fetchone()
    if not st or (token and st['session_token'] and token != st['session_token']):
        conn.close()
        return '', 204
    updates = ["last_heartbeat_at=CURRENT_TIMESTAMP"]
    params = []
    if cur_idx is not None:
        updates.append("current_question_index=?")
        params.append(int(cur_idx))
    if marked_json is not None:
        if isinstance(marked_json, list):
            import json as _j
            marked_json = _j.dumps(marked_json)
        updates.append("marked_for_review_json=?")
        params.append(marked_json)
    if client_seq is not None:
        updates.append("last_saved_seq=MAX(COALESCE(last_saved_seq, 0), ?)")
        params.append(client_seq)
    params.append(student_id)
    c.execute(f"UPDATE students SET {', '.join(updates)} WHERE student_id=?", tuple(params))
    conn.commit()
    conn.close()
    return '', 204



@app.route('/api/exam/pause_request', methods=['POST'])


@student_required


def api_exam_pause_request():
    """
    Student requests a pause. Works only if allow_student_pause is enabled.
    Test stays running until Teacher/Admin approves.
    """
    student_id = session.get('student_id')
    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or 'Personal/Emergency').strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    if student['status'] != 'In Progress':
        conn.close()
        return jsonify({'status': 'error', 'message': 'Exam is not in progress'}), 400
    if student['pause_status'] == 'paused':
        conn.close()
        return jsonify({'status': 'error', 'message': 'Exam is already paused'}), 400
    # Check if there's already a pending request
    c.execute("""SELECT id FROM student_pause_requests
                 WHERE student_id=? AND status='pending' LIMIT 1""", (student_id,))
    if c.fetchone():
        conn.close()
        return jsonify({'status': 'pending', 'message': 'A pause request is already awaiting proctor approval.'})
    # Record pause request
    cls = student['class']
    subj = student['subject']
    tno = student['test_no']
    c.execute("""INSERT INTO student_pause_requests
                 (student_id, class, subject, test_no, reason, status)
                 VALUES (?, ?, ?, ?, ?, 'pending')""",
              (student_id, cls, subj, tno, reason))
    c.execute("UPDATE students SET pause_status='pause_requested' WHERE student_id=?", (student_id,))
    conn.commit()
    rem_sec = get_authoritative_remaining_seconds(student)
    log_attempt_event(conn, student_id, 'pause_requested', actor='student',
                      remaining_seconds=rem_sec, details=f"Requested pause: {reason}")
    conn.close()
    return jsonify({'status': 'success', 'message': 'Pause request sent to proctor. Please continue until approved.'})



@app.route('/api/exam/pause_status', methods=['GET'])


@student_required


def api_exam_pause_status():
    """
    Student polls pause status to detect when proctor approves pause or resumes test.
    """
    student_id = session.get('student_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT pause_status, remaining_seconds, status FROM students WHERE student_id=?""", (student_id,))
    student = c.fetchone()
    conn.close()
    if not student:
        return jsonify({'status': 'error'}), 404
    return jsonify({
        'status': 'ok',
        'exam_status': student['status'],
        'pause_status': student['pause_status'] or 'none',
        'remaining_seconds': student['remaining_seconds']
    })



@app.route('/admin/student_pause/<int:req_id>/<action>', methods=['POST'])


@admin_required


def admin_review_student_pause(req_id, action):
    """Admin approves or rejects student pause request."""
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT spr.*, s.status as student_status, s.remaining_seconds, s.running_since
                 FROM student_pause_requests spr
                 JOIN students s ON s.student_id = spr.student_id
                 WHERE spr.id=?""", (req_id,))
    req_row = c.fetchone()
    if not req_row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Request not found'}), 404
    student_id = req_row['student_id']
    if action == 'approve':
        rem_sec = get_authoritative_remaining_seconds(req_row)
        c.execute("""UPDATE students
                     SET pause_status='paused',
                         remaining_seconds=?,
                         running_since=NULL
                     WHERE student_id=?""", (rem_sec, student_id))
        c.execute("""UPDATE student_pause_requests
                     SET status='approved', reviewed_by='admin', reviewed_at=CURRENT_TIMESTAMP
                     WHERE id=?""", (req_id,))
        log_attempt_event(conn, student_id, 'pause_approved', actor='admin',
                          remaining_seconds=rem_sec, details=f"Pause approved by Admin. Frozen at {rem_sec}s.")
    else:
        c.execute("""UPDATE students SET pause_status='none' WHERE student_id=?""", (student_id,))
        c.execute("""UPDATE student_pause_requests
                     SET status='rejected', reviewed_by='admin', reviewed_at=CURRENT_TIMESTAMP
                     WHERE id=?""", (req_id,))
        log_attempt_event(conn, student_id, 'pause_rejected', actor='admin',
                          details="Pause rejected by Admin.")
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'action': action})



@app.route('/teacher/student_pause/<int:req_id>/<action>', methods=['POST'])


@teacher_required


def teacher_review_student_pause(req_id, action):
    """Teacher approves or rejects student pause request."""
    if action not in ('approve', 'reject'):
        return jsonify({'status': 'error', 'message': 'Invalid action'}), 400
    teacher_id = session.get('teacher_id') or 'teacher'
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT spr.*, s.status as student_status, s.remaining_seconds, s.running_since
                 FROM student_pause_requests spr
                 JOIN students s ON s.student_id = spr.student_id
                 WHERE spr.id=?""", (req_id,))
    req_row = c.fetchone()
    if not req_row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Request not found'}), 404
    student_id = req_row['student_id']
    if action == 'approve':
        rem_sec = get_authoritative_remaining_seconds(req_row)
        c.execute("""UPDATE students
                     SET pause_status='paused',
                         remaining_seconds=?,
                         running_since=NULL
                     WHERE student_id=?""", (rem_sec, student_id))
        c.execute("""UPDATE student_pause_requests
                     SET status='approved', reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP
                     WHERE id=?""", (str(teacher_id), req_id))
        log_attempt_event(conn, student_id, 'pause_approved', actor='teacher', actor_id=str(teacher_id),
                          remaining_seconds=rem_sec, details=f"Pause approved by Teacher. Frozen at {rem_sec}s.")
    else:
        c.execute("""UPDATE students SET pause_status='none' WHERE student_id=?""", (student_id,))
        c.execute("""UPDATE student_pause_requests
                     SET status='rejected', reviewed_by=?, reviewed_at=CURRENT_TIMESTAMP
                     WHERE id=?""", (str(teacher_id), req_id))
        log_attempt_event(conn, student_id, 'pause_rejected', actor='teacher', actor_id=str(teacher_id),
                          details="Pause rejected by Teacher.")
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'action': action})



@app.route('/admin/student_pause/<student_id>/resume', methods=['POST'])


@admin_required


def admin_resume_student_pause(student_id):
    """Admin resumes a student whose test was paused."""
    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    c.execute("""UPDATE students
                 SET pause_status='none',
                     running_since=?
                 WHERE student_id=?""", (now_str, student_id))
    c.execute("""UPDATE student_pause_requests
                 SET status='ended'
                 WHERE student_id=? AND status='approved'""", (student_id,))
    conn.commit()
    rem = student['remaining_seconds']
    log_attempt_event(conn, student_id, 'pause_ended', actor='admin',
                      remaining_seconds=rem, details="Proctor resumed exam.")
    conn.close()
    return jsonify({'status': 'success', 'message': 'Student test resumed'})



@app.route('/teacher/student_pause/<student_id>/resume', methods=['POST'])


@teacher_required


def teacher_resume_student_pause(student_id):
    """Teacher resumes a student whose test was paused."""
    teacher_id = session.get('teacher_id') or 'teacher'
    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    c.execute("""UPDATE students
                 SET pause_status='none',
                     running_since=?
                 WHERE student_id=?""", (now_str, student_id))
    c.execute("""UPDATE student_pause_requests
                 SET status='ended'
                 WHERE student_id=? AND status='approved'""", (student_id,))
    conn.commit()
    rem = student['remaining_seconds']
    log_attempt_event(conn, student_id, 'pause_ended', actor='teacher', actor_id=str(teacher_id),
                      remaining_seconds=rem, details="Teacher resumed exam.")
    conn.close()
    return jsonify({'status': 'success', 'message': 'Student test resumed'})



@app.route('/api/student/<student_id>/attempt_history', methods=['GET'])


def api_student_attempt_history(student_id):
    """Returns attempt history, event log, and archives for a student."""
    conn = get_db()
    data = get_student_attempt_history(conn, student_id)
    conn.close()
    return jsonify(data)

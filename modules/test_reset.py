"""
Test Reset Module — allows Admin (and Teachers for their own classes) to erase
the results of selected students for a specific test+section so they can retake
it fresh, without needing a reattempt request.

Routes:
  GET  /admin/test_reset                 — Admin wizard
  GET  /teacher/test_reset               — Teacher wizard (own assignments only)
  POST /api/test_reset/students          — AJAX: load student list for a test+section
  GET  /api/schedule_clash_check         — AJAX: check schedule clashes for a window
  POST /admin/test_reset/execute         — Execute reset (admin)
  POST /teacher/test_reset/execute       — Execute reset (teacher)
  GET  /admin/test_reset_log             — Admin-only: view reset history & archives
  GET  /api/admin/test_reset_log/data    — JSON data for reset log
  GET  /api/admin/test_reset_log/<id>/students — JSON student list for a reset
  GET  /api/admin/test_reset_log/archives — JSON archived attempts list
"""

import datetime
import json
import os
import shutil

from flask import jsonify, render_template, request, session
from core.auth import admin_required, teacher_required
import core.database as core_db
from core.database import get_db, log_audit_event
from core.extensions import app

# Central configurable buffer (minutes) applied around [start, end) in clash detection
CLASH_BUFFER_MINUTES = 0


# ─────────────────────────────────────────────────────────────────────────────
# Helper: teacher ownership check
# ─────────────────────────────────────────────────────────────────────────────

def _teacher_owns_section(teacher_id, class_, section, subject):
    """
    Returns True if the teacher has an assignment for (class, section, subject).
    Section match: exact match (case-insensitive) OR assignment.section=''.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT id FROM teacher_assignments
        WHERE teacher_id=?
          AND class=?
          AND LOWER(subject)=LOWER(?)
          AND (UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) OR section='' OR section IS NULL)
    """, (teacher_id, class_, subject, section))
    row = c.fetchone()
    conn.close()
    return row is not None


# ─────────────────────────────────────────────────────────────────────────────
# Core: find_schedule_clashes (school-wide, reusable)
# ─────────────────────────────────────────────────────────────────────────────

def find_schedule_clashes(start_dt, end_dt,
                          ignore_test_no=None,
                          ignore_class=None,
                          ignore_section=None,
                          buffer_minutes=None,
                          conn=None):
    """
    Returns a list of dicts describing every other scheduled_tests row or
    non-ended exam_sessions row whose window overlaps [start_dt, end_dt)
    (optionally padded by CLASH_BUFFER_MINUTES).

    Ignores only the scheduled_tests row matching
    (ignore_test_no, ignore_class, ignore_section) — the window being replaced.
    """
    buf = CLASH_BUFFER_MINUTES if buffer_minutes is None else int(buffer_minutes or 0)
    eff_start = start_dt - datetime.timedelta(minutes=buf)
    eff_end = end_dt + datetime.timedelta(minutes=buf)
    start_str = eff_start.strftime('%Y-%m-%d %H:%M:%S')
    end_str = eff_end.strftime('%Y-%m-%d %H:%M:%S')

    clashes = []
    own_conn = conn is None
    if own_conn:
        conn = get_db()
    c = conn.cursor()

    # 1. scheduled_tests rows that overlap (any class, section, board, teacher)
    c.execute("""
        SELECT id, test_no, class, section, subject, board, start_time, end_time, created_by, status
        FROM scheduled_tests
        WHERE status NOT IN ('cancelled', 'expired')
          AND start_time < ?
          AND end_time   > ?
    """, (end_str, start_str))
    for row in c.fetchall():
        # Ignore only the specific test+section window being replaced
        if (ignore_test_no is not None
                and str(row['test_no'] or '').strip().lower() == str(ignore_test_no).strip().lower()
                and str(row['class'] or '').strip().lower() == str(ignore_class or '').strip().lower()
                and str(row['section'] or '').strip().upper() == str(ignore_section or '').strip().upper()):
            continue
        clashes.append({
            'type': 'scheduled',
            'test_no': row['test_no'],
            'class': row['class'],
            'section': row['section'] or '',
            'subject': row['subject'],
            'board': row['board'] or '',
            'teacher': row['created_by'] or 'admin',
            'window_start': row['start_time'],
            'window_end': row['end_time'],
        })

    # 2. exam_sessions that are still non-ended (running/paused/waiting) and overlap
    c.execute("""
        SELECT es.id, es.class, es.section, es.subject, es.test_no,
               es.started_by_name, es.start_time, es.end_time, es.status,
               es.allotted_duration, es.total_paused_secs, es.lab_label
        FROM exam_sessions es
        WHERE es.status NOT IN ('ended')
          AND es.start_time < ?
    """, (end_str,))
    now_dt = datetime.datetime.now()
    for row in c.fetchall():
        es_start = None
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M'):
            try:
                es_start = datetime.datetime.strptime(str(row['start_time'])[:19], fmt)
                break
            except ValueError:
                pass
        if es_start is None:
            continue

        es_end = None
        if row['end_time']:
            for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M'):
                try:
                    es_end = datetime.datetime.strptime(str(row['end_time'])[:19], fmt)
                    break
                except ValueError:
                    pass
        if es_end is None:
            dur_mins = int(row['allotted_duration'] or 60)
            paused_secs = int(row['total_paused_secs'] or 0)
            base_dt = max(es_start, now_dt) if row['status'] == 'paused' else es_start
            es_end = base_dt + datetime.timedelta(minutes=dur_mins, seconds=paused_secs)

        if es_start < eff_end and es_end > eff_start:
            clashes.append({
                'type': 'exam_session',
                'test_no': row['test_no'] or '',
                'class': row['class'],
                'section': row['section'] or '',
                'subject': row['subject'],
                'board': '',
                'teacher': row['started_by_name'] or '',
                'lab': row['lab_label'] or '',
                'window_start': row['start_time'],
                'window_end': row['end_time'] or es_end.strftime('%Y-%m-%d %H:%M:%S') + ' (running)',
                'session_id': row['id'],
                'session_status': row['status'],
            })

    if own_conn:
        conn.close()
    return clashes


# ─────────────────────────────────────────────────────────────────────────────
# Internal Helpers (transactional — never commit mid-transaction)
# ─────────────────────────────────────────────────────────────────────────────

def _log_event_tx(conn, student_id, attempt_no, test_paper_id, class_, subject, test_no,
                  event_type, actor='system', actor_id=None, remaining_seconds=None, details=None):
    c = conn.cursor()
    c.execute("""
        INSERT INTO attempt_events
            (student_id, attempt_number, test_paper_id, class, subject, test_no,
             event_type, actor, actor_id, remaining_seconds, details)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (student_id, attempt_no, test_paper_id, class_, subject, test_no,
          event_type, actor, str(actor_id) if actor_id is not None else None,
          remaining_seconds, details))


def _archive_student_attempt_tx(conn, st_row, test_no, subject, class_, section,
                                test_paper_id, superseded_by, archived_by, arc_cols):
    """
    Archives a student's existing attempt for (subject, test_no) into attempt_archives
    strictly inside the caller's transaction (no conn.commit()).
    Returns attempt_archives.id if an archive row was written, else None.
    """
    c = conn.cursor()
    sid = st_row['student_id']
    st_subj = (st_row.get('subject') or '').strip()
    st_tno = (st_row.get('test_no') or '').strip()
    st_status = st_row.get('status') or 'Not Started'
    same_live_test = (
        st_subj.lower() == subject.strip().lower()
        and (st_tno == test_no or st_tno == '')
    )

    # Fetch result for THIS specific test
    c.execute("""
        SELECT * FROM results
        WHERE student_id=? AND LOWER(subject)=LOWER(?) AND (chapter=? OR chapter='' OR chapter IS NULL)
        ORDER BY id DESC LIMIT 1
    """, (sid, subject, test_no))
    res = c.fetchone()
    res = dict(res) if res else {}

    resp_rows = []
    shuf_rows = []
    if same_live_test:
        c.execute("SELECT * FROM responses WHERE student_id=?", (sid,))
        resp_rows = [dict(r) for r in c.fetchall()]
        c.execute("SELECT * FROM shuffled_questions WHERE student_id=?", (sid,))
        shuf_rows = [dict(r) for r in c.fetchall()]

    # Only archive if there was actually an attempt (result, responses, or active/submitted status on this test)
    has_attempt = bool(res) or bool(resp_rows) or (same_live_test and st_status in ('In Progress', 'Submitted'))
    if not has_attempt:
        return None

    att_num = st_row.get('current_attempt_number') or 1
    score = res.get('score', 0.0)
    total_q = res.get('total_questions') or res.get('total') or len(resp_rows)
    pct = res.get('percentage', 0.0)
    sub_reason = st_row.get('submission_reason') or 'test_reset'

    now_utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None).strftime('%Y-%m-%d %H:%M:%S')
    data = {
        'student_id': sid,
        'attempt_number': att_num,
        'class': class_,
        'section': section or st_row.get('section') or '',
        'subject': subject,
        'test_no': test_no,
        'test_paper_id': test_paper_id,
        'responses_json': json.dumps(resp_rows),
        'shuffled_questions_json': json.dumps(shuf_rows),
        'results_json': json.dumps(res),
        'score': score,
        'score_achieved': score,
        'total_questions': total_q,
        'answered_count': len([r for r in resp_rows if r.get('selected_option')]),
        'percentage': pct,
        'submission_reason': sub_reason,
        'archive_reason': 'test_reset',
        'superseded_by_attempt': superseded_by,
        'archived_by': archived_by,
        'exam_started_at': st_row.get('exam_started_at'),
        'submitted_at': res.get('test_date') or now_utc,
    }

    insert_cols = [k for k in data.keys() if k in arc_cols]
    insert_vals = [data[k] for k in insert_cols]
    placeholders = ', '.join(['?'] * len(insert_cols))
    cols_str = ', '.join(insert_cols)

    c.execute(f"INSERT INTO attempt_archives ({cols_str}) VALUES ({placeholders})", tuple(insert_vals))
    arc_id = c.lastrowid

    _log_event_tx(
        conn, sid, att_num, test_paper_id, class_, subject, test_no,
        'attempt_archived', actor='admin' if archived_by == 'Admin' else 'teacher',
        actor_id=archived_by,
        details=f"Attempt #{att_num} archived by Test Reset. Superseded by #{superseded_by}."
    )
    return arc_id


# ─────────────────────────────────────────────────────────────────────────────
# Core: execute_test_reset  (single atomic database transaction)
# ─────────────────────────────────────────────────────────────────────────────

def execute_test_reset(reset_data):
    """
    Atomically executes a test reset for selected students.

    Returns:
        (success: bool, message: str, summary: dict)
    """
    test_no = str(reset_data['test_no']).strip()
    class_ = str(reset_data['class_']).strip()
    section = str(reset_data['section']).strip()
    subject = str(reset_data['subject']).strip()
    board = str(reset_data.get('board', '')).strip()
    student_ids = list(dict.fromkeys([str(s).strip() for s in reset_data['student_ids'] if str(s).strip()]))
    force_end = bool(reset_data.get('force_end', False))
    force_msg = (reset_data.get('force_end_message') or 'Exam ended by administrator. Test has been reset for a fresh attempt.').strip()
    new_start = reset_data['new_window_start']
    new_end = reset_data['new_window_end']
    mode = reset_data.get('mode', 'archive')
    override = bool(reset_data.get('override_used', False))
    override_by = reset_data.get('override_by', '')
    reason = reset_data.get('reason', '')
    performer_id = str(reset_data.get('performer_id', 'admin'))
    performer_role = reset_data.get('performer_role', 'admin')
    performer_name = reset_data.get('performer_name', 'Admin')
    idempotency_token = str(reset_data.get('idempotency_token') or '').strip()
    expected_states = reset_data.get('expected_states') or {}
    remote_addr = reset_data.get('remote_addr', '')

    new_start_str = new_start.strftime('%Y-%m-%d %H:%M:%S')
    new_end_str = new_end.strftime('%Y-%m-%d %H:%M:%S')
    sched_date = new_start.strftime('%Y-%m-%d')

    db_backup_path = ''

    # ── Pre-transaction: DB backup for permanent_delete ──────────────────────
    if mode == 'permanent_delete':
        db_file = core_db.DB_PATH
        backup_dir = os.path.join(os.path.dirname(db_file), 'backups')
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        db_backup_path = os.path.join(backup_dir, f'pre_reset_{ts}.db')
        try:
            shutil.copy2(db_file, db_backup_path)
            app.logger.info(f"[TestReset] DB backed up to {db_backup_path}")
        except Exception as e:
            app.logger.error(f"[TestReset] DB backup failed: {e}")
            return False, f'Database backup failed: {e}', {}

    conn = get_db()
    c = conn.cursor()

    try:
        # Begin explicit IMMEDIATE transaction to prevent concurrent clash races
        c.execute("BEGIN IMMEDIATE")

        # ── -1. Idempotency token check ──────────────────────────────────────
        if idempotency_token:
            c.execute("SELECT id, selected_count, force_ended_count, mode, new_window_start, new_window_end, db_backup_path FROM test_resets WHERE idempotency_token=?", (idempotency_token,))
            prev_row = c.fetchone()
            if prev_row:
                conn.rollback()
                conn.close()
                return True, 'Test reset already completed (duplicate submission ignored).', {
                    'reset_id': prev_row['id'],
                    'archived_count': prev_row['selected_count'],
                    'force_ended': prev_row['force_ended_count'],
                    'new_window': f"{prev_row['new_window_start']} -> {prev_row['new_window_end']}",
                    'mode': prev_row['mode'],
                    'db_backup_path': prev_row['db_backup_path'] or '',
                    'idempotent_replay': True,
                }

        # ── 0. Re-read student rows and validate states ──────────────────────
        placeholders = ','.join('?' * len(student_ids))
        c.execute(f"""
            SELECT student_id, name, class, section, subject, test_no, status,
                   current_attempt_number, exam_started_at, submission_reason
            FROM students
            WHERE student_id IN ({placeholders})
        """, student_ids)
        live_students = {r['student_id']: dict(r) for r in c.fetchall()}

        # Validate expected states from the review step if supplied
        if expected_states:
            changed = []
            for sid in student_ids:
                if sid in expected_states and sid in live_students:
                    live_st = live_students[sid].get('status') or 'Not Started'
                    exp_st = expected_states[sid]
                    if live_st != exp_st:
                        changed.append(f"{live_students[sid].get('name') or sid} ({exp_st} -> {live_st})")
            if changed:
                conn.rollback()
                conn.close()
                return False, (
                    'Student attempt state changed since review step: '
                    + ', '.join(changed[:5])
                    + '. Please go back and reload the student list.'
                ), {'state_changed': changed}

        in_progress_ids = [
            sid for sid in student_ids
            if live_students.get(sid, {}).get('status') == 'In Progress'
        ]

        # ── 1. Lookup existing test_paper & schedule duration ────────────────
        c.execute("""
            SELECT id FROM test_papers
            WHERE class=? AND LOWER(subject)=LOWER(?) AND test_no=?
              AND (UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) OR section='' OR section IS NULL)
            ORDER BY id DESC LIMIT 1
        """, (class_, subject, test_no, section))
        tp_row = c.fetchone()
        test_paper_id = tp_row['id'] if tp_row else None

        c.execute("""
            SELECT id, duration_minutes FROM scheduled_tests
            WHERE class=? AND UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?))
              AND LOWER(subject)=LOWER(?) AND test_no=? AND status != 'cancelled'
            ORDER BY id DESC LIMIT 1
        """, (class_, section, subject, test_no))
        existing_sched = c.fetchone()
        window_minutes = int((new_end - new_start).total_seconds() // 60)
        if existing_sched and existing_sched['duration_minutes']:
            required_duration = int(existing_sched['duration_minutes'])
            if window_minutes < required_duration:
                conn.rollback()
                conn.close()
                return False, (
                    f'New window ({window_minutes} min) must be at least as long as the test duration ({required_duration} min).'
                ), {'required_duration': required_duration}
        else:
            required_duration = max(1, window_minutes)

        # ── 2. Re-run clash check inside the IMMEDIATE transaction ───────────
        clashes = find_schedule_clashes(
            new_start, new_end,
            ignore_test_no=test_no,
            ignore_class=class_,
            ignore_section=section,
            conn=conn,
        )
        if clashes and not override:
            conn.rollback()
            conn.close()
            return False, 'Schedule clash detected with another scheduled paper or active session.', {'clashes': clashes}

        # ── 3. Force-end in-progress students ────────────────────────────────
        force_ended_ids = []
        if in_progress_ids:
            if not force_end:
                conn.rollback()
                conn.close()
                return False, 'Some selected students are still in progress. Enable force-end to continue.', {
                    'in_progress': in_progress_ids
                }
            for sid in in_progress_ids:
                st_curr = live_students[sid]
                att_curr = st_curr.get('current_attempt_number') or 1
                c.execute(
                    "UPDATE students SET status='Submitted', submission_reason='force_ended_by_reset' WHERE student_id=?",
                    (sid,)
                )
                st_curr['submission_reason'] = 'force_ended_by_reset'
                _log_event_tx(
                    conn, sid, att_curr, test_paper_id, class_, subject, test_no,
                    'force_ended', actor=performer_role, actor_id=performer_id,
                    details=f'Force-ended by Test Reset. {force_msg}'
                )
                force_ended_ids.append(sid)

        # ── 4. Archive / clear each ticked student's attempt ─────────────────
        c.execute("PRAGMA table_info(attempt_archives)")
        arc_cols = set(r[1] for r in c.fetchall())

        archive_ids = {}
        archived_count = 0

        for sid in student_ids:
            st_row = live_students.get(sid)
            if not st_row:
                continue

            old_att = st_row.get('current_attempt_number') or 1
            new_att = old_att + 1

            if mode == 'archive':
                arc_id = _archive_student_attempt_tx(
                    conn, st_row, test_no, subject, class_, section,
                    test_paper_id, new_att, performer_name, arc_cols
                )
                if arc_id:
                    archive_ids[sid] = arc_id
                    archived_count += 1

            # Delete live attempt rows for this student
            st_subj = (st_row.get('subject') or '').strip()
            st_tno = (st_row.get('test_no') or '').strip()
            same_live_test = (
                st_subj.lower() == subject.lower()
                and (st_tno == test_no or st_tno == '')
            )
            if same_live_test or st_row.get('status') != 'In Progress':
                c.execute("DELETE FROM responses WHERE student_id=?", (sid,))
                c.execute("DELETE FROM shuffled_questions WHERE student_id=?", (sid,))
            if test_paper_id:
                c.execute(
                    "DELETE FROM student_section_progress WHERE student_id=? AND test_paper_id=?",
                    (sid, test_paper_id)
                )
            c.execute(
                "DELETE FROM results WHERE student_id=? AND LOWER(subject)=LOWER(?) AND (chapter=? OR chapter='' OR chapter IS NULL)",
                (sid, subject, test_no)
            )
            # Clear coding submissions if Coding Test
            c.execute("""
                DELETE FROM coding_submissions
                WHERE student_id=? AND question_id IN (
                    SELECT id FROM coding_questions
                    WHERE class=? AND LOWER(subject)=LOWER(?) AND test_no=?
                )
            """, (sid, class_, subject, test_no))

            # Reset student row to fresh state
            c.execute("""
                UPDATE students
                SET status='Not Started',
                    exam_started_at=NULL,
                    remaining_seconds=NULL,
                    running_since=NULL,
                    last_heartbeat_at=NULL,
                    session_token=NULL,
                    submission_reason=NULL,
                    pause_status='none',
                    disconnect_count=0,
                    total_disconnect_seconds=0,
                    current_attempt_number=?,
                    marked_for_review_json='[]',
                    current_question_index=0,
                    last_saved_seq=0,
                    subject=?,
                    test_no=?
                WHERE student_id=?
            """, (new_att, subject, test_no, sid))

        # ── 5. Upsert scheduled_tests window ─────────────────────────────────
        now = datetime.datetime.now()
        if now < new_start:
            new_sched_status = 'scheduled'
        elif new_start <= now <= new_end:
            new_sched_status = 'active'
        else:
            new_sched_status = 'expired'

        if existing_sched:
            c.execute("""
                UPDATE scheduled_tests
                SET scheduled_date=?, start_time=?, end_time=?,
                    duration_minutes=?, status=?, created_by=?, board=?
                WHERE id=?
            """, (sched_date, new_start_str, new_end_str,
                  required_duration, new_sched_status,
                  performer_id, board, existing_sched['id']))
        else:
            c.execute("""
                INSERT INTO scheduled_tests
                    (class, section, subject, test_no, scheduled_date,
                     start_time, end_time, duration_minutes, status, created_by, board)
                VALUES (?,?,?,?,?, ?,?,?,?,?,?)
            """, (class_, section, subject, test_no, sched_date,
                  new_start_str, new_end_str, required_duration,
                  new_sched_status, performer_id, board))

        # ── 6. Close pending reattempt_requests for ticked students ──────────
        closed_requests_count = 0
        for sid in student_ids:
            c.execute("""
                UPDATE reattempt_requests
                SET status='superseded',
                    admin_note='Superseded by test reset',
                    reviewed_at=CURRENT_TIMESTAMP
                WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)
                  AND status='pending'
            """, (sid, class_, subject))
            closed_requests_count += c.rowcount or 0

        # ── 7. Write test_resets row ─────────────────────────────────────────
        c.execute("""
            INSERT INTO test_resets
                (test_no, class, section, subject, board,
                 performed_by, performer_id, performer_role,
                 selected_count, force_ended_count, mode,
                 new_window_start, new_window_end,
                 override_used, override_by, reason, db_backup_path, idempotency_token)
            VALUES (?,?,?,?,?, ?,?,?,?,?,?, ?,?, ?,?,?,?,?)
        """, (test_no, class_, section, subject, board,
              performer_name, performer_id, performer_role,
              len(student_ids), len(force_ended_ids), mode,
              new_start_str, new_end_str,
              1 if override else 0, override_by, reason, db_backup_path, idempotency_token))
        reset_id = c.lastrowid

        # ── 8. Write test_reset_students + link attempt_archives.reset_id ────
        for sid in student_ids:
            st_row = live_students.get(sid, {})
            arc_id = archive_ids.get(sid)
            was_ip = 1 if sid in in_progress_ids else 0
            c.execute("""
                INSERT INTO test_reset_students
                    (reset_id, student_id, student_name, archive_id, was_in_progress, force_end_message, notice_seen)
                VALUES (?,?,?,?,?,?,0)
            """, (reset_id, sid, st_row.get('name', ''), arc_id, was_ip, force_msg if was_ip else ''))
            if arc_id:
                c.execute(
                    "UPDATE attempt_archives SET reset_id=? WHERE id=?",
                    (reset_id, arc_id)
                )

        # ── 9. Supersede prior grants & insert new test_attempt_grants ───────
        for sid in student_ids:
            st_row = live_students.get(sid, {})
            new_att = (st_row.get('current_attempt_number') or 1) + 1
            c.execute("""
                UPDATE test_attempt_grants
                SET is_active=0
                WHERE student_id=? AND class=? AND UPPER(TRIM(section))=UPPER(TRIM(?))
                  AND LOWER(subject)=LOWER(?) AND test_no=? AND is_active=1
            """, (sid, class_, section, subject, test_no))
            c.execute("""
                INSERT INTO test_attempt_grants
                    (student_id, class, section, subject, test_no,
                     reset_id, window_start, window_end, attempt_no, is_active)
                VALUES (?,?,?,?,?, ?,?,?,?,1)
            """, (sid, class_, section, subject, test_no,
                  reset_id, new_start_str, new_end_str, new_att))

        # ── 10. Permanent-delete: wipe archived attempts linked to this reset ─
        if mode == 'permanent_delete':
            c.execute(
                "DELETE FROM attempt_archives WHERE reset_id=?",
                (reset_id,)
            )

        # ── 11. Audit log inside transaction ─────────────────────────────────
        c.execute("""
            INSERT INTO audit_logs (user_type, user_id, action, target_table, target_id, ip_address)
            VALUES (?,?,?,?,?,?)
        """, (performer_role, performer_id, 'TEST_RESET_EXECUTE', 'test_resets', str(reset_id), remote_addr))

        conn.commit()
        conn.close()

        return True, 'Test reset completed successfully.', {
            'reset_id': reset_id,
            'selected_count': len(student_ids),
            'archived_count': archived_count,
            'force_ended': len(force_ended_ids),
            'closed_requests': closed_requests_count,
            'new_window': f"{new_start_str} -> {new_end_str}",
            'mode': mode,
            'db_backup_path': db_backup_path,
        }

    except Exception as e:
        try:
            conn.rollback()
            conn.close()
        except Exception:
            pass
        app.logger.error(f"[TestReset] execute_test_reset failed: {e}", exc_info=True)
        return False, f'Reset failed: {e}', {}


# ─────────────────────────────────────────────────────────────────────────────
# API: Schedule clash check (reusable by normal scheduling too)
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/api/schedule_clash_check', methods=['GET'])
def api_schedule_clash_check():
    """
    GET /api/schedule_clash_check?start=YYYY-MM-DD HH:MM:SS&end=...
                                  &ignore_test_no=...&ignore_class=...&ignore_section=...
    Returns JSON: { clashes: [...], count: N }
    """
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    start_raw = request.args.get('start', '').strip()
    end_raw = request.args.get('end', '').strip()
    ign_test = request.args.get('ignore_test_no', '').strip() or None
    ign_class = request.args.get('ignore_class', '').strip() or None
    ign_sec = request.args.get('ignore_section', '').strip() or None

    start_dt = None
    end_dt = None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M'):
        try:
            start_dt = datetime.datetime.strptime(start_raw, fmt)
            end_dt = datetime.datetime.strptime(end_raw, fmt)
            break
        except ValueError:
            start_dt = None
            end_dt = None

    if not start_dt or not end_dt:
        return jsonify({'clashes': [], 'count': 0, 'parse_error': True})

    if end_dt <= start_dt:
        return jsonify({'clashes': [], 'count': 0, 'invalid_window': True})

    clashes = find_schedule_clashes(start_dt, end_dt, ign_test, ign_class, ign_sec)
    return jsonify({'clashes': clashes, 'count': len(clashes)})


# ─────────────────────────────────────────────────────────────────────────────
# API: Load student list for a test+section
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/api/test_reset/students', methods=['POST'])
def api_test_reset_students():
    """
    POST JSON: { class_, section, subject, test_no }
    Returns list of students with their current status for the reset wizard.
    """
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    class_ = (data.get('class_') or data.get('class') or '').strip()
    section = (data.get('section') or '').strip()
    subject = (data.get('subject') or '').strip()
    test_no = (data.get('test_no') or '').strip()

    if not all([class_, section, subject, test_no]):
        return jsonify({'status': 'error', 'message': 'class, section, subject, test_no required'}), 400

    # Teacher auth: must own this section
    if session.get('teacher_logged_in') and not session.get('admin_logged_in'):
        teacher_id = session.get('teacher_id')
        if not _teacher_owns_section(teacher_id, class_, section, subject):
            return jsonify({'status': 'error', 'message': 'Access denied: not your assignment'}), 403

    conn = get_db()
    c = conn.cursor()

    # Get all students in this class+section
    c.execute("""
        SELECT student_id, name, section, status,
               COALESCE(NULLIF(admission_no,''), student_id) as admission_no
        FROM students
        WHERE class=?
          AND UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?))
        ORDER BY name
    """, (class_, section))
    students = [dict(r) for r in c.fetchall()]

    # Check which students have a result for this test
    result_sids = set()
    if students:
        sids = [s['student_id'] for s in students]
        c.execute(
            "SELECT DISTINCT student_id FROM results WHERE student_id IN ({}) AND LOWER(subject)=LOWER(?) AND (chapter=? OR chapter='' OR chapter IS NULL)".format(
                ','.join('?' * len(sids))
            ), sids + [subject, test_no]
        )
        result_sids = {r['student_id'] for r in c.fetchall()}

    # Get test duration from scheduled_tests if present
    c.execute("""
        SELECT duration_minutes FROM scheduled_tests
        WHERE class=? AND UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?))
          AND LOWER(subject)=LOWER(?) AND test_no=? AND status != 'cancelled'
        ORDER BY id DESC LIMIT 1
    """, (class_, section, subject, test_no))
    sch_dur_row = c.fetchone()
    test_duration = int(sch_dur_row['duration_minutes']) if (sch_dur_row and sch_dur_row['duration_minutes']) else 0

    conn.close()

    out = []
    for s in students:
        sid = s['student_id']
        st = s['status'] or 'Not Started'
        has_result = sid in result_sids
        if st == 'In Progress':
            chip = 'in_progress'
        elif st == 'Submitted' and has_result:
            chip = 'submitted'
        elif st == 'Submitted' and not has_result:
            chip = 'submitted_no_result'
        else:
            chip = 'not_started'
        out.append({
            'student_id': sid,
            'admission_no': s['admission_no'],
            'name': s['name'] or '(no name)',
            'status': st,
            'chip': chip,
            'has_result': has_result,
        })

    return jsonify({
        'status': 'success',
        'students': out,
        'count': len(out),
        'duration_minutes': test_duration,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Wizard: Admin
# ─────────────────────────────────────────────────────────────────────────────

def _gather_tests_for_wizard(c, assignments=None):
    """Collect scheduled tests + active test_papers for the Step 1 selector."""
    items = []
    seen = set()
    c.execute("PRAGMA table_info(test_papers)")
    tp_cols = {r[1] for r in c.fetchall()}
    tp_not_deleted = "AND COALESCE(status, 'active') != 'deleted'" if 'status' in tp_cols else ""

    if assignments is None:
        c.execute("""
            SELECT class, section, subject, test_no, board, status,
                   start_time, end_time, duration_minutes
            FROM scheduled_tests
            WHERE status != 'cancelled'
            ORDER BY class, section, subject, test_no
        """)
        rows = [dict(r) for r in c.fetchall()]
        for r in rows:
            key = (r['class'], (r['section'] or '').upper(), r['subject'].lower(), r['test_no'])
            if key not in seen:
                seen.add(key)
                items.append(r)

        c.execute(f"""
            SELECT class, section, subject, test_no, board,
                   CASE WHEN is_active=1 THEN 'active' ELSE 'inactive' END as status,
                   '' as start_time, '' as end_time, 0 as duration_minutes
            FROM test_papers
            WHERE test_no IS NOT NULL AND TRIM(test_no)!='' {tp_not_deleted}
            ORDER BY class, section, subject, test_no
        """)
        for r in [dict(x) for x in c.fetchall()]:
            key = (r['class'], (r['section'] or '').upper(), r['subject'].lower(), r['test_no'])
            if key not in seen:
                seen.add(key)
                items.append(r)
    else:
        for asgn in assignments:
            c.execute("""
                SELECT class, section, subject, test_no, board, status,
                       start_time, end_time, duration_minutes
                FROM scheduled_tests
                WHERE class=?
                  AND (UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) OR section='' OR section IS NULL)
                  AND LOWER(subject)=LOWER(?)
                  AND status != 'cancelled'
                ORDER BY test_no
            """, (asgn['class'], asgn['section'] or '', asgn['subject']))
            for r in [dict(x) for x in c.fetchall()]:
                sec_val = r['section'] or asgn['section'] or ''
                key = (r['class'], sec_val.upper(), r['subject'].lower(), r['test_no'])
                if key not in seen:
                    seen.add(key)
                    r['section'] = sec_val
                    items.append(r)

            c.execute(f"""
                SELECT class, section, subject, test_no, board,
                       CASE WHEN is_active=1 THEN 'active' ELSE 'inactive' END as status,
                       '' as start_time, '' as end_time, 0 as duration_minutes
                FROM test_papers
                WHERE class=?
                  AND (UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) OR section='' OR section IS NULL)
                  AND LOWER(subject)=LOWER(?)
                  AND test_no IS NOT NULL AND TRIM(test_no)!='' {tp_not_deleted}
                ORDER BY test_no
            """, (asgn['class'], asgn['section'] or '', asgn['subject']))
            for r in [dict(x) for x in c.fetchall()]:
                sec_val = r['section'] or asgn['section'] or ''
                key = (r['class'], sec_val.upper(), r['subject'].lower(), r['test_no'])
                if key not in seen:
                    seen.add(key)
                    r['section'] = sec_val
                    items.append(r)

    return items


@app.route('/admin/test_reset', methods=['GET'])
@admin_required
def admin_test_reset():
    """Admin Test Reset wizard page."""
    conn = get_db()
    c = conn.cursor()
    scheduled = _gather_tests_for_wizard(c, assignments=None)
    conn.close()
    return render_template(
        'admin_test_reset.html',
        scheduled_tests=scheduled,
        is_admin=True,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Wizard: Teacher
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/teacher/test_reset', methods=['GET'])
@teacher_required
def teacher_test_reset():
    """Teacher Test Reset wizard — only shows their own class+section+subject tests."""
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT ta.class, ta.section, ta.subject
        FROM teacher_assignments ta
        WHERE ta.teacher_id=?
    """, (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    scheduled = _gather_tests_for_wizard(c, assignments=assignments)
    conn.close()
    return render_template(
        'admin_test_reset.html',
        scheduled_tests=scheduled,
        is_admin=False,
        assignments=assignments,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Execute: Admin / Teacher reset
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/admin/test_reset/execute', methods=['POST'])
@admin_required
def admin_test_reset_execute():
    return _handle_reset_execute(role='admin')


@app.route('/teacher/test_reset/execute', methods=['POST'])
@teacher_required
def teacher_test_reset_execute():
    teacher_id = session.get('teacher_id')
    data = request.get_json(silent=True) or {}
    class_ = (data.get('class_') or data.get('class') or '').strip()
    section = (data.get('section') or '').strip()
    subject = (data.get('subject') or '').strip()

    if not _teacher_owns_section(teacher_id, class_, section, subject):
        return jsonify({'status': 'error', 'message': 'Access denied: not your assignment'}), 403

    if data.get('mode') == 'permanent_delete':
        return jsonify({'status': 'error', 'message': 'Only admins can permanently delete attempts.'}), 403
    if data.get('override_clash'):
        return jsonify({'status': 'error', 'message': 'Only admins can override schedule clashes.'}), 403

    return _handle_reset_execute(role='teacher', teacher_id=teacher_id)


def _handle_reset_execute(role='admin', teacher_id=None):
    """
    Parse the JSON reset payload, validate permissions & window rules,
    and invoke execute_test_reset().
    """
    data = request.get_json(silent=True) or {}

    class_ = (data.get('class_') or data.get('class') or '').strip()
    section = (data.get('section') or '').strip()
    subject = (data.get('subject') or '').strip()
    test_no = (data.get('test_no') or '').strip()
    board = (data.get('board') or '').strip()

    student_ids = data.get('student_ids', [])
    force_end = bool(data.get('force_end', False))
    force_msg = (data.get('force_end_message') or '').strip()
    override_clash = bool(data.get('override_clash', False))
    reason = (data.get('reason') or '').strip()
    mode = data.get('mode', 'archive')
    idempotency_token = (data.get('idempotency_token') or '').strip()
    expected_states = data.get('expected_states') or {}

    if mode not in ('archive', 'permanent_delete'):
        return jsonify({'status': 'error', 'message': 'Invalid reset mode.'}), 400
    if mode == 'permanent_delete' and role != 'admin':
        return jsonify({'status': 'error', 'message': 'Only admins can permanently delete attempts.'}), 403
    if override_clash and role != 'admin':
        return jsonify({'status': 'error', 'message': 'Only admins can override schedule clashes.'}), 403

    confirm_token = (data.get('confirm_token') or '').strip()
    if not test_no or confirm_token.upper() != test_no.upper():
        return jsonify({'status': 'error',
                        'message': f'Confirmation failed. Please type the test number "{test_no}" to confirm.'}), 400

    if mode == 'permanent_delete':
        perm_token = (data.get('perm_confirm_token') or '').strip()
        if perm_token.upper() != f'{test_no.upper()} DELETE':
            return jsonify({'status': 'error',
                            'message': f'Permanent delete confirmation failed. Type "{test_no} DELETE" exactly.'}), 400

    if not all([class_, section, subject, test_no]):
        return jsonify({'status': 'error', 'message': 'class, section, subject, test_no are required'}), 400
    if not student_ids:
        return jsonify({'status': 'error', 'message': 'No students selected'}), 400

    start_raw = (data.get('new_window_start') or '').strip()
    end_raw = (data.get('new_window_end') or '').strip()
    new_start = None
    new_end = None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M'):
        try:
            new_start = datetime.datetime.strptime(start_raw, fmt)
            new_end = datetime.datetime.strptime(end_raw, fmt)
            break
        except ValueError:
            pass
    if not new_start or not new_end:
        return jsonify({'status': 'error', 'message': 'Invalid window dates'}), 400
    if new_start <= datetime.datetime.now():
        return jsonify({'status': 'error', 'message': 'New window start time must be in the future.'}), 400
    if new_end <= new_start:
        return jsonify({'status': 'error', 'message': 'End time must be after start time'}), 400

    if role == 'admin':
        performer_id = 'admin'
        performer_name = 'Admin'
        override_by = 'Admin' if override_clash else ''
    else:
        performer_id = str(teacher_id)
        performer_name = session.get('teacher_name', f'Teacher #{teacher_id}')
        override_by = ''

    success, msg, summary = execute_test_reset({
        'test_no': test_no,
        'class_': class_,
        'section': section,
        'subject': subject,
        'board': board,
        'student_ids': student_ids,
        'force_end': force_end,
        'force_end_message': force_msg,
        'new_window_start': new_start,
        'new_window_end': new_end,
        'mode': mode,
        'override_used': override_clash,
        'override_by': override_by,
        'reason': reason,
        'performer_id': performer_id,
        'performer_role': role,
        'performer_name': performer_name,
        'idempotency_token': idempotency_token,
        'expected_states': expected_states,
        'remote_addr': request.remote_addr or '',
    })

    if success:
        return jsonify({'status': 'success', 'message': msg, 'summary': summary})
    return jsonify({'status': 'error', 'message': msg, 'detail': summary}), 400


# ─────────────────────────────────────────────────────────────────────────────
# Reset Log & Archived Attempts (Admin-only)
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/admin/test_reset_log', methods=['GET'])
@admin_required
def admin_test_reset_log():
    """Admin-only view of all past test reset actions and archived attempts."""
    return render_template('admin_reset_log.html')


@app.route('/api/admin/test_reset_log/data', methods=['GET'])
@admin_required
def api_test_reset_log_data():
    """JSON data for the reset log table."""
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT tr.*, COUNT(trs.id) as student_count
        FROM test_resets tr
        LEFT JOIN test_reset_students trs ON trs.reset_id = tr.id
        GROUP BY tr.id
        ORDER BY tr.performed_at DESC, tr.id DESC
        LIMIT 200
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'status': 'success', 'resets': rows})


@app.route('/api/admin/test_reset_log/<int:reset_id>/students', methods=['GET'])
@admin_required
def api_test_reset_log_students(reset_id):
    """JSON: students included in a specific reset."""
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT trs.*, aa.score, aa.total_questions, aa.percentage, aa.submission_reason, aa.archived_at
        FROM test_reset_students trs
        LEFT JOIN attempt_archives aa ON aa.id = trs.archive_id
        WHERE trs.reset_id=?
        ORDER BY trs.student_name
    """, (reset_id,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'status': 'success', 'students': rows})


@app.route('/api/admin/test_reset_log/archives', methods=['GET'])
@admin_required
def api_test_reset_log_archives():
    """Admin-only JSON: archived attempts created by Test Reset (and other archives)."""
    reset_only = request.args.get('reset_only', '0') == '1'
    conn = get_db()
    c = conn.cursor()
    where = "WHERE aa.reset_id IS NOT NULL" if reset_only else ""
    c.execute(f"""
        SELECT aa.id, aa.student_id, COALESCE(s.name, '') as student_name,
               aa.attempt_number, aa.class, aa.section, aa.subject, aa.test_no,
               aa.score, aa.total_questions, aa.percentage, aa.submission_reason,
               aa.archived_by, aa.archived_at, aa.reset_id
        FROM attempt_archives aa
        LEFT JOIN students s ON s.student_id = aa.student_id
        {where}
        ORDER BY aa.archived_at DESC, aa.id DESC
        LIMIT 300
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'status': 'success', 'archives': rows})

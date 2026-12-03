import sqlite3



import datetime



import json



import uuid







def parse_iso_dt(dt_str):



    if not dt_str:



        return None



    try:



        # Normalize timezone-aware or UTC strings



        clean_str = dt_str.replace('Z', '').split('+')[0].strip()



        if '.' in clean_str:



            clean_str = clean_str.split('.')[0]



        return datetime.datetime.strptime(clean_str, '%Y-%m-%d %H:%M:%S')



    except Exception:



        return None







def format_iso_dt(dt=None):



    if dt is None:



        dt = datetime.datetime.utcnow()



    return dt.strftime('%Y-%m-%d %H:%M:%S')







def log_attempt_event(conn, student_id, event_type, actor='system', actor_id=None, remaining_seconds=None, details=None):



    try:



        c = conn.cursor()



        c.execute("""



            INSERT INTO attempt_events (student_id, event_type, actor, actor_id, remaining_seconds, details, created_at)



            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)



        """, (student_id, event_type, actor, actor_id, remaining_seconds, details))



        conn.commit()



    except Exception as e:



        print(f"Error logging attempt event: {e}")







def get_authoritative_remaining_seconds(student, session_data=None):



    """



    Computes exact remaining time on server:



    - If status == 'In Progress' and pause_status == 'none' and session is not paused and running_since is set:



      remaining = stored_remaining_seconds - (now - running_since)



    - If disconnected or paused:



      remaining = stored_remaining_seconds (frozen, never decrements while offline or paused)



    - Never trusts client clocks.



    """



    if student is not None and not isinstance(student, dict):



        student = dict(student)



    if session_data is not None and not isinstance(session_data, dict):



        session_data = dict(session_data)







    now = datetime.datetime.utcnow()







    if not student:



        return 0







    pause_status = student.get('pause_status', 'none')



    if pause_status == 'paused':



        return max(0, int(student.get('remaining_seconds') or 0))







    if session_data and session_data.get('status') == 'paused':



        return max(0, int(student.get('remaining_seconds') or 0))







    status = (student.get('status') or '').strip().lower()



    if status != 'in progress':



        return max(0, int(student.get('remaining_seconds') or 0))







    running_since_str = student.get('running_since')



    if not running_since_str:



        return max(0, int(student.get('remaining_seconds') or 0))







    running_since = parse_iso_dt(running_since_str)



    if not running_since:



        return max(0, int(student.get('remaining_seconds') or 0))







    elapsed = (now - running_since).total_seconds()



    if elapsed < 0:



        elapsed = 0







    stored_rem = int(student.get('remaining_seconds') or 0)



    current_rem = max(0, int(stored_rem - elapsed))



    return current_rem







def sweep_disconnected_students(conn, timeout_seconds=60, disconnect_timeout_seconds=None):

    """

    Detects in-progress students who stopped sending heartbeats > timeout_seconds ago.

    Freezes their clock at the exact time of the last heartbeat (the gap is NOT charged).

    Sets running_since = NULL.

    """

    if disconnect_timeout_seconds is not None:

        timeout_seconds = disconnect_timeout_seconds



    try:

        c = conn.cursor()

        c.execute("""

            SELECT student_id, remaining_seconds, running_since, last_heartbeat_at,

                   disconnect_count, total_disconnect_seconds

            FROM students

            WHERE status = 'In Progress'

              AND pause_status = 'none'

              AND running_since IS NOT NULL

              AND last_heartbeat_at IS NOT NULL

        """)

        rows = c.fetchall()

        now = datetime.datetime.utcnow()

        updated_count = 0



        for row in rows:

            last_hb = parse_iso_dt(row['last_heartbeat_at'])

            gap = (now - last_hb).total_seconds()

            if gap > timeout_seconds:

                # Student is disconnected!

                running_since = parse_iso_dt(row['running_since'])

                effective_elapsed = max(0, (last_hb - running_since).total_seconds()) if running_since else 0

                cur_rem = row['remaining_seconds'] if row['remaining_seconds'] is not None else 3600

                frozen_rem = max(0, int(cur_rem - effective_elapsed))

                disc_count = int(row['disconnect_count'] or 0) + 1



                c.execute("""

                    UPDATE students

                    SET status = 'disconnected',

                        remaining_seconds = ?,

                        running_since = NULL,

                        disconnect_count = ?

                    WHERE student_id = ?

                """, (frozen_rem, disc_count, row['student_id']))



                log_attempt_event(conn, row['student_id'], 'disconnected', actor='system',

                                  remaining_seconds=frozen_rem,

                                  details=f"Heartbeat lost ({int(gap)}s ago). Clock frozen at {frozen_rem}s.")

                updated_count += 1



        if updated_count > 0:

            conn.commit()

        return updated_count

    except Exception as e:

        print(f"[exam_lifecycle.sweep_disconnected_students] Error: {e}")

        return 0



def archive_student_attempt(conn, student_id, superseded_by=None, archived_by='system', submission_reason=None):

    """

    Losslessly archives the current attempt of a student into attempt_archives.

    Saves responses, shuffled_questions, results, and metadata.

    Dynamically matches whatever columns exist in attempt_archives table.

    Never deletes attempt data from existence.

    """

    c = conn.cursor()

    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))

    st = c.fetchone()

    if not st:

        return False

    st = dict(st)



    att_num = st.get('current_attempt_number') or 1

    cls = st.get('class')

    sec = st.get('section')

    subj = st.get('subject')

    tno = st.get('test_no')



    # Collect responses

    c.execute("SELECT * FROM responses WHERE student_id=?", (student_id,))

    resp_rows = [dict(r) for r in c.fetchall()]

    responses_json = json.dumps(resp_rows)



    # Collect shuffled questions

    c.execute("SELECT * FROM shuffled_questions WHERE student_id=?", (student_id,))

    shuf_rows = [dict(r) for r in c.fetchall()]

    shuf_json = json.dumps(shuf_rows)



    # Get results if exists

    c.execute("SELECT * FROM results WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)", (student_id, cls, subj))

    res = c.fetchone()

    res = dict(res) if res else {}

    score = res.get('score', 0.0)

    total_q = res.get('total_questions') or res.get('total') or len(resp_rows)

    pct = res.get('percentage', 0.0)



    sub_reason = submission_reason or st.get('submission_reason') or 'normal'



    # Check available columns in attempt_archives

    c.execute("PRAGMA table_info(attempt_archives)")

    arc_cols = set(r[1] for r in c.fetchall())



    data = {

        'student_id': student_id,

        'attempt_number': att_num,

        'class': cls,

        'section': sec,

        'subject': subj,

        'test_no': tno,

        'responses_json': responses_json,

        'shuffled_questions_json': shuf_json,

        'results_json': json.dumps(res),

        'score': score,

        'score_achieved': score,

        'total_questions': total_q,

        'answered_count': len([r for r in resp_rows if r.get('selected_option')]),

        'percentage': pct,

        'submission_reason': sub_reason,

        'archive_reason': sub_reason,

        'superseded_by_attempt': superseded_by,

        'archived_by': archived_by,

        'exam_started_at': st.get('exam_started_at'),

        'submitted_at': datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')

    }



    insert_cols = [k for k in data.keys() if k in arc_cols]

    insert_vals = [data[k] for k in insert_cols]

    placeholders = ', '.join(['?'] * len(insert_cols))

    cols_str = ', '.join(insert_cols)



    c.execute(f"INSERT INTO attempt_archives ({cols_str}) VALUES ({placeholders})", tuple(insert_vals))

    conn.commit()



    log_attempt_event(conn, student_id, 'attempt_archived', actor=archived_by,

                      details=f"Attempt #{att_num} archived. Superseded by #{superseded_by if superseded_by else 'none'}.")

    return True







def check_disconnect_safeguards(student, max_reconnects=3, max_disconnect_minutes=15):



    """



    Disconnect safeguards (Requirement E):



    - Caps automatic reconnects per attempt (default 3)



    - Caps total offline duration per attempt (default 15 minutes)



    Beyond either cap, re-login requires Teacher/Admin approval.



    """



    if student is not None and not isinstance(student, dict):



        student = dict(student)







    if not student:



        return True, None







    disc_count = int(student.get('disconnect_count') or 0)



    tot_offline_secs = int(student.get('total_disconnect_seconds') or 0)







    if disc_count >= max_reconnects:



        return False, f"Maximum reconnect limit ({max_reconnects}) reached for this attempt. Please ask your Teacher or Administrator to approve resuming your exam."







    if tot_offline_secs >= (max_disconnect_minutes * 60):



        return False, f"Total offline duration exceeded {max_disconnect_minutes} minutes. Please ask your Teacher or Administrator to approve resuming your exam."







    return True, None







def _has_rr_reviewed_by(c):



    """



    Check if 'reviewed_by' column exists in reattempt_requests.



    Attempts dynamic migration if absent, with graceful fallback.



    """



    try:



        c.execute("PRAGMA table_info(reattempt_requests)")



        cols = [r[1] for r in c.fetchall()]



        if 'reviewed_by' not in cols:



            try:



                c.execute("ALTER TABLE reattempt_requests ADD COLUMN reviewed_by TEXT DEFAULT NULL")



                return True



            except Exception:



                return False



        return True



    except Exception:



        return False







def process_reattempt_approval(conn, req_id, action='approve', mode='resume', extra_minutes=0, admin_note=None, approver_name='Admin', reviewer_type=None, reviewer_id=None):



    """



    Atomic execution of reattempt approval or rejection:



    - If action == 'reject': marks request rejected with note.



    - If action == 'approve':



      - Mode 'resume': reopens SAME attempt, keeps responses and questions, restores frozen time + extra_minutes.



      - Mode 'fresh': archives previous attempt to attempt_archives, increments attempt number, clears responses for a fresh start.



    """



    # Support (conn, req_id, mode='resume', ...) legacy or positional calling convention



    if action in ('resume', 'fresh') and mode == 'resume':



        mode = action



        action = 'approve'







    c = conn.cursor()



    c.execute("SELECT * FROM reattempt_requests WHERE id=?", (req_id,))



    req = c.fetchone()



    if not req:



        return False, "Reattempt request not found."



    req = dict(req)







    if req['status'] != 'pending':



        return False, "Reattempt request is already processed."







    student_id = req['student_id']



    class_ = req['class']



    subject = req['subject']







    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))



    student = c.fetchone()



    if not student:



        return False, "Student record not found."



    student = dict(student)







    now_str = datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')



    approver = reviewer_id or approver_name or 'Admin'



    note_text = f"{approver}: {admin_note}".strip() if admin_note else f"{action.capitalize()} by {approver}"







    if action == 'reject':



        if _has_rr_reviewed_by(c):



            c.execute("""



                UPDATE reattempt_requests



                SET status='rejected',



                    reviewed_at=?,



                    admin_note=?,



                    reviewed_by=?



                WHERE id=?



            """, (now_str, note_text, str(approver), req_id))



        else:



            c.execute("""



                UPDATE reattempt_requests



                SET status='rejected',



                    reviewed_at=?,



                    admin_note=?



                WHERE id=?



            """, (now_str, note_text, req_id))



        conn.commit()



        log_attempt_event(conn, student_id, 'reattempt_rejected', actor=str(approver), actor_id=str(approver), details=note_text)



        return True, "Reattempt request rejected."







    # Action is approve



    if mode == 'resume':



        # Reopen SAME attempt: KEEP responses, restore frozen remaining seconds



        frozen_secs = req.get('frozen_remaining_seconds') or student.get('remaining_seconds') or 300



        restored_rem = max(60, int(frozen_secs) + (int(extra_minutes or 0) * 60))







        c.execute("""



            UPDATE students



            SET status='In Progress',



                pause_status='none',



                remaining_seconds=?,



                running_since=NULL,



                session_token=NULL,



                submission_reason=NULL



            WHERE student_id=?



        """, (restored_rem, student_id))







        if _has_rr_reviewed_by(c):



            c.execute("""



                UPDATE reattempt_requests



                SET status='approved',



                    approval_mode='resume',



                    extra_minutes=?,



                    reviewed_at=?,



                    admin_note=?,



                    reviewed_by=?



                WHERE id=?



            """, (int(extra_minutes or 0), now_str, note_text, str(approver), req_id))



        else:



            c.execute("""



                UPDATE reattempt_requests



                SET status='approved',



                    approval_mode='resume',



                    extra_minutes=?,



                    reviewed_at=?,



                    admin_note=?



                WHERE id=?



            """, (int(extra_minutes or 0), now_str, note_text, req_id))







        conn.commit()







        log_attempt_event(conn, student_id, 'reattempt_approved', actor=str(approver),



                          remaining_seconds=restored_rem,



                          details=f"Mode: Resume. Restored {restored_rem}s (+{extra_minutes}m). Responses preserved.")



        return True, "Attempt reopened in Resume mode. Responses and remaining time preserved."







    else:



        # Fresh restart: ARCHIVE old attempt, increment attempt number, erase active responses



        current_att = student.get('current_attempt_number') or 1



        next_att = current_att + 1







        archive_student_attempt(conn, student_id, superseded_by=next_att, archived_by=str(approver), submission_reason=req.get('submission_reason'))







        # Clean responses and results for the fresh attempt



        c.execute("""DELETE FROM responses WHERE student_id=? AND question_id IN (



                     SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)



                  )""", (student_id, class_, subject))



        c.execute("DELETE FROM results WHERE student_id=? AND class=? AND LOWER(subject)=LOWER(?)",



                  (student_id, class_, subject))



        c.execute("""DELETE FROM shuffled_questions WHERE student_id=? AND question_id IN (



                     SELECT id FROM questions WHERE class=? AND LOWER(subject)=LOWER(?)



                  )""", (student_id, class_, subject))







        c.execute("""



            UPDATE students



            SET status='Not Started',



                exam_started_at=NULL,



                current_attempt_number=?,



                remaining_seconds=NULL,



                running_since=NULL,



                session_token=NULL,



                pause_status='none',



                disconnect_count=0,



                total_disconnect_seconds=0,



                submission_reason=NULL,



                marked_for_review_json='[]',



                current_question_index=0,



                last_saved_seq=0



            WHERE student_id=?



        """, (next_att, student_id))







        if _has_rr_reviewed_by(c):



            c.execute("""



                UPDATE reattempt_requests



                SET status='approved',



                    approval_mode='fresh',



                    extra_minutes=?,



                    reviewed_at=?,



                    admin_note=?,



                    reviewed_by=?



                WHERE id=?



            """, (int(extra_minutes or 0), now_str, note_text, str(approver), req_id))



        else:



            c.execute("""



                UPDATE reattempt_requests



                SET status='approved',



                    approval_mode='fresh',



                    extra_minutes=?,



                    reviewed_at=?,



                    admin_note=?



                WHERE id=?



            """, (int(extra_minutes or 0), now_str, note_text, req_id))







        conn.commit()







        log_attempt_event(conn, student_id, 'reattempt_approved', actor=str(approver),



                          details=f"Mode: Fresh Restart (Attempt #{next_att}). Previous attempt data archived.")



        return True, f"Attempt #{next_att} created in Fresh mode. Old attempt data safely archived."







def process_bulk_reattempt(conn, action_or_ids=None, request_ids=None, action=None, mode='fresh', extra_minutes=0, note='', approver_name='Admin', reviewer_type=None, reviewer_id=None):



    """



    Processes multiple reattempt requests atomically.



    Supports either:



      process_bulk_reattempt(conn, action='approve', request_ids=[1, 2], ...)



      process_bulk_reattempt(conn, [1, 2], action='approve', ...)



    """



    if action is not None:



        act = action



        req_ids = action_or_ids if isinstance(action_or_ids, (list, tuple, set)) else request_ids



    elif isinstance(action_or_ids, (list, tuple, set)):



        req_ids = list(action_or_ids)



        act = 'approve'



    elif str(action_or_ids).lower() in ('approve', 'reject'):



        act = str(action_or_ids).lower()



        req_ids = request_ids



    else:



        act = 'approve'



        req_ids = request_ids







    c = conn.cursor()



    if req_ids:



        placeholders = ','.join(['?'] * len(req_ids))



        c.execute(f"SELECT id FROM reattempt_requests WHERE id IN ({placeholders}) AND status='pending'", list(req_ids))



    else:



        c.execute("SELECT id FROM reattempt_requests WHERE status='pending'")



    pending_ids = [r['id'] for r in c.fetchall()]







    if not pending_ids:



        return 0, "No pending requests found to process."







    processed = 0



    skipped = 0



    now_str = datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')



    approver = reviewer_id or approver_name or 'Admin'



    note_text = f"{approver}: {note}".strip() if note else f"Bulk {act} by {approver}"







    for rid in pending_ids:



        if act == 'approve':



            ok, _ = process_reattempt_approval(conn, rid, action='approve', mode=mode, extra_minutes=extra_minutes, admin_note=note, approver_name=approver_name, reviewer_type=reviewer_type, reviewer_id=reviewer_id)



            if ok:



                processed += 1



            else:



                skipped += 1



        else: # reject



            if _has_rr_reviewed_by(c):



                c.execute("""



                    UPDATE reattempt_requests



                    SET status='rejected',



                        reviewed_at=?,



                        admin_note=?,



                        reviewed_by=?



                    WHERE id=? AND status='pending'



                """, (now_str, note_text, str(approver), rid))



            else:



                c.execute("""



                    UPDATE reattempt_requests



                    SET status='rejected',



                        reviewed_at=?,



                        admin_note=?



                    WHERE id=? AND status='pending'



                """, (now_str, note_text, rid))



            processed += 1



            log_attempt_event(conn, 'bulk', 'reattempt_rejected', actor=str(approver), details=f"Req #{rid} rejected in bulk")







    conn.commit()



    msg = f"{processed} request(s) successfully {act}d." + (f" ({skipped} skipped)" if skipped else "")



    return processed, msg







def get_student_attempt_history(conn, student_id):



    """



    Returns complete attempt audit history for a student:



    - Current student state (attempt number, remaining time, disconnects)



    - All lifecycle events from attempt_events



    - All previous archived attempts from attempt_archives



    """



    c = conn.cursor()



    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))



    student = c.fetchone()



    if not student:



        return {'student': None, 'events': [], 'archives': []}



    student = dict(student)







    c.execute("""



        SELECT id, attempt_number, event_type, actor, actor_id, remaining_seconds, details, created_at



        FROM attempt_events



        WHERE student_id = ?



        ORDER BY id ASC



    """, (student_id,))



    events = [dict(r) for r in c.fetchall()]







    c.execute("""
        SELECT *
        FROM attempt_archives
        WHERE student_id = ?
        ORDER BY attempt_number ASC
    """, (student_id,))



    archives = [dict(r) for r in c.fetchall()]







    return {



        'student': {



            'student_id': student.get('student_id'),



            'name': student.get('name'),



            'class': student.get('class'),



            'subject': student.get('subject'),



            'test_no': student.get('test_no'),



            'status': student.get('status'),



            'pause_status': student.get('pause_status', 'none'),



            'remaining_seconds': student.get('remaining_seconds'),



            'current_attempt_number': student.get('current_attempt_number', 1),



            'disconnect_count': student.get('disconnect_count', 0),



            'total_disconnect_seconds': student.get('total_disconnect_seconds', 0),



            'submission_reason': student.get('submission_reason'),



            'current_question_index': student.get('current_question_index', 0),



            'last_heartbeat_at': student.get('last_heartbeat_at')



        },



        'events': events,



        'archives': archives



    }




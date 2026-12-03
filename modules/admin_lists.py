"""
Registry of reusable ListConfig definitions and unified paginated API routes
for all Admin (and shared Teacher) DataTable screens.
"""

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from flask import jsonify, request, session
from core.database import get_db, log_audit_event, update_scheduled_tests_status
from core.extensions import BASE_DIR, app
from core.list_engine import FilterDef, ListConfig, execute_bulk_action, query_list
from exam_lifecycle import get_student_attempt_history, process_bulk_reattempt
from test_register_manager import count_student_attempts_for_test, normalize_class


LISTS: Dict[str, ListConfig] = {}


# ---------------------------------------------------------------------------
# Shared Helpers (Scope, Facets, Filter Builders)
# ---------------------------------------------------------------------------

def _current_actor() -> Dict[str, str]:
    if session.get('admin_logged_in'):
        return {'role': 'admin', 'id': 'admin', 'name': 'Admin'}
    return {
        'role': 'teacher',
        'id': str(session.get('teacher_id') or ''),
        'name': str(session.get('teacher_name') or 'Teacher'),
    }


def _check_list_access(cfg: ListConfig) -> Optional[Tuple[Any, int]]:
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_admin and not is_teacher:
        return jsonify({'status': 'error', 'message': 'Authentication required.'}), 401
    if not is_admin and 'teacher' not in cfg.roles:
        return jsonify({'status': 'error', 'message': 'Admin privilege required.'}), 403
    return None


def _teacher_scope_builder(cls_col: str, subj_col: Optional[str] = None):
    def _scope(conn, session_obj):
        if session_obj.get('admin_logged_in'):
            return '', []
        teacher_id = session_obj.get('teacher_id')
        rows = conn.execute(
            "SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?",
            (teacher_id,),
        ).fetchall()
        if not rows:
            return '', []
        clauses = []
        params: List[Any] = []
        for a in rows:
            cls = str(a['class'] or '').strip()
            clean_cls = cls.replace('th', '').replace('st', '').replace('nd', '').replace('rd', '').strip()
            subj = str(a['subject'] or '').strip()
            if subj_col:
                clauses.append(
                    f"(({cls_col}=? OR {cls_col}=? OR {cls_col} LIKE ?) "
                    f"AND (LOWER(COALESCE({subj_col},''))=LOWER(?) OR {subj_col} LIKE ?))"
                )
                params.extend([cls, clean_cls, f"%{clean_cls}%", subj, f"%{subj}%"])
            else:
                clauses.append(f"({cls_col}=? OR {cls_col}=? OR {cls_col} LIKE ?)")
                params.extend([cls, clean_cls, f"%{clean_cls}%"])
        return " OR ".join(clauses), params
    return _scope


def _natural_sort_key(val: str):
    return [(0, int(p), len(p), p.lower()) if p.isdigit() else (1, 0, 0, p.lower()) for p in re.split(r'(\d+)', str(val or ''))]


def _distinct_values(conn, table: str, col: str, where_extra: str = '') -> List[str]:
    w = f"WHERE {col} IS NOT NULL AND TRIM({col}) != ''"
    if where_extra:
        w += f" AND ({where_extra})"
    rows = conn.execute(f"SELECT DISTINCT TRIM({col}) FROM {table} {w} ORDER BY {col}").fetchall()
    return [r[0] for r in rows]


def _distinct_scoped_values(conn, table: str, col: str, scope_sql: str = '', scope_params: List[Any] = ()) -> List[str]:
    w = f"WHERE {col} IS NOT NULL AND TRIM({col}) != ''"
    params: Tuple[Any, ...] = tuple(scope_params or ())
    if scope_sql:
        w += f" AND ({scope_sql})"
    else:
        params = ()
    rows = conn.execute(f"SELECT DISTINCT TRIM({col}) FROM {table} {w}", params).fetchall()
    return sorted([r[0] for r in rows if r[0]], key=_natural_sort_key)


def _normalize_class_filter(col: str):
    def _fn(val: str) -> Tuple[str, List[Any]]:
        clean = normalize_class(val)
        return f"({col} = ? OR {col} = ?)", [val, clean]
    return _fn


def _qtype_filter(col: str):
    def _fn(val: str) -> Tuple[str, List[Any]]:
        v = val.strip().lower()
        if v == 'mcq':
            return f"LOWER(COALESCE(NULLIF(TRIM({col}),''), 'mcq')) = 'mcq'", []
        if v in ('true_false', 'tf'):
            return f"(LOWER(COALESCE({col},'')) LIKE '%true%' OR LOWER(COALESCE({col},'')) IN ('tf','true_false'))", []
        if v in ('fill_blank', 'fib'):
            return f"(LOWER(COALESCE({col},'')) LIKE '%fill%' OR LOWER(COALESCE({col},'')) LIKE '%blank%' OR LOWER(COALESCE({col},'')) IN ('fib','fill_blank'))", []
        if v in ('one_word', 'ow'):
            return f"(LOWER(COALESCE({col},'')) LIKE '%one%' OR LOWER(COALESCE({col},'')) LIKE '%word%')", []
        return f"LOWER(COALESCE({col},'')) = LOWER(?)", [val]
    return _fn


# ---------------------------------------------------------------------------
# 1. STUDENTS (/admin/students)
# ---------------------------------------------------------------------------

def _students_facets(conn, session_obj):
    return {
        'classes': _distinct_values(conn, 'students', 'class'),
        'sections': _distinct_values(conn, 'students', 'section'),
        'subjects': _distinct_values(conn, 'students', 'subject'),
        'statuses': ['Not Started', 'In Progress', 'Submitted'],
    }


def _students_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT s.*, CASE WHEN scl.student_id IS NOT NULL THEN 1 ELSE 0 END AS class_locked,
                  scl.locked_at AS class_locked_at
           FROM students s
           LEFT JOIN student_class_lock scl ON s.student_id = scl.student_id
           WHERE s.student_id = ?""",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    results = [
        dict(r) for r in conn.execute(
            """SELECT id, subject, chapter, score, total_questions, percentage, test_date
               FROM results WHERE student_id=? ORDER BY test_date DESC LIMIT 8""",
            (record_id,),
        ).fetchall()
    ]
    events = [
        dict(r) for r in conn.execute(
            """SELECT event_type, actor, actor_id, remaining_seconds, details, created_at
               FROM attempt_events WHERE student_id=? ORDER BY created_at DESC LIMIT 8""",
            (record_id,),
        ).fetchall()
    ]
    pending_reattempts = conn.execute(
        "SELECT COUNT(*) FROM reattempt_requests WHERE student_id=? AND status='pending'",
        (record_id,),
    ).fetchone()[0] or 0
    return {
        'record': item,
        'results': results,
        'events': events,
        'pending_reattempts': pending_reattempts,
    }


def _students_bulk_delete(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    done = 0
    failed = 0
    errors = []
    c = conn.cursor()
    for sid in ids:
        try:
            exists = c.execute("SELECT 1 FROM students WHERE student_id=?", (sid,)).fetchone()
            if not exists:
                continue
            for tbl in ('students', 'responses', 'results', 'shuffled_questions', 'student_class_lock', 'reattempt_requests'):
                c.execute(f"DELETE FROM {tbl} WHERE student_id=?", (sid,))
            done += 1
        except Exception as exc:
            failed += 1
            errors.append({'id': sid, 'error': str(exc)})
    conn.commit()
    if done:
        log_audit_event(actor['role'], actor['id'], 'STUDENT_BULK_DELETE', 'students', f"count={done}", client_ip)
    return {'done': done, 'skipped': max(0, len(ids) - done - failed), 'failed': failed, 'errors': errors}


def _students_bulk_unlock(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    c = conn.cursor()
    done = 0
    skipped = 0
    for sid in ids:
        c.execute("DELETE FROM student_class_lock WHERE student_id=?", (sid,))
        if c.rowcount > 0:
            done += 1
        else:
            skipped += 1
    conn.commit()
    if done:
        log_audit_event(actor['role'], actor['id'], 'STUDENT_BULK_UNLOCK', 'student_class_lock', f"count={done}", client_ip)
    return {'done': done, 'skipped': skipped, 'failed': 0, 'errors': []}


LISTS['students'] = ListConfig(
    name='students',
    title='Students',
    select_sql="""
        s.student_id, s.admission_no, s.name, s.class, s.section,
        s.subject, s.test_no, s.status, s.ip, s.system_name,
        s.exam_started_at, s.dob, s.house, s.parents_name, s.address,
        COALESCE(s.current_attempt_number, 1) AS current_attempt_number,
        s.remaining_seconds,
        CASE WHEN scl.student_id IS NOT NULL THEN 1 ELSE 0 END AS class_locked
    """,
    from_sql="students s LEFT JOIN student_class_lock scl ON s.student_id = scl.student_id",
    row_pk='student_id',
    target_id_sql='s.student_id',
    search_columns=('s.name', 's.admission_no', 's.student_id', 's.subject', 's.parents_name'),
    filters={
        'class': FilterDef('s.class', op='eq'),
        'section': FilterDef('s.section', op='upper_eq'),
        'status': FilterDef('s.status', op='eq'),
        'date': FilterDef('s.exam_started_at', op='date_eq'),
        'locked': FilterDef("CASE WHEN scl.student_id IS NOT NULL THEN '1' ELSE '0' END", op='eq'),
    },
    sort_columns={
        'name': 's.name {dir}, s.admission_no ASC',
        'admission_no': "COALESCE(NULLIF(s.admission_no,''), s.student_id) {dir}",
        'class': 's.class {dir}, s.section {dir}, s.name ASC',
        'subject': 's.subject {dir}, s.test_no {dir}',
        'status': 's.status {dir}, s.name ASC',
        'exam_started_at': 's.exam_started_at {dir}, s.name ASC',
    },
    default_sort='name',
    default_dir='asc',
    roles=('admin',),
    facets_fn=_students_facets,
    detail_fn=_students_detail,
    bulk_handlers={
        'delete': _students_bulk_delete,
        'unlock_class': _students_bulk_unlock,
    },
)


# ---------------------------------------------------------------------------
# 2. QUESTIONS DATASET (/admin/questions, /teacher/questions)
# ---------------------------------------------------------------------------

def _questions_facets(conn, session_obj):
    scope_sql, scope_params = _teacher_scope_builder('class', 'subject')(conn, session_obj or {})
    where = f"({scope_sql})" if scope_sql else "1=1"
    test_rows = conn.execute(
        f"""SELECT DISTINCT COALESCE(NULLIF(TRIM(test_no),''), TRIM(chapter)) AS tn
            FROM questions
            WHERE {where} AND COALESCE(NULLIF(TRIM(test_no),''), TRIM(chapter)) != ''""",
        tuple(scope_params) if scope_sql else (),
    ).fetchall()
    tests = sorted({r[0] for r in test_rows if r[0]}, key=_natural_sort_key)
    return {
        'classes': _distinct_scoped_values(conn, 'questions', 'class', scope_sql, scope_params),
        'sections': _distinct_scoped_values(conn, 'questions', 'section', scope_sql, scope_params),
        'subjects': _distinct_scoped_values(conn, 'questions', 'subject', scope_sql, scope_params),
        'tests': tests,
        'types': ['mcq', 'true_false', 'fill_blank', 'one_word'],
    }


def _questions_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM questions WHERE id=?", (record_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    alts = [
        dict(r) for r in conn.execute(
            "SELECT blank_index, answer_text, is_primary FROM question_answers WHERE question_id=? ORDER BY is_primary DESC, blank_index, id",
            (record_id,),
        ).fetchall()
    ]
    return {'record': item, 'answers': alts}


def _questions_bulk_delete(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    done = 0
    failed = 0
    errors = []
    c = conn.cursor()
    for qid in ids:
        try:
            row = c.execute(
                "SELECT image_path, option_a_image, option_b_image, option_c_image, option_d_image FROM questions WHERE id=?",
                (qid,),
            ).fetchone()
            if not row:
                continue
            for col in ('image_path', 'option_a_image', 'option_b_image', 'option_c_image', 'option_d_image'):
                if row[col]:
                    fpath = os.path.join(BASE_DIR, 'static', row[col])
                    if os.path.exists(fpath):
                        try:
                            os.remove(fpath)
                        except OSError:
                            pass
            c.execute("DELETE FROM question_answers WHERE question_id=?", (qid,))
            c.execute("DELETE FROM questions WHERE id=?", (qid,))
            if c.rowcount > 0:
                done += 1
        except Exception as exc:
            failed += 1
            errors.append({'id': qid, 'error': str(exc)})
    conn.commit()
    if done:
        log_audit_event(actor['role'], actor['id'], 'QUESTION_BULK_DELETE', 'questions', f"count={done}", client_ip)
    return {'done': done, 'skipped': max(0, len(ids) - done - failed), 'failed': failed, 'errors': errors}


def _questions_bulk_approve(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    c = conn.cursor()
    done = 0
    skipped = 0
    for qid in ids:
        c.execute("UPDATE questions SET approved=1 WHERE id=? AND COALESCE(approved,1)=0", (qid,))
        if c.rowcount > 0:
            done += 1
        else:
            skipped += 1
    conn.commit()
    return {'done': done, 'skipped': skipped, 'failed': 0, 'errors': []}


LISTS['questions'] = ListConfig(
    name='questions',
    title='Questions Dataset',
    select_sql="""
        q.id, q.class, q.section, q.subject, q.question, q.question_hi,
        q.option_a, q.option_b, q.option_c, q.option_d,
        q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image,
        q.correct_answer, q.image_path, q.diagram_json, q.test_no, q.chapter,
        COALESCE(q.approved, 1) AS approved, q.board,
        CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END AS question_type,
        GROUP_CONCAT(qa.answer_text, ' | ') AS alternate_answers
    """,
    from_sql="questions q LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0",
    group_by_sql="q.id",
    row_pk='id',
    target_id_sql='q.id',
    fts_table='questions_fts',
    fts_rowid_col='q.id',
    search_columns=('q.question', 'q.question_hi', 'q.chapter', 'q.test_no', 'q.subject', 'q.correct_answer', 'CAST(q.id AS TEXT)'),
    filters={
        'class': FilterDef('q.class', op='eq'),
        'section': FilterDef('q.section', op='upper_eq'),
        'subject': FilterDef('q.subject', op='lower_eq'),
        'question_type': FilterDef('q.question_type', custom_fn=_qtype_filter('q.question_type')),
        'test_no': FilterDef('q.test_no', custom_fn=lambda v: ("(LOWER(TRIM(COALESCE(q.test_no,''))) = LOWER(TRIM(?)) OR LOWER(TRIM(COALESCE(q.chapter,''))) = LOWER(TRIM(?)))", [v, v])),
        'approved': FilterDef('COALESCE(q.approved, 1)', op='eq'),
    },
    sort_columns={
        'id': 'q.id {dir}',
        'class': 'q.class {dir}, q.subject ASC, q.id ASC',
        'subject': 'q.subject {dir}, q.class ASC, q.id ASC',
        'test_no': "COALESCE(NULLIF(q.test_no,''), q.chapter, '') {dir}, q.id ASC",
        'question_type': 'question_type {dir}, q.id ASC',
        'approved': 'COALESCE(q.approved, 1) {dir}, q.id DESC',
    },
    default_sort='id',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('q.class', 'q.subject'),
    facets_fn=_questions_facets,
    detail_fn=_questions_detail,
    bulk_handlers={
        'delete': _questions_bulk_delete,
        'approve': _questions_bulk_approve,
    },
)


# ---------------------------------------------------------------------------
# 3. REATTEMPT REQUESTS (/admin/reattempt_requests, /teacher/reattempt_requests)
# ---------------------------------------------------------------------------

def _reattempt_row_transform(row: Dict[str, Any]) -> Dict[str, Any]:
    st = (row.get('status') or '').strip().lower()
    row['can_select'] = (st == 'pending')
    if st != 'pending':
        row['ineligible_reason'] = f"Request already {st}"
    return row


def _reattempt_facets(conn, session_obj):
    ec = conn.execute("SELECT is_active FROM exam_control WHERE id=1").fetchone()
    return {
        'classes': _distinct_values(conn, 'reattempt_requests', 'class'),
        'subjects': _distinct_values(conn, 'reattempt_requests', 'subject'),
        'statuses': ['pending', 'approved', 'rejected'],
        'exam_is_active': bool(ec['is_active']) if ec else False,
    }


def _reattempt_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT r.*, s.name, s.admission_no, s.section, s.current_attempt_number,
                  s.disconnect_count, s.remaining_seconds AS current_remaining_seconds
           FROM reattempt_requests r
           LEFT JOIN students s ON r.student_id = s.student_id
           WHERE r.id=?""",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    req = dict(row)
    history = get_student_attempt_history(conn, req['student_id'])
    return {
        'record': req,
        'events': history.get('events', []),
        'archives': history.get('archives', []),
    }


def _reattempt_bulk(action: str):
    def _handler(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
        placeholders = ','.join(['?'] * len(ids))
        pending_rows = conn.execute(
            f"SELECT id FROM reattempt_requests WHERE id IN ({placeholders}) AND status='pending'",
            tuple(ids),
        ).fetchall()
        pending_ids = [r['id'] for r in pending_rows]
        skipped = len(ids) - len(pending_ids)
        if not pending_ids:
            return {'done': 0, 'skipped': skipped, 'failed': 0, 'errors': [], 'message': 'All selected requests are already processed.'}
        mode = str(params.get('mode') or 'resume').strip().lower()
        try:
            extra_minutes = max(0, int(params.get('extra_minutes') or 0))
        except (TypeError, ValueError):
            extra_minutes = 0
        note = str(params.get('note') or '').strip()
        count, msg = process_bulk_reattempt(
            conn, action, request_ids=pending_ids,
            mode=mode, extra_minutes=extra_minutes, note=note,
            approver_name=actor['name'], reviewer_type=actor['role'], reviewer_id=actor['id'],
        )
        log_audit_event(actor['role'], actor['id'], f"BULK_REATTEMPT_{action.upper()}", 'reattempt_requests', f"count={count}", client_ip)
        return {'done': count, 'skipped': skipped + max(0, len(pending_ids) - count), 'failed': 0, 'errors': [], 'message': msg}
    return _handler


LISTS['reattempts'] = ListConfig(
    name='reattempts',
    title='Reattempt Requests',
    select_sql="""
        r.id, r.student_id, COALESCE(s.name, r.student_id) AS name, s.admission_no,
        r.class, COALESCE(s.section, '') AS section, r.subject, r.status,
        r.requested_at, r.reviewed_at, r.admin_note, r.submission_reason,
        r.answered_count, r.frozen_remaining_seconds, r.approval_mode, r.extra_minutes,
        r.reviewed_by, s.current_attempt_number, s.disconnect_count,
        s.remaining_seconds AS current_remaining_seconds
    """,
    from_sql="reattempt_requests r LEFT JOIN students s ON r.student_id = s.student_id",
    row_pk='id',
    target_id_sql='r.id',
    search_columns=('r.student_id', 's.name', 's.admission_no', 'r.subject', 'r.submission_reason', 'r.admin_note'),
    filters={
        'status': FilterDef('r.status', op='lower_eq'),
        'class': FilterDef('r.class', custom_fn=_normalize_class_filter('r.class')),
        'subject': FilterDef('r.subject', op='lower_eq'),
    },
    sort_columns={
        'requested_at': 'r.requested_at {dir}, r.id {dir}',
        'name': 's.name {dir}, r.requested_at DESC',
        'class': 'r.class {dir}, r.subject ASC',
        'status': 'r.status {dir}, r.requested_at DESC',
        'answered_count': 'COALESCE(r.answered_count, 0) {dir}',
    },
    default_sort='requested_at',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('r.class', 'r.subject'),
    row_transform=_reattempt_row_transform,
    facets_fn=_reattempt_facets,
    detail_fn=_reattempt_detail,
    bulk_handlers={
        'approve': _reattempt_bulk('approve'),
        'reject': _reattempt_bulk('reject'),
    },
)


# ---------------------------------------------------------------------------
# 4. QUESTION BANK BROWSE (/question-bank)
# ---------------------------------------------------------------------------

def _qb_facets(conn, session_obj):
    return {
        'boards': _distinct_values(conn, 'question_bank_items', 'board'),
        'classes': _distinct_values(conn, 'question_bank_items', 'class'),
        'subjects': _distinct_values(conn, 'question_bank_items', 'subject'),
        'chapters': _distinct_values(conn, 'question_bank_items', 'chapter'),
        'qtypes': _distinct_values(conn, 'question_bank_items', 'question_type'),
    }


def _qb_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT qbi.*, qbp.original_filename
           FROM question_bank_items qbi
           LEFT JOIN question_bank_papers qbp ON qbi.paper_id = qbp.id
           WHERE qbi.id=?""",
        (record_id,),
    ).fetchone()
    return {'record': dict(row)} if row else None


def _qb_bulk_delete(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    placeholders = ','.join(['?'] * len(ids))
    c = conn.cursor()
    c.execute(f"DELETE FROM question_bank_items WHERE id IN ({placeholders})", tuple(ids))
    done = c.rowcount
    conn.commit()
    return {'done': done, 'skipped': max(0, len(ids) - done), 'failed': 0, 'errors': []}


def _qb_bulk_approve(conn, ids: List[Any], params: Dict[str, Any], actor: Dict[str, str], client_ip: str = '') -> Dict[str, Any]:
    placeholders = ','.join(['?'] * len(ids))
    c = conn.cursor()
    c.execute(
        f"UPDATE question_bank_items SET approved=1, approved_by=? WHERE id IN ({placeholders}) AND COALESCE(approved,0)=0",
        (actor['name'],) + tuple(ids),
    )
    done = c.rowcount
    conn.commit()
    return {'done': done, 'skipped': max(0, len(ids) - done), 'failed': 0, 'errors': []}


LISTS['question_bank'] = ListConfig(
    name='question_bank',
    title='Question Bank',
    select_sql="""
        qbi.id, qbi.paper_id, qbi.board, qbi.class, qbi.subject, qbi.chapter,
        COALESCE(qbi.topic, '') AS topic, qbi.question_type, qbi.raw_question_text,
        qbi.raw_options, qbi.raw_answer, qbi.image_path, qbi.diagram_json,
        COALESCE(qbi.ai_generated, 0) AS ai_generated,
        COALESCE(qbi.approved, 0) AS approved, qbi.source_page, qbi.created_at,
        qbp.original_filename
    """,
    from_sql="question_bank_items qbi LEFT JOIN question_bank_papers qbp ON qbi.paper_id = qbp.id",
    row_pk='id',
    target_id_sql='qbi.id',
    fts_table='question_bank_fts',
    fts_rowid_col='qbi.id',
    search_columns=('qbi.raw_question_text', 'qbi.chapter', 'qbi.topic', 'qbi.subject', 'qbi.raw_answer'),
    filters={
        'board': FilterDef('qbi.board', op='lower_eq'),
        'class': FilterDef('qbi.class', custom_fn=_normalize_class_filter('qbi.class')),
        'subject': FilterDef('qbi.subject', op='lower_eq'),
        'chapter': FilterDef('qbi.chapter', op='lower_eq'),
        'topic': FilterDef('qbi.topic', op='lower_eq'),
        'question_type': FilterDef('qbi.question_type', op='lower_eq'),
        'approved': FilterDef('COALESCE(qbi.approved, 0)', op='eq'),
    },
    sort_columns={
        'id': 'qbi.id {dir}',
        'board': 'qbi.board {dir}, qbi.class ASC, qbi.id DESC',
        'class': 'qbi.class {dir}, qbi.subject ASC, qbi.id DESC',
        'subject': 'qbi.subject {dir}, qbi.chapter ASC',
        'question_type': 'qbi.question_type {dir}, qbi.id DESC',
        'approved': 'COALESCE(qbi.approved, 0) {dir}, qbi.id DESC',
    },
    default_sort='id',
    default_dir='desc',
    roles=('admin', 'teacher'),
    facets_fn=_qb_facets,
    detail_fn=_qb_detail,
    bulk_handlers={
        'delete': _qb_bulk_delete,
        'approve': _qb_bulk_approve,
    },
)


# ---------------------------------------------------------------------------
# 5. RESULTS (/admin/results, /admin/results_filter)
# ---------------------------------------------------------------------------

def _results_facets(conn, session_obj):
    return {
        'classes': _distinct_values(conn, 'results', 'class'),
        'sections': _distinct_values(conn, 'results', 'section'),
        'subjects': _distinct_values(conn, 'results', 'subject'),
        'tests': _distinct_values(conn, 'results', 'chapter'),
    }


def _results_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT r.*, COALESCE(NULLIF(r.section,''), s.section, '') AS student_section,
                  s.admission_no, s.exam_started_at, s.submission_reason
           FROM results r LEFT JOIN students s ON r.student_id = s.student_id
           WHERE r.id=?""",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    if item.get('section_breakdown') and isinstance(item['section_breakdown'], str):
        try:
            item['section_breakdown_parsed'] = json.loads(item['section_breakdown'])
        except Exception:
            item['section_breakdown_parsed'] = []
    return {'record': item}


LISTS['results'] = ListConfig(
    name='results',
    title='Test Results',
    select_sql="""
        r.id, r.student_id, r.name, COALESCE(s.admission_no, r.student_id) AS admission_no,
        r.class, COALESCE(NULLIF(r.section,''), s.section, '') AS section,
        r.subject, COALESCE(r.chapter, '') AS chapter,
        r.score, r.total_questions, r.percentage, r.test_date, r.section_breakdown,
        s.exam_started_at
    """,
    from_sql="results r LEFT JOIN students s ON r.student_id = s.student_id",
    where_sql="NOT EXISTS (SELECT 1 FROM results r2 WHERE r2.student_id = r.student_id AND LOWER(r2.subject) = LOWER(r.subject) AND COALESCE(r2.chapter, '') = COALESCE(r.chapter, '') AND r2.id > r.id)",
    row_pk='id',
    target_id_sql='r.id',
    search_columns=('r.student_id', 'r.name', 's.admission_no', 'r.subject', 'r.chapter'),
    filters={
        'class': FilterDef('r.class', custom_fn=_normalize_class_filter('r.class')),
        'section': FilterDef("COALESCE(NULLIF(r.section,''), s.section, '')", op='upper_eq'),
        'subject': FilterDef('r.subject', op='lower_eq'),
        'test_no': FilterDef('r.chapter', op='eq'),
        'start_date': FilterDef('r.test_date', op='gte_dt'),
        'end_date': FilterDef('r.test_date', op='lte_dt'),
    },
    sort_columns={
        'test_date': 'r.test_date {dir}, r.class ASC, r.name ASC',
        'name': 'r.name {dir}',
        'student_id': 'r.student_id {dir}',
        'score': 'r.score {dir}, r.percentage {dir}',
        'percentage': 'r.percentage {dir}, r.score {dir}',
        'class': 'r.class {dir}, section ASC, r.name ASC',
        'subject': 'r.subject {dir}, r.chapter ASC, r.score DESC',
    },
    default_sort='test_date',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('r.class', 'r.subject'),
    facets_fn=_results_facets,
    detail_fn=_results_detail,
)


# ---------------------------------------------------------------------------
# 6. AUDIT LOGS (/admin/audit_logs)
# ---------------------------------------------------------------------------

def _audit_facets(conn, session_obj):
    return {
        'user_types': ['admin', 'teacher', 'student'],
        'actions': _distinct_values(conn, 'audit_logs', 'action'),
        'counts': {
            'total': conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] or 0,
            'admin': conn.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='admin'").fetchone()[0] or 0,
            'teacher': conn.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='teacher'").fetchone()[0] or 0,
            'student': conn.execute("SELECT COUNT(*) FROM audit_logs WHERE LOWER(user_type)='student'").fetchone()[0] or 0,
        },
    }


def _audit_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM audit_logs WHERE id=?", (record_id,)).fetchone()
    return {'record': dict(row)} if row else None


LISTS['audit_logs'] = ListConfig(
    name='audit_logs',
    title='Audit Logs',
    select_sql="a.id, a.user_type, a.user_id, a.action, a.target_table, a.target_id, a.timestamp, a.ip_address",
    from_sql="audit_logs a",
    row_pk='id',
    target_id_sql='a.id',
    search_columns=('a.user_id', 'a.action', 'a.target_table', 'a.target_id', 'a.ip_address'),
    filters={
        'user_type': FilterDef('a.user_type', op='lower_eq'),
        'action': FilterDef('a.action', op='eq'),
        'start_date': FilterDef('a.timestamp', op='gte_dt'),
        'end_date': FilterDef('a.timestamp', op='lte_dt'),
    },
    sort_columns={
        'timestamp': 'a.timestamp {dir}, a.id {dir}',
        'user_type': 'a.user_type {dir}, a.timestamp DESC',
        'action': 'a.action {dir}, a.timestamp DESC',
        'target_table': 'a.target_table {dir}, a.timestamp DESC',
    },
    default_sort='timestamp',
    default_dir='desc',
    roles=('admin',),
    facets_fn=_audit_facets,
    detail_fn=_audit_detail,
)


# ---------------------------------------------------------------------------
# 7. TEST REGISTER & TEST PAPERS & TEST SETTINGS SELECTOR
# ---------------------------------------------------------------------------

def _test_register_status_filter(val: str) -> Tuple[str, List[Any]]:
    st = val.strip().lower()
    if st == 'active':
        return "(tp.status = 'active' OR (tp.status IS NULL AND tp.is_active = 1))", []
    if st == 'deleted':
        return "tp.status = 'deleted'", []
    if st == 'inactive':
        return "(tp.status = 'inactive' OR (tp.status IS NULL AND tp.is_active = 0))", []
    return "LOWER(COALESCE(tp.status,'')) = LOWER(?)", [val]


def _test_register_page_transform(conn, items: List[Dict[str, Any]], session_obj) -> List[Dict[str, Any]]:
    for d in items:
        if d.get('uploader_type') == 'admin' or d.get('uploaded_by') == 'admin':
            d['created_by_display'] = 'Admin'
        elif d.get('teacher_creator_name'):
            d['created_by_display'] = d['teacher_creator_name']
        else:
            d['created_by_display'] = d.get('uploaded_by') or 'Unknown'
        st = d.get('status') or ('active' if d.get('is_active') else 'inactive')
        d['effective_status'] = st
        d['student_attempts'] = count_student_attempts_for_test(
            d.get('class', ''), d.get('subject', ''), d.get('test_no', ''), db_conn=conn
        )
    return items


def _test_paper_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT tp.*, t.name AS teacher_creator_name
           FROM test_papers tp
           LEFT JOIN teachers t ON (tp.uploaded_by = CAST(t.id AS TEXT) OR tp.uploaded_by = t.id)
           WHERE tp.id=?""",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    item['student_attempts'] = count_student_attempts_for_test(
        item.get('class', ''), item.get('subject', ''), item.get('test_no', ''), db_conn=conn
    )
    sections = [
        dict(r) for r in conn.execute(
            "SELECT * FROM test_sections WHERE test_paper_id=? ORDER BY order_index, id",
            (record_id,),
        ).fetchall()
    ]
    return {'record': item, 'sections': sections}


def _test_register_facets(conn, session_obj):
    return {
        'boards': _distinct_values(conn, 'test_papers', 'board'),
        'classes': _distinct_values(conn, 'test_papers', 'class'),
        'sections': _distinct_values(conn, 'test_papers', 'section'),
        'subjects': _distinct_values(conn, 'test_papers', 'subject'),
        'statuses': ['active', 'inactive', 'deleted'],
        'paper_types': _distinct_values(conn, 'test_papers', 'paper_type'),
        'counts': {
            'total': conn.execute("SELECT COUNT(*) FROM test_papers").fetchone()[0] or 0,
            'active': conn.execute("SELECT COUNT(*) FROM test_papers WHERE status='active' OR (status IS NULL AND is_active=1)").fetchone()[0] or 0,
            'deleted': conn.execute("SELECT COUNT(*) FROM test_papers WHERE status='deleted'").fetchone()[0] or 0,
            'today': conn.execute("SELECT COUNT(*) FROM test_papers WHERE date(created_at)=date('now','localtime')").fetchone()[0] or 0,
        },
    }


LISTS['test_register'] = ListConfig(
    name='test_register',
    title='Official Test Register',
    select_sql="""
        tp.id, tp.filename, tp.board, tp.class, tp.section, tp.subject,
        tp.test_no, tp.chapter, tp.paper_type, tp.question_count,
        tp.uploaded_by, tp.uploader_type, tp.requested_by_id, tp.requested_by_name,
        tp.created_at, tp.is_active, tp.status, tp.show_analysis, tp.allow_student_pause,
        t.name AS teacher_creator_name
    """,
    from_sql="test_papers tp LEFT JOIN teachers t ON (tp.uploaded_by = CAST(t.id AS TEXT) OR tp.uploaded_by = t.id)",
    row_pk='id',
    target_id_sql='tp.id',
    search_columns=('tp.test_no', 'tp.chapter', 'tp.subject', 'tp.requested_by_name', 't.name', 'tp.filename'),
    filters={
        'board': FilterDef('tp.board', op='lower_eq'),
        'class': FilterDef('tp.class', custom_fn=_normalize_class_filter('tp.class')),
        'section': FilterDef('tp.section', op='upper_eq'),
        'subject': FilterDef('tp.subject', op='lower_eq'),
        'status': FilterDef('tp.status', custom_fn=_test_register_status_filter),
        'paper_type': FilterDef('tp.paper_type', op='lower_eq'),
        'teacher': FilterDef('tp.requested_by_name', custom_fn=lambda v: (
            "(tp.requested_by_name LIKE ? OR t.name LIKE ? OR (tp.uploaded_by='admin' AND LOWER(?) LIKE '%admin%'))",
            [f"%{v}%", f"%{v}%", v],
        )),
        'date_from': FilterDef('date(tp.created_at)', op='gte_dt'),
        'date_to': FilterDef('date(tp.created_at)', op='lte_dt'),
    },
    sort_columns={
        'id': 'tp.id {dir}',
        'created_at': 'tp.created_at {dir}, tp.id {dir}',
        'test_no': 'tp.test_no {dir}, tp.id DESC',
        'class': 'tp.class {dir}, tp.section ASC, tp.subject ASC',
        'subject': 'tp.subject {dir}, tp.test_no ASC',
        'status': 'COALESCE(tp.status, CASE WHEN tp.is_active=1 THEN "active" ELSE "inactive" END) {dir}',
    },
    default_sort='created_at',
    default_dir='desc',
    roles=('admin',),
    post_page_transform=_test_register_page_transform,
    facets_fn=_test_register_facets,
    detail_fn=_test_paper_detail,
)

LISTS['test_papers'] = ListConfig(
    name='test_papers',
    title='Test Papers',
    select_sql=LISTS['test_register'].select_sql,
    from_sql=LISTS['test_register'].from_sql,
    where_sql="COALESCE(tp.status, 'active') != 'deleted'",
    row_pk='id',
    target_id_sql='tp.id',
    search_columns=('tp.filename', 'tp.test_no', 'tp.chapter', 'tp.subject', 'tp.requested_by_name'),
    filters={
        'board': FilterDef('tp.board', op='lower_eq'),
        'class': FilterDef('tp.class', custom_fn=_normalize_class_filter('tp.class')),
        'section': FilterDef('tp.section', op='upper_eq'),
        'subject': FilterDef('tp.subject', op='lower_eq'),
        'status': FilterDef('tp.status', custom_fn=_test_register_status_filter),
    },
    sort_columns=LISTS['test_register'].sort_columns,
    default_sort='created_at',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('tp.class', 'tp.subject'),
    post_page_transform=_test_register_page_transform,
    facets_fn=_test_register_facets,
    detail_fn=_test_paper_detail,
)


# ---------------------------------------------------------------------------
# 8. SCHEDULED TESTS, TEST HISTORY, RESET LOG, RESET ARCHIVES
# ---------------------------------------------------------------------------

def _scheduled_facets(conn, session_obj):
    update_scheduled_tests_status()
    return {
        'boards': _distinct_values(conn, 'scheduled_tests', 'board'),
        'classes': _distinct_values(conn, 'scheduled_tests', 'class'),
        'sections': _distinct_values(conn, 'scheduled_tests', 'section'),
        'statuses': ['scheduled', 'active', 'expired', 'cancelled'],
    }


def _scheduled_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM scheduled_tests WHERE id=?", (record_id,)).fetchone()
    return {'record': dict(row)} if row else None


LISTS['scheduled_tests'] = ListConfig(
    name='scheduled_tests',
    title='Test Scheduler',
    select_sql="""
        st.id, st.board, st.class, st.section, st.subject, st.test_no,
        st.scheduled_date, st.start_time, st.end_time, st.duration_minutes,
        st.status, st.created_by, st.created_at
    """,
    from_sql="scheduled_tests st",
    row_pk='id',
    target_id_sql='st.id',
    search_columns=('st.subject', 'st.test_no', 'st.created_by', 'st.board', 'st.class'),
    filters={
        'board': FilterDef('st.board', op='lower_eq'),
        'status': FilterDef('st.status', op='lower_eq'),
        'class': FilterDef('st.class', custom_fn=_normalize_class_filter('st.class')),
        'section': FilterDef('st.section', op='upper_eq'),
    },
    sort_columns={
        'scheduled_date': 'st.scheduled_date {dir}, st.start_time {dir}',
        'class': 'st.class {dir}, st.section ASC',
        'subject': 'st.subject {dir}, st.test_no ASC',
        'status': 'st.status {dir}, st.scheduled_date DESC',
    },
    default_sort='scheduled_date',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('st.class', 'st.subject'),
    facets_fn=_scheduled_facets,
    detail_fn=_scheduled_detail,
)


def _history_facets(conn, session_obj):
    return {
        'classes': _distinct_values(conn, 'test_generation_history', 'class'),
        'subjects': _distinct_values(conn, 'test_generation_history', 'subject'),
        'modes': _distinct_values(conn, 'test_generation_history', 'output_mode'),
    }


def _history_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM test_generation_history WHERE id=?", (record_id,)).fetchone()
    return {'record': dict(row)} if row else None


LISTS['test_history'] = ListConfig(
    name='test_history',
    title='Paper & Test Creation History',
    select_sql="""
        h.id, h.teacher_id, h.class, h.section, h.subject, h.chapter, h.test_no,
        h.output_mode, h.total_questions, h.mcq_count, h.assertion_count,
        h.very_short_count, h.short_count, h.long_count, h.case_study_count,
        h.remark, h.paper_type, h.board, h.doc_rel_path, h.docx_rel_path, h.created_at
    """,
    from_sql="test_generation_history h",
    row_pk='id',
    target_id_sql='h.id',
    search_columns=('h.subject', 'h.chapter', 'h.test_no', 'h.remark', 'h.class'),
    filters={
        'class': FilterDef('h.class', custom_fn=_normalize_class_filter('h.class')),
        'subject': FilterDef('h.subject', op='lower_eq'),
        'output_mode': FilterDef('h.output_mode', op='lower_eq'),
    },
    sort_columns={
        'created_at': 'h.created_at {dir}, h.id {dir}',
        'class': 'h.class {dir}, h.subject ASC',
        'subject': 'h.subject {dir}, h.created_at DESC',
        'total_questions': 'h.total_questions {dir}',
    },
    default_sort='created_at',
    default_dir='desc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('h.class', 'h.subject'),
    facets_fn=_history_facets,
    detail_fn=_history_detail,
)


def _reset_log_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM test_resets WHERE id=?", (record_id,)).fetchone()
    if not row:
        return None
    students = [
        dict(r) for r in conn.execute(
            "SELECT * FROM test_reset_students WHERE reset_id=? ORDER BY student_name",
            (record_id,),
        ).fetchall()
    ]
    return {'record': dict(row), 'students': students}


def _reset_archives_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """SELECT a.*, s.name AS student_name, s.admission_no
           FROM attempt_archives a LEFT JOIN students s ON a.student_id = s.student_id
           WHERE a.id=?""",
        (record_id,),
    ).fetchone()
    return {'record': dict(row)} if row else None


LISTS['reset_log'] = ListConfig(
    name='reset_log',
    title='Test Reset Log',
    select_sql="tr.*",
    from_sql="test_resets tr",
    row_pk='id',
    target_id_sql='tr.id',
    search_columns=('tr.test_no', 'tr.subject', 'tr.performed_by', 'tr.reason', 'tr.class'),
    filters={
        'class': FilterDef('tr.class', custom_fn=_normalize_class_filter('tr.class')),
        'mode': FilterDef('tr.mode', op='lower_eq'),
    },
    sort_columns={
        'performed_at': 'tr.performed_at {dir}, tr.id {dir}',
        'test_no': 'tr.test_no {dir}',
        'selected_count': 'tr.selected_count {dir}',
    },
    default_sort='performed_at',
    default_dir='desc',
    roles=('admin',),
    detail_fn=_reset_log_detail,
)

LISTS['reset_archives'] = ListConfig(
    name='reset_archives',
    title='Archived Attempts',
    select_sql="""
        a.id, a.student_id, COALESCE(s.name, a.student_id) AS student_name, s.admission_no,
        a.attempt_number, a.class, a.section, a.subject, a.test_no, a.test_paper_id,
        a.score, a.total_questions, a.percentage, a.submission_reason,
        a.submitted_at, a.archived_by, a.archived_at, a.reset_id
    """,
    from_sql="attempt_archives a LEFT JOIN students s ON a.student_id = s.student_id",
    row_pk='id',
    target_id_sql='a.id',
    search_columns=('a.student_id', 's.name', 's.admission_no', 'a.subject', 'a.test_no', 'a.archived_by'),
    filters={
        'reset_only': FilterDef('a.reset_id', custom_fn=lambda v: ("a.reset_id IS NOT NULL", []) if str(v) == '1' else ("", [])),
        'class': FilterDef('a.class', custom_fn=_normalize_class_filter('a.class')),
    },
    sort_columns={
        'archived_at': 'a.archived_at {dir}, a.id {dir}',
        'student_name': 'student_name {dir}',
        'score': 'a.score {dir}',
    },
    default_sort='archived_at',
    default_dir='desc',
    roles=('admin',),
    detail_fn=_reset_archives_detail,
)


# ---------------------------------------------------------------------------
# 9. TEACHERS ROSTER & CURRICULUM COMBINED QUESTIONS & MONITORING
# ---------------------------------------------------------------------------

def _teachers_page_transform(conn, items: List[Dict[str, Any]], session_obj) -> List[Dict[str, Any]]:
    t_ids = [d['id'] for d in items]
    if not t_ids:
        return items
    placeholders = ','.join(['?'] * len(t_ids))
    assigns = conn.execute(
        f"SELECT id, teacher_id, class, section, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id IN ({placeholders}) ORDER BY class, section, subject",
        tuple(t_ids),
    ).fetchall()
    by_tid: Dict[int, List[Dict[str, Any]]] = {}
    for a in assigns:
        by_tid.setdefault(a['teacher_id'], []).append(dict(a))
    for d in items:
        d['assignment_list'] = by_tid.get(d['id'], [])
    return items


def _teacher_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT id, name, mobile, email, address, status, created_at FROM teachers WHERE id=?",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    assigns = [
        dict(r) for r in conn.execute(
            "SELECT id, class, section, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=? ORDER BY class, section",
            (record_id,),
        ).fetchall()
    ]
    return {'record': dict(row), 'assignments': assigns}


LISTS['teachers'] = ListConfig(
    name='teachers',
    title='Teachers Roster',
    select_sql="t.id, t.name, t.mobile, t.email, t.address, COALESCE(t.status, 'active') AS status, t.created_at",
    from_sql="teachers t",
    row_pk='id',
    target_id_sql='t.id',
    search_columns=('t.name', 't.mobile', 't.email'),
    filters={'status': FilterDef("COALESCE(t.status, 'active')", op='lower_eq')},
    sort_columns={'name': 't.name {dir}', 'id': 't.id {dir}', 'status': 't.status {dir}'},
    default_sort='name',
    default_dir='asc',
    roles=('admin',),
    post_page_transform=_teachers_page_transform,
    detail_fn=_teacher_detail,
)


def _curriculum_questions_facets(conn, session_obj):
    return {
        'boards': ['CBSE', 'ICSE / ISC', 'State / Other Board'],
        'classes': [str(i) for i in range(1, 13)],
        'types': ['MCQ', 'AR', 'FIB', 'TF', 'VS', 'SH', 'LG', 'CS'],
    }


def _curriculum_question_detail(conn, record_id: str, session_obj) -> Optional[Dict[str, Any]]:
    if ':' not in str(record_id):
        return None
    src, raw_id = str(record_id).split(':', 1)
    if src == 'questions':
        row = conn.execute("SELECT * FROM questions WHERE id=?", (raw_id,)).fetchone()
        return {'record': dict(row), 'source': 'questions'} if row else None
    if src == 'question_bank':
        row = conn.execute("SELECT * FROM question_bank_items WHERE id=?", (raw_id,)).fetchone()
        return {'record': dict(row), 'source': 'question_bank'} if row else None
    return None


LISTS['curriculum_questions'] = ListConfig(
    name='curriculum_questions',
    title='Combined Curriculum Question Bank',
    select_sql="u.uid, u.id, u.source, u.board, u.class, u.subject, u.chapter, u.question_type, u.question, u.answer",
    from_sql="""(
        SELECT 'questions:' || id AS uid, id, 'questions' AS source,
               COALESCE(NULLIF(TRIM(board),''), 'CBSE') AS board,
               COALESCE(class,'') AS class, COALESCE(subject,'') AS subject,
               COALESCE(chapter, test_no, '') AS chapter,
               COALESCE(NULLIF(TRIM(question_type),''), 'MCQ') AS question_type,
               COALESCE(question,'') AS question,
               COALESCE(correct_answer,'') AS answer
        FROM questions
        UNION ALL
        SELECT 'question_bank:' || id AS uid, id, 'question_bank' AS source,
               COALESCE(NULLIF(TRIM(board),''), 'CBSE') AS board,
               COALESCE(class,'') AS class, COALESCE(subject,'') AS subject,
               COALESCE(chapter,'') AS chapter,
               COALESCE(question_type,'MCQ') AS question_type,
               COALESCE(raw_question_text,'') AS question,
               COALESCE(raw_answer,'') AS answer
        FROM question_bank_items
    ) u""",
    row_pk='uid',
    target_id_sql='u.uid',
    search_columns=('u.question', 'u.chapter', 'u.subject', 'u.answer'),
    filters={
        'board': FilterDef('u.board', op='lower_eq'),
        'class': FilterDef('u.class', custom_fn=_normalize_class_filter('u.class')),
        'subject': FilterDef('u.subject', op='like'),
        'chapter': FilterDef('u.chapter', op='like'),
        'question_type': FilterDef('u.question_type', op='lower_eq'),
        'source': FilterDef('u.source', op='eq'),
    },
    sort_columns={
        'id': 'u.id {dir}',
        'class': 'u.class {dir}, u.subject ASC',
        'subject': 'u.subject {dir}, u.chapter ASC',
        'question_type': 'u.question_type {dir}',
    },
    default_sort='id',
    default_dir='desc',
    roles=('admin',),
    facets_fn=_curriculum_questions_facets,
    detail_fn=_curriculum_question_detail,
)


def _monitoring_facets(conn, session_obj):
    stats_row = conn.execute("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status='In Progress' THEN 1 ELSE 0 END) AS in_progress,
               SUM(CASE WHEN status='Submitted' THEN 1 ELSE 0 END) AS submitted,
               SUM(CASE WHEN status IS NULL OR status='Not Started' THEN 1 ELSE 0 END) AS not_started
        FROM students
    """).fetchone()
    return {
        'classes': _distinct_values(conn, 'students', 'class'),
        'subjects': _distinct_values(conn, 'students', 'subject'),
        'statuses': ['Not Started', 'In Progress', 'Submitted'],
        'stats': dict(stats_row) if stats_row else {},
    }


LISTS['monitoring'] = ListConfig(
    name='monitoring',
    title='Live Exam Monitoring',
    select_sql="""
        s.student_id, s.admission_no, s.name, s.class, COALESCE(s.section,'') AS section,
        s.subject, COALESCE(s.test_no,'') AS test_no, s.ip, s.system_name,
        COALESCE(s.status,'Not Started') AS status, s.exam_started_at,
        s.current_section, s.remaining_seconds, COALESCE(s.pause_status,'') AS pause_status
    """,
    from_sql="students s",
    row_pk='student_id',
    target_id_sql='s.student_id',
    search_columns=('s.name', 's.student_id', 's.admission_no', 's.ip', 's.subject'),
    filters={
        'status': FilterDef("COALESCE(s.status, 'Not Started')", op='eq'),
        'class': FilterDef('s.class', custom_fn=_normalize_class_filter('s.class')),
        'subject': FilterDef('s.subject', op='lower_eq'),
    },
    sort_columns={
        'status': "COALESCE(s.status,'Not Started') {dir}, s.name ASC",
        'name': 's.name {dir}',
        'class': 's.class {dir}, s.section ASC, s.name ASC',
        'exam_started_at': 's.exam_started_at {dir}',
    },
    default_sort='status',
    default_dir='asc',
    roles=('admin', 'teacher'),
    role_scope_fn=_teacher_scope_builder('s.class', 's.subject'),
    facets_fn=_monitoring_facets,
    detail_fn=_students_detail,
)


def _recent_sessions_facets(conn, session_obj):
    return {
        'classes': _distinct_values(conn, 'results', 'class'),
        'sections': _distinct_values(conn, 'results', 'section'),
        'subjects': _distinct_values(conn, 'results', 'subject'),
    }


def _recent_sessions_row_transform(d: Dict[str, Any]) -> Dict[str, Any]:
    sc = d.get('student_count') or 0
    pc = d.get('pass_count') or 0
    d['pass_rate'] = round((pc / sc * 100), 1) if sc > 0 else 0.0
    d['uid'] = f"{d.get('class','')}|{d.get('section','')}|{d.get('subject','')}|{d.get('test_no','')}|{d.get('session_date','')}"
    return d


LISTS['recent_sessions'] = ListConfig(
    name='recent_sessions',
    title='Current & Completed Test Sessions',
    select_sql="""
        r.class,
        COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), '') AS section,
        r.subject,
        COALESCE(NULLIF(r.chapter, ''), 'Test') AS test_no,
        DATE(r.test_date) AS session_date,
        MAX(r.test_date) AS test_date,
        COUNT(DISTINCT r.student_id) AS student_count,
        ROUND(AVG(r.score), 1) AS avg_score,
        ROUND(AVG(r.percentage), 1) AS avg_percentage,
        MAX(r.score) AS max_score,
        MIN(r.score) AS min_score,
        MAX(r.total_questions) AS total_questions,
        SUM(CASE WHEN r.percentage >= 40 THEN 1 ELSE 0 END) AS pass_count
    """,
    from_sql="results r LEFT JOIN students s ON r.student_id = s.student_id",
    where_sql="r.class IS NOT NULL AND r.class != ''",
    group_by_sql="r.class, COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), ''), r.subject, r.chapter, DATE(r.test_date)",
    row_pk='uid',
    search_columns=('r.subject', 'r.chapter', 'r.class'),
    filters={
        'class': FilterDef('r.class', custom_fn=_normalize_class_filter('r.class')),
        'section': FilterDef("COALESCE(NULLIF(r.section, ''), NULLIF(s.section, ''), '')", op='upper_eq'),
        'subject': FilterDef('r.subject', op='lower_eq'),
        'session_date': FilterDef('DATE(r.test_date)', op='date_eq'),
    },
    sort_columns={
        'test_date': 'MAX(r.test_date) {dir}',
        'class': 'r.class {dir}, section ASC',
        'subject': 'r.subject {dir}, MAX(r.test_date) DESC',
        'student_count': 'student_count {dir}',
        'avg_percentage': 'avg_percentage {dir}',
    },
    default_sort='test_date',
    default_dir='desc',
    roles=('admin',),
    row_transform=_recent_sessions_row_transform,
    facets_fn=_recent_sessions_facets,
)


# ---------------------------------------------------------------------------
# Flask API Routes
# ---------------------------------------------------------------------------

@app.route('/admin/api/lists/<list_name>', methods=['GET'])
def api_list_query(list_name: str):
    cfg = LISTS.get(list_name)
    if not cfg:
        return jsonify({'status': 'error', 'message': f"Unknown list '{list_name}'"}), 404
    auth_err = _check_list_access(cfg)
    if auth_err:
        return auth_err
    conn = get_db()
    try:
        params = request.args.to_dict(flat=True)
        payload = query_list(conn, cfg, params, session_obj=session)
        return jsonify(payload)
    finally:
        conn.close()


@app.route('/admin/api/lists/<list_name>/bulk', methods=['POST'])
def api_list_bulk(list_name: str):
    cfg = LISTS.get(list_name)
    if not cfg:
        return jsonify({'status': 'error', 'message': f"Unknown list '{list_name}'"}), 404
    auth_err = _check_list_access(cfg)
    if auth_err:
        return auth_err
    data = request.get_json(silent=True) or {}
    conn = get_db()
    try:
        resp, status_code = execute_bulk_action(
            conn,
            cfg,
            data,
            actor=_current_actor(),
            session_obj=session,
            client_ip=request.remote_addr or '',
        )
        return jsonify(resp), status_code
    finally:
        conn.close()


@app.route('/admin/api/lists/<list_name>/<path:record_id>', methods=['GET'])
def api_list_detail(list_name: str, record_id: str):
    cfg = LISTS.get(list_name)
    if not cfg:
        return jsonify({'status': 'error', 'message': f"Unknown list '{list_name}'"}), 404
    auth_err = _check_list_access(cfg)
    if auth_err:
        return auth_err
    if not cfg.detail_fn:
        return jsonify({'status': 'error', 'message': 'Details view is not configured for this list.'}), 404
    conn = get_db()
    try:
        detail = cfg.detail_fn(conn, record_id, session)
        if not detail:
            return jsonify({'status': 'error', 'message': 'Record not found.'}), 404
        return jsonify({'status': 'success', **detail})
    finally:
        conn.close()

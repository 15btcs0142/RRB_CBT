"""
Test Register Manager for RRB CBT Platform
Provides canonical test number normalization, multi-layer duplicate checking,
next-number sequence suggestion, gap analysis, and schema management.
"""

import io
import re
import os
import sqlite3
import datetime
import unicodedata
from typing import Dict, Any, Optional, List, Tuple


def canonical_test_no(val: Optional[str]) -> str:
    """
    Normalizes a test number into a canonical form:
    - Unicode NFC normalization
    - Devanagari numerals converted to ASCII (०-९ -> 0-9)
    - Lowercase
    - Removes all spaces, hyphens, underscores, dots, and slashes
    - Strips leading zeros inside digit runs (Test01 -> test1, Test002 -> test2, but Test10 -> test10)
    - Keeps solitary 0 if number is 0
    """
    if val is None:
        return ""
    s = unicodedata.normalize("NFC", str(val)).lower().strip()
    devanagari_digits = str.maketrans('०१२३४५६७८९', '0123456789')
    s = s.translate(devanagari_digits)
    # Remove separators
    s = re.sub(r'[\s\-_./]+', '', s)
    # Strip leading zeros in digit sequences (e.g. test01 -> test1, test003 -> test3, test10 stays test10)
    s = re.sub(r'(?<!\d)0+(\d+)', r'\1', s)
    return s


def normalize_class(class_name: Optional[str]) -> str:
    """Normalize class string to clean numeric or standardized form."""
    if not class_name:
        return ""
    s = unicodedata.normalize("NFC", str(class_name)).lower().strip()
    s = re.sub(r'\b(class|grade|th|st|nd|rd)\b', '', s).strip()
    s = re.sub(r'\s+', ' ', s)
    return s


def normalize_subject(subject: Optional[str]) -> str:
    """Normalize subject string for case and whitespace insensitive matching."""
    if not subject:
        return ""
    s = unicodedata.normalize("NFC", str(subject)).lower().strip()
    s = re.sub(r'\s+', ' ', s)
    return s


def normalize_board(board: Optional[str]) -> str:
    """Normalize board name (e.g. CBSE, ICSE)."""
    if not board:
        return "cbse"
    return str(board).strip().lower()


def normalize_section(section: Optional[str]) -> str:
    """Normalize section string."""
    if not section:
        return ""
    return str(section).strip().upper()


def get_db_connection(db_conn=None):
    """Returns an active SQLite connection or opens database.db."""
    if db_conn is not None:
        return db_conn, False
    base_dir = os.path.dirname(os.path.abspath(__file__))
    db_path = os.path.join(base_dir, 'database.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn, True


def ensure_test_register_schema(db_conn=None):
    """
    Ensures all required columns and indexes exist in test_papers table:
    - canonical_test_no TEXT
    - chapter TEXT
    - requested_by_id TEXT
    - requested_by_name TEXT
    - status TEXT DEFAULT 'active'
    Backfills canonical_test_no and chapter, and applies the unique index.
    """
    conn, should_close = get_db_connection(db_conn)
    old_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        c = conn.cursor()

        c.execute("PRAGMA table_info(test_papers)")
        existing_cols = set(r['name'] if isinstance(r, (sqlite3.Row, dict)) else r[1] for r in c.fetchall())

        new_cols = [
            ('canonical_test_no', 'TEXT'),
            ('chapter', 'TEXT'),
            ('requested_by_id', 'TEXT'),
            ('requested_by_name', 'TEXT'),
            ('status', "TEXT DEFAULT 'active'")
        ]

        for col_name, col_type in new_cols:
            if col_name not in existing_cols:
                c.execute(f"ALTER TABLE test_papers ADD COLUMN {col_name} {col_type}")

        # Backfill canonical_test_no where missing
        c.execute("SELECT id, test_no, class, subject FROM test_papers WHERE canonical_test_no IS NULL OR canonical_test_no=''")
        rows_to_backfill = c.fetchall()
        for r in rows_to_backfill:
            t_val = r['test_no'] if isinstance(r, (sqlite3.Row, dict)) else r[1]
            r_id = r['id'] if isinstance(r, (sqlite3.Row, dict)) else r[0]
            c_no = canonical_test_no(t_val)
            c.execute("UPDATE test_papers SET canonical_test_no=? WHERE id=?", (c_no, r_id))

        # Backfill chapter from questions table where chapter is missing in test_papers
        c.execute("SELECT id, class, subject, test_no FROM test_papers WHERE chapter IS NULL OR chapter=''")
        tp_missing_chapter = c.fetchall()
        for tp in tp_missing_chapter:
            tp_cls = tp['class'] if isinstance(tp, (sqlite3.Row, dict)) else tp[1]
            tp_sub = tp['subject'] if isinstance(tp, (sqlite3.Row, dict)) else tp[2]
            tp_no = tp['test_no'] if isinstance(tp, (sqlite3.Row, dict)) else tp[3]
            tp_id = tp['id'] if isinstance(tp, (sqlite3.Row, dict)) else tp[0]
            c.execute("""SELECT chapter FROM questions 
                         WHERE (class=? OR class=?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR chapter=?) 
                           AND chapter IS NOT NULL AND chapter!='' AND chapter!=test_no LIMIT 1""",
                      (tp_cls, normalize_class(tp_cls), tp_sub, tp_no, tp_no))
            q_chap = c.fetchone()
            if q_chap:
                ch_val = q_chap['chapter'] if isinstance(q_chap, (sqlite3.Row, dict)) else q_chap[0]
                if ch_val:
                    c.execute("UPDATE test_papers SET chapter=? WHERE id=?", (ch_val, tp_id))

        # Backfill status based on is_active if status is null or empty
        c.execute("UPDATE test_papers SET status='active' WHERE is_active=1 AND (status IS NULL OR status='')")
        c.execute("UPDATE test_papers SET status='inactive' WHERE is_active=0 AND (status IS NULL OR status='')")

        # Create unique index if not exists: on (canonical_test_no, class, subject)
        try:
            c.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_test_papers_unique_test_no 
                         ON test_papers(canonical_test_no, class, subject)
                         WHERE status != 'deleted'""")
        except Exception as e:
            pass

        conn.commit()
    finally:
        conn.row_factory = old_factory
        if should_close:
            conn.close()


def validate_test_number_availability(
    test_no: str,
    class_name: str,
    subject: str,
    board: Optional[str] = None,
    section: Optional[str] = None,
    exclude_paper_id: Optional[int] = None,
    db_conn=None
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """
    Validates if a test number is available or already used for the given class and subject.
    Returns:
      (True, None) if available
      (False, conflict_details_dict) if duplicate/conflict found
    """
    if not test_no or not str(test_no).strip():
        return False, {"message": "Test number cannot be empty."}

    c_no = canonical_test_no(test_no)
    if not c_no:
        return False, {"message": "Invalid test number format."}

    cls_norm = normalize_class(class_name)
    subj_norm = normalize_subject(subject)

    conn, should_close = get_db_connection(db_conn)
    c = conn.cursor()

    # 1. Check test_papers table
    query = """
        SELECT id, test_no, canonical_test_no, board, class, section, subject, chapter, 
               uploaded_by, uploader_type, requested_by_id, requested_by_name, status, is_active, created_at, paper_type
        FROM test_papers
        WHERE canonical_test_no = ?
          AND (class = ? OR class = ?)
          AND LOWER(TRIM(subject)) = LOWER(TRIM(?))
    """
    params = [c_no, class_name, cls_norm, subject]

    if exclude_paper_id:
        query += " AND id != ?"
        params.append(exclude_paper_id)

    c.execute(query, params)
    row = c.fetchone()

    if row:
        conflict = dict(row)
        # Check if student attempts exist
        c.execute("""SELECT COUNT(DISTINCT student_id) as cnt FROM results 
                     WHERE (class=? OR class=?) AND LOWER(subject)=LOWER(?) AND chapter=?""",
                  (row['class'], cls_norm, row['subject'], row['test_no']))
        res_row = c.fetchone()
        attempts = res_row['cnt'] if res_row else 0
        conflict['student_attempts'] = attempts

        if should_close:
            conn.close()
        return False, conflict

    # 2. Check active scheduled_tests
    c.execute("""
        SELECT id, test_no, board, class, section, subject, scheduled_date, status, created_by, created_at
        FROM scheduled_tests
        WHERE (class=? OR class=?) AND LOWER(TRIM(subject))=LOWER(TRIM(?))
          AND status IN ('active', 'scheduled')
    """, (class_name, cls_norm, subject))
    sched_rows = c.fetchall()
    for sr in sched_rows:
        if canonical_test_no(sr['test_no']) == c_no:
            conflict = dict(sr)
            conflict['source'] = 'scheduled_tests'
            if should_close:
                conn.close()
            return False, conflict

    if should_close:
        conn.close()
    return True, None


def get_used_test_numbers(
    class_name: str,
    subject: str,
    db_conn=None
) -> List[Dict[str, Any]]:
    """
    Returns a sorted list of all used test numbers for a given class + subject
    with comprehensive metadata (chapter, created_at, teacher, status).
    """
    if not class_name or not subject:
        return []

    cls_norm = normalize_class(class_name)
    conn, should_close = get_db_connection(db_conn)
    c = conn.cursor()

    c.execute("""
        SELECT id, test_no, canonical_test_no, board, class, section, subject, chapter,
               uploaded_by, uploader_type, requested_by_name, status, is_active, created_at, paper_type
        FROM test_papers
        WHERE (class = ? OR class = ?) AND LOWER(TRIM(subject)) = LOWER(TRIM(?))
        ORDER BY id ASC
    """, (class_name, cls_norm, subject))
    rows = [dict(r) for r in c.fetchall()]

    if should_close:
        conn.close()

    # Sort numerically by extracted number if available
    def sort_key(item):
        tno = item.get('test_no', '')
        m = re.search(r'(\d+)', tno)
        num = int(m.group(1)) if m else 999999
        return (num, tno.lower())

    return sorted(rows, key=sort_key)


def suggest_next_test_number(
    class_name: str,
    subject: str,
    prefix: str = "Test",
    padding: int = 2,
    db_conn=None
) -> str:
    """
    Analyzes existing test numbers for class + subject and suggests the next sequential number.
    e.g. If Test01 .. Test07 exist, suggests Test08. If none exist, suggests Test01.
    Respects existing padding (e.g. Test01 vs Test1).
    """
    used = get_used_test_numbers(class_name, subject, db_conn=db_conn)
    if not used:
        return f"{prefix}{str(1).zfill(padding)}"

    numbers = []
    has_leading_zero = False

    for item in used:
        tno = item.get('test_no', '')
        # Match pattern like Test01, TEST-02, Test_3
        m = re.search(r'(\d+)', tno)
        if m:
            num_str = m.group(1)
            if num_str.startswith('0') and len(num_str) > 1:
                has_leading_zero = True
            try:
                numbers.append(int(num_str))
            except ValueError:
                pass

    if not numbers:
        return f"{prefix}{str(1).zfill(padding)}"

    max_num = max(numbers)
    next_num = max_num + 1
    pad = padding if (has_leading_zero or padding > 1) else 1
    return f"{prefix}{str(next_num).zfill(pad)}"


def find_sequence_gaps(
    class_name: str,
    subject: str,
    db_conn=None
) -> Dict[str, Any]:
    """
    Analyzes test number sequence for gaps.
    e.g. If Test01, Test02, Test04 exist, reports Test03 as a gap.
    """
    used = get_used_test_numbers(class_name, subject, db_conn=db_conn)
    num_map = {}

    for item in used:
        tno = item.get('test_no', '')
        m = re.search(r'(\d+)', tno)
        if m:
            try:
                n = int(m.group(1))
                num_map[n] = item
            except ValueError:
                pass

    if not num_map:
        return {
            "min_num": 0,
            "max_num": 0,
            "existing_count": 0,
            "missing_numbers": [],
            "items": []
        }

    min_n = min(num_map.keys())
    max_n = max(num_map.keys())

    missing = []
    # Check sequence from 1 to max_n
    for i in range(1, max_n + 1):
        if i not in num_map:
            missing.append(f"Test{str(i).zfill(2)}")

    return {
        "min_num": min_n,
        "max_num": max_n,
        "existing_count": len(num_map),
        "missing_numbers": missing,
        "items": used
    }


def get_active_teachers_list(db_conn=None) -> List[Dict[str, Any]]:
    """Returns list of active teachers for autocomplete from teachers table."""
    conn, should_close = get_db_connection(db_conn)
    c = conn.cursor()
    c.execute("SELECT id, name, email, mobile FROM teachers WHERE status='active' ORDER BY name ASC")
    teachers = [dict(r) for r in c.fetchall()]
    if should_close:
        conn.close()
    return teachers


def count_student_attempts_for_test(
    class_name: str,
    subject: str,
    test_no: str,
    db_conn=None
) -> int:
    """Returns count of student results/attempts associated with a test."""
    conn, should_close = get_db_connection(db_conn)
    c = conn.cursor()
    cls_norm = normalize_class(class_name)

    c.execute("""
        SELECT COUNT(DISTINCT student_id) as cnt FROM results
        WHERE (class=? OR class=?) AND LOWER(subject)=LOWER(?) AND chapter=?
    """, (class_name, cls_norm, subject, test_no))
    row = c.fetchone()
    res_cnt = row['cnt'] if row else 0

    c.execute("""
        SELECT COUNT(DISTINCT student_id) as cnt FROM students
        WHERE (class=? OR class=?) AND LOWER(subject)=LOWER(?) AND test_no=?
    """, (class_name, cls_norm, subject, test_no))
    st_row = c.fetchone()
    st_cnt = st_row['cnt'] if st_row else 0

    if should_close:
        conn.close()
    return max(res_cnt, st_cnt)


def get_test_register_records(
    filters: Optional[Dict[str, Any]] = None,
    db_conn=None
) -> Dict[str, Any]:
    """
    Retrieves filtered test register records, newest first, with author, teacher requested,
    status, student attempts count, and global stats.
    """
    filters = filters or {}
    conn, should_close = get_db_connection(db_conn)
    c = conn.cursor()

    base_query = """
        SELECT tp.*, t.name as teacher_creator_name
        FROM test_papers tp
        LEFT JOIN teachers t ON (tp.uploaded_by = CAST(t.id AS TEXT) OR tp.uploaded_by = t.id)
        WHERE 1=1
    """
    params = []

    if filters.get('board'):
        base_query += " AND LOWER(TRIM(tp.board)) = LOWER(TRIM(?))"
        params.append(filters['board'])

    if filters.get('class'):
        cls = filters['class'].strip()
        cls_norm = normalize_class(cls)
        base_query += " AND (tp.class = ? OR tp.class = ?)"
        params.extend([cls, cls_norm])

    if filters.get('section'):
        base_query += " AND UPPER(TRIM(tp.section)) = UPPER(TRIM(?))"
        params.append(filters['section'])

    if filters.get('subject'):
        base_query += " AND LOWER(TRIM(tp.subject)) = LOWER(TRIM(?))"
        params.append(filters['subject'])

    if filters.get('status'):
        st = filters['status'].strip().lower()
        if st == 'active':
            base_query += " AND (tp.status = 'active' OR (tp.status IS NULL AND tp.is_active = 1))"
        elif st == 'deleted':
            base_query += " AND tp.status = 'deleted'"
        elif st == 'inactive':
            base_query += " AND (tp.status = 'inactive' OR (tp.status IS NULL AND tp.is_active = 0))"
        else:
            base_query += " AND LOWER(tp.status) = LOWER(?)"
            params.append(st)

    if filters.get('paper_type'):
        base_query += " AND LOWER(tp.paper_type) = LOWER(?)"
        params.append(filters['paper_type'])

    if filters.get('teacher'):
        t_term = f"%{filters['teacher'].strip()}%"
        base_query += " AND (tp.requested_by_name LIKE ? OR t.name LIKE ? OR (tp.uploaded_by = 'admin' AND LOWER(?) LIKE '%admin%'))"
        params.extend([t_term, t_term, filters['teacher'].strip()])

    if filters.get('date_from'):
        base_query += " AND date(tp.created_at) >= date(?)"
        params.append(filters['date_from'])

    if filters.get('date_to'):
        base_query += " AND date(tp.created_at) <= date(?)"
        params.append(filters['date_to'])

    if filters.get('search'):
        term = f"%{filters['search'].strip()}%"
        base_query += " AND (tp.test_no LIKE ? OR tp.chapter LIKE ? OR tp.subject LIKE ? OR tp.requested_by_name LIKE ? OR t.name LIKE ?)"
        params.extend([term, term, term, term, term])

    base_query += " ORDER BY tp.created_at DESC, tp.id DESC"

    c.execute(base_query, params)
    raw_rows = c.fetchall()

    records = []
    today_str = datetime.date.today().strftime('%Y-%m-%d')
    today_count = 0
    active_count = 0
    deleted_count = 0

    for r in raw_rows:
        d = dict(r)
        if d.get('uploader_type') == 'admin' or d.get('uploaded_by') == 'admin':
            d['created_by_display'] = 'Admin'
        elif d.get('teacher_creator_name'):
            d['created_by_display'] = d['teacher_creator_name']
        else:
            d['created_by_display'] = d.get('uploaded_by') or 'Unknown'

        # Student attempts count
        attempts = count_student_attempts_for_test(d['class'], d['subject'], d['test_no'], db_conn=conn)
        d['student_attempts'] = attempts

        status = d.get('status') or ('active' if d.get('is_active') else 'inactive')
        d['display_status'] = status
        if status == 'active':
            active_count += 1
        elif status == 'deleted':
            deleted_count += 1

        cat = d.get('created_at') or ''
        if cat.startswith(today_str):
            today_count += 1
            d['is_today'] = True
        else:
            d['is_today'] = False

        records.append(d)

    c.execute("SELECT COUNT(*) as total FROM test_papers")
    tot_row = c.fetchone()
    total_in_db = tot_row['total'] if tot_row else len(records)

    c.execute("SELECT COUNT(*) as cnt FROM test_papers WHERE date(created_at) = date('now', 'localtime')")
    tod_row = c.fetchone()
    all_today_count = tod_row['cnt'] if tod_row else today_count

    if should_close:
        conn.close()

    return {
        'records': records,
        'filtered_count': len(records),
        'total_count': total_in_db,
        'today_count': all_today_count,
        'active_count': active_count,
        'deleted_count': deleted_count
    }


def export_test_register_to_excel(filters: Optional[Dict[str, Any]] = None, db_conn=None) -> io.BytesIO:
    """Generates a professional Excel workbook for the filtered test register."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    data = get_test_register_records(filters, db_conn=db_conn)
    records = data['records']

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Test Register"
    ws.views.sheetView[0].showGridLines = True

    # Title block
    ws.merge_cells("A1:N1")
    title_cell = ws["A1"]
    title_cell.value = "RRB CBT - OFFICIAL TEST REGISTER"
    title_cell.font = Font(name="Segoe UI", size=15, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36

    # Subtitle / Export metadata
    ws.merge_cells("A2:N2")
    sub_cell = ws["A2"]
    now_str = datetime.datetime.now().strftime("%d %b %Y, %I:%M %p")
    sub_cell.value = f"Exported on {now_str} | Total Records: {len(records)}"
    sub_cell.font = Font(name="Segoe UI", size=10, italic=True, color="475569")
    sub_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # Headers
    headers = [
        ("ID", 8),
        ("Test No", 14),
        ("Board", 10),
        ("Class", 10),
        ("Sec", 8),
        ("Subject", 24),
        ("Chapter / Topics", 32),
        ("Type", 16),
        ("Questions", 12),
        ("Created By", 18),
        ("Requested By", 18),
        ("Created At", 20),
        ("Status", 12),
        ("Attempts", 10),
    ]

    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )

    ws.row_dimensions[4].height = 26
    for col_idx, (hdr, width) in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=hdr)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width

    # Rows
    regular_font = Font(name="Segoe UI", size=10)
    bold_font = Font(name="Segoe UI", size=10, bold=True)
    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

    row_num = 5
    for r in records:
        ws.row_dimensions[row_num].height = 22
        fill = zebra_fill if row_num % 2 == 0 else white_fill

        values = [
            r.get('id', ''),
            r.get('test_no', ''),
            r.get('board', 'CBSE') or 'CBSE',
            r.get('class', ''),
            r.get('section', '') or '—',
            r.get('subject', ''),
            r.get('chapter', '') or '—',
            r.get('paper_type', 'MCQ') or 'MCQ',
            r.get('question_count', 0),
            r.get('created_by_display', 'Admin'),
            r.get('requested_by_name', '') or '—',
            r.get('created_at', ''),
            r.get('display_status', 'active').capitalize(),
            r.get('student_attempts', 0)
        ]

        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=row_num, column=col_idx, value=val)
            cell.font = bold_font if col_idx == 2 else regular_font
            cell.fill = fill
            cell.border = thin_border
            if col_idx in (1, 3, 4, 5, 8, 9, 12, 13, 14):
                cell.alignment = center_align
            else:
                cell.alignment = left_align

        row_num += 1

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


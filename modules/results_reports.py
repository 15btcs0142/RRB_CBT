"""Auto-modularized from app.py -> modules/results_reports.py"""

import base64
import datetime
import html as _html
import json
import openpyxl
import os
from flask import flash, jsonify, make_response, redirect, render_template, request, send_file, session, url_for
from test_register_manager import canonical_test_no
from weasyprint import HTML
from core.ai_providers import batch_ensure_paper_explanations
from core.auth import admin_required, student_required, teacher_has_access, teacher_required
from core.database import get_db, get_setting, get_site_config, log_audit_event
from core.extensions import app
from core.utils import _fetch_paper_questions, render_unmatched_answers_view, score_student_question


@app.route('/api/class_report/subjects')


def api_class_report_subjects():
    """Return list of subjects available across test_papers, questions, and results for a given class & section."""
    class_ = request.args.get('class', '').strip()
    section = request.args.get('section', '').strip()
    if not class_:
        return jsonify({'subjects': []})
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    teacher_id = session.get('teacher_id')
    is_admin = session.get('admin_logged_in')
    if teacher_id and not is_admin:
        c.execute("SELECT subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=? AND (class=? OR class LIKE ?)",
                  (teacher_id, class_, f"%{clean_cls}%"))
        t_rows = [dict(r) for r in c.fetchall()]
        is_ct = any(r.get('is_class_teacher') for r in t_rows)
        t_subjs = sorted(list(set([r['subject'] for r in t_rows if r.get('subject')])))
        if not is_ct and t_subjs:
            conn.close()
            return jsonify({'subjects': t_subjs})
    # Admin or Class Teacher: Query distinct subjects across test_papers, questions, and results
    c.execute("""SELECT DISTINCT subject FROM test_papers WHERE (class=? OR class LIKE ?)
                 UNION
                 SELECT DISTINCT subject FROM questions WHERE (class=? OR class LIKE ?)
                 UNION
                 SELECT DISTINCT subject FROM results WHERE (class=? OR class LIKE ?)""",
              (class_, f"%{clean_cls}%", class_, f"%{clean_cls}%", class_, f"%{clean_cls}%"))
    subjects = sorted(list(set(r['subject'] for r in c.fetchall() if r['subject'])))
    conn.close()
    return jsonify({'subjects': subjects})



@app.route('/api/class_report/test_numbers')


def api_class_report_test_numbers():
    """Return list of test numbers created for a given class, section and subject across test_papers, questions, and results."""
    class_ = request.args.get('class', '').strip()
    section = request.args.get('section', '').strip()
    subject = request.args.get('subject', '').strip()
    if not class_ or not subject:
        return jsonify({'test_numbers': []})
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    # Query created test numbers from test_papers, questions (chapter & test_no), and results
    c.execute("""SELECT DISTINCT test_no as tn FROM test_papers WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no IS NOT NULL AND test_no != ''
                 UNION
                 SELECT DISTINCT chapter as tn FROM questions WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND chapter IS NOT NULL AND chapter != ''
                 UNION
                 SELECT DISTINCT test_no as tn FROM questions WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no IS NOT NULL AND test_no != ''
                 UNION
                 SELECT DISTINCT chapter as tn FROM results WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND chapter IS NOT NULL AND chapter != ''""",
              (class_, f"%{clean_cls}%", subject,
               class_, f"%{clean_cls}%", subject,
               class_, f"%{clean_cls}%", subject,
               class_, f"%{clean_cls}%", subject))
    test_numbers = sorted(list(set(r['tn'] for r in c.fetchall() if r['tn'])))
    conn.close()
    return jsonify({'test_numbers': test_numbers})



@app.route('/api/results/filters')


def api_results_filters():
    """Return distinct classes, sections, subjects, test_numbers from results."""
    conn = get_db()
    c = conn.cursor()
    # Classes from results
    c.execute("SELECT DISTINCT class FROM results WHERE class IS NOT NULL AND class != '' ORDER BY class")
    classes = [r['class'] for r in c.fetchall()]
    # Sections from students (join with results)
    c.execute("""SELECT DISTINCT s.section FROM results r
                 JOIN students s ON r.student_id = s.student_id
                 WHERE s.section IS NOT NULL AND s.section != ''
                 ORDER BY s.section""")
    sections = [r['section'] for r in c.fetchall()]
    # Subjects from results
    c.execute("SELECT DISTINCT subject FROM results WHERE subject IS NOT NULL AND subject != '' ORDER BY subject")
    subjects = [r['subject'] for r in c.fetchall()]
    # Test numbers (chapter) from results
    c.execute("SELECT DISTINCT chapter FROM results WHERE chapter IS NOT NULL AND chapter != '' ORDER BY chapter")
    test_numbers = [r['chapter'] for r in c.fetchall()]
    conn.close()
    return jsonify({
        'classes': classes,
        'sections': sections,
        'subjects': subjects,
        'test_numbers': test_numbers
    })



@app.route('/api/results/summary')


def api_results_summary():
    """Return aggregated summary per class, section, subject, test_no."""
    conn = get_db()
    c = conn.cursor()
    query = """
        SELECT
            r.class,
            COALESCE(r.section, s.section, '') as section,
            r.subject,
            r.chapter as test_no,
            COUNT(DISTINCT r.student_id) as student_count,
            AVG(r.score) as avg_score,
            MAX(r.score) as max_score,
            MIN(r.score) as min_score
        FROM results r
        LEFT JOIN students s ON r.student_id = s.student_id
        WHERE r.class IS NOT NULL AND r.class != ''
          AND r.subject IS NOT NULL AND r.subject != ''
        GROUP BY r.class, COALESCE(r.section, s.section, ''), r.subject, r.chapter
        ORDER BY r.class, COALESCE(r.section, s.section, ''), r.subject, r.chapter
    """
    c.execute(query)
    rows = c.fetchall()
    summary = [dict(row) for row in rows]
    # Total registered students from students table
    c.execute("SELECT COUNT(*) as total FROM students")
    total_st_row = c.fetchone()
    c.execute("SELECT COUNT(DISTINCT student_id) as total_res FROM results")
    total_res_row = c.fetchone()
    total_students = max(total_st_row['total'] if total_st_row else 0, total_res_row['total_res'] if total_res_row else 0)
    conn.close()
    return jsonify({
        'summary': summary,
        'total_students': total_students
    })



@app.route('/admin/results')


def results_page():
    """
    Render the results page showing all test results. Accessible to both Admin and Teacher roles.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    return render_template('results.html',
                           is_admin=bool(session.get('admin_logged_in')),
                           is_teacher=bool(session.get('teacher_logged_in')))



@app.route('/admin/results/data')


def results_data():
    """
    API endpoint to fetch results data with filtering. Accessible to both Admin and Teacher roles.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    """
    API endpoint to fetch results data with filtering:
    class, section (via join), subject, test_no (chapter).
    """
    class_filter   = request.args.get('class', '')
    section_filter = request.args.get('section', '')
    subject_filter = request.args.get('subject', '')
    test_filter    = request.args.get('test_no', '')
    conn = get_db()
    c = conn.cursor()
    query = """
        SELECT
            r.id, r.student_id, r.name, r.class, r.subject,
            r.score, r.total_questions, r.percentage, r.test_date,
            r.chapter, r.section_breakdown,
            COALESCE(r.section, s.section, '') as section,
            s.exam_started_at
        FROM results r
        LEFT JOIN students s ON r.student_id = s.student_id
        WHERE r.id IN (
            SELECT MAX(id) FROM results GROUP BY student_id, LOWER(subject), COALESCE(chapter, '')
        )
    """
    params = []
    if class_filter:
        query += " AND r.class = ?"
        params.append(class_filter)
    if section_filter:
        query += " AND COALESCE(r.section, s.section, '') = ?"
        params.append(section_filter)
    if subject_filter:
        query += " AND r.subject = ?"
        params.append(subject_filter)
    if test_filter:
        query += " AND r.chapter = ?"
        params.append(test_filter)
    query += " ORDER BY r.test_date DESC, r.class, r.subject, r.name"
    c.execute(query, params)
    results = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(results)



@app.route('/admin/results_filter')


@admin_required


def results_filter():
    """
    Render the advanced results filter and export page.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class FROM results WHERE class IS NOT NULL AND class != '' UNION SELECT DISTINCT class FROM questions WHERE class IS NOT NULL AND class != '' ORDER BY class")
    classes = [dict(r)['class'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT subject FROM results WHERE subject IS NOT NULL AND subject != '' UNION SELECT DISTINCT subject FROM questions WHERE subject IS NOT NULL AND subject != '' ORDER BY subject")
    subjects = [dict(r)['subject'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT section FROM students WHERE section IS NOT NULL AND section != '' ORDER BY section")
    sections = [dict(r)['section'] for r in c.fetchall()]
    conn.close()
    return render_template('results_filter.html', classes=classes, subjects=subjects, sections=sections)



@app.route('/admin/export_results_page')


@admin_required


def export_results_page():
    """
    Render the page for exporting results.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class FROM students ORDER BY class")
    classes = [row['class'] for row in c.fetchall()]
    c.execute("SELECT DISTINCT subject FROM students ORDER BY subject")
    subjects = [row['subject'] for row in c.fetchall()]
    c.execute("SELECT DISTINCT section FROM students WHERE section IS NOT NULL AND section != '' ORDER BY section")
    sections = [row['section'] for row in c.fetchall()]
    conn.close()
    return render_template('export_results_filter.html', classes=classes, subjects=subjects, sections=sections)



@app.route('/admin/export/results')


@admin_required


def export_results():
    """
    Export results to Excel, PDF, or JSON (preview) with filters and sorting.
    """

    # ── Parse filters & sorting ────────────────────────────────────────
    class_filter   = request.args.get('class', '')
    section_filter = request.args.get('section', '')
    subject_filter = request.args.get('subject', '')
    test_filter    = request.args.get('test_no', '')
    start_date     = request.args.get('start_date', '')
    end_date       = request.args.get('end_date', '')
    single_date    = request.args.get('date', '')
    format_type    = request.args.get('format', 'excel')  # 'excel', 'pdf', 'json'
    sort_by        = request.args.get('sort_by', 'rank')   # 'rank', 'name', 'student_id', 'score', 'percentage', 'class', 'test_date'
    sort_order     = request.args.get('sort_order', 'asc') # 'asc', 'desc'
    conn = get_db()
    c = conn.cursor()

    # ── Build query ────────────────────────────────────────────────────
    query = '''
        SELECT
            s.student_id,
            s.name,
            s.class,
            COALESCE(s.section, '') as section,
            s.subject,
            COALESCE(NULLIF(r.chapter,''), NULLIF(s.test_no,''), '—') as test_no,
            COALESCE(r.score, 0) as score,
            COALESCE(r.total_questions, 0) as total_questions,
            COALESCE(r.percentage, 0.0) as percentage,
            COALESCE(r.test_date, s.exam_started_at) as test_date,
            s.exam_started_at
        FROM students s
        LEFT JOIN results r ON r.id = (
            SELECT id FROM results 
            WHERE student_id = s.student_id 
              AND (LOWER(subject) = LOWER(s.subject) OR subject IS NULL OR subject = '')
              AND (chapter = s.test_no OR chapter IS NULL OR chapter = '' OR s.test_no IS NULL OR s.test_no = '')
            ORDER BY id DESC LIMIT 1
        )
        WHERE 1=1
    '''
    params = []
    if class_filter and class_filter != 'All':
        clean_cls = class_filter.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        query += " AND (s.class = ? OR s.class LIKE ? OR r.class = ? OR r.class LIKE ?)"
        params.extend([class_filter, f"%{clean_cls}%", class_filter, f"%{clean_cls}%"])
    if section_filter and section_filter != 'All':
        query += " AND LOWER(COALESCE(s.section, '')) = LOWER(?)"
        params.append(section_filter.strip())
    if subject_filter and subject_filter != 'All':
        query += " AND LOWER(COALESCE(s.subject, r.subject)) = LOWER(?)"
        params.append(subject_filter.strip())
    if test_filter and test_filter != '' and test_filter != 'All':
        query += " AND (r.chapter = ? OR s.test_no = ?)"
        params.extend([test_filter, test_filter])
    if single_date:
        query += " AND DATE(COALESCE(r.test_date, s.exam_started_at)) = ?"
        params.append(single_date)
    else:
        if start_date:
            query += " AND DATE(COALESCE(r.test_date, s.exam_started_at)) >= ?"
            params.append(start_date)
        if end_date:
            query += " AND DATE(COALESCE(r.test_date, s.exam_started_at)) <= ?"
            params.append(end_date)
    query += " ORDER BY LOWER(TRIM(s.name)) ASC, s.student_id ASC"
    c.execute(query, params)
    rows = c.fetchall()
    seen = set()
    deduped_results = []
    for row in rows:
        r_dict = dict(row)
        key = (r_dict['student_id'], r_dict['subject'], r_dict['test_no'])
        if key not in seen:
            seen.add(key)
            deduped_results.append(r_dict)
    results = deduped_results
    conn.close()

    # ─── Compute Ranks (based on score & percentage DESC) ───────────────
    rank_pool = sorted(
        results,
        key=lambda x: (float(x.get('percentage') or 0.0), float(x.get('score') or 0.0)),
        reverse=True
    )
    current_rank = 0
    prev_metric = None
    for idx, item in enumerate(rank_pool):
        metric = (round(float(item.get('percentage') or 0.0), 2), round(float(item.get('score') or 0.0), 2))
        if metric != prev_metric:
            current_rank = idx + 1
            prev_metric = metric
        item['rank'] = current_rank

    # ─── Multi-column Sorting ───────────────────────────────────────────
    is_desc = (sort_order.lower() == 'desc')
    if sort_by == 'rank':
        results.sort(key=lambda x: (int(x.get('rank') or 999999), (x.get('name') or '').strip().lower()), reverse=is_desc)
    elif sort_by == 'student_id':
        results.sort(key=lambda x: (x.get('student_id') or '').strip().lower(), reverse=is_desc)
    elif sort_by == 'name':
        results.sort(key=lambda x: (x.get('name') or '').strip().lower(), reverse=is_desc)
    elif sort_by == 'percentage':
        results.sort(key=lambda x: (float(x.get('percentage') or 0.0), float(x.get('score') or 0.0)), reverse=is_desc)
    elif sort_by == 'score':
        results.sort(key=lambda x: (float(x.get('score') or 0.0), float(x.get('percentage') or 0.0)), reverse=is_desc)
    elif sort_by == 'class':
        results.sort(key=lambda x: (str(x.get('class') or '').lower(), str(x.get('section') or '').lower(), (x.get('name') or '').lower()), reverse=is_desc)
    elif sort_by == 'subject':
        results.sort(key=lambda x: ((x.get('subject') or '').lower(), (x.get('name') or '').lower()), reverse=is_desc)
    elif sort_by == 'test_no':
        results.sort(key=lambda x: ((x.get('test_no') or '').lower(), int(x.get('rank') or 999999)), reverse=is_desc)
    elif sort_by == 'test_date':
        results.sort(key=lambda x: str(x.get('test_date') or x.get('exam_started_at') or ''), reverse=is_desc)
    else:
        results.sort(key=lambda x: (int(x.get('rank') or 999999), (x.get('name') or '').strip().lower()), reverse=is_desc)
    total_students = len(results)

    # ─── JSON (Preview) ──────────────────────────────────────────────────
    if format_type == 'json':
        return jsonify({'results': results, 'count': total_students})

    # ─── Common metadata ────────────────────────────────────────────────
    school_name = get_setting('school_name', 'RRB Group of Schools')
    class_display = class_filter if class_filter and class_filter != 'All' else "All Classes"
    section_display = section_filter if section_filter and section_filter != 'All' else "All Sections"
    subject_display = subject_filter if subject_filter and subject_filter != 'All' else "All Subjects"
    test_display = test_filter if test_filter else "All Tests"
    if single_date:
        date_display = single_date
    elif start_date and end_date:
        date_display = f"{start_date} to {end_date}"
    elif start_date:
        date_display = f"From {start_date}"
    elif end_date:
        date_display = f"Up to {end_date}"
    else:
        date_display = "All Dates"
    export_time = datetime.datetime.now().strftime('%d-%m-%Y %H:%M')

    # ─── PDF Export ──────────────────────────────────────────────────────
    if format_type == 'pdf':
        # Build logo base64 if exists
        logo_path = get_setting('logo_path', '')
        logo_base64 = None
        if logo_path:
            abs_path = os.path.join(app.static_folder, logo_path)
            if os.path.exists(abs_path):
                with open(abs_path, "rb") as f:
                    logo_bytes = f.read()
                    ext = os.path.splitext(abs_path)[1].lower()
                    mime = "image/png" if ext == ".png" else "image/jpeg"
                    logo_base64 = f"data:{mime};base64,{base64.b64encode(logo_bytes).decode()}"
        rendered = render_template('export_results_pdf.html',
            school_name=school_name,
            logo_base64=logo_base64,
            class_display=class_display,
            section_display=section_display,
            subject_display=subject_display,
            test_display=test_display,
            date_display=date_display,
            export_time=export_time,
            total_students=total_students,
            results=results
        )
        if request.args.get('download') == 'pdf':
            pdf = HTML(string=rendered).write_pdf()
            response = make_response(pdf)
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename=export_results_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf'
            return response
        return rendered

    # ─── Excel Export (default) ─────────────────────────────────────────
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Exam Results"
    # Header rows
    ws.merge_cells('A1:I1')
    ws['A1'].value = school_name
    ws['A1'].font = openpyxl.styles.Font(bold=True, size=16)
    ws['A1'].alignment = openpyxl.styles.Alignment(horizontal='center')
    ws.merge_cells('A2:I2')
    ws['A2'].value = f"Class: {class_display}  |  Section: {section_display}  |  Subject: {subject_display}  |  Test: {test_display}"
    ws['A2'].font = openpyxl.styles.Font(bold=True, size=12)
    ws['A2'].alignment = openpyxl.styles.Alignment(horizontal='center')
    ws.merge_cells('A3:I3')
    ws['A3'].value = f"Date: {date_display}  |  Total Students: {total_students}  |  Sorted By: {sort_by.upper()} ({sort_order.upper()})  |  Generated: {export_time}"
    ws['A3'].font = openpyxl.styles.Font(italic=True)
    ws['A3'].alignment = openpyxl.styles.Alignment(horizontal='center')
    ws.append([])
    headers = ['Rank', 'Student ID', 'Name', 'Class', 'Section', 'Subject', 'Test No', 'Score', 'Percentage']
    header_row = 5
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=header)
        cell.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
        cell.fill = openpyxl.styles.PatternFill(start_color="2E7D32", end_color="2E7D32", fill_type="solid")
        cell.alignment = openpyxl.styles.Alignment(horizontal='center')
    for row_idx, row in enumerate(results, start=header_row + 1):
        ws.cell(row=row_idx, column=1, value=row.get('rank', '—'))
        ws.cell(row=row_idx, column=2, value=row['student_id'])
        ws.cell(row=row_idx, column=3, value=row['name'])
        ws.cell(row=row_idx, column=4, value=row['class'])
        ws.cell(row=row_idx, column=5, value=row.get('section', 'N/A'))
        ws.cell(row=row_idx, column=6, value=row['subject'])
        ws.cell(row=row_idx, column=7, value=row.get('test_no', 'N/A'))
        ws.cell(row=row_idx, column=8, value=f"{row['score']}/{row['total_questions']}" if row['total_questions'] else row['score'])
        ws.cell(row=row_idx, column=9, value=f"{row['percentage']:.1f}%" if row['percentage'] else 'N/A')
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 15
    ws.column_dimensions['C'].width = 25
    ws.column_dimensions['D'].width = 10
    ws.column_dimensions['E'].width = 10
    ws.column_dimensions['F'].width = 15
    ws.column_dimensions['G'].width = 12
    ws.column_dimensions['H'].width = 12
    ws.column_dimensions['I'].width = 12
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    file_parts = []
    file_parts.append(class_filter if class_filter and class_filter != 'All' else 'all')
    file_parts.append(subject_filter if subject_filter and subject_filter != 'All' else 'all')
    if start_date and end_date:
        file_parts.append(f"{start_date}_to_{end_date}")
    elif start_date:
        file_parts.append(f"from_{start_date}")
    elif end_date:
        file_parts.append(f"to_{end_date}")
    else:
        file_parts.append("all_dates")
    file_parts.append(f"sort_{sort_by}_{sort_order}")
    file_parts.append(timestamp)
    filename = f"results_{'_'.join(file_parts)}.xlsx"
    filepath = os.path.join(app.config['EXPORT_FOLDER'], filename)
    wb.save(filepath)
    return send_file(filepath, as_attachment=True, download_name=filename)



@app.route('/admin/student/responses/<student_id>')


@admin_required


def view_student_responses(student_id):
    """
    Render page to view all responses of a specific student.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        return "Student not found", 404
    log_audit_event('admin', 'admin', 'STUDENT_RESULT_VIEW', 'students', student_id, request.remote_addr)
    # Fetch questions, prioritizing shuffled_questions for exact student exam sequence & multi-section support
    c.execute("""
        SELECT q.id, q.question, q.option_a, q.option_b, q.option_c, q.option_d, q.correct_answer, q.question_type,
               q.section_id, ts.section_name
        FROM shuffled_questions sq
        JOIN questions q ON sq.question_id = q.id
        LEFT JOIN test_sections ts ON q.section_id = ts.id
        WHERE sq.student_id = ?
        ORDER BY sq.shuffled_index
    """, (student_id,))
    questions = c.fetchall()
    test_no = (student['test_no'] if ('test_no' in student.keys() and student['test_no']) else '').strip()
    if not questions:
        if test_no:
            c.execute("SELECT id, question, option_a, option_b, option_c, option_d, correct_answer, question_type, NULL as section_id, '' as section_name FROM questions WHERE class=? AND subject=? AND (test_no=? OR chapter=?) ORDER BY id",
                      (student['class'], student['subject'], test_no, test_no))
        else:
            c.execute("SELECT id, question, option_a, option_b, option_c, option_d, correct_answer, question_type, NULL as section_id, '' as section_name FROM questions WHERE class=? AND subject=? ORDER BY id",
                      (student['class'], student['subject']))
        questions = c.fetchall()
    questions = [dict(q) for q in questions]
    c.execute("SELECT section_breakdown FROM results WHERE student_id=? ORDER BY id DESC LIMIT 1", (student_id,))
    res_row = c.fetchone()
    section_breakdown = []
    if res_row and res_row['section_breakdown']:
        try:
            section_breakdown = json.loads(res_row['section_breakdown'])
        except Exception:
            section_breakdown = []
    c.execute("SELECT question_id, selected_option FROM responses WHERE student_id=?", (student_id,))
    responses = {row['question_id']: row['selected_option'] for row in c.fetchall()}
    # Fetch coding submissions & approved coding questions for this student
    clean_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    c.execute("SELECT * FROM coding_submissions WHERE student_id=? ORDER BY question_id", (student_id,))
    coding_subs = {row['question_id']: dict(row) for row in c.fetchall()}
    c.execute("""SELECT id, title, problem_statement, constraints, sample_input, sample_output, total_marks 
                 FROM coding_questions 
                 WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR topic=? OR test_no='') AND approved=1
                 ORDER BY id""",
              (student['class'], f"%{clean_cls}%", student['subject'], test_no, test_no))
    coding_qs = [dict(r) for r in c.fetchall()]
    # conn.close() moved after question scoring loop
    question_data = []
    for q in questions:
        selected = responses.get(q['id'], '')
        is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
            q, selected, conn, pos_m=1.0, neg_m=0.0, neg_enabled=False
        )
        sec_name = ''
        try:
            sec_name = q['section_name'] or ''
        except Exception:
            pass
        question_data.append({
            'id': q['id'],
            'question': q['question'],
            'question_type': q.get('question_type') or 'MCQ',
            'section_name': sec_name,
            'options': {
                'A': q.get('option_a', ''),
                'B': q.get('option_b', ''),
                'C': q.get('option_c', ''),
                'D': q.get('option_d', '')
            },
            'correct': cor_display or '—',
            'selected': selected,
            'is_correct': is_cor
        })
    coding_responses = []
    for q in coding_qs:
        sub = coding_subs.get(q['id'])
        case_results = []
        if sub and sub.get('stdout_output'):
            try:
                case_results = json.loads(sub['stdout_output'])
            except Exception:
                case_results = []
        coding_responses.append({
            'id': q['id'],
            'title': q['title'],
            'problem_statement': q['problem_statement'],
            'total_marks': float(q['total_marks'] or 10.0),
            'submitted': bool(sub),
            'language': sub['language'] if sub else 'N/A',
            'code': sub['code'] if sub else '',
            'status': sub['status'] if sub else 'Unattempted',
            'test_cases_passed': sub['test_cases_passed'] if sub else 0,
            'total_test_cases': sub['total_test_cases'] if sub else 0,
            'marks_awarded': float(sub['marks_awarded']) if sub else 0.0,
            'case_results': case_results
        })
    conn.close()
    return render_template('student_responses.html', student=student, questions=question_data, coding_responses=coding_responses, section_breakdown=section_breakdown)



@app.route('/api/admin/results/get_classes')


@admin_required


def api_get_classes():
    """
    API endpoint to get all classes with results.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class FROM results WHERE class IS NOT NULL AND class != '' ORDER BY class")
    classes = [row['class'] for row in c.fetchall()]
    conn.close()
    return jsonify({'classes': classes})



@app.route('/api/admin/results/get_subjects/<class_name>')


@admin_required


def api_get_subjects(class_name):
    """
    API endpoint to get subjects for a specific class.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT subject FROM results WHERE class=? AND subject IS NOT NULL AND subject != '' ORDER BY subject", (class_name,))
    subjects = [row['subject'] for row in c.fetchall()]
    conn.close()
    return jsonify({'subjects': subjects})



@app.route('/api/admin/results/get_test_numbers/<class_name>/<subject_name>')


@admin_required


def api_get_test_numbers(class_name, subject_name):
    """
    API endpoint to get test numbers for a specific class and subject.
    """
    conn = get_db()
    c = conn.cursor()
    # Get test_no from chapters (stored in results.chapter)
    c.execute("SELECT DISTINCT chapter FROM results WHERE class=? AND subject=? AND chapter IS NOT NULL AND chapter != '' ORDER BY chapter", 
              (class_name, subject_name))
    test_numbers = [row['chapter'] for row in c.fetchall()]
    conn.close()
    return jsonify({'test_numbers': test_numbers})



@app.route('/api/admin/results/get_dates/<class_name>/<subject_name>/<test_no>')


@admin_required


def api_get_dates(class_name, subject_name, test_no):
    """
    API endpoint to get test dates for a specific class, subject, and test number.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT DISTINCT DATE(test_date) as date FROM results 
                 WHERE class=? AND subject=? AND chapter=? 
                 ORDER BY test_date DESC""", 
              (class_name, subject_name, test_no))
    dates = [row['date'] for row in c.fetchall()]
    conn.close()
    return jsonify({'dates': dates})



@app.route('/api/admin/results/get_filtered_results')


@admin_required


def api_get_filtered_results():
    """
    API endpoint to get filtered results based on class, subject, test_no, and date.
    """
    class_name = request.args.get('class', '')
    subject_name = request.args.get('subject', '')
    test_no = request.args.get('test_no', '')
    date_filter = request.args.get('date', '')
    conn = get_db()
    c = conn.cursor()
    query = '''SELECT r.id, r.student_id, r.name, r.class, r.subject, r.score,
                      r.total_questions, r.percentage, r.test_date, r.chapter
               FROM results r
               WHERE 1=1'''
    params = []
    if class_name:
        query += " AND r.class = ?"
        params.append(class_name)
    if subject_name:
        query += " AND r.subject = ?"
        params.append(subject_name)
    if test_no:
        query += " AND r.chapter = ?"
        params.append(test_no)
    if date_filter:
        query += " AND DATE(r.test_date) = ?"
        params.append(date_filter)
    query += " ORDER BY r.name ASC"
    c.execute(query, params)
    results = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify({
        'results': results,
        'count': len(results),
        'filters': {
            'class': class_name,
            'subject': subject_name,
            'test_no': test_no,
            'date': date_filter
        }
    })



@app.route('/admin/export/answers')


@admin_required


def export_answers():
    conn = get_db()
    c = conn.cursor()
    c.execute('''SELECT r.student_id, q.question, r.selected_option, q.correct_answer
                 FROM responses r JOIN questions q ON r.question_id = q.id
                 ORDER BY r.student_id, q.id''')
    rows = c.fetchall()
    conn.close()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Answers"
    ws.append(['Student ID', 'Question', 'Selected', 'Correct'])
    for row in rows:
        ws.append([row['student_id'], row['question'], row['selected_option'], row['correct_answer']])
    filename = f"answers_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    filepath = os.path.join(app.config['EXPORT_FOLDER'], filename)
    wb.save(filepath)
    return send_file(filepath, as_attachment=True)



@app.route('/admin/current_test_results')


@admin_required


def current_test_results():
    """Show results of the test session, filtered by class, section, subject, test_no, date."""
    format_type = request.args.get('format', 'html')
    class_filter = request.args.get('class', '').strip()
    section_filter = request.args.get('section', '').strip()
    subject_filter = request.args.get('subject', '').strip()
    test_no_filter = request.args.get('test_no', '').strip()
    date_filter = request.args.get('date', '').strip()
    conn = get_db()
    c = conn.cursor()
    clean_cls = class_filter.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    # Build base query with joins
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
    if not results:
        return "No results found for the selected filters.", 404
    # Assign ranks and parse section_breakdown
    for i, res in enumerate(results):
        res['rank'] = i + 1
        bd = res.get('section_breakdown')
        if bd and isinstance(bd, str):
            try:
                res['parsed_breakdown'] = json.loads(bd)
            except Exception:
                res['parsed_breakdown'] = []
        elif isinstance(bd, list):
            res['parsed_breakdown'] = bd
        else:
            res['parsed_breakdown'] = []
        if res.get('parsed_breakdown'):
            res_max = sum(s.get('max_marks', 0) for s in res['parsed_breakdown'])
            if res_max > 0:
                res['max_marks'] = res_max
    total_q = results[0].get('total_questions', 0) if results else 0
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path = get_setting('logo_path', '')
    logo_base64 = None
    if logo_path:
        abs_path = os.path.join(app.static_folder, logo_path)
        if os.path.exists(abs_path):
            with open(abs_path, "rb") as f:
                logo_bytes = f.read()
                ext = os.path.splitext(abs_path)[1].lower()
                mime = "image/png" if ext == ".png" else "image/jpeg"
                logo_base64 = f"data:{mime};base64,{base64.b64encode(logo_bytes).decode()}"
    total_q_map = {f"{res['class']}_{res['subject']}": res.get('total_questions', 0) for res in results}
    max_total_marks = results[0].get('max_marks') if (results and results[0].get('max_marks')) else total_q
    display_class = results[0]['class'] if results else '—'
    display_section = section_filter or results[0].get('student_section', '—') if results else '—'
    display_subject = results[0]['subject'] if results else '—'
    display_test_no = results[0].get('chapter', '—') if results else '—'
    start_time = results[0]['test_date'] if results else ''
    date_val = date_filter or (start_time[:10] if start_time else '')
    # Compute additional statistics
    scores = [r.get('score', 0) for r in results]
    highest_score = max(scores) if scores else 0
    lowest_score = min(scores) if scores else 0
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    pass_students = sum(1 for r in results if (r.get('percentage') or 0) >= 40)
    pass_rate = round((pass_students / len(results)) * 100, 1) if results else 0.0
    if format_type == 'pdf':
        rendered = render_template('current_test_results.html',
                                   results=results,
                                   school_name=school_name,
                                   logo_base64=logo_base64,
                                   start_time=start_time,
                                   total_students=len(results),
                                   total_q_map=total_q_map,
                                   max_total_marks=max_total_marks,
                                   display_class=display_class,
                                   display_section=display_section,
                                   display_subject=display_subject,
                                   display_test_no=display_test_no,
                                   date_filter=date_val,
                                   highest_score=highest_score,
                                   lowest_score=lowest_score,
                                   avg_score=avg_score,
                                   pass_rate=pass_rate,
                                   datetime=datetime)
        pdf = HTML(string=rendered).write_pdf()
        response = make_response(pdf)
        response.headers['Content-Type'] = 'application/pdf'
        response.headers['Content-Disposition'] = f'attachment; filename=current_test_results_{display_class}_{display_subject}.pdf'
        return response
    elif format_type == 'excel':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Results"
        ws.append(['Rank', 'S.No.', 'Admission No', 'Student Name', 'Class', 'Section', 'Subject', 'Test No', f'Marks (out of {max_total_marks})', 'Percentage'])
        for i, res in enumerate(results):
            pct_str = f"{res['percentage']:.1f}%" if res.get('percentage') else 'N/A'
            ws.append([res['rank'], i+1, res.get('admission_no', ''), res['name'], res['class'], res.get('student_section', '—'), res['subject'], res.get('chapter') or display_test_no or '—', f"{res['score']}/{max_total_marks}", pct_str])
        filename = f"current_test_results_{display_class}_{display_subject}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        filepath = os.path.join(app.config['EXPORT_FOLDER'], filename)
        wb.save(filepath)
        return send_file(filepath, as_attachment=True, download_name=filename)
    else:
        return render_template('current_test_results.html',
                               results=results,
                               school_name=school_name,
                               logo_base64=logo_base64,
                               start_time=start_time,
                               total_students=len(results),
                               total_q_map=total_q_map,
                               max_total_marks=max_total_marks,
                               display_class=display_class,
                               display_section=display_section,
                               display_subject=display_subject,
                               display_test_no=display_test_no,
                               date_filter=date_val,
                               highest_score=highest_score,
                               lowest_score=lowest_score,
                               avg_score=avg_score,
                               pass_rate=pass_rate,
                               datetime=datetime)



@app.route('/api/student_performance/<student_id>')


@teacher_required


def api_student_performance(student_id):
    """API endpoint to get detailed student performance analysis and graph data."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student not found'}), 404
    student = dict(student)
    teacher_id = session.get('teacher_id')
    c.execute("SELECT class, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    is_class_teacher = any(a['class'] == student['class'] and a['is_class_teacher'] for a in assignments)
    if is_class_teacher:
        c.execute("""
            SELECT id, subject, chapter, score, total_questions, percentage, test_date
            FROM results
            WHERE student_id=?
            ORDER BY test_date ASC
        """, (student_id,))
    else:
        teacher_subjects = [a['subject'] for a in assignments if a['class'] == student['class']]
        if teacher_subjects:
            placeholders = ','.join(['?'] * len(teacher_subjects))
            c.execute(f"""
                SELECT id, subject, chapter, score, total_questions, percentage, test_date
                FROM results
                WHERE student_id=? AND subject IN ({placeholders})
                ORDER BY test_date ASC
            """, [student_id] + teacher_subjects)
        else:
            c.execute("SELECT id, subject, chapter, score, total_questions, percentage, test_date FROM results WHERE 1=0")
    results_list = [dict(r) for r in c.fetchall()]
    total_tests = len(results_list)
    avg_score = round(sum(r['percentage'] or 0 for r in results_list) / total_tests, 1) if total_tests > 0 else 0.0
    max_score = round(max((r['percentage'] or 0 for r in results_list), default=0.0), 1)
    passed_tests = sum(1 for r in results_list if (r['percentage'] or 0) >= 40.0)
    pass_rate = round((passed_tests / total_tests) * 100, 1) if total_tests > 0 else 0.0
    subject_graphs = {}
    for r in results_list:
        subj = r['subject'] or 'General'
        if subj not in subject_graphs:
            subject_graphs[subj] = {'labels': [], 'scores': [], 'max_marks': []}
        t_label = r['chapter'] if r.get('chapter') else f"Test #{r['id']}"
        label = f"{t_label} ({r['test_date'][:10] if r.get('test_date') else ''})"
        subject_graphs[subj]['labels'].append(label)
        subject_graphs[subj]['scores'].append(round(r['percentage'] or 0.0, 1))
        subject_graphs[subj]['max_marks'].append(f"{r['score']}/{r['total_questions']}")
    conn.close()
    return jsonify({
        'status': 'success',
        'student': student,
        'stats': {
            'total_tests': total_tests,
            'avg_score': avg_score,
            'max_score': max_score,
            'passed_tests': passed_tests,
            'pass_rate': pass_rate
        },
        'results': results_list,
        'subject_graphs': subject_graphs
    })



@app.route('/teacher/test/<int:result_id>/responses')


@teacher_required


def teacher_view_test_responses(result_id):
    conn = get_db()
    c = conn.cursor()
    # Get test result details
    c.execute("SELECT * FROM results WHERE id=?", (result_id,))
    result = c.fetchone()
    if not result:
        conn.close()
        return "Test result not found", 404
    result = dict(result)
    # Parse section_breakdown if present
    if result.get('section_breakdown'):
        try:
            result['parsed_breakdown'] = json.loads(result['section_breakdown'])
        except Exception:
            result['parsed_breakdown'] = []
    else:
        result['parsed_breakdown'] = []
    # Get student responses with full question data, prioritizing shuffled_questions
    c.execute("""
        SELECT q.id, q.question, q.option_a, q.option_b, q.option_c, q.option_d, 
               q.correct_answer, q.image_path, r.selected_option, q.question_type,
               q.section_id, ts.section_name
        FROM shuffled_questions sq
        JOIN questions q ON sq.question_id = q.id
        LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
        LEFT JOIN test_sections ts ON q.section_id = ts.id
        WHERE sq.student_id = ?
        ORDER BY sq.shuffled_index
    """, (result['student_id'], result['student_id']))
    rows = c.fetchall()
    if not rows:
        c.execute("""
            SELECT q.id, q.question, q.option_a, q.option_b, q.option_c, q.option_d, 
                   q.correct_answer, q.image_path, r.selected_option, q.question_type,
                   NULL as section_id, '' as section_name
            FROM questions q
            LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
            WHERE q.class = ? AND q.subject = ?
            ORDER BY q.id
        """, (result['student_id'], result['class'], result['subject']))
        rows = c.fetchall()
    # conn.close() moved after scoring loop
    # Process questions to map correct_answer to a letter
    questions = []
    questions = []
    for row in rows:
        q = dict(row)
        selected = q.get('selected_option') or ''
        q_type = q.get('question_type') or 'MCQ'
        is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
            q, selected, conn, pos_m=1.0, neg_m=0.0, neg_enabled=False
        )
        sec_name = ''
        try:
            sec_name = q.get('section_name') or ''
        except Exception:
            pass
        questions.append({
            'id': q['id'],
            'question': q['question'],
            'question_type': q_type,
            'section_name': sec_name,
            'options': {
                'A': q.get('option_a') or '',
                'B': q.get('option_b') or '',
                'C': q.get('option_c') or '',
                'D': q.get('option_d') or ''
            },
            'image_path': q.get('image_path'),
            'correct': cor_display or '—',
            'selected': selected,
            'is_correct': is_cor
        })
    conn.close()
    return render_template('teacher_test_responses.html',
                         result=result,
                         questions=questions)



@app.route('/teacher/generate_student_report/<student_id>')


@teacher_required


def teacher_generate_student_report(student_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = dict(c.fetchone())
    c.execute("""SELECT subject, chapter, score, total_questions, percentage, test_date
                 FROM results WHERE student_id=?
                 ORDER BY test_date DESC""", (student_id,))
    test_history = [dict(row) for row in c.fetchall()]
    conn.close()
    from modules.test_generator_ai import _load_school_logo_b64
    school_name = get_setting('school_name', 'RRB Group of Schools')
    _, logo_base64 = _load_school_logo_b64()
    logo_html = f"<img src='{logo_base64}' style='max-height:46px;max-width:120px;object-fit:contain;' alt='Logo'>" if logo_base64 else ""
    rows_html = ""
    for i, test in enumerate(test_history, 1):
        pct = float(test.get('percentage') or 0)
        badge_bg = "#ecfdf5;color:#065f46;border:0.6pt solid #a7f3d0;" if pct >= 75 else ("#eef2ff;color:#3730a3;border:0.6pt solid #c7d2fe;" if pct >= 40 else "#fef2f2;color:#991b1b;border:0.6pt solid #fecaca;")
        rows_html += f"""
            <tr>
                <td>{i}</td>
                <td>{str(test.get('test_date', ''))[:10]}</td>
                <td><strong>{test.get('subject', 'N/A')}</strong></td>
                <td>{test.get('chapter') or '—'}</td>
                <td><strong>{test.get('score', 0)}/{test.get('total_questions', 0)}</strong></td>
                <td><span style='padding:2px 7px;border-radius:4px;font-weight:700;font-size:7.8pt;{badge_bg}'>{pct:.1f}%</span></td>
            </tr>"""
    html_content = f"""<!DOCTYPE html><html><head><meta charset='UTF-8'><style>
        @page {{ size: A4 portrait; margin: 10mm 11mm 12mm 11mm; @bottom-center {{ content: "Page " counter(page) " of " counter(pages); font-family: 'Segoe UI', Arial, sans-serif; font-size: 7.5pt; color: #64748b; }} }}
        * {{ box-sizing: border-box; }}
        body {{ font-family: 'Plus Jakarta Sans', 'Segoe UI', Arial, sans-serif; margin: 0; font-size: 8.8pt; color: #1e293b; background: #fff; line-height: 1.35; }}
        .school-header {{ display: flex; align-items: center; justify-content: center; gap: 12px; border-bottom: 1.8pt solid #1e293b; padding-bottom: 6px; margin-bottom: 8px; text-align: center; }}
        .school-name {{ font-size: 13.5pt; font-weight: 800; color: #0f172a; }}
        .exam-title {{ font-size: 8.2pt; font-weight: 700; color: #334155; text-transform: uppercase; letter-spacing: 0.04em; margin-top: 2px; }}
        .meta-grid {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; background: #f8fafc; border: 0.9pt solid #cbd5e1; font-size: 8pt; }}
        .meta-grid td {{ padding: 4px 8px; border: 0.6pt solid #cbd5e1; }}
        .section-header {{ background: #1e293b; color: #ffffff; padding: 5px 10px; border-radius: 4px; font-weight: 800; font-size: 8.6pt; display: flex; justify-content: space-between; margin: 10px 0 6px 0; }}
        table.data-tbl {{ width: 100%; border-collapse: collapse; font-size: 8.4pt; }}
        table.data-tbl th {{ background: #1e293b; color: #fff; padding: 6px 8px; text-align: left; font-weight: 700; border: 0.6pt solid #1e293b; }}
        table.data-tbl td {{ border: 0.6pt solid #cbd5e1; padding: 5.5px 8px; }}
        table.data-tbl tr:nth-child(even) td {{ background: #f8fafc; }}
    </style></head><body>
        <div class='school-header'>
            {logo_html}
            <div>
                <div class='school-name'>{school_name}</div>
                <div class='exam-title'>Student Progress &amp; Assessment Report</div>
            </div>
        </div>
        <table class='meta-grid'>
            <tr>
                <td><strong>Student Name:</strong> {student.get('name', 'N/A')}</td>
                <td><strong>Admission No:</strong> {student.get('admission_no', 'N/A')}</td>
                <td><strong>Class &amp; Section:</strong> Class {student.get('class', 'N/A')} {student.get('section', '')}</td>
            </tr>
            <tr>
                <td><strong>House:</strong> {student.get('house') or '—'}</td>
                <td><strong>Total Tests:</strong> {len(test_history)}</td>
                <td><strong>Generated:</strong> {datetime.datetime.now().strftime('%d/%m/%Y')}</td>
            </tr>
        </table>
        <div class='section-header'><span>ASSESSMENT HISTORY</span><span>{len(test_history)} Records</span></div>
        <table class='data-tbl'>
            <thead><tr><th>#</th><th>Date</th><th>Subject</th><th>Test No</th><th>Marks</th><th>Percentage</th></tr></thead>
            <tbody>{rows_html or '<tr><td colspan="6" style="text-align:center;color:#64748b;">No test results recorded yet.</td></tr>'}</tbody>
        </table>
    </body></html>"""
    from weasyprint import HTML
    pdf = HTML(string=html_content).write_pdf()
    response = make_response(pdf)
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=student_report_{student_id}.pdf'
    return response



@app.route('/admin/class_report')


@admin_required


def admin_class_report():
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT DISTINCT class FROM students WHERE class IS NOT NULL AND class != ''
                 UNION
                 SELECT DISTINCT class FROM results WHERE class IS NOT NULL AND class != ''
                 UNION
                 SELECT DISTINCT class FROM questions WHERE class IS NOT NULL AND class != ''
                 UNION
                 SELECT DISTINCT class FROM test_papers WHERE class IS NOT NULL AND class != ''""")
    classes = sorted(list(set(r['class'].strip() for r in c.fetchall() if r['class'] and r['class'].strip())))
    conn.close()
    return render_template('class_report.html', role='admin', classes=classes)



@app.route('/teacher/class_report')


@teacher_required


def teacher_class_report():
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, section, subject, is_class_teacher FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('class_report.html', role='teacher', assignments=assignments)



@app.route('/api/class_report/generate', methods=['POST'])


def generate_class_report():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error'}), 401
    data = request.get_json(silent=True) or request.form or {}
    class_       = data.get('class', '').strip()
    section      = data.get('section', '').strip()
    subject      = data.get('subject', '').strip()
    date_from    = data.get('date_from', '').strip()
    date_to      = data.get('date_to', '').strip()
    export_format = data.get('format', 'excel')
    sort_by      = data.get('sort_by', 'name')
    if not class_:
        return jsonify({'status': 'error', 'message': 'Please enter a class to generate the report.'}), 400
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    # 1. Fetch students from students table
    stu_query = """SELECT student_id, name, admission_no, class, section, house, parents_name, picture
                   FROM students WHERE (class=? OR class=? OR class LIKE ?)"""
    stu_params = [class_, clean_cls, f"%{clean_cls}%"]
    if section:
        stu_query += " AND (section=? OR section IS NULL OR section='')"
        stu_params.append(section)
    c.execute(stu_query, stu_params)
    db_students = [dict(r) for r in c.fetchall()]
    # 2. Fetch distinct student_ids from results table for this class
    res_query = """SELECT DISTINCT student_id, name, class, section FROM results
                   WHERE (class=? OR class=? OR class LIKE ?)"""
    res_params = [class_, clean_cls, f"%{clean_cls}%"]
    if section:
        res_query += " AND (section=? OR section IS NULL OR section='')"
        res_params.append(section)
    c.execute(res_query, res_params)
    res_students = [dict(r) for r in c.fetchall()]
    # Combine and deduplicate strictly by student_id (or name if student_id blank)
    student_map = {}
    for st in db_students:
        key = (st.get('student_id') or st.get('name') or '').strip().lower()
        if key and key not in student_map:
            st['admission_no'] = st.get('admission_no') or st.get('student_id') or ''
            student_map[key] = st
    for r in res_students:
        key = (r.get('student_id') or r.get('name') or '').strip().lower()
        if key and key not in student_map:
            student_map[key] = {
                'student_id': r.get('student_id'),
                'name': r.get('name') or key,
                'admission_no': r.get('student_id') or '',
                'class': r.get('class') or class_,
                'section': r.get('section') or section,
                'house': '',
                'parents_name': '',
                'picture': ''
            }
    students = list(student_map.values())

    # ── AB MARKING: Determine if the selected test window has expired ──────────
    # AB = student never submitted any result for this specific test AND the
    # scheduled exam window has definitively closed. Only applies when a specific
    # test_no is requested (not "All Tests").
    test_no = data.get('test_no', '').strip()
    is_test_window_expired = False
    if test_no and subject:
        sec_filter = (section or '').strip()
        c.execute("""
            SELECT status, end_time FROM scheduled_tests
            WHERE test_no=? AND (class=? OR class=? OR class LIKE ?)
              AND (? = '' OR UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) OR section='' OR section IS NULL)
              AND LOWER(subject)=LOWER(?) AND status != 'cancelled'
            ORDER BY CASE WHEN ? != '' AND UPPER(TRIM(COALESCE(section,'')))=UPPER(TRIM(?)) THEN 0 ELSE 1 END,
                     CASE WHEN status='expired' THEN 0
                          WHEN status='active'  THEN 1
                          ELSE 2 END, id DESC LIMIT 1""",
            (test_no, class_, clean_cls, f"%{clean_cls}%",
             sec_filter, sec_filter, subject, sec_filter, sec_filter))
        _sch = c.fetchone()
        if _sch:
            if _sch['status'] == 'expired':
                is_test_window_expired = True
            elif _sch['status'] == 'active' and _sch['end_time']:
                # Edge case: status not yet updated but end_time has passed
                try:
                    _end_dt = datetime.datetime.fromisoformat(
                        str(_sch['end_time']).replace('T', ' '))
                    if _end_dt < datetime.datetime.now():
                        is_test_window_expired = True
                except Exception:
                    pass

    # ── END AB MARKING SETUP ──────────────────────────────────────────────────
    report_data = []
    for st in students:
        result_query  = """SELECT subject, chapter, score, total_questions, percentage, test_date, section_breakdown
                           FROM results WHERE student_id=?"""
        result_params = [st['student_id']]
        if subject:
            result_query += " AND (LOWER(subject)=LOWER(?) OR subject LIKE ?)"
            result_params.extend([subject, f"%{subject}%"])
        if test_no:
            result_query += " AND (chapter=? OR chapter LIKE ?)"
            result_params.extend([test_no, f"%{test_no}%"])
        if date_from:
            result_query += " AND DATE(test_date)>=?"
            result_params.append(date_from)
        if date_to:
            result_query += " AND DATE(test_date)<=?"
            result_params.append(date_to)
        result_query += " ORDER BY test_date DESC"
        c.execute(result_query, result_params)
        results    = [dict(r) for r in c.fetchall()]
        for r in results:
            bd = r.get('section_breakdown')
            if bd and isinstance(bd, str):
                try:
                    r['parsed_breakdown'] = json.loads(bd)
                except Exception:
                    r['parsed_breakdown'] = []
            elif isinstance(bd, list):
                r['parsed_breakdown'] = bd
            else:
                r['parsed_breakdown'] = []
        total_score      = sum(r['score'] or 0 for r in results)
        total_possible   = sum(r['total_questions'] or 0 for r in results)
        avg_pct          = round(sum(r['percentage'] or 0 for r in results) / len(results), 1) if results else 0
        st['results']        = results
        st['avg_percentage'] = avg_pct
        st['total_tests']    = len(results)
        st['total_score']    = total_score
        st['total_possible'] = total_possible

        # ── AB / PENDING MARKING: never-attempted or reset student ──────────────
        _is_pending = False
        if len(results) == 0 and test_no:
            try:
                _now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                c.execute("""SELECT id FROM test_attempt_grants
                             WHERE student_id=? AND test_no=?
                               AND (class=? OR class=?)
                               AND (? = '' OR LOWER(subject)=LOWER(?))
                               AND is_active=1
                               AND (window_end IS NULL OR window_end > ?)""",
                          (st['student_id'], test_no, class_, clean_cls,
                           subject or '', subject or '', _now_str))
                _is_pending = bool(c.fetchone())
            except Exception:
                pass
        if len(results) == 0 and _is_pending:
            st['score_ratio'] = 'Pending'
            st['is_pending']  = True
            st['is_ab']       = False
        elif len(results) == 0 and is_test_window_expired:
            st['score_ratio'] = 'AB'
            st['is_ab']       = True
            st['is_pending']  = False
        elif total_possible:
            st['score_ratio'] = f"{total_score}/{total_possible}"
            st['is_ab']       = False
            st['is_pending']  = False
        else:
            st['score_ratio'] = '0/0'
            st['is_ab']       = False
            st['is_pending']  = False
        report_data.append(st)
    school_name = get_setting('school_name', 'RRB Group of Schools')
    conn.close()  # single close here
    if sort_by == 'percentage':
        report_data.sort(key=lambda x: x['avg_percentage'], reverse=True)
    else:
        report_data.sort(key=lambda x: x['name'])
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    label     = f"{class_}{section}_{subject or 'All'}_{timestamp}"
    # Bug #5 Fix: json preview no longer calls conn.close() again
    if export_format == 'json':
        return jsonify({'status': 'success', 'students': report_data})
    elif export_format == 'excel':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Class Report"
        # Header
        ws.merge_cells('A1:H1')
        ws['A1'] = school_name
        ws['A1'].font = openpyxl.styles.Font(bold=True, size=16)
        ws['A1'].alignment = openpyxl.styles.Alignment(horizontal='center')
        ws.merge_cells('A2:H2')
        ws['A2'] = f"Class: {class_}{section}  |  Subject: {subject or 'All'}  |  Test No: {test_no or 'All'}  |  Generated: {datetime.datetime.now().strftime('%d-%m-%Y')}"
        ws['A2'].font = openpyxl.styles.Font(bold=True, size=12)
        ws['A2'].alignment = openpyxl.styles.Alignment(horizontal='center')
        ws.append([])
        headers = ['#', 'Admission No / ID', 'Name', 'Class', 'Section', 'House', 'Total Tests', 'Score']
        ws.append(headers)
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=4, column=col_idx)
            cell.font = openpyxl.styles.Font(bold=True, color='FFFFFF')
            cell.fill = openpyxl.styles.PatternFill(start_color='1b5e20', end_color='1b5e20', fill_type='solid')
            cell.alignment = openpyxl.styles.Alignment(horizontal='center')
        for i, st in enumerate(report_data, 1):
            row_num = i + 4  # header is rows 1-4
            ws.append([i, st.get('admission_no') or st.get('student_id') or '', st['name'], st['class'],
                       st.get('section') or '', st.get('house') or '',
                       st['total_tests'], st.get('score_ratio', '0/0')])
            # Color AB score cell red/orange so it stands out in Excel
            if st.get('is_ab'):
                score_cell = ws.cell(row=row_num, column=8)
                score_cell.font = openpyxl.styles.Font(bold=True, color='FFFFFF')
                score_cell.fill = openpyxl.styles.PatternFill(start_color='c0392b', end_color='c0392b', fill_type='solid')
                score_cell.alignment = openpyxl.styles.Alignment(horizontal='center')
            elif st.get('is_pending'):
                score_cell = ws.cell(row=row_num, column=8)
                score_cell.font = openpyxl.styles.Font(bold=True, color='FFFFFF')
                score_cell.fill = openpyxl.styles.PatternFill(start_color='d97706', end_color='d97706', fill_type='solid')
                score_cell.alignment = openpyxl.styles.Alignment(horizontal='center')
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = max(len(str(col[0].value or '')), 12) + 2
        filepath = os.path.join(app.config['EXPORT_FOLDER'], f"class_report_{label}.xlsx")
        wb.save(filepath)
        return send_file(filepath, as_attachment=True, download_name=f"class_report_{label}.xlsx")
    else:  # PDF / Printable Preview
        rows_html = ''
        for i, st in enumerate(report_data, 1):
            _is_ab = st.get('is_ab', False)
            _is_pending = st.get('is_pending', False)
            _score_html = (
                '<strong style="color:#c0392b;background:#fde8e8;padding:2px 8px;border-radius:4px;">AB</strong>'
                if _is_ab
                else (
                    '<strong style="color:#d97706;background:#fef3c7;padding:2px 8px;border-radius:4px;">Pending</strong>'
                    if _is_pending
                    else f'<strong>{st.get("score_ratio", "0/0")}</strong>'
                )
            )
            _adm_no = st.get('admission_no') or st.get('student_id') or '—'
            _house = st.get('house') or '—'
            rows_html += f"""<tr>
                <td>{i}</td>
                <td>{_adm_no}</td>
                <td><strong>{st['name']}</strong></td>
                <td>{st['class']}{st.get('section') or ''}</td>
                <td>{_house}</td>
                <td>{st['total_tests']}</td>
                <td>{_score_html}</td>
            </tr>"""
        from modules.test_generator_ai import _load_school_logo_b64
        _, logo_b64 = _load_school_logo_b64()
        logo_tag = f'<img src="{logo_b64}" style="max-height:46px;max-width:120px;object-fit:contain;" alt="Logo">' if logo_b64 else ''
        html = f"""<!DOCTYPE html><html><head>
        <meta charset="UTF-8">
        <title>Class Report - {school_name}</title>
        <style>
            @page {{ size: A4 portrait; margin: 10mm 11mm 12mm 11mm; @bottom-center {{ content: "Page " counter(page) " of " counter(pages); font-family: 'Segoe UI', Arial, sans-serif; font-size: 7.5pt; color: #64748b; }} }}
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{ font-family: 'Plus Jakarta Sans', 'Segoe UI', Arial, Helvetica, sans-serif; font-size: 9pt; color: #1e293b; background: #f1f5f9; line-height: 1.4; padding-bottom: 40px; }}
            .action-toolbar {{
                position: sticky; top: 0; z-index: 9999;
                background: #0f172a; color: #ffffff;
                padding: 10px 24px; display: flex; align-items: center; justify-content: space-between; gap: 12px;
                box-shadow: 0 4px 20px rgba(0,0,0,0.22);
            }}
            .toolbar-title {{ font-weight: 800; font-size: 0.96rem; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
            .pill-badge {{ background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.2); padding: 2px 10px; border-radius: 20px; font-size: 0.74rem; color: #a5b4fc; font-weight: 600; }}
            .print-btn {{ background: #ffffff; color: #0f172a; border: none; padding: 6px 15px; border-radius: 20px; font-weight: 700; font-size: 0.8rem; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }}
            .paper-wrapper {{ max-width: 900px; margin: 20px auto 0; padding: 0 14px; }}
            .paper-sheet {{ background: #ffffff; border-radius: 10px; border: 1px solid #e2e8f0; box-shadow: 0 8px 30px rgba(0,0,0,0.06); padding: 26px 32px; }}
            .school-header {{ display: flex; align-items: center; justify-content: center; gap: 12px; border-bottom: 1.8pt solid #1e293b; padding-bottom: 8px; margin-bottom: 10px; text-align: center; }}
            .school-title {{ font-size: 15pt; font-weight: 800; color: #0f172a; }}
            .sub-title {{ font-size: 8.5pt; color: #334155; margin-top: 2px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }}
            .meta-grid {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; background: #f8fafc; border: 1px solid #cbd5e1; font-size: 8.2pt; }}
            .meta-grid td {{ padding: 4px 10px; border: 1px solid #cbd5e1; }}
            .section-header {{ background: #1e293b; color: #ffffff; padding: 5px 12px; border-radius: 5px; font-weight: 800; font-size: 8.8pt; display: flex; justify-content: space-between; margin: 12px 0 8px 0; }}
            table.data-tbl {{ width: 100%; border-collapse: collapse; font-size: 8.4pt; }}
            table.data-tbl th {{ background: #1e293b; color: #ffffff; padding: 6px 8px; text-align: left; font-weight: 700; border: 0.6pt solid #1e293b; }}
            table.data-tbl td {{ border: 0.6pt solid #cbd5e1; padding: 6px 8px; }}
            table.data-tbl tr:nth-child(even) td {{ background: #f8fafc; }}
            .footer {{ margin-top: 20px; text-align: center; font-size: 8pt; color: #64748b; border-top: 1px solid #e2e8f0; padding-top: 8px; }}
            @media print {{
                body {{ background: #ffffff !important; padding: 0 !important; }}
                .action-toolbar {{ display: none !important; }}
                .paper-wrapper {{ max-width: 100% !important; margin: 0 !important; padding: 0 !important; }}
                .paper-sheet {{ box-shadow: none !important; border: none !important; padding: 0 !important; }}
                th, .section-header, .meta-grid {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
            }}
        </style></head><body>
        <div class="action-toolbar">
            <div class="toolbar-title">
                Class Performance Report
                <span class="pill-badge">Class {class_}{section}</span>
                <span class="pill-badge">{subject or 'All Subjects'}</span>
                <span class="pill-badge"># {data.get('test_no') or 'All Tests'}</span>
            </div>
            <div><button onclick="window.print()" class="print-btn">Print / Save PDF</button></div>
        </div>
        <div class="paper-wrapper"><div class="paper-sheet">
            <div class="school-header">
                {logo_tag}
                <div>
                    <div class="school-title">{school_name}</div>
                    <div class="sub-title">Class Performance &amp; Results Report</div>
                </div>
            </div>
            <table class="meta-grid">
                <tr>
                    <td><strong>Class &amp; Section:</strong> Class {class_}{section}</td>
                    <td><strong>Subject:</strong> {subject or 'All Subjects'}</td>
                    <td><strong>Test No:</strong> {data.get('test_no') or 'All Tests'}</td>
                </tr>
                <tr>
                    <td><strong>Date:</strong> {datetime.datetime.now().strftime('%d/%m/%Y')}</td>
                    <td><strong>Total Students:</strong> {len(report_data)}</td>
                    <td><strong>Generated By:</strong> Assessment Control</td>
                </tr>
            </table>
            <div class="section-header"><span>STUDENT PERFORMANCE SUMMARY</span><span>{len(report_data)} Students</span></div>
            <table class="data-tbl">
                <thead>
                    <tr><th>#</th><th>Admission No</th><th>Name</th><th>Class</th><th>House</th><th>Tests</th><th>Score</th></tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
            <div class="footer">Generated by RRB CBT | {_html.escape(get_site_config()['developer_credit'])}</div>
        </div></div>
        <script>
            window.addEventListener('load', function() {{
                if (!window.location.search.includes('noprint')) {{
                    setTimeout(function() {{ window.print(); }}, 400);
                }}
            }});
        </script>
        </body></html>"""
        if export_format == 'download_pdf':
            pdf = HTML(string=html).write_pdf()
            resp = make_response(pdf)
            resp.headers['Content-Type'] = 'application/pdf'
            resp.headers['Content-Disposition'] = f'attachment; filename=class_report_{label}.pdf'
            return resp
        # Default: HTML Printable Preview
        return html



@app.route('/teacher/print_test/<int:result_id>')


@teacher_required


def teacher_print_test(result_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM results WHERE id=?", (result_id,))
    result = c.fetchone()
    if not result:
        conn.close()
        return "Test result not found", 404
    result = dict(result)
    teacher_id = session['teacher_id']
    if not teacher_has_access(teacher_id, result['class'], result['subject']):
        conn.close()
        return "Access denied", 403
    test_no = result.get('chapter') or ''
    questions = _fetch_paper_questions(c, result['class'], result['subject'], test_no, result.get('section') or '')
    conn.close()
    from modules.test_generator_ai import render_unified_paper_review
    paper = {
        'id': 0,
        'filename': f"{result['class']}{result.get('section') or ''}_{result['subject']}_{test_no or 'Paper'}",
        'class': result['class'],
        'section': result.get('section') or '',
        'subject': result['subject'],
        'test_no': test_no or 'All',
        'board': 'CBSE',
        'chapter': test_no,
    }
    return render_unified_paper_review(paper=paper, questions=questions, with_answers=True, as_pdf=False)



@app.route('/admin/unmatched_answers/<test_no>', methods=['GET'])


@admin_required


def admin_unmatched_answers(test_no):
    """
    Renders unmatched answers review screen for admin.
    """
    return render_unmatched_answers_view(test_no, is_admin=True)



@app.route('/teacher/unmatched_answers/<test_no>', methods=['GET'])


@teacher_required


def teacher_unmatched_answers(test_no):
    """
    Renders unmatched answers review screen for teacher.
    """
    return render_unmatched_answers_view(test_no, is_admin=False)



@app.route('/student/analysis/<int:paper_id>')


@student_required


def student_analysis(paper_id):
    """
    Renders detailed response analysis & solutions for a student's own submitted attempt.
    Enforces strict security:
    - Attempt ownership validation
    - Must be submitted (no viewing during active test)
    - Blocked if admin toggle 'show_analysis' is OFF
    """
    student_id = session.get('student_id')
    if not student_id:
        return redirect(url_for('index'))
    conn = get_db()
    c = conn.cursor()
    # 1. Fetch student and verify submission status
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        flash('Student record not found.', 'error')
        return redirect(url_for('index'))
    if student['status'] != 'Submitted':
        conn.close()
        flash('Analysis is only available after submitting the exam.', 'warning')
        return redirect(url_for('submitted'))
    # 2. Fetch test paper and its settings
    c.execute("""
        SELECT tp.*, COALESCE(ts.show_analysis, tp.show_analysis, 0) as show_analysis
        FROM test_papers tp
        LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
        WHERE tp.id = ?
    """, (paper_id,))
    paper = c.fetchone()
    if not paper:
        conn.close()
        flash('Test paper not found.', 'error')
        return redirect(url_for('submitted'))
    # 3. Server-side guard: block if toggle is OFF
    if not paper['show_analysis']:
        conn.close()
        flash('Response and analysis is not enabled for this test.', 'error')
        return redirect(url_for('submitted'))
    # 4. Attempt ownership validation:
    clean_student_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    clean_paper_cls = (paper['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    if clean_student_cls.lower() != clean_paper_cls.lower():
        conn.close()
        flash('You do not have access to view analysis for this test paper.', 'error')
        return redirect(url_for('submitted'))
    # Guard against viewing analysis for an archived/reset attempt or mismatched paper
    p_tno = (paper['test_no'] or '').strip()
    p_subj = (paper['subject'] or '').strip()
    if p_subj and p_tno:
        c.execute("""
            SELECT id FROM results
            WHERE student_id=? AND LOWER(subject)=LOWER(?) AND (chapter=? OR chapter='' OR chapter IS NULL)
            ORDER BY id DESC LIMIT 1
        """, (student_id, p_subj, p_tno))
        if not c.fetchone():
            conn.close()
            flash('Analysis is not available for reset or archived attempts.', 'warning')
            return redirect(url_for('submitted'))
    # Check student responses exist
    c.execute("SELECT question_id, selected_option FROM responses WHERE student_id=?", (student_id,))
    response_map = {row['question_id']: row['selected_option'] for row in c.fetchall()}
    if not response_map:
        conn.close()
        flash('No submitted responses found for your attempt.', 'warning')
        return redirect(url_for('submitted'))
    # 5. Fetch questions prioritizing shuffled_questions
    c.execute("""
        SELECT q.id, q.question, q.option_a, q.option_b, q.option_c, q.option_d,
               q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image,
               q.correct_answer, q.question_type, q.image_path, q.explanation
        FROM shuffled_questions sq
        JOIN questions q ON sq.question_id = q.id
        WHERE sq.student_id = ?
        ORDER BY sq.shuffled_index
    """, (student_id,))
    questions = c.fetchall()
    if not questions:
        c_no = canonical_test_no(paper['test_no']) if paper['test_no'] else ''
        c.execute("""
            SELECT id, question, option_a, option_b, option_c, option_d,
                   option_a_image, option_b_image, option_c_image, option_d_image,
                   correct_answer, question_type, image_path, explanation
            FROM questions
            WHERE class=? AND subject=? AND (test_no=? OR test_no=? OR chapter=?)
            ORDER BY id
        """, (student['class'], student['subject'], paper['test_no'], c_no, paper['test_no']))
        questions = c.fetchall()
    questions = [dict(q) for q in questions]
    # Ensure explanations are populated (generate and persist via AI once if missing for old tests)
    try:
        batch_ensure_paper_explanations(questions, conn)
    except Exception as exp_err:
        app.logger.warning(f"Error ensuring explanations in student_analysis: {exp_err}")
    # 6. Evaluate questions and build analysis breakdown
    analysis_items = []
    correct_count = 0
    wrong_count = 0
    unattempted_count = 0
    for idx, q in enumerate(questions, start=1):
        qid = q['id']
        selected = response_map.get(qid, '')
        is_att, is_cor, marks, cor_disp, det = score_student_question(
            q, selected, conn, pos_m=1.0, neg_m=0.0, neg_enabled=False
        )
        if not is_att:
            status = 'unattempted'
            unattempted_count += 1
        elif is_cor:
            status = 'correct'
            correct_count += 1
        else:
            status = 'wrong'
            wrong_count += 1
        exp_val = ''
        if 'explanation' in q.keys() and q['explanation']:
            exp_val = q['explanation'].strip()
        analysis_items.append({
            'q_num': idx,
            'id': qid,
            'question': q['question'],
            'image_path': q['image_path'] if ('image_path' in q.keys() and q['image_path']) else '',
            'question_type': q['question_type'] if 'question_type' in q.keys() else 'MCQ',
            'options': {
                'A': q['option_a'] or '',
                'B': q['option_b'] or '',
                'C': q['option_c'] or '',
                'D': q['option_d'] or ''
            },
            'option_images': {
                'A': q.get('option_a_image') or '',
                'B': q.get('option_b_image') or '',
                'C': q.get('option_c_image') or '',
                'D': q.get('option_d_image') or ''
            },
            'selected_option': selected,
            'is_attempted': is_att,
            'is_correct': is_cor,
            'correct_answer': cor_disp or q['correct_answer'],
            'explanation': exp_val,
            'status': status
        })
    total_q = len(questions)
    accuracy = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0
    summary = {
        'total': total_q,
        'correct': correct_count,
        'wrong': wrong_count,
        'unattempted': unattempted_count,
        'accuracy': accuracy
    }
    conn.close()
    return render_template('student_analysis.html',
                           student=student,
                           paper=paper,
                           analysis_items=analysis_items,
                           summary=summary)

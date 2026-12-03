"""Auto-modularized from app.py -> modules/test_generator_ai.py"""

import base64
import csv
import curriculum_data
import datetime
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlencode
import threading
import urllib.error
import urllib.request
import uuid
from core import ai_providers as _ai_providers
from curriculum_blueprints import convert_blueprint_to_form_counts, get_official_blueprint
from flask import jsonify, make_response, redirect, render_template, request, send_file, session, url_for
from rq.job import Job as RQ_Job
from test_register_manager import canonical_test_no, count_student_attempts_for_test, validate_test_number_availability
from weasyprint import HTML
from werkzeug.utils import secure_filename
from core.ai_providers import (
    _get_gemini_key,
    _run_translation,
    call_gemini_generate_content,
    generate_ai_content,
    generate_cbt_questions_in_batches,
    has_any_ai_provider_configured,
    paper_job_lock,
    paper_job_results,
)
from core.auth import admin_required, student_required, teacher_required
from core.database import get_db, get_setting, log_audit_event, set_setting
from core.extensions import app, limiter
from core.utils import _fetch_paper_questions, _group_questions_by_type, is_language_subject, latex_to_html_math, parse_question_csv_row, process_cbt_question_image, save_question_with_answers


def _natural_test_sort_key(val):
    return [(0, int(p), len(p), p.lower()) if p.isdigit() else (1, 0, 0, p.lower()) for p in re.split(r'(\d+)', str(val or ''))]


def _load_school_logo_b64():
    """Return (logo_path, data_uri_or_None) for current school logo."""
    logo_path = get_setting('logo_path', '')
    logo_base64 = None
    if logo_path and app.static_folder:
        abs_path = os.path.join(app.static_folder, logo_path)
        if os.path.exists(abs_path):
            try:
                with open(abs_path, 'rb') as f:
                    logo_bytes = f.read()
                ext = os.path.splitext(abs_path)[1].lower()
                mime = 'image/png' if ext == '.png' else ('image/webp' if ext == '.webp' else 'image/jpeg')
                logo_base64 = f"data:{mime};base64,{base64.b64encode(logo_bytes).decode('utf-8')}"
            except Exception:
                logo_base64 = None
    return logo_path, logo_base64


def _resolve_paper_chapter(questions, test_no='', fallback=''):
    t_str = str(test_no or '').strip().lower()
    unique_ch = []
    for q in questions or []:
        ch_val = str(q.get('chapter') or '').strip()
        if ch_val and ch_val.lower() != t_str and ch_val not in unique_ch:
            unique_ch.append(ch_val)
    if unique_ch:
        return ", ".join(unique_ch)
    return fallback or str(test_no or '').strip() or 'All Topics'


def _local_static_urls_to_file_uris(html_str):
    """Rewrite /static/... img src paths to file:/// URIs when the file exists locally for offline WeasyPrint PDFs."""
    if not html_str or not app.static_folder:
        return html_str
    static_root = os.path.abspath(app.static_folder)

    def _repl(match):
        prefix, rel_path, suffix = match.group(1), match.group(2), match.group(3)
        rel_clean = rel_path.split('?', 1)[0].split('#', 1)[0].lstrip('/')
        full_path = os.path.abspath(os.path.join(static_root, rel_clean))
        if full_path.startswith(static_root) and os.path.exists(full_path):
            return f'{prefix}{Path(full_path).as_uri()}{suffix}'
        return match.group(0)

    return re.sub(r'(<img\b[^>]*\bsrc=["\'])/static/([^"\']+)(["\'])', _repl, html_str, flags=re.I)


def render_unified_paper_review(
    paper,
    questions,
    chapter_override='',
    with_answers=True,
    as_pdf=False,
    pdf_filename='Question_Paper.pdf',
    pdf_qp_url=None,
    pdf_key_url=None,
    time_allowed='60 Minutes',
):
    """Single source of truth for Question Paper Preview & PDF (Image 2 paper_review.html format)."""
    for q in questions:
        q_type = str(q.get('question_type') or '').strip()
        if not q_type or q_type.upper() in ('MCQ', 'CHOICE', 'OBJECTIVE'):
            q['question_type'] = 'MCQ'

    grouped_questions = _group_questions_by_type(questions)
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path, logo_base64 = _load_school_logo_b64()
    paper_chapter = chapter_override or _resolve_paper_chapter(
        questions, paper.get('test_no', ''), paper.get('chapter', '')
    )

    qp_url = pdf_qp_url
    key_url = pdf_key_url
    if not qp_url or not key_url:
        pid = int(paper.get('id') or 0)
        if pid > 0:
            qp_url = qp_url or f"/api/paper/{pid}/pdf?with_answers=0"
            key_url = key_url or f"/api/paper/{pid}/pdf?with_answers=1"
        else:
            common_q = {
                'class': paper.get('class', ''),
                'section': paper.get('section', ''),
                'subject': paper.get('subject', ''),
                'test_no': paper.get('test_no', ''),
                'chapter': paper_chapter,
                'board': paper.get('board', 'CBSE'),
            }
            qp_url = qp_url or f"/api/paper/pdf?{urlencode({**common_q, 'with_answers': '0'})}"
            key_url = key_url or f"/api/paper/pdf?{urlencode({**common_q, 'with_answers': '1'})}"

    rendered_html = render_template(
        'paper_review.html',
        paper=paper,
        questions=questions,
        grouped_questions=grouped_questions,
        school_name=school_name,
        logo_path=logo_path,
        logo_base64=logo_base64,
        paper_chapter=paper_chapter,
        total_marks=len(questions),
        exam_date=datetime.datetime.now().strftime('%d/%m/%Y'),
        time_allowed=time_allowed,
        with_answers=with_answers,
        pdf_qp_url=qp_url,
        pdf_key_url=key_url,
    )
    if not as_pdf:
        return rendered_html

    pdf_html = _local_static_urls_to_file_uris(rendered_html)
    pdf_bytes = HTML(string=pdf_html, base_url=request.base_url).write_pdf()
    resp = make_response(pdf_bytes)
    resp.headers['Content-Type'] = 'application/pdf'
    safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', str(pdf_filename or 'Question_Paper.pdf')).strip('_') or 'Question_Paper.pdf'
    if not safe_name.lower().endswith('.pdf'):
        safe_name += '.pdf'
    resp.headers['Content-Disposition'] = f'attachment; filename="{safe_name}"'
    return resp


@app.route('/api/questions/test_numbers', methods=['GET'])
def api_questions_test_numbers():
    """Return distinct already-present Test Nos filtered optionally by class, section, and subject."""
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_admin and not is_teacher:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    class_ = request.args.get('class', '').strip()
    section = request.args.get('section', '').strip()
    subject = request.args.get('subject', '').strip()
    clean_cls = re.sub(r'(st|nd|rd|th)$', '', class_, flags=re.I).strip()

    conn = get_db()
    c = conn.cursor()

    allowed_pairs = None
    if is_teacher and not is_admin:
        tid = session.get('teacher_id')
        allowed_pairs = [
            (str(r['class'] or '').strip(), str(r['subject'] or '').strip())
            for r in c.execute(
                "SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?",
                (tid,),
            ).fetchall()
        ]
        if not allowed_pairs:
            conn.close()
            return jsonify({'status': 'success', 'test_numbers': []})

    def _apply_scope(clauses, params, cls_col='class', subj_col='subject'):
        if allowed_pairs is not None:
            sub_clauses = []
            for a_cls, a_subj in allowed_pairs:
                a_clean = re.sub(r'(st|nd|rd|th)$', '', a_cls, flags=re.I).strip()
                sub_clauses.append(
                    f"(({cls_col}=? OR {cls_col}=? OR {cls_col} LIKE ?) AND LOWER(TRIM(COALESCE({subj_col},'')))=LOWER(TRIM(?)))"
                )
                params.extend([a_cls, a_clean, f"%{a_clean}%", a_subj])
            clauses.append("(" + " OR ".join(sub_clauses) + ")")

    # 1. Existing test numbers in `questions`
    q_where = ["COALESCE(NULLIF(TRIM(test_no), ''), TRIM(chapter)) != ''"]
    q_params = []
    if class_:
        q_where.append("(class=? OR class=? OR LOWER(class)=LOWER(?))")
        q_params.extend([class_, clean_cls, clean_cls])
    if section:
        q_where.append("(UPPER(TRIM(section))=UPPER(TRIM(?)) OR section='' OR section IS NULL)")
        q_params.append(section)
    if subject:
        q_where.append("LOWER(TRIM(subject))=LOWER(TRIM(?))")
        q_params.append(subject)
    _apply_scope(q_where, q_params)

    c.execute(
        f"SELECT DISTINCT COALESCE(NULLIF(TRIM(test_no), ''), TRIM(chapter)) AS tn FROM questions WHERE {' AND '.join(q_where)}",
        tuple(q_params),
    )
    found = {r['tn'] for r in c.fetchall() if r['tn']}

    # 2. Existing non-deleted test papers
    tp_where = ["COALESCE(status, 'active') != 'deleted'", "TRIM(COALESCE(test_no,'')) != ''"]
    tp_params = []
    if class_:
        tp_where.append("(class=? OR class=? OR LOWER(class)=LOWER(?))")
        tp_params.extend([class_, clean_cls, clean_cls])
    if section:
        tp_where.append("(UPPER(TRIM(section))=UPPER(TRIM(?)) OR section='' OR section IS NULL)")
        tp_params.append(section)
    if subject:
        tp_where.append("LOWER(TRIM(subject))=LOWER(TRIM(?))")
        tp_params.append(subject)
    _apply_scope(tp_where, tp_params)

    c.execute(
        f"SELECT DISTINCT TRIM(test_no) AS tn FROM test_papers WHERE {' AND '.join(tp_where)}",
        tuple(tp_params),
    )
    found.update(r['tn'] for r in c.fetchall() if r['tn'])

    conn.close()
    return jsonify({
        'status': 'success',
        'test_numbers': sorted(found, key=_natural_test_sort_key),
    })


@app.route('/api/generate_combined_test', methods=['POST'])


@limiter.limit("13 per minute")


def generate_combined_test():
    """Generate a truly unified multi-subject test — one entity, multiple subjects."""
    if not session.get('teacher_logged_in') and not session.get('admin_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    import urllib.request, json as json_lib
    class_   = request.form.get('class','').strip()
    section  = request.form.get('section','').strip()
    test_no  = request.form.get('test_no','').strip()
    title    = request.form.get('title','').strip() or test_no
    remark   = request.form.get('remark','').strip()
    # subjects_json: [{"subject":"Math","count":10}, ...]
    try:
        subjects = json_lib.loads(request.form.get('subjects_json','[]'))
    except Exception:
        return jsonify({'status':'error','message':'Invalid subjects data'}), 400
    if not class_ or not test_no or not subjects:
        return jsonify({'status':'error','message':'Class, Test No and at least one subject required'}), 400
    if not has_any_ai_provider_configured():
        return jsonify({'status':'error','message':'No AI API key configured (HF_TOKEN, OPENROUTER_API_KEY, or GEMINI_API_KEY)'}), 500
    conn = get_db()
    c = conn.cursor()
    # Check no combined test with same test_no+class already exists
    c.execute("SELECT id FROM combined_tests WHERE test_no=? AND class=?", (test_no, class_))
    if c.fetchone():
        conn.close()
        return jsonify({'status':'error',
                        'message':f'Combined test "{test_no}" already exists for Class {class_}. Choose a different Test No.'}), 400
    creator_id   = str(session.get('teacher_id','admin'))
    creator_type = 'teacher' if session.get('teacher_logged_in') else 'admin'
    # Create the combined_tests record first
    c.execute("""INSERT INTO combined_tests (test_no, class, section, title, created_by, creator_type)
                 VALUES (?,?,?,?,?,?)""",
             (test_no, class_, section, title, creator_id, creator_type))
    combined_id = c.lastrowid
    conn.commit()
    errors       = []
    total_inserted = 0
    for subj_entry in subjects:
        subject   = subj_entry.get('subject','').strip()
        mcq_count = int(subj_entry.get('count', 0))
        if not subject or mcq_count <= 0:
            continue
        try:
            questions, gen_err = generate_cbt_questions_in_batches(
                class_, section, subject, f'{title} — {subject}', test_no,
                remark or 'Standard CBSE difficulty',
                type_counts=[('MCQ (4 options, mark correct_answer as option_a/b/c/d)', mcq_count)],
                board='CBSE', max_batch_size=10
            )
            if not questions or not isinstance(questions, list):
                app.logger.error(f"Auto generate failed for {subject}: {gen_err}")
                continue
            inserted = 0
            for q in questions:
                if q.get('question_type','MCQ') in ('MCQ','Assertion-Reason'):
                    save_question_with_answers(
                        c, q, class_, section, subject, title, test_no,
                        board='CBSE', approved=1
                    )
                    inserted += 1
            # Record subject in combined_test_subjects
            c.execute("""INSERT INTO combined_test_subjects (combined_test_id, subject, question_count)
                         VALUES (?,?,?)""", (combined_id, subject, inserted))
            total_inserted += inserted
            conn.commit()
        except Exception as e:
            errors.append(f"{subject}: {str(e)}")
    if errors and total_inserted == 0:
        # Complete failure — clean up
        c.execute("DELETE FROM combined_tests WHERE id=?", (combined_id,))
        conn.commit()
        conn.close()
        return jsonify({'status':'error','message':'Generation failed:\n' + '\n'.join(errors)}), 500
    conn.close()
    msg = f'Combined test "{test_no}" created with {total_inserted} questions across {len(subjects)} subjects.'
    if errors:
        msg += f'\nWarnings: ' + '; '.join(errors)
    return jsonify({'status':'success','message':msg,'combined_test_id':combined_id})



@app.route('/api/check_test_no')


def api_check_test_no():
    """Feature #5: Check if a test_no already exists for a subject (across all sections)."""
    subject = request.args.get('subject','').strip()
    test_no = request.args.get('test_no','').strip()
    class_  = request.args.get('class','').strip()
    if not subject or not test_no:
        return jsonify({'exists': False, 'details': []})
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT DISTINCT tp.class, tp.section, tp.test_no, t.name as teacher_name, tp.created_at
                 FROM test_papers tp
                 LEFT JOIN teachers t ON tp.uploaded_by = t.id AND tp.uploader_type='teacher'
                 WHERE tp.subject=? AND tp.test_no=? AND tp.class=?""",
             (subject, test_no, class_))
    rows = [dict(r) for r in c.fetchall()]
    return jsonify({'exists': len(rows) > 0, 'details': rows})



@app.route('/api/create_multi_section_test', methods=['POST'])


@limiter.limit("15 per minute")


def api_create_multi_section_test():
    """Create a Multi-Section Test with independent per-section subjects, counts, marking schemes, and question sources."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    uploader_type = 'admin' if is_admin else 'teacher'
    uploader_id = str(session.get('teacher_id') or 'admin')
    teacher_name = session.get('teacher_name') or uploader_type.capitalize()
    if request.is_json:
        data = request.get_json() or {}
        board = (data.get('board') or 'CBSE').strip() or 'CBSE'
        class_ = (data.get('class') or '').strip()
        section = (data.get('section') or '').strip()
        title = (data.get('title') or '').strip()
        test_no = (data.get('test_no') or '').strip()
        timing_mode = (data.get('timing_mode') or 'disabled').strip()
        shuffle_sections = 1 if data.get('shuffle_sections') in (True, 1, '1', 'true', 'on') else 0
        remark = (data.get('remark') or '').strip()
        sections = data.get('sections', [])
    else:
        board = request.form.get('board', 'CBSE').strip() or 'CBSE'
        class_ = request.form.get('class', '').strip()
        section = request.form.get('section', '').strip()
        title = request.form.get('title', '').strip()
        test_no = request.form.get('test_no', '').strip()
        timing_mode = request.form.get('timing_mode', 'disabled').strip()
        shuffle_sections = 1 if request.form.get('shuffle_sections') in ('true', '1', 'on') else 0
        remark = request.form.get('remark', '').strip()
        try:
            sections = json.loads(request.form.get('sections_json', '[]'))
        except Exception as e:
            return jsonify({'status': 'error', 'message': f'Invalid sections data: {str(e)}'}), 400
    if not (class_ and title and test_no and sections):
        return jsonify({'status': 'error', 'message': 'Class, Title, Test No and at least one section are required'}), 400
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    conn = get_db()
    c = conn.cursor()
    # Check for duplicate test title + test_no in this class
    is_avail, conflict = validate_test_number_availability(test_no, class_, title, board=board, section=section, db_conn=conn)
    if not is_avail:
        conn.close()
        return jsonify({
            'status': 'error',
            'code': 'DUPLICATE_TEST_NO',
            'message': f'A test with Title "{title}" and Test No "{test_no}" already exists in Class {class_}. Please choose a different Test No or Title.',
            'conflict': conflict
        }), 409
    # 1. Insert test_papers record
    c_no = canonical_test_no(test_no)
    c.execute("""INSERT INTO test_papers
                 (filename, class, section, subject, test_no, canonical_test_no, chapter,
                  uploaded_by, uploader_type, requested_by_id, requested_by_name,
                  question_count, is_active, status, board, paper_type)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, 'active', ?, 'multi_section')""",
              (f"{class_}{section}_{title}_{test_no}", class_, section, title, test_no,
               c_no, title, uploader_id, uploader_type, uploader_id, teacher_name, board))
    test_paper_id = c.lastrowid
    # 2. Insert test_section_config
    c.execute("""INSERT INTO test_section_config
                 (test_paper_id, timing_mode, shuffle_sections, two_stage_instructions)
                 VALUES (?, ?, ?, 1)""",
              (test_paper_id, timing_mode, shuffle_sections))
    total_inserted = 0
    errors = []
    # 3. Process each section
    for idx, sec in enumerate(sections):
        sec_name = sec.get('section_name', f'Section {chr(65 + idx)}').strip()
        sec_subj = sec.get('subject', '').strip()
        sec_count = int(sec.get('question_count', 5))
        pos_marks = float(sec.get('positive_marks', 1.0))
        neg_marks = float(sec.get('negative_marks', 0.0))
        duration_mins = int(sec.get('duration_minutes', 0)) if timing_mode == 'fixed' else 0
        gen_mode = (sec.get('generation_mode') or sec.get('source_mode') or 'ai').strip().lower()
        sec_chapter = sec.get('chapter', '').strip()
        if not sec_subj or sec_count <= 0:
            continue
        c.execute("""INSERT INTO test_sections
                     (test_paper_id, section_name, subject, question_count, positive_marks, negative_marks, duration_minutes, order_index, generation_mode)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (test_paper_id, sec_name, sec_subj, sec_count, pos_marks, neg_marks, duration_mins, idx, gen_mode))
        section_id = c.lastrowid
        sec_inserted = 0
        # Mode A: Question Bank Auto-Pick
        if gen_mode == 'qb':
            qb_query = "SELECT * FROM question_bank_items WHERE approved=1 AND class=? AND subject=?"
            qb_params = [class_, sec_subj]
            if sec_chapter:
                qb_query += " AND chapter LIKE ?"
                qb_params.append(f"%{sec_chapter}%")
            qb_query += " ORDER BY RANDOM() LIMIT ?"
            qb_params.append(sec_count)
            c.execute(qb_query, qb_params)
            qb_items = [dict(r) for r in c.fetchall()]
            for qi in qb_items:
                raw_opts = qi.get('raw_options', '[]')
                try:
                    opts = json.loads(raw_opts)
                except Exception:
                    opts = []
                opt_a = opts[0] if len(opts) > 0 else 'A'
                opt_b = opts[1] if len(opts) > 1 else 'B'
                opt_c = opts[2] if len(opts) > 2 else 'C'
                opt_d = opts[3] if len(opts) > 3 else 'D'
                c.execute("""INSERT INTO questions
                             (class, subject, chapter, test_no, question_type, question, question_hi,
                              option_a, option_b, option_c, option_d, correct_answer, board, section_id, image_path, diagram_json)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                          (class_, sec_subj, f"{sec_name}: {sec_subj}", test_no,
                           qi.get('question_type', 'MCQ'), qi.get('raw_question_text', ''), '',
                           opt_a, opt_b, opt_c, opt_d,
                           qi.get('raw_answer', ''), board, section_id, qi.get('image_path', ''), qi.get('diagram_json', '')))
                sec_inserted += 1
            if sec_inserted < sec_count:
                needed = sec_count - sec_inserted
                c.execute("""SELECT * FROM questions 
                             WHERE class=? AND subject=? AND (test_no != ? OR test_no IS NULL)
                             ORDER BY RANDOM() LIMIT ?""", (class_, sec_subj, test_no, needed))
                repo_items = [dict(r) for r in c.fetchall()]
                for ri in repo_items:
                    c.execute("""INSERT INTO questions
                                 (class, subject, chapter, test_no, question_type, question, question_hi,
                                  option_a, option_a_hi, option_b, option_b_hi, option_c, option_c_hi,
                                  option_d, option_d_hi, correct_answer, board, section_id, image_path, diagram_json)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                              (class_, sec_subj, f"{sec_name}: {sec_subj}", test_no,
                               ri.get('question_type', 'MCQ'), ri.get('question', ''), ri.get('question_hi', ''),
                               ri.get('option_a', ''), ri.get('option_a_hi', ''),
                               ri.get('option_b', ''), ri.get('option_b_hi', ''),
                               ri.get('option_c', ''), ri.get('option_c_hi', ''),
                               ri.get('option_d', ''), ri.get('option_d_hi', ''),
                               ri.get('correct_answer', ''), board, section_id, ri.get('image_path', ''), ri.get('diagram_json', '')))
                    sec_inserted += 1
        # Mode B: CSV Upload for section
        elif gen_mode == 'upload':
            file_key = f'csv_file_{idx}'
            csv_file = request.files.get(file_key)
            if csv_file and csv_file.filename.endswith('.csv'):
                fname = secure_filename(csv_file.filename)
                fpath = os.path.join(app.config['UPLOAD_FOLDER'], f"ms_{uuid.uuid4().hex[:8]}_{fname}")
                csv_file.save(fpath)
                try:
                    with open(fpath, 'r', encoding='utf-8-sig') as f:
                        reader = csv.DictReader(f)
                        for r_row in reader:
                            if sec_inserted >= sec_count:
                                break
                            parsed = parse_question_csv_row(r_row)
                            if not parsed or not parsed['question']:
                                continue
                            c.execute("""INSERT INTO questions
                                         (class, subject, chapter, test_no, question_type, question,
                                          option_a, option_b, option_c, option_d, correct_answer, board, section_id)
                                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                      (class_, sec_subj, f"{sec_name}: {sec_subj}", test_no,
                                       parsed.get('question_type', 'MCQ'), parsed['question'],
                                       parsed['option_a'], parsed['option_b'], parsed['option_c'], parsed['option_d'],
                                       parsed['correct_answer'], board, section_id))
                            sec_inserted += 1
                finally:
                    if os.path.exists(fpath):
                        os.remove(fpath)
            else:
                errors.append(f"{sec_name} ({sec_subj}): No valid CSV file uploaded.")
        # Mode C: AI Generate (Default)
        else:
            try:
                type_counts = [('MCQ (4 options)', sec_count)]
                q_list, gen_err = generate_cbt_questions_in_batches(
                    class_, section, sec_subj, sec_chapter or f"{title} — {sec_name}", test_no,
                    remark=remark or f"Multi-Section: {sec_name}",
                    type_counts=type_counts, board=board, max_batch_size=10
                )
                if q_list and isinstance(q_list, list):
                    for q in q_list:
                        img_path = process_cbt_question_image(q, class_, section, sec_subj, sec_chapter)
                        c.execute("""INSERT INTO questions
                                     (class, subject, chapter, test_no, question_type, question, question_hi,
                                      option_a, option_a_hi, option_b, option_b_hi, option_c, option_c_hi,
                                      option_d, option_d_hi, correct_answer, image_path, board, section_id)
                                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                  (class_, sec_subj, f"{sec_name}: {sec_subj}", test_no,
                                   q.get('question_type', 'MCQ'), q.get('question', ''), q.get('question_hi', ''),
                                   q.get('option_a', ''), q.get('option_a_hi', ''),
                                   q.get('option_b', ''), q.get('option_b_hi', ''),
                                   q.get('option_c', ''), q.get('option_c_hi', ''),
                                   q.get('option_d', ''), q.get('option_d_hi', ''),
                                   q.get('correct_answer', ''), img_path, board, section_id))
                        sec_inserted += 1
                else:
                    errors.append(f"{sec_name} ({sec_subj}): AI Generation failed ({gen_err})")
            except Exception as e:
                errors.append(f"{sec_name} ({sec_subj}): {str(e)}")
        total_inserted += sec_inserted
    # Update question count in test_papers
    c.execute("UPDATE test_papers SET question_count=? WHERE id=?", (total_inserted, test_paper_id))
    # Record history
    c.execute("""INSERT INTO test_generation_history
                 (teacher_id, class, section, subject, chapter, test_no, output_mode,
                  total_questions, mcq_count, remark, board, paper_type)
                 VALUES (?, ?, ?, ?, ?, ?, 'cbt', ?, ?, ?, ?, 'multi_section')""",
              (uploader_id, class_, section, title, f"Multi-Section: {len(sections)} sections", test_no,
               total_inserted, total_inserted, remark or 'Multi-Section Test', board))
    c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                 VALUES (?, ?, ?, ?, ?, ?, ?)""",
              (uploader_id if uploader_type == 'teacher' else 0, teacher_name, class_, section, title, test_no, total_inserted))
    conn.commit()
    conn.close()
    if total_inserted == 0:
        return jsonify({'status': 'error', 'message': 'Failed to create sections:\n' + '\n'.join(errors)}), 500
    msg = f'Multi-Section Test "{title}" ({test_no}) created with {total_inserted} questions across {len(sections)} sections.'
    if errors:
        msg += '\nWarnings: ' + '; '.join(errors)
    return jsonify({
        'status': 'success',
        'message': msg,
        'test_paper_id': test_paper_id,
        'title': title,
        'test_no': test_no,
        'total_questions': total_inserted
    })



@app.route('/admin/generate_question_paper')


@app.route('/teacher/generate_question_paper')


def generate_question_paper():
    """
    Render unified paper view / PDF (Image 2 paper_review.html format) for a class/subject/test_no.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    class_ = request.args.get('class', '').strip()
    section = request.args.get('section', '').strip()
    subject = request.args.get('subject', '').strip()
    test_no = request.args.get('test_no', '').strip()
    if not class_ or not subject:
        return "Class and subject required", 400
    conn = get_db()
    c = conn.cursor()
    questions = _fetch_paper_questions(c, class_, subject, test_no, section)
    c.execute(
        """SELECT * FROM test_papers
           WHERE class=? AND LOWER(subject)=LOWER(?)
             AND (? = '' OR test_no=? OR test_no LIKE ?)
           ORDER BY id DESC LIMIT 1""",
        (class_, subject, test_no, test_no, f"%{test_no}%"),
    )
    paper_row = c.fetchone()
    conn.close()
    req_chapter = request.args.get('chapter', '').strip()
    req_board = request.args.get('board', '').strip()
    board_display = req_board or (questions[0].get('board') if questions and questions[0].get('board') else 'CBSE')
    display_class = f"{class_}{section}" if section else class_
    if paper_row and not req_chapter:
        paper = dict(paper_row)
    else:
        paper = {
            'id': paper_row['id'] if paper_row else 0,
            'filename': f"{display_class}_{subject}_{test_no or 'Questions'}",
            'class': class_,
            'section': section,
            'subject': subject,
            'test_no': test_no or 'All',
            'board': board_display,
            'chapter': req_chapter or (paper_row['chapter'] if paper_row else test_no),
        }
    is_download_pdf = request.args.get('format') == 'download_pdf'
    with_answers_arg = request.args.get('with_answers')
    if with_answers_arg is None:
        with_answers = not is_download_pdf
    else:
        with_answers = str(with_answers_arg).strip().lower() in ('1', 'true', 'yes')
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        chapter_override=req_chapter,
        with_answers=with_answers,
        as_pdf=is_download_pdf,
        pdf_filename=f"Question_Paper_{display_class}_{subject}.pdf",
    )



@app.route('/teacher/create_test', methods=['GET', 'POST'])


@teacher_required


@limiter.limit("13 per minute")


def teacher_create_test():
    if request.method == 'POST':
        board = request.form.get('board', 'CBSE').strip() or 'CBSE'
        class_ = request.form.get('class')
        subject = request.form.get('subject')
        chapter = request.form.get('chapter')
        num_questions = int(request.form.get('num_questions', 10))
        prompt = request.form.get('prompt', '')
        method = request.form.get('method', 'ai')  # 'ai' or 'upload'
        if method == 'upload':
            # Handle CSV upload
            file = request.files.get('csv_file')
            if file and file.filename.endswith('.csv'):
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                # Import questions from CSV
                with open(filepath, 'r', encoding='utf-8') as csvfile:
                    reader = csv.DictReader(csvfile)
                    conn = get_db()
                    c = conn.cursor()
                    for row in reader:
                        c.execute("""INSERT INTO questions 
                                   (class, subject, chapter, question, option_a, option_b, option_c, option_d, correct_answer, board)
                                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                                (class_, subject, chapter,
                                 row.get('question', ''),
                                 row.get('option a', row.get('option_a', '')),
                                 row.get('option b', row.get('option_b', '')),
                                 row.get('option c', row.get('option_c', '')),
                                 row.get('option d', row.get('option_d', '')),
                                 row.get('correct_answer', ''),
                                 board))
                    conn.commit()
                    conn.close()
                os.remove(filepath)
                return jsonify({'status': 'success', 'message': 'Questions uploaded successfully'})
        else:  # AI generation using batched Multi-Provider AI
            try:
                type_counts = [('MCQ (4 options)', num_questions)]
                questions, gen_err = generate_cbt_questions_in_batches(
                    class_, '', subject, chapter, 'AI_Test', prompt,
                    type_counts=type_counts, board=board, max_batch_size=10
                )
                if not questions:
                    return jsonify({'status': 'error', 'message': gen_err or 'Failed to generate questions'}), 500
                # Save to database (including smiles and content_type for multimodal rendering)
                conn = get_db()
                c = conn.cursor()
                for q in questions:
                    img_path = process_cbt_question_image(q, class_, '', subject, chapter)
                    q['image_path'] = img_path
                    save_question_with_answers(
                        c, q, class_, '', subject, chapter, '',
                        board=board, approved=1
                    )
                conn.commit()
                conn.close()
                return jsonify({'status': 'success', 'message': f'{len(questions)} questions generated and saved!'})
            except urllib.error.HTTPError as e:
                err_body = e.read().decode('utf-8') if hasattr(e, 'read') else str(e)
                app.logger.error(f"Gemini HTTP error: {err_body}")
                return jsonify({'status': 'error', 'message': f'Gemini API error: {e.code} - {err_body[:200]}'}), 500
            except Exception as e:
                app.logger.error(f"Teacher create test error: {e}")
                return jsonify({'status': 'error', 'message': str(e)}), 500
    # GET request - show form
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(row) for row in c.fetchall()]
    class_subject_map = {}
    for a in assignments:
        cls = a['class']
        if cls not in class_subject_map:
            class_subject_map[cls] = []
        if a['subject'] not in class_subject_map[cls]:
            class_subject_map[cls].append(a['subject'])
    category = request.args.get('category', '').strip()
    is_coding = (category == 'coding_test')
    return render_template('teacher_create_test_v2.html', assignments=assignments, class_subject_map=class_subject_map, category=category, is_coding=is_coding)



@app.route('/admin/test_papers')


@admin_required


def admin_test_papers():
    return render_template('test_papers.html', role='admin')



@app.route('/teacher/test_papers')


@teacher_required


def teacher_test_papers():
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('test_papers.html', role='teacher', assignments=assignments)



@app.route('/api/test_papers')


def api_test_papers():
    role = request.args.get('role', 'admin')
    teacher_id = session.get('teacher_id') if role == 'teacher' else None
    conn = get_db()
    c = conn.cursor()
    if role == 'teacher' and teacher_id:
        c.execute("""SELECT ta.class, ta.subject FROM teacher_assignments ta WHERE ta.teacher_id=?""", (teacher_id,))
        assigns = c.fetchall()
        papers = []
        for a in assigns:
            c.execute("""SELECT tp.*, t.name as uploader_name FROM test_papers tp
                         LEFT JOIN teachers t ON tp.uploaded_by = t.id AND tp.uploader_type='teacher'
                         WHERE tp.class=? AND tp.subject=?
                         ORDER BY tp.created_at DESC""", (a['class'], a['subject']))
            papers.extend([dict(r) for r in c.fetchall()])
    else:
        c.execute("""SELECT tp.* FROM test_papers tp ORDER BY tp.created_at DESC""")
        papers = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'papers': papers})



@app.route('/api/test_papers/upload', methods=['POST'])


def upload_test_paper():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    file = request.files.get('csv_file')
    if not file or not file.filename.endswith('.csv'):
        return jsonify({'status': 'error', 'message': 'CSV file required'}), 400
    # Parse filename convention: Class_Subject_TestNo.csv
    raw_name = os.path.splitext(file.filename)[0]
    parts = raw_name.split('_')
    if len(parts) < 3:
        return jsonify({'status': 'error',
                        'message': 'Filename must follow format: Class_Subject_TestNo (e.g. 10A_Math_Test01)'}), 400
    class_ = parts[0].strip()
    test_no = parts[-1].strip()
    subject = '_'.join(parts[1:-1]).strip()
    section = ''
    # If class has letter suffix treat it as section: e.g. 10A -> class=10, section=A
    if class_ and class_[-1].isalpha():
        section = class_[-1].upper()
        class_ = class_[:-1]
    uploader_type = 'admin' if session.get('admin_logged_in') else 'teacher'
    uploaded_by = 'admin' if uploader_type == 'admin' else str(session.get('teacher_id'))
    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)
    # Import questions
    conn = get_db()
    c = conn.cursor()
    is_avail, conflict = validate_test_number_availability(test_no, class_, subject, db_conn=conn)
    if not is_avail:
        conn.close()
        return jsonify({
            'status': 'error',
            'code': 'DUPLICATE_TEST_NO',
            'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}.",
            'conflict': conflict
        }), 409
    question_count = 0
    try:
        with open(filepath, 'r', encoding='utf-8-sig') as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                parsed = parse_question_csv_row(row)
                if not parsed or not parsed['question']:
                    continue
                c.execute("""INSERT INTO questions
                             (class, subject, chapter, question, option_a, option_b, option_c, option_d, correct_answer)
                             VALUES (?,?,?,?,?,?,?,?,?)""",
                         (class_, subject, test_no, parsed['question'],
                          parsed['option_a'], parsed['option_b'], parsed['option_c'], parsed['option_d'],
                          parsed['correct_answer']))
                question_count += 1
        c_no = canonical_test_no(test_no)
        c.execute("""INSERT INTO test_papers
                     (filename, class, section, subject, test_no, canonical_test_no, chapter,
                      uploaded_by, uploader_type, question_count, is_active, status)
                     VALUES (?,?,?,?,?,?,?,?,?,?,1,'active')""",
                  (raw_name, class_, section, subject, test_no, c_no, test_no, uploaded_by, uploader_type, question_count))
        # Record into mcq_test_history table
        t_id = session.get('teacher_id')
        t_name = uploader_type.capitalize()
        if t_id:
            c.execute("SELECT name FROM teachers WHERE id=?", (t_id,))
            t_r = c.fetchone()
            if t_r: t_name = t_r['name']
        c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                     VALUES (?,?,?,?,?,?,?)""",
                  (t_id, t_name, class_, section, subject, test_no, question_count))
        c.execute("""INSERT INTO test_generation_history
                     (teacher_id,class,section,subject,chapter,test_no,output_mode,
                      total_questions,mcq_count,assertion_count,very_short_count,
                      short_count,long_count,case_study_count,remark)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (uploaded_by, class_, section, subject, test_no, test_no, 'cbt',
                   question_count, question_count, 0, 0, 0, 0, 0, 'Test Paper CSV Upload'))
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        os.remove(filepath)
        return jsonify({'status': 'error', 'message': str(e)}), 500
    conn.close()
    os.remove(filepath)
    return jsonify({'status': 'success',
                    'message': f'Uploaded {question_count} questions for {class_}{section} {subject} - {test_no}'})



@app.route('/api/test_papers/<int:paper_id>/toggle', methods=['POST'])


def toggle_test_paper(paper_id):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, filename, test_no, class, subject, is_active FROM test_papers WHERE id=?", (paper_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Not found'}), 404
    new_status = 0 if row['is_active'] else 1
    c.execute("UPDATE test_papers SET is_active=? WHERE id=?", (new_status, paper_id))
    conn.commit()
    conn.close()
    status_label = "Active (visible to students)" if new_status else "Inactive (hidden from students)"
    msg = f"Test Paper '{row['filename']}' is now {status_label}."
    return jsonify({'status': 'success', 'is_active': new_status, 'message': msg})



@app.route('/api/test_papers/<int:paper_id>/delete', methods=['DELETE', 'POST'])


def delete_test_paper(paper_id):
    """Delete a CBT test paper and all its associated questions from the database."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_papers WHERE id=?", (paper_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Test paper not found'}), 404
    paper = dict(row)
    # Check teacher authorization
    if session.get('teacher_logged_in') and not session.get('admin_logged_in'):
        t_id = str(session.get('teacher_id'))
        if str(paper.get('uploaded_by')) != t_id:
            c.execute("SELECT 1 FROM teacher_assignments WHERE teacher_id=? AND class=? AND subject=?",
                      (t_id, paper['class'], paper['subject']))
            if not c.fetchone():
                conn.close()
                return jsonify({'status': 'error', 'message': 'Not authorized to delete this test paper'}), 403
    # Test Register deletion policy: verify student attempts
    attempts = count_student_attempts_for_test(paper['class'], paper['subject'], paper['test_no'], db_conn=conn)
    u_type = 'teacher' if session.get('teacher_logged_in') else 'admin'
    u_id = session.get('teacher_id') if session.get('teacher_logged_in') else 0
    if attempts > 0:
        # Soft delete: archive paper and keep number reserved in Register to protect student results
        c.execute("UPDATE test_papers SET status='deleted', is_active=0 WHERE id=?", (paper_id,))
        conn.commit()
        conn.close()
        log_audit_event(u_type, u_id, 'CBT_PAPER_SOFT_DELETE', 'test_papers', paper_id, request.remote_addr)
        return jsonify({
            'status': 'success',
            'message': f"Test '{paper['test_no']}' has {attempts} student attempt(s). It has been archived / soft-deleted (test number remains reserved in the Register to safeguard student results).",
            'soft_deleted': True
        })
    # 0 attempts: Hard delete and free up the test number
    c.execute("""DELETE FROM questions 
                 WHERE (class=? OR class=?) 
                   AND (LOWER(subject)=LOWER(?)) 
                   AND (test_no=? OR chapter=?)""",
              (paper['class'],
               paper['class'].replace('th','').replace('st','').replace('nd','').replace('rd',''),
               paper['subject'], paper['test_no'], paper['test_no']))
    del_questions = c.rowcount
    c.execute("DELETE FROM test_papers WHERE id=?", (paper_id,))
    c.execute("""DELETE FROM mcq_test_history WHERE class=? AND LOWER(subject)=LOWER(?) AND test_no=?""",
              (paper['class'], paper['subject'], paper['test_no']))
    c.execute("""DELETE FROM test_generation_history WHERE class=? AND LOWER(subject)=LOWER(?) AND test_no=?""",
              (paper['class'], paper['subject'], paper['test_no']))
    conn.commit()
    conn.close()
    log_audit_event(u_type, u_id, 'CBT_PAPER_DELETE', 'test_papers', paper_id, request.remote_addr)
    return jsonify({
        'status': 'success',
        'message': f"Test Paper '{paper.get('filename')}' and {del_questions} CBT questions deleted successfully."
    })



@app.route('/admin/paper/<int:paper_id>/review')


@app.route('/teacher/paper/<int:paper_id>/review')


def view_paper_review_by_id(paper_id):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_papers WHERE id=?", (paper_id,))
    paper_row = c.fetchone()
    if not paper_row:
        conn.close()
        return "Test paper not found", 404
    paper = dict(paper_row)
    questions = _fetch_paper_questions(c, paper['class'], paper['subject'], paper['test_no'], paper.get('section') or '')
    conn.close()
    return render_unified_paper_review(paper=paper, questions=questions, with_answers=True, as_pdf=False)



@app.route('/admin/paper/review')


@app.route('/teacher/paper/review')


def view_paper_review_by_params():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    test_no = request.args.get('test_no', '').strip()
    section = request.args.get('section', '').strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT * FROM test_papers
        WHERE class=? AND LOWER(subject)=LOWER(?) AND (test_no=? OR test_no LIKE ?)
        ORDER BY id DESC LIMIT 1
    """, (class_, subject, test_no, f"%{test_no}%"))
    paper_row = c.fetchone()
    if paper_row:
        paper = dict(paper_row)
    else:
        paper = {
            'id': 0,
            'filename': f"{class_}{section}_{subject}_{test_no}",
            'class': class_,
            'section': section,
            'subject': subject,
            'test_no': test_no,
            'board': request.args.get('board', 'CBSE'),
            'chapter': request.args.get('chapter', test_no)
        }
    questions = _fetch_paper_questions(c, class_, subject, test_no, section)
    conn.close()
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        chapter_override=request.args.get('chapter', '').strip(),
        with_answers=True,
        as_pdf=False,
    )



@app.route('/api/paper/<int:paper_id>/pdf', endpoint='paper_download_pdf_route')


@app.route('/api/paper/pdf', endpoint='paper_download_pdf_route_params')


def paper_download_pdf_route(paper_id=None):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    if paper_id:
        c.execute("SELECT * FROM test_papers WHERE id=?", (paper_id,))
        p_row = c.fetchone()
        if not p_row:
            conn.close()
            return "Not found", 404
        paper = dict(p_row)
        class_ = paper['class']
        subject = paper['subject']
        test_no = paper['test_no']
        section = paper.get('section', '')
    else:
        class_ = request.args.get('class', '').strip()
        subject = request.args.get('subject', '').strip()
        test_no = request.args.get('test_no', '').strip()
        section = request.args.get('section', '').strip()
        paper = {
            'id': 0,
            'filename': f"{class_}{section}_{subject}_{test_no or 'Paper'}",
            'class': class_,
            'section': section,
            'subject': subject,
            'test_no': test_no,
            'board': request.args.get('board', 'CBSE'),
            'chapter': request.args.get('chapter', test_no),
        }
    questions = _fetch_paper_questions(c, class_, subject, test_no, section)
    conn.close()
    with_answers = request.args.get('with_answers', '0') == '1'
    suffix = 'With_Answers' if with_answers else 'Question_Paper'
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        chapter_override=request.args.get('chapter', '').strip(),
        with_answers=with_answers,
        as_pdf=True,
        pdf_filename=f"{paper['filename']}_{suffix}.pdf",
    )



@app.route('/api/test_papers/<int:paper_id>/pdf')


def test_paper_pdf(paper_id):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_papers WHERE id=?", (paper_id,))
    paper = c.fetchone()
    if not paper:
        conn.close()
        return "Not found", 404
    paper = dict(paper)
    questions = _fetch_paper_questions(c, paper['class'], paper['subject'], paper['test_no'], paper.get('section') or '')
    if not questions and paper.get('filename'):
        parts = paper['filename'].split('_')
        if len(parts) >= 3:
            raw_cls = parts[0]
            subj = '_'.join(parts[1:-1]).replace('_', ' ')
            m = re.match(r'^(\d+)([A-Za-z]*)', raw_cls)
            if m:
                questions = _fetch_paper_questions(c, m.group(1), subj, '', m.group(2))
    if not questions:
        c.execute("""SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
                            q.option_a, q.option_b, q.option_c, q.option_d,
                            q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image,
                            q.correct_answer, q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
                            CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END as question_type
                     FROM questions q
                     ORDER BY q.id LIMIT 50""")
        questions = [dict(r) for r in c.fetchall()]
    conn.close()
    is_download_pdf = request.args.get('format') == 'download_pdf'
    with_answers_arg = request.args.get('with_answers')
    with_answers = (not is_download_pdf) if with_answers_arg is None else (str(with_answers_arg).strip().lower() in ('1', 'true', 'yes'))
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        with_answers=with_answers,
        as_pdf=is_download_pdf,
        pdf_filename=f"{paper['filename']}.pdf",
    )



@app.route('/admin/create_test', methods=['GET', 'POST'])


@admin_required


@limiter.limit("13 per minute")


def admin_create_test():
    """Feature #8: Admin test generation - unrestricted class/subject access."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, subject FROM questions WHERE class IS NOT NULL AND class!='' ORDER BY class, subject")
    all_pairs = [dict(r) for r in c.fetchall()]
    if request.method == 'POST':
        import urllib.request, json as json_lib
        board     = request.form.get('board', 'CBSE').strip() or 'CBSE'
        class_    = request.form.get('class','').strip()
        section   = request.form.get('section','').strip()
        subject   = request.form.get('subject','').strip()
        chapter   = request.form.get('chapter','').strip()
        test_no   = request.form.get('test_no','').strip()
        remark    = request.form.get('remark','').strip()
        output_mode = request.form.get('output_mode','cbt')
        method    = request.form.get('method','ai')
        # Test Register: capture requested teacher and enforce HARD duplicate block
        requested_by_name = request.form.get('requested_by','').strip() or request.form.get('requested_by_name','').strip()
        req_teacher_id = request.form.get('requested_by_id','').strip()
        if not req_teacher_id and requested_by_name:
            c.execute("SELECT id FROM teachers WHERE LOWER(name)=LOWER(?) LIMIT 1", (requested_by_name,))
            _tr_match = c.fetchone()
            if _tr_match:
                req_teacher_id = str(_tr_match['id'])
        is_avail, conflict = validate_test_number_availability(test_no, class_, subject, board=board, section=section, db_conn=conn)
        if not is_avail:
            conn.close()
            return jsonify({
                'status': 'error',
                'code': 'DUPLICATE_TEST_NO',
                'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}.",
                'conflict': conflict
            }), 409
        if method == 'upload':
            eng_file = request.files.get('english_csv') or request.files.get('csv_file')
            hindi_file = request.files.get('hindi_csv')
            if not eng_file or not eng_file.filename.endswith('.csv'):
                conn.close()
                return jsonify({'status':'error','message':'English CSV file is required'}), 400
            # 1. Process compulsory English CSV & record inserted Row IDs
            eng_filename = secure_filename(eng_file.filename)
            eng_filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"eng_{uuid.uuid4().hex[:8]}_{eng_filename}")
            eng_file.save(eng_filepath)
            inserted_ids = []
            try:
                with open(eng_filepath, 'r', encoding='utf-8-sig') as csvfile:
                    reader = csv.DictReader(csvfile)
                    for row in reader:
                        parsed = parse_question_csv_row(row)
                        if not parsed or not parsed['question']:
                            continue
                        c.execute("""INSERT INTO questions
                                   (class, subject, chapter, test_no, question, option_a, option_b, option_c, option_d, correct_answer, board)
                                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                                 (class_, subject, chapter or test_no, test_no,
                                  parsed['question'], parsed['option_a'], parsed['option_b'],
                                  parsed['option_c'], parsed['option_d'], parsed['correct_answer'], board))
                        inserted_ids.append(c.lastrowid)
                conn.commit()
            except Exception as e:
                conn.close()
                return jsonify({'status':'error','message':f'Error parsing English CSV: {str(e)}'}), 400
            finally:
                if os.path.exists(eng_filepath):
                    os.remove(eng_filepath)
            if not inserted_ids:
                conn.close()
                return jsonify({'status':'error','message':'No valid questions found in English CSV'}), 400
            # 2. Process optional Hindi CSV & update matching English questions via Row index
            hindi_updated = 0
            if hindi_file and hindi_file.filename.endswith('.csv'):
                hin_filename = secure_filename(hindi_file.filename)
                hin_filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"hin_{uuid.uuid4().hex[:8]}_{hin_filename}")
                hindi_file.save(hin_filepath)
                try:
                    with open(hin_filepath, 'r', encoding='utf-8-sig') as csvfile:
                        reader = csv.DictReader(csvfile)
                        for idx, row in enumerate(reader):
                            if idx < len(inserted_ids):
                                parsed = parse_question_csv_row(row)
                                if parsed and parsed['question']:
                                    c.execute("""UPDATE questions SET
                                               question_hi=?, option_a_hi=?, option_b_hi=?, option_c_hi=?, option_d_hi=?
                                               WHERE id=?""",
                                             (parsed['question'], parsed['option_a'], parsed['option_b'],
                                              parsed['option_c'], parsed['option_d'], inserted_ids[idx]))
                                    hindi_updated += 1
                    conn.commit()
                except Exception as e:
                    app.logger.warning(f"Error parsing Hindi CSV: {str(e)}")
                finally:
                    if os.path.exists(hin_filepath):
                        os.remove(hin_filepath)
            # 3. Record test generation history & test paper entries
            uploader_type = 'admin' if session.get('admin_logged_in') else 'teacher'
            uploader_id = 'admin' if uploader_type == 'admin' else str(session.get('teacher_id') or '0')
            teacher_name = uploader_type.capitalize()
            t_id = session.get('teacher_id')
            if t_id:
                c.execute("SELECT name FROM teachers WHERE id=?", (t_id,))
                t_r = c.fetchone()
                if t_r: teacher_name = t_r['name']
            c.execute("""INSERT INTO test_generation_history
                         (teacher_id,class,section,subject,chapter,test_no,output_mode,
                          total_questions,mcq_count,assertion_count,very_short_count,
                          short_count,long_count,case_study_count,remark,board)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (uploader_id, class_, section, subject, chapter or test_no, test_no, output_mode,
                       len(inserted_ids), len(inserted_ids), 0, 0, 0, 0, 0, remark or 'CSV Upload', board))
            c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                         VALUES (?,?,?,?,?,?,?)""",
                      (t_id or 0, teacher_name, class_, section, subject, test_no, len(inserted_ids)))
            if output_mode in ('cbt', 'both'):
                c_no = canonical_test_no(test_no)
                c.execute("""INSERT INTO test_papers
                             (filename,class,section,subject,test_no,canonical_test_no,chapter,
                              uploaded_by,uploader_type,requested_by_id,requested_by_name,
                              question_count,is_active,status,board)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?)""",
                          (f"{class_}{section}_{subject}_{test_no}", class_, section, subject, test_no,
                           c_no, chapter or test_no, uploader_id, uploader_type, req_teacher_id or None,
                           requested_by_name or None, len(inserted_ids), board))
            conn.commit()
            conn.close()
            msg = f"{len(inserted_ids)} English questions uploaded"
            if hindi_updated > 0:
                msg += f" (with {hindi_updated} Hindi translations mapped)"
            return jsonify({'status':'success','message': msg})
        mcq_count        = int(request.form.get('mcq_count', 0) or 0)
        assertion_count  = int(request.form.get('assertion_count', 0) or 0)
        true_false_count = int(request.form.get('true_false_count', 0) or 0)
        fill_blank_count = int(request.form.get('fill_blank_count', 0) or 0)
        one_word_count   = int(request.form.get('one_word_count', 0) or 0)
        type_counts = []
        if mcq_count:        type_counts.append(('MCQ', mcq_count))
        if assertion_count:  type_counts.append(('Assertion-Reason', assertion_count))
        if true_false_count: type_counts.append(('True/False', true_false_count))
        if fill_blank_count: type_counts.append(('Fill in the Blank', fill_blank_count))
        if one_word_count:   type_counts.append(('One-Word Answer', one_word_count))
        if not type_counts:
            conn.close()
            return jsonify({'status':'error','message':'Enter at least 1 question quantity'}), 400
        # Check duplicate test_no upfront to avoid waiting on AI generation
        if output_mode in ('cbt', 'both'):
            c.execute("SELECT COUNT(*) as cnt FROM questions WHERE class=? AND subject=? AND test_no=?",
                     (class_, subject, test_no))
            if c.fetchone()['cnt'] > 0:
                conn.close()
                return jsonify({'status':'error',
                                'message':f'Test No "{test_no}" already exists for {subject} Class {class_}. Use a different Test No.'}), 400

        # ── AI generation (batched to prevent token truncation) ──
        try:
            questions, gen_err = generate_cbt_questions_in_batches(
                class_, section, subject, chapter, test_no, remark,
                type_counts=type_counts, board=board, max_batch_size=10
            )
            if not questions:
                conn.close()
                return jsonify({'status':'error','message': gen_err or 'Failed to generate questions'}), 500
            c.execute("""INSERT INTO test_generation_history
                         (teacher_id,class,section,subject,chapter,test_no,output_mode,
                          total_questions,mcq_count,assertion_count,very_short_count,
                          short_count,long_count,case_study_count,remark,board)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      ('admin',class_,section,subject,chapter,test_no,output_mode,
                       len(questions),mcq_count,assertion_count,0,0,0,0,remark,board))
            c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                         VALUES (0, 'Admin', ?, ?, ?, ?, ?)""",
                      (class_, section, subject, test_no, len(questions)))
            if output_mode in ('cbt', 'both'):
                inserted = 0
                for q in questions:
                    img_path = process_cbt_question_image(q, class_, section, subject, chapter)
                    q['image_path'] = img_path
                    save_question_with_answers(
                        c, q, class_, section, subject, chapter or test_no, test_no,
                        board=board, approved=1
                    )
                    inserted += 1
                c_no = canonical_test_no(test_no)
                c.execute("""INSERT INTO test_papers
                             (filename,class,section,subject,test_no,canonical_test_no,chapter,
                              uploaded_by,uploader_type,requested_by_id,requested_by_name,
                              question_count,is_active,status,board)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?)""",
                          (f"{class_}{section}_{subject}_{test_no}", class_, section, subject, test_no,
                           c_no, chapter or test_no, 'admin', 'admin', req_teacher_id or None,
                           requested_by_name or None, inserted, board))
                conn.commit()
            conn.commit()
            history_id = c.lastrowid
            conn.close()
            if output_mode == 'print':
                return jsonify({'status':'success','mode':'print',
                                'questions':questions,'history_id':history_id,
                                'message':f'{len(questions)} questions generated'})
            return jsonify({'status':'success','mode':'cbt',
                            'message':f'{len(questions)} questions generated. Test No: {test_no}'})
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8') if hasattr(e, 'read') else str(e)
            app.logger.error(f"Gemini HTTP error: {err_body}")
            return jsonify({'status':'error','message':f'Gemini API error: {e.code} - {err_body[:200]}'}), 500
        except Exception as e:
            app.logger.error(f"Gemini exception: {str(e)}")
            return jsonify({'status':'error','message':str(e)}), 500
    conn.close()
    category = request.args.get('category', '').strip()
    is_coding = (category == 'coding_test')
    return render_template('admin_create_test.html', all_pairs=all_pairs, category=category, is_coding=is_coding)



def _build_descriptive_pdf_html(paper_data, meta_info, logo_base64=None):
    """Build print-safe Image 2-styled HTML for WeasyPrint PDF generation of saved descriptive papers."""
    meta_info = meta_info or {}
    school_name = meta_info.get('school_name') or get_setting('school_name', 'RRB Group of Schools')
    school_address = meta_info.get('school_address') or ''
    academic_sess = meta_info.get('academic_session') or ''
    paper_type = meta_info.get('paper_type') or 'Descriptive Paper'
    exam_type = meta_info.get('exam_type') or ''
    is_graded = meta_info.get('is_graded', paper_type in ('Descriptive Paper', 'DPP'))
    class_ = meta_info.get('class') or ''
    section = meta_info.get('section') or ''
    subject = meta_info.get('subject') or ''
    topic_str = str(meta_info.get('topic') or '').strip()
    is_full_syl = meta_info.get('full_syllabus') in (True, 'yes', 'true', '1') or topic_str.lower() in (
        'full syllabus', 'complete syllabus', 'all chapters', 'whole syllabus', 'none', 'all topics', ''
    )
    duration = meta_info.get('duration') or '3 Hours'
    max_marks = meta_info.get('max_marks') or ''

    def _fmt(val):
        if not val:
            return ''
        return latex_to_html_math(str(val)).replace('\n', '<br>')

    secs_html = ''
    for sec in (paper_data or {}).get('sections', []):
        label = _fmt(sec.get('section_label', 'Section'))
        title = _fmt(sec.get('section_title', ''))
        inst = _fmt(sec.get('instruction', ''))
        marks_q = sec.get('marks_per_question', 1)
        q_cnt = len(sec.get('questions', []) or [])
        right_meta = f"{q_cnt} Questions{' · ' + str(marks_q) + 'M Each' if is_graded else ''}"
        secs_html += f"""
        <div class='section-header'>
          <span>{label}{': ' + title if title else ''}</span>
          <span class='sec-marks'>{right_meta}</span>
        </div>"""
        if inst:
            secs_html += f"<div class='instructions-box'><strong>Note:</strong> {inst}</div>"
        for idx, q in enumerate(sec.get('questions', []), start=1):
            q_num = q.get('number', idx)
            q_html = _fmt(q.get('question', ''))
            badge = f"<span class='q-type-badge'>[{marks_q}M]</span>" if is_graded else ''
            secs_html += f"<div class='q-card'><div class='q-top-row'><span class='q-number-pill'>Q{q_num}. {badge}</span></div><div class='q-statement'>{q_html}</div>"
            if q.get('image_base64'):
                secs_html += f"<div style='margin:5px 0;'><img src='{q['image_base64']}' style='max-width:260px;max-height:170px;border:0.6pt solid #cbd5e1;border-radius:4px;' alt='Diagram'></div>"
            elif q.get('image_placeholder'):
                secs_html += f"<div style='background:#fef08a;color:#854d0e;padding:4px 10px;border-radius:4px;font-weight:bold;font-size:8pt;margin:4px 0;display:inline-block;'>[IMAGE NEEDED: {q['image_placeholder']}]</div>"
            if q.get('options'):
                secs_html += "<div class='options-grid'>"
                for opt in q['options']:
                    secs_html += f"<div class='opt-box'>{_fmt(opt)}</div>"
                secs_html += "</div>"
            if q.get('sub_questions'):
                secs_html += "<ol type='i' style='padding-left:18px;margin:4px 0;font-size:8.4pt;'>"
                for sq in q['sub_questions']:
                    sq_t = sq.get('question', '') if isinstance(sq, dict) else str(sq)
                    secs_html += f"<li style='margin-bottom:2px;'>{_fmt(sq_t)}</li>"
                secs_html += "</ol>"
            secs_html += "</div>"

    logo_tag = f"<img src='{logo_base64}' class='school-logo' alt='Logo'>" if logo_base64 else ''
    topic_val = topic_str if (not is_full_syl and topic_str) else 'All Chapters'
    marks_cell = f"<td><strong>Maximum Marks:</strong> {max_marks}</td>" if (is_graded and max_marks) else f"<td><strong>Total Questions:</strong> {meta_info.get('total_questions', '')}</td>"
    exam_sub = f"{paper_type.upper()}{' · ' + exam_type.upper() if exam_type and exam_type.lower() != paper_type.lower() else ''}{f' · Session {academic_sess}' if academic_sess else ''}"
    date_str = datetime.datetime.now().strftime('%d/%m/%Y')
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'>
<style>
  @page {{ size: A4 portrait; margin: 10mm 11mm 12mm 11mm; @bottom-center {{ content: "Page " counter(page) " of " counter(pages); font-family: 'Segoe UI', Arial, sans-serif; font-size: 7.5pt; color: #64748b; }} }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Plus Jakarta Sans', 'Segoe UI', Arial, sans-serif; font-size: 8.8pt; line-height: 1.35; color: #1e293b; margin: 0; padding: 0; background: #fff; }}
  .school-header {{ display: flex; align-items: center; justify-content: center; gap: 12px; border-bottom: 1.8pt solid #1e293b; padding-bottom: 6px; margin-bottom: 8px; text-align: center; }}
  .school-logo {{ max-height: 44px; max-width: 120px; object-fit: contain; }}
  .school-name {{ font-size: 13.5pt; font-weight: 800; color: #0f172a; line-height: 1.18; }}
  .exam-title {{ font-size: 8.2pt; font-weight: 700; color: #334155; margin-top: 2px; text-transform: uppercase; letter-spacing: 0.04em; }}
  .meta-grid {{ width: 100%; border-collapse: collapse; margin-bottom: 8px; background: #f8fafc; border: 0.9pt solid #cbd5e1; font-size: 7.8pt; }}
  .meta-grid td {{ padding: 3.5px 8px; border: 0.6pt solid #cbd5e1; }}
  .meta-grid strong {{ color: #0f172a; }}
  .instructions-box {{ font-size: 7.6pt; color: #475569; background: #ffffff; padding: 4px 9px; border-left: 2.5pt solid #4f46e5; margin-bottom: 7px; }}
  .section-header {{ background: #1e293b; color: #ffffff; padding: 4.5px 10px; border-radius: 4px; font-weight: 800; font-size: 8.4pt; display: flex; align-items: center; justify-content: space-between; margin: 10px 0 6px 0; page-break-after: avoid; break-after: avoid; }}
  .section-header .sec-marks {{ font-size: 7.4pt; font-weight: 600; color: #cbd5e1; }}
  .q-card {{ border: 0.75pt solid #cbd5e1; border-radius: 6px; padding: 7px 11px; margin-bottom: 6px; background: #ffffff; page-break-inside: avoid; break-inside: avoid; }}
  .q-top-row {{ margin-bottom: 3px; }}
  .q-number-pill {{ font-weight: 800; color: #0f172a; font-size: 8.8pt; }}
  .q-type-badge {{ font-size: 6.8pt; font-weight: 700; padding: 1px 5px; border-radius: 3px; background: #e0e7ff; color: #3730a3; border: 0.5pt solid #c7d2fe; margin-left: 5px; }}
  .q-statement {{ font-size: 8.8pt; font-weight: 600; color: #0f172a; line-height: 1.35; }}
  .options-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 4px 10px; margin-top: 5px; }}
  .opt-box {{ padding: 4px 8px; border-radius: 4px; border: 0.6pt solid #cbd5e1; background: #f8fafc; font-size: 8.2pt; }}
</style>
</head><body>
<div class='school-header'>
  {logo_tag}
  <div>
    <div class='school-name'>{school_name}</div>
    {f"<div style='font-size:7.6pt;color:#64748b;'>{school_address}</div>" if school_address else ''}
    <div class='exam-title'>{exam_sub}</div>
  </div>
</div>
<table class='meta-grid'>
  <tr>
    <td><strong>Class &amp; Section:</strong> Class {class_}{section}</td>
    <td><strong>Subject:</strong> {subject}</td>
    <td><strong>Paper Type:</strong> {paper_type}</td>
  </tr>
  <tr>
    <td><strong>Chapter / Topic:</strong> {topic_val}</td>
    <td><strong>Time Allowed:</strong> {duration}</td>
    {marks_cell}
  </tr>
  <tr>
    <td><strong>Date:</strong> {date_str}</td>
    <td><strong>Session:</strong> {academic_sess or 'Current'}</td>
    <td><strong>Evaluator:</strong> Faculty</td>
  </tr>
</table>
{secs_html}
</body></html>"""


@app.route('/api/test_generation_history/<int:hid>/pdf')


def test_gen_history_pdf(hid):
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_admin and not is_teacher:
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_generation_history WHERE id=?", (hid,))
    hist = c.fetchone()
    if not hist:
        conn.close()
        return "Not found", 404
    hist = dict(hist)
    if not is_admin and str(hist.get('teacher_id')) not in (str(session.get('teacher_id')), 'admin'):
        conn.close()
        return "Forbidden", 403
    _, logo_base64 = _load_school_logo_b64()
    # If this is a Descriptive / Word paper snapshot, render PDF directly from snapshot
    if hist.get('paper_json'):
        try:
            snap = json.loads(hist['paper_json'])
            conn.close()
            rendered_desc = _build_descriptive_pdf_html(snap.get('paper') or {}, snap.get('meta') or {}, logo_base64=logo_base64)
            pdf = HTML(string=rendered_desc, base_url=request.base_url).write_pdf()
            resp = make_response(pdf)
            resp.headers['Content-Type'] = 'application/pdf'
            resp.headers['Content-Disposition'] = f'attachment; filename=descriptive_{hist.get("class","")}_{hist.get("subject","")}_{hid}.pdf'
            return resp
        except Exception as e_snap:
            app.logger.warning(f"Descriptive PDF snapshot fallback failed for hid={hid}: {e_snap}")
    if (hist.get('output_mode') or '').lower() == 'docx':
        conn.close()
        return "Descriptive paper snapshot not stored for this legacy entry. Please download it from Test Papers Shared Repository.", 404
    questions = _fetch_paper_questions(
        c,
        hist.get('class', ''),
        hist.get('subject', ''),
        hist.get('test_no') or hist.get('chapter') or '',
        hist.get('section') or '',
    )
    conn.close()
    paper = {
        'id': 0,
        'filename': f"{hist.get('class','')}{hist.get('section','')}_{hist.get('subject','')}_{hist.get('test_no') or 'Test'}",
        'class': hist.get('class', ''),
        'section': hist.get('section', ''),
        'subject': hist.get('subject', ''),
        'test_no': hist.get('test_no') or 'All',
        'board': 'CBSE',
        'chapter': hist.get('chapter') or hist.get('test_no') or '',
    }
    with_answers = request.args.get('with_answers', '0') == '1'
    suffix = 'With_Answers' if with_answers else 'Question_Paper'
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        chapter_override=hist.get('chapter') or '',
        with_answers=with_answers,
        as_pdf=True,
        pdf_filename=f"test_{hist.get('test_no') or hid}_{suffix}.pdf",
        pdf_qp_url=f"/api/test_generation_history/{hid}/pdf?with_answers=0",
        pdf_key_url=f"/api/test_generation_history/{hid}/pdf?with_answers=1",
    )



@app.route('/api/generate_diagram', methods=['POST'])


def generate_diagram():
    """Proxy endpoint: receives an image prompt, calls Gemini Imagen, returns base64 image."""
    if not session.get('teacher_logged_in') and not session.get('admin_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    import urllib.request, json as json_lib
    data = request.get_json() or {}
    image_prompt = data.get('prompt', '').strip()
    if not image_prompt:
        return jsonify({'status': 'error', 'message': 'No prompt provided'}), 400
    gemini_api_key = _get_gemini_key()
    if not gemini_api_key:
        return jsonify({'status': 'error', 'message': 'GEMINI_API_KEY not set'}), 500
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={gemini_api_key}"
        payload = json_lib.dumps({
            "instances": [{"prompt": image_prompt}],
            "parameters": {"sampleCount": 1, "aspectRatio": "1:1", "safetyFilterLevel": "block_some"}
        }).encode('utf-8')
        req = urllib.request.Request(url, data=payload,
                                     headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=45) as resp:
            result = json_lib.loads(resp.read().decode('utf-8'))
        img_b64 = result['predictions'][0]['bytesBase64Encoded']
        mime = result['predictions'][0].get('mimeType', 'image/png')
        return jsonify({'status': 'success', 'image': f'data:{mime};base64,{img_b64}',
                        'prompt': image_prompt})
    except urllib.error.HTTPError as e:
        err = e.read().decode('utf-8')
        return jsonify({'status': 'error', 'message': f'Imagen API error: {err}'}), 500
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/test_generation_history/<int:hid>/delete', methods=['DELETE'])


def delete_test_history(hid):
    """Feature #1: Delete individual test history entry (restricted to owner or admin)."""
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_teacher and not is_admin:
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, teacher_id FROM test_generation_history WHERE id=?", (hid,))
    row = c.fetchone()
    if not row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Entry not found'}), 404
    if not is_admin and str(row['teacher_id']) != str(session.get('teacher_id')):
        conn.close()
        return jsonify({'status': 'error', 'message': 'Permission denied: You can only delete your own generated history.'}), 403
    c.execute("DELETE FROM test_generation_history WHERE id=?", (hid,))
    conn.commit()
    conn.close()
    u_type = 'teacher' if (is_teacher and not is_admin) else 'admin'
    u_id = session.get('teacher_id') if u_type == 'teacher' else 'admin'
    log_audit_event(u_type, u_id, 'PAPER_DELETE', 'test_generation_history', hid, request.remote_addr)
    return jsonify({'status': 'success'})



@app.route('/api/test_generation_history/<int:hid>/print_preview')


def test_gen_print_preview(hid):
    """Feature #6: Return unified Image 2 print/review preview (supports descriptive snapshots & CBT tests)."""
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_teacher and not is_admin:
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_generation_history WHERE id=?", (hid,))
    hist = c.fetchone()
    if not hist:
        conn.close()
        return "Not found", 404
    hist = dict(hist)
    if not is_admin and str(hist.get('teacher_id')) not in (str(session.get('teacher_id')), 'admin'):
        conn.close()
        return "Forbidden", 403
    school_name = get_setting('school_name', 'RRB Group of Schools')
    _, logo_base64 = _load_school_logo_b64()
    if hist.get('paper_json'):
        try:
            snap = json.loads(hist['paper_json'])
            conn.close()
            doc_link = f"/api/shared_papers/download/{hist['doc_rel_path']}" if hist.get('doc_rel_path') else ''
            docx_link = f"/api/shared_papers/download/{hist['docx_rel_path']}" if hist.get('docx_rel_path') else ''
            return render_template('descriptive_history_print.html',
                                   school_name=school_name,
                                   logo_base64=logo_base64,
                                   hist=hist,
                                   paper=snap.get('paper') or {'sections': []},
                                   meta=snap.get('meta') or {},
                                   doc_link=doc_link,
                                   docx_link=docx_link,
                                   pdf_link=f"/api/test_generation_history/{hid}/pdf")
        except Exception as e_snap:
            app.logger.warning(f"Failed to parse paper_json for hid={hid}: {e_snap}")
    if (hist.get('output_mode') or '').lower() == 'docx':
        conn.close()
        return "<h3>Descriptive Paper preview snapshot is unavailable for this legacy record. Please download the Word document from Test Papers repository.</h3>", 404
    questions = _fetch_paper_questions(
        c,
        hist.get('class', ''),
        hist.get('subject', ''),
        hist.get('test_no') or hist.get('chapter') or '',
        hist.get('section') or '',
    )
    conn.close()
    paper = {
        'id': 0,
        'filename': f"{hist.get('class','')}{hist.get('section','')}_{hist.get('subject','')}_{hist.get('test_no') or 'Test'}",
        'class': hist.get('class', ''),
        'section': hist.get('section', ''),
        'subject': hist.get('subject', ''),
        'test_no': hist.get('test_no') or 'All',
        'board': 'CBSE',
        'chapter': hist.get('chapter') or hist.get('test_no') or '',
    }
    return render_unified_paper_review(
        paper=paper,
        questions=questions,
        chapter_override=hist.get('chapter') or '',
        with_answers=True,
        as_pdf=False,
        pdf_qp_url=f"/api/test_generation_history/{hid}/pdf?with_answers=0",
        pdf_key_url=f"/api/test_generation_history/{hid}/pdf?with_answers=1",
    )



@app.route('/teacher/create_test_v2', methods=['GET', 'POST'])


@teacher_required


@limiter.limit("13 per minute")


def teacher_create_test_v2():
    teacher_id = session.get('teacher_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT DISTINCT class, section, subject FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assignments = [dict(r) for r in c.fetchall()]
    if request.method == 'POST':
        import urllib.request, json as json_lib
        board    = request.form.get('board', 'CBSE').strip() or 'CBSE'
        class_   = request.form.get('class','').strip()
        section  = request.form.get('section','').strip()
        subject  = request.form.get('subject','').strip()
        chapter  = request.form.get('chapter','').strip()
        test_no  = request.form.get('test_no','').strip()
        remark   = request.form.get('remark','').strip()
        output_mode = request.form.get('output_mode','cbt')
        method   = request.form.get('method','ai')
        # Test Register: duplicate check
        is_avail, conflict = validate_test_number_availability(test_no, class_, subject, board=board, section=section, db_conn=conn)
        if not is_avail:
            conn.close()
            return jsonify({
                'status': 'error',
                'code': 'DUPLICATE_TEST_NO',
                'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}.",
                'conflict': conflict
            }), 409
        mcq_count        = int(request.form.get('mcq_count', 0) or 0)
        assertion_count  = int(request.form.get('assertion_count', 0) or 0)
        true_false_count = int(request.form.get('true_false_count', 0) or 0)
        fill_blank_count = int(request.form.get('fill_blank_count', 0) or 0)
        one_word_count   = int(request.form.get('one_word_count', 0) or 0)
        very_short_count = int(request.form.get('very_short_count', 0) or 0)
        short_count      = int(request.form.get('short_count', 0) or 0)
        long_count       = int(request.form.get('long_count', 0) or 0)
        case_study_count = int(request.form.get('case_study_count', 0) or 0)
        if method == 'upload':
            eng_file = request.files.get('english_csv') or request.files.get('csv_file')
            hindi_file = request.files.get('hindi_csv')
            if not eng_file or not eng_file.filename.endswith('.csv'):
                conn.close()
                return jsonify({'status':'error','message':'English CSV file is required'}), 400
            eng_filename = secure_filename(eng_file.filename)
            eng_filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"eng_{uuid.uuid4().hex[:8]}_{eng_filename}")
            eng_file.save(eng_filepath)
            inserted_ids = []
            try:
                with open(eng_filepath, 'r', encoding='utf-8-sig') as csvfile:
                    reader = csv.DictReader(csvfile)
                    for row in reader:
                        parsed = parse_question_csv_row(row)
                        if not parsed or not parsed['question']:
                            continue
                        c.execute("""INSERT INTO questions
                                   (class,subject,chapter,test_no,question_type,question,
                                    option_a,option_b,option_c,option_d,correct_answer,board)
                                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                                 (class_, subject, chapter, test_no, parsed.get('question_type','MCQ'), parsed['question'],
                                  parsed['option_a'], parsed['option_b'], parsed['option_c'], parsed['option_d'],
                                  parsed['correct_answer'], board))
                        inserted_ids.append(c.lastrowid)
                conn.commit()
            finally:
                if os.path.exists(eng_filepath):
                    os.remove(eng_filepath)
            if not inserted_ids:
                conn.close()
                return jsonify({'status':'error','message':'No valid questions found in English CSV'}), 400
            hindi_updated = 0
            if hindi_file and hindi_file.filename and hindi_file.filename.endswith('.csv'):
                hin_filename = secure_filename(hindi_file.filename)
                hin_filepath = os.path.join(app.config['UPLOAD_FOLDER'], f"hin_{uuid.uuid4().hex[:8]}_{hin_filename}")
                hindi_file.save(hin_filepath)
                try:
                    with open(hin_filepath, 'r', encoding='utf-8-sig') as csvfile:
                        reader = csv.DictReader(csvfile)
                        for idx, row in enumerate(reader):
                            if idx >= len(inserted_ids):
                                break
                            parsed_hi = parse_question_csv_row(row)
                            if not parsed_hi:
                                continue
                            q_id = inserted_ids[idx]
                            c.execute("""UPDATE questions
                                         SET question_hi=?, option_a_hi=?, option_b_hi=?, option_c_hi=?, option_d_hi=?
                                         WHERE id=?""",
                                     (parsed_hi['question'], parsed_hi['option_a'], parsed_hi['option_b'],
                                      parsed_hi['option_c'], parsed_hi['option_d'], q_id))
                            hindi_updated += 1
                    conn.commit()
                finally:
                    if os.path.exists(hin_filepath):
                        os.remove(hin_filepath)
            uploader_type = 'admin' if session.get('admin_logged_in') else 'teacher'
            uploader_id = 'admin' if uploader_type == 'admin' else str(session.get('teacher_id') or '0')
            teacher_name = uploader_type.capitalize()
            t_id = session.get('teacher_id')
            if t_id:
                c.execute("SELECT name FROM teachers WHERE id=?", (t_id,))
                t_r = c.fetchone()
                if t_r: teacher_name = t_r['name']
            c.execute("""INSERT INTO test_generation_history
                         (teacher_id,class,section,subject,chapter,test_no,output_mode,
                          total_questions,mcq_count,assertion_count,very_short_count,
                          short_count,long_count,case_study_count,remark,board)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (uploader_id, class_, section, subject, chapter or test_no, test_no, output_mode,
                       len(inserted_ids), len(inserted_ids), 0, 0, 0, 0, 0, remark or 'CSV Upload', board))
            c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                         VALUES (?,?,?,?,?,?,?)""",
                      (t_id or 0, teacher_name, class_, section, subject, test_no, len(inserted_ids)))
            if output_mode in ('cbt', 'both'):
                c_no = canonical_test_no(test_no)
                c.execute("""INSERT INTO test_papers
                             (filename,class,section,subject,test_no,canonical_test_no,chapter,
                              uploaded_by,uploader_type,requested_by_id,requested_by_name,
                              question_count,is_active,status,board)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?)""",
                          (f"{class_}{section}_{subject}_{test_no}", class_, section, subject, test_no,
                           c_no, chapter or test_no, uploader_id, uploader_type, str(teacher_id or '0'),
                           teacher_name, len(inserted_ids), board))
            conn.commit()
            conn.close()
            msg = f"{len(inserted_ids)} English questions uploaded"
            if hindi_updated > 0:
                msg += f" (with {hindi_updated} Hindi translations mapped)"
            return jsonify({'status':'success','message': msg})

        # ── AI generation ──
        type_counts = []
        if mcq_count:        type_counts.append(('MCQ (4 options)', mcq_count))
        if assertion_count:  type_counts.append(('Assertion-Reason', assertion_count))
        if true_false_count: type_counts.append(('True/False', true_false_count))
        if fill_blank_count: type_counts.append(('Fill in the Blank', fill_blank_count))
        if one_word_count:   type_counts.append(('One-Word Answer', one_word_count))
        if very_short_count: type_counts.append(('Very Short Answer (1 Mark)', very_short_count))
        if short_count:      type_counts.append(('Short Answer (3 Marks)', short_count))
        if long_count:       type_counts.append(('Long Answer (5 Marks)', long_count))
        if case_study_count: type_counts.append(('Case Study (4 Marks)', case_study_count))
        if not type_counts:
            conn.close()
            return jsonify({'status':'error','message':'Enter at least 1 question quantity'}), 400
        # Check duplicate test_no upfront to avoid waiting on AI generation
        if output_mode in ('cbt', 'both'):
            c.execute("""SELECT COUNT(*) as cnt FROM questions
                         WHERE class=? AND subject=? AND test_no=?""",
                     (class_, subject, test_no))
            if c.fetchone()['cnt'] > 0:
                conn.close()
                return jsonify({
                    'status': 'error',
                    'message': f'Test No "{test_no}" already has questions for {subject} Class {class_}. Use a different Test No.'
                }), 400

        # ── AI generation (batched to prevent token truncation) ──
        try:
            questions, gen_err = generate_cbt_questions_in_batches(
                class_, section, subject, chapter, test_no, remark,
                type_counts=type_counts, board=board, max_batch_size=10
            )
            if not questions:
                conn.close()
                return jsonify({'status':'error','message': gen_err or 'Failed to generate questions'}), 500
            if output_mode in ('cbt', 'both'):
                inserted = 0
                for q in questions:
                    img_path = process_cbt_question_image(q, class_, section, subject, chapter)
                    q['image_path'] = img_path
                    save_question_with_answers(
                        c, q, class_, section, subject, chapter or test_no, test_no,
                        board=board, approved=1
                    )
                    inserted += 1
                c_no = canonical_test_no(test_no)
                c.execute("""INSERT INTO test_papers
                             (filename,class,section,subject,test_no,canonical_test_no,chapter,
                              uploaded_by,uploader_type,requested_by_id,requested_by_name,
                              question_count,is_active,status,board)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?)""",
                          (f"{class_}{section}_{subject}_{test_no}", class_, section, subject, test_no,
                           c_no, chapter or test_no, str(teacher_id), 'teacher', str(teacher_id or '0'),
                           teacher_name, inserted, board))
                conn.commit()
            c.execute("""INSERT INTO test_generation_history
                         (teacher_id,class,section,subject,chapter,test_no,output_mode,
                          total_questions,mcq_count,assertion_count,very_short_count,
                          short_count,long_count,case_study_count,remark,board)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (str(teacher_id),class_,section,subject,chapter,test_no,output_mode,
                       len(questions),mcq_count,assertion_count,very_short_count,
                       short_count,long_count,case_study_count,remark,board))
            teacher_name = session.get('teacher_name') or 'Teacher'
            c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                         VALUES (?,?,?,?,?,?,?)""",
                      (teacher_id or 0, teacher_name, class_, section, subject, test_no, len(questions)))
            conn.commit()
            history_id = c.lastrowid
            conn.close()
            if output_mode == 'print':
                return jsonify({'status':'success','mode':'print',
                                'preview_url': f'/api/test_generation_history/{history_id}/print_preview',
                                'history_id': history_id,
                                'message':f'{len(questions)} questions generated'})
            else:
                return jsonify({'status':'success','mode':'cbt',
                                'message':f'{len(questions)} questions generated. Test No: {test_no}'})
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8') if hasattr(e, 'read') else str(e)
            app.logger.error(f"Gemini HTTP error: {err_body}")
            return jsonify({'status':'error','message':f'Gemini API error: {e.code} - {err_body[:200]}'}), 500
        except Exception as e:
            app.logger.error(f"Teacher test generation exception: {str(e)}")
            return jsonify({'status':'error','message':str(e)}), 500
    conn.close()
    # Build class -> section -> subjects map
    class_section_subject_map = {}
    class_subject_map = {}
    for a in assignments:
        cls  = str(a['class']).strip() if a['class'] is not None else ''
        sec  = str(a.get('section') or '').strip().upper()
        subj = str(a['subject']).strip() if a['subject'] is not None else ''
        if not cls or not subj:
            continue
        if cls not in class_subject_map:
            class_subject_map[cls] = []
        if subj not in class_subject_map[cls]:
            class_subject_map[cls].append(subj)
        if cls not in class_section_subject_map:
            class_section_subject_map[cls] = {'all_subjects': [], 'sections': {}}
        if subj not in class_section_subject_map[cls]['all_subjects']:
            class_section_subject_map[cls]['all_subjects'].append(subj)
        if sec:
            if sec not in class_section_subject_map[cls]['sections']:
                class_section_subject_map[cls]['sections'][sec] = []
            if subj not in class_section_subject_map[cls]['sections'][sec]:
                class_section_subject_map[cls]['sections'][sec].append(subj)
    # Fetch recent test generation and upload history
    conn = get_db()
    c = conn.cursor()
    if session.get('admin_logged_in'):
        c.execute("SELECT * FROM test_generation_history ORDER BY created_at DESC LIMIT 20")
    else:
        c.execute("SELECT * FROM test_generation_history WHERE teacher_id=? OR teacher_id='admin' ORDER BY created_at DESC LIMIT 20", (str(teacher_id),))
    history = [dict(r) for r in c.fetchall()]
    conn.close()
    category = request.args.get('category', '').strip()
    is_coding = (category == 'coding_test')
    return render_template('teacher_create_test_v2.html',
                           assignments=assignments,
                           class_subject_map=class_subject_map,
                           class_section_subject_map=class_section_subject_map,
                           history=history,
                           category=category,
                           is_coding=is_coding)



@app.route('/api/paper_job/<job_id>', methods=['GET'])


def get_paper_job_status(job_id):
    """Poll job status for background AI paper processing."""
    with paper_job_lock:
        res = paper_job_results.get(job_id)
    if res:
        return jsonify({'status': 'success', 'job': res})
    # Check RQ Job if Redis is available
    if _ai_providers.REDIS_AVAILABLE and _ai_providers.redis_conn:
        try:
            rq_j = RQ_Job.fetch(job_id, connection=_ai_providers.redis_conn)
            if rq_j:
                return jsonify({
                    'status': 'success',
                    'job': {
                        'status': rq_j.get_status(),
                        'message': f"Job status: {rq_j.get_status()}"
                    }
                })
        except Exception:
            pass
    return jsonify({'status': 'error', 'message': 'Job ID not found'}), 404



def _teacher_shared_paper_access(rel_path):
    """Return (can_view, can_delete) for shared paper repository files."""
    if session.get('admin_logged_in'):
        return True, True
    if not session.get('teacher_logged_in'):
        return False, False
    teacher_id = session.get('teacher_id')
    norm_rel = rel_path.replace('\\', '/').lstrip('/')
    parts = norm_rel.split('/')
    file_cls = parts[0].replace('Class_', '').strip().lower() if len(parts) > 1 else ''
    file_sec = parts[1].replace('Section_', '').strip().upper() if len(parts) > 2 else ''
    filename_l = os.path.basename(norm_rel).lower()

    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT teacher_id FROM test_generation_history WHERE doc_rel_path=? OR docx_rel_path=? LIMIT 1", (norm_rel, norm_rel))
    hist_row = c.fetchone()
    c.execute("SELECT DISTINCT class, COALESCE(section, '') as section FROM teacher_assignments WHERE teacher_id=?", (teacher_id,))
    assign_rows = c.fetchall()
    c.execute("SELECT name FROM teachers WHERE id=?", (teacher_id,))
    t_row = c.fetchone()
    conn.close()

    is_creator = bool(hist_row and str(hist_row['teacher_id']) == str(teacher_id))
    has_scope = False
    for r in assign_rows:
        r_cls = re.sub(r'[^a-z0-9]+', '_', str(r['class'] or '').strip().lower()).strip('_')
        r_sec = re.sub(r'[^A-Z0-9]+', '_', str(r['section'] or '').strip().upper()).strip('_')
        if r_cls and r_cls == re.sub(r'[^a-z0-9]+', '_', file_cls).strip('_'):
            if not r_sec or r_sec == 'ALL' or not file_sec or r_sec == file_sec:
                has_scope = True
                break
    teacher_slug = re.sub(r'[^a-z0-9]+', '_', str((t_row['name'] if t_row else '') or '').strip().lower()).strip('_')
    can_view = is_creator or has_scope
    if hist_row:
        can_delete = is_creator
    else:
        can_delete = has_scope and bool(teacher_slug and teacher_slug in filename_l)
    return can_view, can_delete


@app.route('/api/shared_papers', methods=['GET'])


def list_shared_papers():
    """Browse shared paper/Class_<N>/Section_<X>/ directory repository (scoped for teachers)."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    cls_param = request.args.get('class', '').strip()
    sec_param = request.args.get('section', '').strip()
    paper_base = os.path.join(app.root_path, 'paper')
    if not os.path.exists(paper_base):
        return jsonify({'status': 'success', 'files': []})
    papers_list = []
    for root, dirs, files in os.walk(paper_base):
        for f in files:
            if f.endswith('.doc') or f.endswith('.docx'):
                abs_path = os.path.join(root, f)
                rel_path = os.path.relpath(abs_path, paper_base).replace('\\', '/')
                can_view, can_delete = _teacher_shared_paper_access(rel_path)
                if not can_view:
                    continue
                path_parts = rel_path.split('/')
                # Check path filters
                file_cls = path_parts[0].replace('Class_', '') if len(path_parts) > 1 else ''
                file_sec = path_parts[1].replace('Section_', '') if len(path_parts) > 2 else ''
                if cls_param and file_cls.lower() != cls_param.lower():
                    continue
                if sec_param and file_sec.lower() != sec_param.lower():
                    continue
                stat = os.stat(abs_path)
                mtime = datetime.datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
                size_kb = round(stat.st_size / 1024, 1)
                papers_list.append({
                    'filename': f,
                    'class': file_cls,
                    'section': file_sec,
                    'rel_path': rel_path,
                    'size_kb': size_kb,
                    'modified_at': mtime,
                    'can_delete': can_delete,
                    'download_url': f"/api/shared_papers/download/{rel_path}"
                })
    papers_list.sort(key=lambda x: x['modified_at'], reverse=True)
    return jsonify({'status': 'success', 'files': papers_list})



@app.route('/api/shared_papers/download/<path:rel_path>', methods=['GET'])


def download_shared_paper(rel_path):
    """Download .doc/.docx paper file from repository."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    if rel_path.startswith('paper/') or rel_path.startswith('paper\\'):
        rel_path = rel_path[6:]
    paper_base = os.path.abspath(os.path.join(app.root_path, 'paper'))
    abs_file_path = os.path.abspath(os.path.join(paper_base, rel_path))
    # Security check: prevent path traversal out of paper directory
    if os.path.commonpath([paper_base, abs_file_path]) != paper_base:
        return jsonify({'status': 'error', 'message': 'Invalid file path'}), 400
    can_view, _ = _teacher_shared_paper_access(rel_path)
    if not can_view:
        return jsonify({'status': 'error', 'message': 'Permission denied: You are not assigned to this class/section paper.'}), 403
    if not os.path.exists(abs_file_path):
        return jsonify({'status': 'error', 'message': 'File not found'}), 404
    filename = os.path.basename(abs_file_path)
    mimetype = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if filename.endswith('.docx') else 'application/msword'
    return send_file(abs_file_path, as_attachment=True, download_name=filename, mimetype=mimetype)



@app.route('/api/shared_papers/delete', methods=['POST'])


def delete_shared_paper():
    """API endpoint to delete a shared paper file from the repository (owner or admin only)."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    data = request.get_json() if request.is_json else request.form
    rel_path = (data.get('rel_path') or '').strip()
    if not rel_path:
        return jsonify({'status': 'error', 'message': 'Missing file path'}), 400
    if rel_path.startswith('paper/') or rel_path.startswith('paper\\'):
        rel_path = rel_path[6:]
    paper_base = os.path.abspath(os.path.join(app.root_path, 'paper'))
    abs_file_path = os.path.abspath(os.path.join(paper_base, rel_path))
    # Path traversal protection
    if os.path.commonpath([paper_base, abs_file_path]) != paper_base:
        return jsonify({'status': 'error', 'message': 'Invalid file path'}), 400
    _, can_delete = _teacher_shared_paper_access(rel_path)
    if not can_delete:
        return jsonify({'status': 'error', 'message': 'Permission denied: Only Admin or the creator can delete this paper file.'}), 403
    if not os.path.exists(abs_file_path):
        return jsonify({'status': 'error', 'message': 'File not found'}), 404
    try:
        os.remove(abs_file_path)
        u_type = 'teacher' if (session.get('teacher_logged_in') and not session.get('admin_logged_in')) else 'admin'
        u_id = session.get('teacher_id') if u_type == 'teacher' else 'admin'
        log_audit_event(u_type, u_id, 'DELETE_SHARED_PAPER', 'paper', rel_path, request.remote_addr)
        return jsonify({'status': 'success', 'message': 'Paper file deleted successfully.'})
    except Exception as e:
        app.logger.error(f"Error deleting shared paper file: {e}")
        return jsonify({'status': 'error', 'message': f'Failed to delete file: {e}'}), 500



@app.route('/api/curriculum/boards', methods=['GET'])


def api_curriculum_boards():
    """Return available education boards (CBSE, ICSE, State Board)."""
    return jsonify({
        'status': 'success',
        'boards': curriculum_data.get_available_boards()
    })



@app.route('/api/curriculum/classes', methods=['GET'])


def api_curriculum_classes():
    """Return list of supported classes 1 to 12."""
    board = request.args.get('board', 'CBSE')
    return jsonify({
        'status': 'success',
        'classes': curriculum_data.get_classes_for_board(board)
    })



@app.route('/api/curriculum/subjects', methods=['GET'])


def api_curriculum_subjects():
    """Return list of subjects for a given class and board."""
    cls = request.args.get('class', '10')
    board = request.args.get('board', 'CBSE')
    subjects = curriculum_data.get_subjects_for_class(cls, board)
    return jsonify({
        'status': 'success',
        'class': cls,
        'board': board,
        'subjects': subjects
    })



@app.route('/api/curriculum/topics', methods=['GET'])


def api_curriculum_topics():
    """Return list of chapters and topic breakdown for a given class, subject, and board."""
    cls = request.args.get('class', '10')
    subj = request.args.get('subject', 'Science')
    board = request.args.get('board', 'CBSE')
    chapters = curriculum_data.get_chapters_and_topics(cls, subj, board)
    return jsonify({
        'status': 'success',
        'class': cls,
        'subject': subj,
        'board': board,
        'chapters': chapters
    })



@app.route('/api/curriculum/search', methods=['GET'])


def api_curriculum_search():
    """Search topics or chapters across all classes and subjects."""
    q = request.args.get('q', '').strip()
    results = curriculum_data.search_curriculum(q)
    return jsonify({
        'status': 'success',
        'query': q,
        'count': len(results),
        'results': results
    })



@app.route('/api/shared_tests')


def api_shared_tests():
    """FEAT-008: List all shared/available tests for a class+subject."""
    class_   = request.args.get('class','').strip()
    subject  = request.args.get('subject','').strip()
    if not class_ or not subject:
        return jsonify({'tests': []})
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT tp.id, tp.filename, tp.test_no, tp.section, tp.question_count,
                        tp.is_active, tp.created_at, tp.uploader_type,
                        COALESCE(t.name,'Admin') as creator_name
                 FROM test_papers tp
                 LEFT JOIN teachers t ON tp.uploaded_by=t.id AND tp.uploader_type='teacher'
                 WHERE tp.class=? AND tp.subject=?
                 ORDER BY tp.created_at DESC""", (class_, subject))
    tests = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'tests': tests})



@app.route('/api/assign_existing_test', methods=['POST'])


def assign_existing_test():
    """FEAT-008: Link an existing test to a class/section without duplicating questions."""
    if not session.get('teacher_logged_in') and not session.get('admin_logged_in'):
        return jsonify({'status':'error'}), 401
    paper_id  = request.form.get('paper_id', type=int)
    section   = request.form.get('section','').strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM test_papers WHERE id=?", (paper_id,))
    paper = c.fetchone()
    if not paper:
        conn.close()
        return jsonify({'status':'error','message':'Test not found'}), 404
    # Update section assignment (or leave as shared)
    c.execute("UPDATE test_papers SET section=?, is_active=1 WHERE id=?", (section, paper_id))
    conn.commit()
    conn.close()
    return jsonify({'status':'success','message':f'Test "{paper["filename"]}" assigned to Section {section or "All"}'})



@app.route('/api/translate_question', methods=['POST'])


@student_required


def api_translate_question():
    """
    Endpoint to translate a single exam question to Hindi.
    Returns existing question_hi from DB if available, otherwise invokes Gemini
    and caches the result into the questions table.
    """
    data = request.get_json(silent=True) or {}
    q_id = data.get('question_id')
    if not q_id:
        return jsonify({'status': 'error', 'message': 'Missing question_id'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT id, question, question_hi, option_a, option_a_hi,
                        option_b, option_b_hi, option_c, option_c_hi,
                        option_d, option_d_hi, question_type, subject
                 FROM questions WHERE id = ?""", (q_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Question not found'}), 404
    q_subj = row['subject'] or ''
    if is_language_subject(q_subj):
        conn.close()
        return jsonify({'status': 'error', 'message': 'Language subjects cannot be translated'}), 400
    # If Hindi translation already in DB, return it immediately
    if row['question_hi'] and row['question_hi'].strip():
        conn.close()
        return jsonify({
            'status': 'success',
            'translated': {
                'question': row['question_hi'],
                'option_a': row['option_a_hi'] or row['option_a'] or '',
                'option_b': row['option_b_hi'] or row['option_b'] or '',
                'option_c': row['option_c_hi'] or row['option_c'] or '',
                'option_d': row['option_d_hi'] or row['option_d'] or ''
            }
        })
    # Invoke Multi-Provider AI (HF -> OpenRouter -> Gemini)
    if not has_any_ai_provider_configured():
        conn.close()
        return jsonify({'status': 'error', 'message': 'No AI API key configured'}), 500
    prompt = f"""You are an expert educational translator. Translate this exam question and its options from English to Hindi (Devanagari script).
Keep mathematical expressions, formulas, variable names, code, and placeholders like {{{{1}}}}, {{1}}, or ___ exactly as-is.
Return ONLY a valid JSON object with keys: "question", "option_a", "option_b", "option_c", "option_d".

Question: {row['question']}
Option A: {row['option_a'] or ''}
Option B: {row['option_b'] or ''}
Option C: {row['option_c'] or ''}
Option D: {row['option_d'] or ''}
"""
    result, _prov, err = generate_ai_content(prompt, timeout=30)
    if err or not result:
        conn.close()
        return jsonify({'status': 'error', 'message': err or 'Failed to generate translation'}), 500
    try:
        raw_text = result['candidates'][0]['content']['parts'][0]['text'].strip()
        raw_text = re.sub(r'^```(?:json)?|```$', '', raw_text, flags=re.MULTILINE).strip()
        parsed = json.loads(raw_text)
        q_hi = (parsed.get('question') or '').strip()
        opt_a_hi = (parsed.get('option_a') or '').strip()
        opt_b_hi = (parsed.get('option_b') or '').strip()
        opt_c_hi = (parsed.get('option_c') or '').strip()
        opt_d_hi = (parsed.get('option_d') or '').strip()
        # Cache in DB
        c.execute("""UPDATE questions SET question_hi=?, option_a_hi=?, option_b_hi=?, option_c_hi=?, option_d_hi=?
                     WHERE id=?""", (q_hi, opt_a_hi, opt_b_hi, opt_c_hi, opt_d_hi, q_id))
        conn.commit()
        conn.close()
        return jsonify({
            'status': 'success',
            'translated': {
                'question': q_hi,
                'option_a': opt_a_hi,
                'option_b': opt_b_hi,
                'option_c': opt_c_hi,
                'option_d': opt_d_hi
            }
        })
    except Exception as e:
        conn.close()
        return jsonify({'status': 'error', 'message': f'Parse error: {e}'}), 500



@app.route('/admin/translate', methods=['POST'])


def admin_translate():
    """Kick off background translation for a language."""
    if not session.get('admin_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    lang_code = request.json.get('lang_code', '').strip().lower()[:10]
    if not lang_code:
        return jsonify({'status': 'error', 'message': 'lang_code required'}), 400
    # Check if already in progress
    conn = get_db()
    row = conn.execute(
        "SELECT status FROM translation_meta WHERE lang_code=?", (lang_code,)
    ).fetchone()
    if row and row[0] == 'in_progress':
        conn.close()
        return jsonify({'status': 'already_running', 'message': 'Translation already in progress'})
    # Check if already done + hash unchanged
    try:
        from ui_strings import UI_STRINGS
        current_hash = hashlib.sha256(
            '|'.join(f'{k}={v}' for k, v in UI_STRINGS.items()).encode()
        ).hexdigest()
        if row and row[0] == 'done':
            meta = conn.execute(
                "SELECT source_hash FROM translation_meta WHERE lang_code=?", (lang_code,)
            ).fetchone()
            if meta and meta[0] == current_hash:
                conn.close()
                # Already translated, just activate
                set_setting('active_language', lang_code)
                return jsonify({'status': 'cached', 'message': 'Using existing translation'})
    except Exception:
        pass
    conn.close()
    threading.Thread(target=_run_translation, args=(lang_code,), daemon=True).start()
    return jsonify({'status': 'started', 'message': f'Translation started for {lang_code}'})



@app.route('/api/curriculum/blueprint', methods=['GET'])


def api_curriculum_blueprint():
    """
    API to return official verified blueprint for given board, class, subject, and exam.
    Used by the Descriptive Paper generator UI to strictly follow official board guidelines.
    """
    board = request.args.get('board', 'CBSE')
    class_num = request.args.get('class', '10')
    subject = request.args.get('subject', 'Science')
    exam = request.args.get('exam', 'Half Yearly')
    marks_str = request.args.get('max_marks', '')
    target_marks = int(marks_str) if marks_str.isdigit() else None
    bp = get_official_blueprint(board, class_num, subject, exam_type=exam, target_marks=target_marks)
    form_data = convert_blueprint_to_form_counts(bp)
    return jsonify({
        'status': 'success',
        'blueprint': bp,
        'form_counts': form_data
    })

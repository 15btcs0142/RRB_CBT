"""Auto-modularized from app.py -> modules/question_bank.py"""

import base64
import csv
import datetime
import excel_question_manager
import exemplar_extractor
import json
import os
import question_bank
import re
import threading
import uuid
from evaluation import normalize_answer
from flask import jsonify, redirect, render_template, request, send_file, send_from_directory, session, url_for
from test_register_manager import canonical_test_no, validate_test_number_availability
from werkzeug.utils import secure_filename
from core.ai_providers import generate_ai_content, generate_and_store_question_explanation
from core.auth import admin_required, teacher_required
from core.database import get_db, get_setting, log_audit_event
from core.extensions import EXPORT_FOLDER, QB_UPLOAD_FOLDER, app, limiter
from core.utils import _serialize_diagram_json, is_language_subject, safe_json_loads, save_paper_to_repository, save_question_image, save_question_with_answers, score_student_question


@app.route('/admin/question/add', methods=['POST'])


@admin_required


def add_question():
    """
    API endpoint to add a new question to the database.
    """
    if request.is_json:
        data = request.get_json()
        class_ = data['class']
        section = data.get('section', '').strip()
        subject = data['subject']
        test_no = data.get('test_no', '').strip()
        question = data['question']
        opt_a = data['option_a']
        opt_b = data['option_b']
        opt_c = data['option_c']
        opt_d = data['option_d']
        correct = data['correct_answer']
        diagram_json = _serialize_diagram_json(data.get('diagram') or data.get('diagram_json'))
        image_file = None
    else:
        class_ = request.form.get('class')
        section = request.form.get('section', '').strip()
        subject = request.form.get('subject')
        test_no = request.form.get('test_no', '').strip()
        question = request.form.get('question')
        opt_a = request.form.get('option_a')
        opt_b = request.form.get('option_b')
        opt_c = request.form.get('option_c')
        opt_d = request.form.get('option_d')
        correct = request.form.get('correct_answer')
        diagram_json = _serialize_diagram_json(request.form.get('diagram') or request.form.get('diagram_json'))
        image_file = request.files.get('image')
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO questions (class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, diagram_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (class_, section, subject, test_no, test_no, question, opt_a, opt_b, opt_c, opt_d, correct, diagram_json))
    qid = c.lastrowid
    image_path = None
    if image_file and image_file.filename != '':
        image_path = save_question_image(image_file, class_, subject, qid)
        if image_path:
            c.execute("UPDATE questions SET image_path=? WHERE id=?", (image_path, qid))
    for opt_k in ['a', 'b', 'c', 'd']:
        opt_f = request.files.get(f'option_{opt_k}_image')
        if opt_f and opt_f.filename != '':
            opt_img_path = save_question_image(opt_f, class_, subject, qid, opt_k)
            if opt_img_path:
                c.execute(f"UPDATE questions SET option_{opt_k}_image=? WHERE id=?", (opt_img_path, qid))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'id': qid})



@app.route('/admin/question/update/<int:qid>', methods=['POST'])


@admin_required


def update_question(qid):
    """
    API endpoint to update an existing question.
    """
    class_ = request.form.get('class')
    section = request.form.get('section', '').strip()
    subject = request.form.get('subject')
    test_no = request.form.get('test_no', '').strip()
    question = request.form.get('question')
    opt_a = request.form.get('option_a')
    opt_b = request.form.get('option_b')
    opt_c = request.form.get('option_c')
    opt_d = request.form.get('option_d')
    correct = request.form.get('correct_answer')
    image_file = request.files.get('image')
    remove_image = request.form.get('remove_image') == 'true'
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT image_path FROM questions WHERE id=?", (qid,))
    old_image = c.fetchone()
    old_path = old_image['image_path'] if old_image else None
    c.execute('''UPDATE questions 
                 SET class=?, section=?, subject=?, test_no=?, chapter=?, question=?, option_a=?, option_b=?, option_c=?, option_d=?, correct_answer=?
                 WHERE id=?''',
              (class_, section, subject, test_no, test_no, question, opt_a, opt_b, opt_c, opt_d, correct, qid))
    image_path = old_path
    if remove_image:
        if old_path and os.path.exists(os.path.join('static', old_path)):
            try:
                os.remove(os.path.join('static', old_path))
            except:
                pass
        image_path = None
        c.execute("UPDATE questions SET image_path=NULL WHERE id=?", (qid,))
    elif image_file and image_file.filename != '':
        if old_path and os.path.exists(os.path.join('static', old_path)):
            try:
                os.remove(os.path.join('static', old_path))
            except:
                pass
        new_path = save_question_image(image_file, class_, subject, qid)
        if new_path:
            image_path = new_path
            c.execute("UPDATE questions SET image_path=? WHERE id=?", (image_path, qid))
    # Handle option images (A, B, C, D)
    for opt_k in ['a', 'b', 'c', 'd']:
        col = f"option_{opt_k}_image"
        c.execute(f"SELECT {col} FROM questions WHERE id=?", (qid,))
        cur_row = c.fetchone()
        cur_opt_img = cur_row[col] if cur_row else None
        rem_opt = request.form.get(f"remove_option_{opt_k}_image") == 'true'
        opt_f = request.files.get(f"option_{opt_k}_image")
        if rem_opt:
            if cur_opt_img and os.path.exists(os.path.join('static', cur_opt_img)):
                try:
                    os.remove(os.path.join('static', cur_opt_img))
                except Exception:
                    pass
            c.execute(f"UPDATE questions SET {col}='' WHERE id=?", (qid,))
        elif opt_f and opt_f.filename != '':
            if cur_opt_img and os.path.exists(os.path.join('static', cur_opt_img)):
                try:
                    os.remove(os.path.join('static', cur_opt_img))
                except Exception:
                    pass
            new_opt_path = save_question_image(opt_f, class_, subject, qid, opt_k)
            if new_opt_path:
                c.execute(f"UPDATE questions SET {col}=? WHERE id=?", (new_opt_path, qid))
    conn.commit()
    conn.close()
    return jsonify({'status': 'updated'})



@app.route('/admin/question/delete/<int:qid>', methods=['DELETE'])


@admin_required


def delete_question(qid):
    """
    API endpoint to delete a question by ID.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT image_path, option_a_image, option_b_image, option_c_image, option_d_image FROM questions WHERE id=?", (qid,))
    row = c.fetchone()
    if row:
        for k in ['image_path', 'option_a_image', 'option_b_image', 'option_c_image', 'option_d_image']:
            if row[k]:
                p = os.path.join('static', row[k])
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
    c.execute("DELETE FROM questions WHERE id=?", (qid,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'deleted'})



@app.route('/teacher/question/add', methods=['POST'])


@teacher_required


def teacher_add_question():
    """
    API endpoint for teachers to add a new question.
    """
    if request.is_json:
        data = request.get_json()
        class_ = data.get('class', '')
        section = data.get('section', '').strip()
        subject = data.get('subject', '')
        test_no = data.get('test_no', '').strip()
        question = data.get('question', '')
        opt_a = data.get('option_a', '')
        opt_b = data.get('option_b', '')
        opt_c = data.get('option_c', '')
        opt_d = data.get('option_d', '')
        correct = data.get('correct_answer', '')
        diagram_json = _serialize_diagram_json(data.get('diagram') or data.get('diagram_json'))
        image_file = None
    else:
        class_ = request.form.get('class', '')
        section = request.form.get('section', '').strip()
        subject = request.form.get('subject', '')
        test_no = request.form.get('test_no', '').strip()
        question = request.form.get('question', '')
        opt_a = request.form.get('option_a', '')
        opt_b = request.form.get('option_b', '')
        opt_c = request.form.get('option_c', '')
        opt_d = request.form.get('option_d', '')
        correct = request.form.get('correct_answer', '')
        diagram_json = _serialize_diagram_json(request.form.get('diagram') or request.form.get('diagram_json'))
        image_file = request.files.get('image')
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO questions (class, section, subject, test_no, chapter, question, option_a, option_b, option_c, option_d, correct_answer, diagram_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (class_, section, subject, test_no, test_no, question, opt_a, opt_b, opt_c, opt_d, correct, diagram_json))
    qid = c.lastrowid
    image_path = None
    if image_file and image_file.filename != '':
        image_path = save_question_image(image_file, class_, subject, qid)
        if image_path:
            c.execute("UPDATE questions SET image_path=? WHERE id=?", (image_path, qid))
    for opt_k in ['a', 'b', 'c', 'd']:
        opt_f = request.files.get(f'option_{opt_k}_image')
        if opt_f and opt_f.filename != '':
            opt_img_path = save_question_image(opt_f, class_, subject, qid, opt_k)
            if opt_img_path:
                c.execute(f"UPDATE questions SET option_{opt_k}_image=? WHERE id=?", (opt_img_path, qid))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'id': qid})



@app.route('/teacher/question/update/<int:qid>', methods=['POST'])


@teacher_required


def teacher_update_question(qid):
    """
    API endpoint for teachers to update an existing question.
    """
    class_ = request.form.get('class', '')
    section = request.form.get('section', '').strip()
    subject = request.form.get('subject', '')
    test_no = request.form.get('test_no', '').strip()
    question = request.form.get('question', '')
    opt_a = request.form.get('option_a', '')
    opt_b = request.form.get('option_b', '')
    opt_c = request.form.get('option_c', '')
    opt_d = request.form.get('option_d', '')
    correct = request.form.get('correct_answer', '')
    image_file = request.files.get('image')
    remove_image = request.form.get('remove_image') == 'true'
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT image_path FROM questions WHERE id=?", (qid,))
    old_image = c.fetchone()
    old_path = old_image['image_path'] if old_image else None
    c.execute('''UPDATE questions 
                 SET class=?, section=?, subject=?, test_no=?, chapter=?, question=?, option_a=?, option_b=?, option_c=?, option_d=?, correct_answer=?
                 WHERE id=?''',
              (class_, section, subject, test_no, test_no, question, opt_a, opt_b, opt_c, opt_d, correct, qid))
    image_path = old_path
    if remove_image:
        if old_path and os.path.exists(os.path.join('static', old_path)):
            try:
                os.remove(os.path.join('static', old_path))
            except:
                pass
        image_path = None
        c.execute("UPDATE questions SET image_path=NULL WHERE id=?", (qid,))
    elif image_file and image_file.filename != '':
        if old_path and os.path.exists(os.path.join('static', old_path)):
            try:
                os.remove(os.path.join('static', old_path))
            except:
                pass
        new_path = save_question_image(image_file, class_, subject, qid)
        if new_path:
            image_path = new_path
            c.execute("UPDATE questions SET image_path=? WHERE id=?", (image_path, qid))
    # Handle option images (A, B, C, D)
    for opt_k in ['a', 'b', 'c', 'd']:
        col = f"option_{opt_k}_image"
        c.execute(f"SELECT {col} FROM questions WHERE id=?", (qid,))
        cur_row = c.fetchone()
        cur_opt_img = cur_row[col] if cur_row else None
        rem_opt = request.form.get(f"remove_option_{opt_k}_image") == 'true'
        opt_f = request.files.get(f"option_{opt_k}_image")
        if rem_opt:
            if cur_opt_img and os.path.exists(os.path.join('static', cur_opt_img)):
                try:
                    os.remove(os.path.join('static', cur_opt_img))
                except Exception:
                    pass
            c.execute(f"UPDATE questions SET {col}='' WHERE id=?", (qid,))
        elif opt_f and opt_f.filename != '':
            if cur_opt_img and os.path.exists(os.path.join('static', cur_opt_img)):
                try:
                    os.remove(os.path.join('static', cur_opt_img))
                except Exception:
                    pass
            new_opt_path = save_question_image(opt_f, class_, subject, qid, opt_k)
            if new_opt_path:
                c.execute(f"UPDATE questions SET {col}=? WHERE id=?", (new_opt_path, qid))
    conn.commit()
    conn.close()
    return jsonify({'status': 'updated'})



@app.route('/teacher/question/delete/<int:qid>', methods=['DELETE'])


@teacher_required


def teacher_delete_question(qid):
    """
    API endpoint for teachers to delete a question by ID.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT image_path, option_a_image, option_b_image, option_c_image, option_d_image FROM questions WHERE id=?", (qid,))
    row = c.fetchone()
    if row:
        for k in ['image_path', 'option_a_image', 'option_b_image', 'option_c_image', 'option_d_image']:
            if row[k]:
                p = os.path.join('static', row[k])
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
    c.execute("DELETE FROM questions WHERE id=?", (qid,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'deleted'})



@app.route('/api/paper/question/<int:qid>/update', methods=['POST'])


def api_paper_question_update(qid):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM questions WHERE id=?", (qid,))
    old_q = c.fetchone()
    if not old_q:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Question not found'}), 404
    q_text = (request.form.get('question') or '').strip()
    q_type = (request.form.get('question_type') or 'MCQ').strip()
    opt_a = (request.form.get('option_a') or '').strip()
    opt_b = (request.form.get('option_b') or '').strip()
    opt_c = (request.form.get('option_c') or '').strip()
    opt_d = (request.form.get('option_d') or '').strip()
    raw_type = q_type.lower().replace('-', '_')
    if 'true' in raw_type or 'tf' in raw_type:
        correct_answer = request.form.get('tf_correct') or 'True'
        q_type = 'true_false'
    elif 'fill' in raw_type or 'blank' in raw_type:
        correct_answer = (request.form.get('text_answer') or '').strip()
        q_type = 'fill_blank'
    elif 'one' in raw_type or 'word' in raw_type:
        correct_answer = (request.form.get('text_answer') or '').strip()
        q_type = 'one_word'
    else:
        mcq_cor = (request.form.get('mcq_correct') or 'A').upper().strip()
        correct_answer = f"option_{mcq_cor.lower()}"
        q_type = 'MCQ'
    image_path = old_q['image_path'] or ''
    if request.form.get('remove_image') == 'true':
        image_path = ''
    image_file = request.files.get('image')
    if image_file and image_file.filename:
        from werkzeug.utils import secure_filename
        fname = secure_filename(image_file.filename)
        save_name = f"q_{qid}_{uuid.uuid4().hex[:6]}_{fname}"
        save_path = os.path.join(app.static_folder, 'images', save_name)
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        image_file.save(save_path)
        image_path = f"images/{save_name}"
    c.execute("""
        UPDATE questions
        SET question=?, question_type=?, option_a=?, option_b=?, option_c=?, option_d=?, correct_answer=?, image_path=?
        WHERE id=?
    """, (q_text, q_type, opt_a, opt_b, opt_c, opt_d, correct_answer, image_path, qid))
    alternate_str = (request.form.get('alternate_answers') or '').strip()
    if q_type in ('fill_blank', 'one_word'):
        c.execute("DELETE FROM question_answers WHERE question_id=?", (qid,))
        if correct_answer:
            norm_pri = correct_answer.lower().strip()
            c.execute("""
                INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                VALUES (?, 0, ?, ?, 1)
            """, (qid, correct_answer, norm_pri))
        if alternate_str:
            alts = [a.strip() for a in alternate_str.split('|') if a.strip()]
            for alt in alts:
                norm_alt = alt.lower().strip()
                c.execute("""
                    INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                    VALUES (?, 0, ?, ?, 0)
                """, (qid, alt, norm_alt))
    conn.commit()
    c.execute("""
        SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
               q.option_a, q.option_b, q.option_c, q.option_d,
               q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image, q.correct_answer,
               q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
               q.question_type,
               GROUP_CONCAT(qa.answer_text, ' | ') as alternate_answers
        FROM questions q
        LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0
        WHERE q.id=?
        GROUP BY q.id
    """, (qid,))
    updated_row = dict(c.fetchone())
    conn.close()
    return jsonify({'status': 'success', 'question': updated_row})



@app.route('/question_bank_images/<path:filename>')


def serve_question_bank_image(filename):
    """Serve images stored in question_bank_images directory."""
    qb_dir = os.path.join(app.root_path, 'question_bank_images')
    return send_from_directory(qb_dir, filename)



@app.route('/descriptive_paper', methods=['GET', 'POST'])


@app.route('/question_bank', methods=['GET', 'POST'])


@limiter.limit("30 per minute")


def descriptive_paper():
    """Unified Paper & Question Bank generator — accessible to both admin and teacher."""
    is_admin = bool(session.get('admin_logged_in'))
    is_teacher = bool(session.get('teacher_logged_in'))
    if not is_admin and not is_teacher:
        if request.method == 'POST' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({
                'status': 'error',
                'session_expired': True,
                'message': 'Your session has expired. Please log in again.'
            }), 401
        return redirect(url_for('teacher_login'))
    # GET — show the form
    if request.method == 'GET':
        teacher_id = session.get('teacher_id')
        assignments = []
        all_pairs   = []
        if teacher_id and not is_admin:
            conn = get_db()
            c = conn.cursor()
            c.execute("""SELECT DISTINCT class, COALESCE(section, '') as section, subject
                         FROM teacher_assignments
                         WHERE teacher_id=?
                         ORDER BY class, section, subject""", (teacher_id,))
            assignments = [dict(r) for r in c.fetchall()]
            conn.close()
        elif is_admin:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT DISTINCT class, subject FROM questions WHERE class IS NOT NULL AND class!='' ORDER BY class, subject")
            all_pairs = [dict(r) for r in c.fetchall()]
            conn.close()
        school_name      = get_setting('school_name', 'RRB Group of Schools')
        school_address   = get_setting('school_address', '')
        academic_session = get_setting('academic_session', '')
        logo_path        = get_setting('logo_path', '')
        default_paper_type = 'Question Bank' if request.path == '/question_bank' else 'Descriptive Paper'
        req_type = request.args.get('type')
        if req_type:
            default_paper_type = req_type
        return render_template('descriptive_paper.html',
                               assignments=assignments,
                               all_pairs=all_pairs,
                               school_name=school_name,
                               school_address=school_address,
                               academic_session=academic_session,
                               logo_path=logo_path,
                               is_admin=is_admin,
                               default_paper_type=default_paper_type)
    # POST — generate via Gemini or Exemplar Bank and return structured JSON for preview
    import urllib.request, json as json_lib

    # ── Collect all form fields ──────────────────────────────────────────────
    board          = request.form.get('board', 'CBSE').strip() or 'CBSE'
    class_         = request.form.get('class', '').strip()
    section_val    = (request.form.get('section', 'A').strip() or 'A').upper()
    subject        = request.form.get('subject', '').strip()
    topics         = request.form.get('topics', '').strip()
    full_syllabus  = request.form.get('full_syllabus') == 'yes'
    exam_type      = request.form.get('exam_type', 'Unit Test').strip()
    paper_type     = request.form.get('paper_type', 'Descriptive Paper').strip() or 'Descriptive Paper'
    is_graded      = paper_type in ('Descriptive Paper', 'DPP')
    duration       = request.form.get('duration', '3 Hours').strip()
    if is_graded:
        max_marks  = request.form.get('max_marks', '30').strip() or '30'
    else:
        max_marks  = ''
    academic_sess  = request.form.get('academic_session', '').strip() or get_setting('academic_session', '')
    school_nm      = request.form.get('school_name', '').strip() or get_setting('school_name', 'RRB Group of Schools')
    school_addr    = request.form.get('school_address', '').strip() or get_setting('school_address', '')
    remarks        = request.form.get('remarks', '').strip()

    if not class_ or not subject:
        return jsonify({'status': 'error', 'message': 'Class and Subject are required.'}), 400

    # Enforce teacher assignment boundaries on POST
    if is_teacher and not is_admin:
        teacher_id_chk = session.get('teacher_id')
        conn_chk = get_db()
        c_chk = conn_chk.cursor()
        c_chk.execute("""SELECT class, COALESCE(section, '') as section, subject
                         FROM teacher_assignments WHERE teacher_id=?""", (teacher_id_chk,))
        t_rows = c_chk.fetchall()
        conn_chk.close()
        norm_req_cls = class_.lower()
        norm_req_sub = subject.lower()
        matched_rows = [
            r for r in t_rows
            if str(r['class'] or '').strip().lower() == norm_req_cls
            and str(r['subject'] or '').strip().lower() == norm_req_sub
        ]
        if not matched_rows:
            return jsonify({
                'status': 'error',
                'permission_denied': True,
                'message': f'Permission denied: You are not assigned to Class {class_} ({subject}).'
            }), 403
        assigned_secs = {str(r['section'] or '').strip().upper() for r in matched_rows}
        if assigned_secs and '' not in assigned_secs and 'ALL' not in assigned_secs and section_val not in assigned_secs:
            return jsonify({
                'status': 'error',
                'permission_denied': True,
                'message': f'Permission denied: You are only assigned to section(s) {", ".join(sorted(assigned_secs))} for Class {class_} {subject}.'
            }), 403

    # Question counts and marks per type
    mcq_count        = int(request.form.get('mcq_count', 0) or 0)
    mcq_marks        = int(request.form.get('mcq_marks', 1) or 1) if is_graded else 1
    fib_count        = int(request.form.get('fib_count', 0) or 0)
    fib_marks        = int(request.form.get('fib_marks', 1) or 1) if is_graded else 1
    tf_count         = int(request.form.get('tf_count', 0) or 0)
    tf_marks         = int(request.form.get('tf_marks', 1) or 1) if is_graded else 1
    ar_count         = int(request.form.get('ar_count', 0) or 0)
    ar_marks         = int(request.form.get('ar_marks', 1) or 1) if is_graded else 1
    vs_count         = int(request.form.get('vs_count', 0) or 0)
    vs_marks         = int(request.form.get('vs_marks', 2) or 2) if is_graded else 1
    sh_count         = int(request.form.get('sh_count', 0) or 0)
    sh_marks         = int(request.form.get('sh_marks', 3) or 3) if is_graded else 1
    lg_count         = int(request.form.get('lg_count', 0) or 0)
    lg_marks         = int(request.form.get('lg_marks', 5) or 5) if is_graded else 1
    cs_count         = int(request.form.get('cs_count', 0) or 0)
    cs_marks         = int(request.form.get('cs_marks', 4) or 4) if is_graded else 1
    try:
        blueprint_attempts = json_lib.loads(request.form.get('blueprint_attempts_json') or '{}')
        if not isinstance(blueprint_attempts, dict):
            blueprint_attempts = {}
    except Exception:
        blueprint_attempts = {}
    try:
        raw_custom_secs = json_lib.loads(request.form.get('custom_sections_json') or '[]')
        if not isinstance(raw_custom_secs, list):
            raw_custom_secs = []
    except Exception:
        raw_custom_secs = []
    custom_sections = []
    for cs in raw_custom_secs:
        if not isinstance(cs, dict):
            continue
        c_cnt = max(0, int(cs.get('count') or 0))
        if c_cnt <= 0:
            continue
        c_att = int(cs.get('attempt') or c_cnt)
        if c_att <= 0 or c_att > c_cnt:
            c_att = c_cnt
        c_mks = max(1, int(cs.get('marks') or 1)) if is_graded else 1
        c_name = str(cs.get('type') or cs.get('title') or 'Custom Type').strip()
        custom_sections.append({
            'type': re.sub(r'[^a-z0-9]+', '_', c_name.lower()).strip('_') or 'custom',
            'title': str(cs.get('title') or c_name).strip(),
            'count': c_cnt,
            'attempt': c_att,
            'marks': c_mks,
            'instruction': str(cs.get('instruction') or '').strip() or (f'Attempt any {c_att} out of {c_cnt} questions.' if c_att < c_cnt else f'Answer the following {c_name} questions.'),
            'detail': f'Generate {c_cnt} well-structured {c_name} questions suitable for Class {class_} {subject}. Set "options": []. Set "sub_questions": [].',
            'orig_total_count': c_att,
        })
    custom_q_sum = sum(cs['count'] for cs in custom_sections)
    total_q = mcq_count + fib_count + tf_count + ar_count + vs_count + sh_count + lg_count + cs_count + custom_q_sum
    if total_q == 0:
        return jsonify({'status': 'error', 'message': 'Please enter at least 1 question'}), 400
    max_allowed_q = 250 if paper_type in ('Question Bank', 'Worksheet') else 80
    if total_q > max_allowed_q:
        return jsonify({'status': 'error', 'message': f'Total questions ({total_q}) exceeds limit of {max_allowed_q} for {paper_type}.'}), 400

    # ── Branch by source_mode ('ai' vs 'exemplar') then run unified post-processing ─
    source_mode = request.form.get('source_mode', 'ai').strip().lower()
    used_provider = 'Gemini AI'
    try:
        if source_mode in ('exemplar', 'exemplar_bank'):
            used_provider = 'NCERT Exemplar Bank'
            chapter_query = None if full_syllabus else (topics.split('\n')[0].strip() if topics else None)
            ex_paper = exemplar_extractor.generate_paper_from_exemplar(
                subject=subject,
                class_num=class_,
                chapter_name=chapter_query,
                mcq_count=mcq_count,
                short_count=sh_count + vs_count,
                long_count=lg_count + cs_count
            )
            if not (ex_paper and ex_paper.get('sections') and any(s.get('questions') for s in ex_paper['sections'])):
                return jsonify({
                    'status': 'error',
                    'message': f'No questions found in Exemplar Bank for {subject} Class {class_} ({chapter_query or "All Chapters"}). Please upload an Exemplar PDF first, or switch Source Mode to AI Generation.'
                }), 404
            merged_sections = ex_paper['sections']
            # Stamp configured marks onto Exemplar sections
            short_marks_cfg = sh_marks if sh_count >= vs_count else vs_marks
            long_marks_cfg = lg_marks if lg_count >= cs_count else cs_marks
            for sec in merged_sections:
                title_l = str(sec.get('section_title', '')).lower()
                if 'mcq' in title_l or 'multiple choice' in title_l:
                    sec['marks_per_question'] = mcq_marks if is_graded else 1
                elif 'long' in title_l or 'case' in title_l:
                    sec['marks_per_question'] = long_marks_cfg if is_graded else 1
                else:
                    sec['marks_per_question'] = short_marks_cfg if is_graded else 1
        else:
            # ── Optional image upload ────────────────────────────────────────────
            image_context = ''
            img_b64 = None
            img_mime = 'image/jpeg'
            img_file = request.files.get('image_file')
            if img_file and img_file.filename:
                allowed_img = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
                ext = img_file.filename.rsplit('.', 1)[-1].lower()
                if ext in allowed_img:
                    img_bytes   = img_file.read()
                    img_b64     = base64.b64encode(img_bytes).decode()
                    img_mime    = f'image/{ext}' if ext != 'jpg' else 'image/jpeg'
                    image_context = f'\n\nAn image has been provided. Use it conceptually to inspire questions involving diagrams, graphs, or visual-based problems relevant to {subject}.'

            # ── Build structured section specifications ──────────────────────────
            section_specs = []
            if mcq_count:
                section_specs.append({
                    'type': 'mcq',
                    'title': 'Multiple Choice Questions (MCQ)',
                    'count': mcq_count,
                    'marks': mcq_marks,
                    'instruction': 'Choose the correct option from (a), (b), (c), or (d).',
                    'detail': 'Each question MUST have an "options" array with exactly 4 distinct choices: ["(a) ...", "(b) ...", "(c) ...", "(d) ..."]. Set "sub_questions": [].'
                })
            if fib_count:
                section_specs.append({
                    'type': 'fib',
                    'title': 'Fill in the Blanks',
                    'count': fib_count,
                    'marks': fib_marks,
                    'instruction': 'Fill in the blanks with appropriate terms.',
                    'detail': 'Each question statement MUST contain a blank line "_______" to fill. Set "options": []. Set "sub_questions": [].'
                })
            if tf_count:
                section_specs.append({
                    'type': 'tf',
                    'title': 'True / False',
                    'count': tf_count,
                    'marks': tf_marks,
                    'instruction': 'State whether the following statements are True or False.',
                    'detail': 'Clear factual statements. Set "options": ["True", "False"]. Set "sub_questions": [].'
                })
            if ar_count:
                section_specs.append({
                    'type': 'ar',
                    'title': 'Assertion-Reason',
                    'count': ar_count,
                    'marks': ar_marks,
                    'instruction': 'Read the Assertion (A) and Reason (R) statements and choose the correct option.',
                    'detail': 'State Assertion (A) and Reason (R) clearly. Provide standard 4 AR options: ["(a) Both A and R are true and R is the correct explanation of A", "(b) Both A and R are true but R is not the correct explanation of A", "(c) A is true but R is false", "(d) A is false but R is true"].'
                })
            if vs_count:
                section_specs.append({
                    'type': 'vs',
                    'title': 'Very Short Answer',
                    'count': vs_count,
                    'marks': vs_marks,
                    'instruction': 'Answer in one or two sentences.',
                    'detail': 'Direct, concise conceptual questions. Set "options": []. Set "sub_questions": [].'
                })
            if sh_count:
                section_specs.append({
                    'type': 'sh',
                    'title': 'Short Answer',
                    'count': sh_count,
                    'marks': sh_marks,
                    'instruction': 'Answer in 30 to 50 words.',
                    'detail': 'Conceptual, numerical, or analytical questions. Set "options": []. Set "sub_questions": [].'
                })
            if lg_count:
                section_specs.append({
                    'type': 'lg',
                    'title': 'Long Answer',
                    'count': lg_count,
                    'marks': lg_marks,
                    'instruction': 'Answer in detail with diagrams, steps, or derivations where applicable.',
                    'detail': 'Comprehensive questions, derivations, or multi-part problems. Set "options": [].'
                })
            if cs_count:
                section_specs.append({
                    'type': 'cs',
                    'title': 'Case Study Based',
                    'count': cs_count,
                    'marks': cs_marks,
                    'instruction': 'Read the case passage carefully and answer the following sub-questions.',
                    'detail': 'In "question", provide a 3-5 sentence contextual passage/case scenario. In "sub_questions", provide an array of 3-4 sub-questions (e.g. [{"question": "(i) ..."}, {"question": "(ii) ..."}]).'
                })
            for sp in section_specs:
                bp_att = int(blueprint_attempts.get(sp['type']) or 0)
                if 0 < bp_att < sp['count']:
                    sp['attempt'] = bp_att
                    sp['orig_total_count'] = bp_att
                    if 'attempt any' not in sp['instruction'].lower():
                        sp['instruction'] = f"{sp['instruction']} Attempt any {bp_att} out of {sp['count']} questions.".strip()
            section_specs.extend(custom_sections)
            subj_lower = (subject or '').strip().lower()
            is_hindi = any(h in subj_lower for h in ['hindi', 'हिन्दी', 'हिंदी'])
            is_english = any(e in subj_lower for e in ['english', 'अंग्रेजी', 'अंग्रेज़ी'])
            if is_hindi:
                lang_rule_paper = """- STRICT HINDI LANGUAGE DIRECTIVE (MANDATORY):
  * Since the subject is HINDI, the ENTIRE question paper (all questions, options, sub_questions, section instructions, and passages) MUST be generated in HINDI language ONLY (Devanagari script). DO NOT output in English."""
            elif is_english:
                lang_rule_paper = """- STRICT ENGLISH LANGUAGE DIRECTIVE (MANDATORY):
  * Since the subject is ENGLISH, the ENTIRE question paper MUST be generated in ENGLISH language only. DO NOT convert or translate into Hindi."""
            elif is_language_subject(subject):
                lang_rule_paper = f"""- STRICT {subject.upper()} LANGUAGE DIRECTIVE (MANDATORY):
  * Since the subject is {subject} (a Language Subject), the ENTIRE question paper (all questions, options, sub_questions, section instructions, and passages) MUST be generated in {subject} language only. DO NOT convert or translate into Hindi or English."""
            else:
                lang_rule_paper = f"""- STRICT LANGUAGE DIRECTIVE (MANDATORY):
  * Since the subject is {subject} (NOT Hindi), generate the entire question paper strictly in ENGLISH (or the standard subject language). DO NOT convert or translate questions into Hindi."""
            topic_text = 'Complete Syllabus' if full_syllabus else (topics or 'All Topics')
            grading_line = f"- Maximum Marks: {max_marks}" if is_graded and max_marks else "- Marks: Not Applicable (Practice material - ungraded)"

            # ── Group requested sections into balanced batches (max ~20-25 questions per batch) ───
            batches = []
            current_batch = []
            current_q_count = 0
            for spec in section_specs:
                if spec['count'] > 25:
                    if current_batch:
                        batches.append(current_batch)
                        current_batch = []
                        current_q_count = 0
                    remaining = spec['count']
                    chunk_num = 1
                    while remaining > 0:
                        take = min(remaining, 20)
                        sub_spec = dict(spec)
                        sub_spec['count'] = take
                        sub_spec['orig_total_count'] = spec['count']
                        if spec['count'] > 25:
                            sub_spec['title'] = f"{spec['title']} (Part {chunk_num})"
                        batches.append([sub_spec])
                        remaining -= take
                        chunk_num += 1
                else:
                    if current_q_count + spec['count'] > 25 and current_batch:
                        batches.append(current_batch)
                        current_batch = [spec]
                        current_q_count = spec['count']
                    else:
                        current_batch.append(spec)
                        current_q_count += spec['count']
            if current_batch:
                batches.append(current_batch)
            import math as _math

            def _attach_spec_metadata(secs, batch_specs):
                def _norm(val):
                    t = re.sub(r'\s*\(Part\s*\d+\)', '', str(val or ''), flags=re.IGNORECASE)
                    t = re.sub(r'^Section\s+[A-Z0-9]+[\s:\-—]+', '', t, flags=re.IGNORECASE)
                    return re.sub(r'[^a-zA-Z0-9]', '', t).lower()
                if len(secs) == len(batch_specs):
                    pairs = zip(secs, batch_specs)
                else:
                    spec_by_key = {_norm(sp['title']): sp for sp in batch_specs}
                    pairs = []
                    for i, sec in enumerate(secs):
                        sp = spec_by_key.get(_norm(sec.get('section_title'))) or (batch_specs[i] if i < len(batch_specs) else batch_specs[-1])
                        pairs.append((sec, sp))
                for sec, sp in pairs:
                    sec['_spec_type'] = sp['type']
                    sec['_spec_marks'] = sp['marks'] if is_graded else 1
                    sec['_spec_orig_count'] = sp.get('orig_total_count', sp['count'])
                return secs

            def _validate_batch_diagrams(secs):
                try:
                    from diagrams import validate_diagram_spec
                except Exception:
                    return
                for s in secs:
                    for q in s.get('questions', []):
                        if isinstance(q, dict) and q.get('diagram'):
                            try:
                                q['diagram'] = validate_diagram_spec(q['diagram'])
                            except Exception as derr:
                                app.logger.warning(f"Dropping invalid AI diagram spec ({derr}): {q.get('diagram')!r}")
                                q.pop('diagram', None)

            def generate_single_batch(batch_specs, b_idx):
                lines = []
                for s in batch_specs:
                    m_str = f", {s['marks']} mark{'s' if s['marks'] > 1 else ''} each" if is_graded else ""
                    orig_count = s['count']
                    explicit_att = int(s.get('attempt') or 0)
                    choice_types = ('vs', 'sh', 'lg', 'cs', 'ar')
                    if 0 < explicit_att < orig_count:
                        extra_count = orig_count
                        choice_note = f" (Generate EXACTLY {extra_count} questions; students will attempt any {explicit_att} out of {extra_count})"
                        inst_suffix = '' if 'attempt any' in str(s.get('instruction', '')).lower() else f" Attempt any {explicit_att} out of {extra_count}."
                    elif s.get('type') in choice_types and orig_count >= 2:
                        extra_count = _math.ceil(orig_count * 1.25)
                        choice_note = f" (Generate EXACTLY {extra_count} questions; students will attempt any {orig_count} out of {extra_count})"
                        inst_suffix = f" Attempt any {orig_count} out of {extra_count}."
                    else:
                        extra_count = orig_count
                        choice_note = ""
                        inst_suffix = ""
                    lines.append(f"• Section: {s['title']} — EXACTLY {extra_count} questions{m_str}.{choice_note}\n  Instruction: {s['instruction']}{inst_suffix}\n  Requirements: {s['detail']}")
                example_marks = batch_specs[0]['marks'] if (batch_specs and is_graded) else 1
                try:
                    from diagrams import diagram_catalog_text
                    diag_catalog = diagram_catalog_text(subject) or "(none available)"
                except Exception:
                    diag_catalog = "(unavailable)"
                batch_prompt = f"""You are an expert {board} question paper setter.
Generate ONLY the following specific section(s) of a {paper_type.lower()} strictly adhering to the LATEST 2024-25 / 2025-26 rationalized curriculum.

PAPER DETAILS:
- Paper Type: {paper_type}
- Board: {board}
- Class: {class_}
- Subject: {subject}
- Topics/Chapters: {topic_text}
{grading_line}

SECTIONS TO GENERATE IN THIS CALL (MANDATORY: GENERATE EVERY QUESTION LISTED BELOW):
{chr(10).join(lines)}

TEACHER INSTRUCTIONS / REMARKS:
{remarks if remarks else f'Standard board difficulty. High quality questions. Follow latest {board} pattern.'}
{image_context}

SUBJECT-SPECIFIC FORMATTING DIRECTIVES (STRICT COMPLIANCE — apply whichever is relevant):
1. PHYSICS / SCIENCE:
   - For all formulas, equations, units, and mathematical symbols: ALWAYS use LaTeX math delimiters \\( ... \\).
   - Display equations (standalone on their own line): \\[ ... \\].
   - Examples: \\( v = u + at \\), \\( F = G\\frac{{m_1 m_2}}{{r^2}} \\), \\( E = mc^2 \\), \\( \\vec{{F}} = m\\vec{{a}} \\), \\( \\lambda = \\frac{{h}}{{p}} \\), \\( 10\\ \\Omega \\), \\( 5\\ \\mu\\text{{F}} \\), \\( 9.8\\ \\text{{m/s}}^2 \\).
   - Greek letters: \\( \\alpha, \\beta, \\gamma, \\theta, \\lambda, \\mu, \\pi, \\rho, \\sigma, \\tau, \\phi, \\omega, \\Delta, \\Omega \\).

2. CHEMISTRY:
   - For all chemical formulas, equations, reactions, states, and equilibrium: ALWAYS use LaTeX \\ce{{...}} inside math delimiters \\( \\ce{{...}} \\).
   - Examples: \\( \\ce{{2H2 + O2 -> 2H2O}} \\), \\( \\ce{{CaCO3 ->[\\Delta] CaO + CO2 ^}} \\), \\( \\ce{{Fe^{{2+}} + 2e- -> Fe}} \\), \\( \\ce{{H2SO4}} \\), \\( \\ce{{CH3COOH <=> CH3COO- + H+}} \\).
   - States of matter: \\( \\ce{{NaCl (aq)}} \\), \\( \\ce{{H2O (l)}} \\), \\( \\ce{{CO2 (g)}} \\), \\( \\ce{{AgCl (s) v}} \\).

3. MATHEMATICS / STATISTICS:
   - ALWAYS use LaTeX delimiters for ALL mathematical content — expressions, fractions, integrals, summations, limits, matrices, sets, and inequalities.
   - Inline math: \\( ... \\). Display/block math: \\[ ... \\].
   - Fractions: \\( \\frac{{a}}{{b}} \\), \\( \\frac{{d}}{{dx}}(x^n) = nx^{{n-1}} \\).
   - Integrals: \\( \\int_{{a}}^{{b}} f(x)\\,dx \\), \\( \\int x^2\\,dx = \\frac{{x^3}}{{3}} + C \\).
   - Summation: \\( \\sum_{{i=1}}^{{n}} i = \\frac{{n(n+1)}}{{2}} \\).
   - Limits: \\( \\lim_{{x \\to 0}} \\frac{{\\sin x}}{{x}} = 1 \\).
   - Matrices: \\( \\begin{{pmatrix}} a & b \\\\ c & d \\end{{pmatrix}} \\).
   - Sets / Probability: \\( P(A \\cup B) \\), \\( \\binom{{n}}{{r}} \\), \\( \\bar{{x}} \\), \\( \\sigma^2 \\).
   - Geometry / Trigonometry: \\( \\sin\\theta \\), \\( \\cos^2\\theta + \\sin^2\\theta = 1 \\), \\( \\triangle ABC \\), \\( \\angle BAC = 60^\\circ \\).
   - NEVER write math as plain text (e.g. write \\( x^2 + 3x - 4 = 0 \\) NOT 'x^2 + 3x - 4 = 0').

4. ACCOUNTANCY / COMMERCE / ECONOMICS / BUSINESS STUDIES:
   - For Journal Entries, Ledger Accounts, Balance Sheets, Trial Balances, Cash Flow Statements, Trading & Profit & Loss Accounts, Ratio Analysis tables: ALWAYS use a properly formatted markdown table OR a plaintext ASCII ledger table inside a code block.
   - Journal Entry example (use markdown table):
     | Date | Particulars | L.F. | Dr (₹) | Cr (₹) |
     |------|-------------|------|--------|--------|
     | ...  | ...         | ...  | ...    | ...    |
   - Ledger Account / T-account example (use code block):
     ```
     Dr.          [Account Name] Account          Cr.
     Date | Particulars | J.F. | Amount  |  Date | Particulars | J.F. | Amount
     -----|-------------|------|---------|-------|-------------|------|-------
     ```
   - Balance Sheet / Financial Statement example (use markdown table with clear Liabilities | Amount | Assets | Amount columns).
   - Monetary amounts: ALWAYS use ₹ symbol (e.g. ₹ 50,000 or Rs. 50,000). NEVER use $ for Indian Rupees.
   - Ratios and formulae: write in plain text within the question (e.g. "Current Ratio = Current Assets / Current Liabilities") OR use LaTeX \\( ... \\) for formula display.

5. PROGRAMMING (Java, Python, C++, C, SQL, HTML, etc.):
   - For ALL multi-line code snippets, programs, and code tracing problems: ALWAYS enclose in markdown code blocks with the exact language identifier:
     ```java
     public class Solution {{
         public static void main(String[] args) {{
             System.out.println("Result: " + (5 + 3));
         }}
     }}
     ```
   - Preserve clean, accurate 4-space indentation and line breaks.
   - For inline keywords, variable names, class names, and method signatures: ALWAYS use single backticks: `public static void main`, `int x = 0;`, `Character.isLetter()`, `ArrayList<String>`, `i++`, `print()`, `SELECT * FROM`.
   - NEVER use LaTeX math mode \\( ... \\) for programming code or variable names with underscores!
   - When asked for programming questions (e.g. remarks or long answers): provide realistic, syntactically correct code snippets with proper logic and clear specifications.

CRITICAL JSON RULES:
{lang_rule_paper}
- Return ONLY a valid JSON object with the format:
{{
  "sections": [
    {{
      "section_title": "Title of the section",
      "instruction": "Section instruction",
      "marks_per_question": {example_marks},
      "questions": [
        {{
          "question": "Question statement",
          "options": ["(a) ...", "(b) ...", "(c) ...", "(d) ..."],
          "sub_questions": [],
          "diagram": null,
          "needs_image": false,
          "image_keywords": []
        }}
      ]
    }}
  ]
}}
- OFFLINE 2D DIAGRAMS (OPTIONAL): Include "diagram" ONLY if the question genuinely needs a 2D figure, using ONLY a listed type and parameters below (set "diagram": null otherwise):
{diag_catalog}
- Set "marks_per_question" in each section to match the exact mark value given in SECTIONS TO GENERATE IN THIS CALL above.
- For MCQ and True/False, provide choices in "options". For other question types, "options" must be empty [].
- For Case Study, provide the context passage in "question" and sub-questions in "sub_questions".
- Return ONLY valid raw JSON without markdown fences."""
                timeout_val = 120
                import time as time_mod
                for retry in range(4):
                    res_dict, prov, err = generate_ai_content(batch_prompt, timeout=timeout_val, image_b64=img_b64, image_mime=img_mime)
                    if res_dict:
                        try:
                            raw_text = res_dict['candidates'][0]['content']['parts'][0]['text'].strip()
                            if raw_text.startswith('```'):
                                first_nl = raw_text.find('\n')
                                if first_nl != -1: raw_text = raw_text[first_nl + 1:].strip()
                                else: raw_text = raw_text.lstrip('`').strip()
                                if raw_text.startswith('json'): raw_text = raw_text[4:].strip()
                            if raw_text.endswith('```'):
                                raw_text = raw_text[:-3].strip()
                            parsed = safe_json_loads(raw_text)
                            if parsed and isinstance(parsed, dict) and parsed.get('sections'):
                                secs = parsed.get('sections', [])
                                if any(s.get('questions') for s in secs):
                                    _validate_batch_diagrams(secs)
                                    return _attach_spec_metadata(secs, batch_specs)
                            elif parsed and isinstance(parsed, list):
                                if any(s.get('questions') for s in parsed):
                                    _validate_batch_diagrams(parsed)
                                    return _attach_spec_metadata(parsed, batch_specs)
                        except Exception as e:
                            app.logger.warning(f"Batch {b_idx} JSON parse error (attempt {retry+1}): {e}")
                    # Backoff delay if failed or rate-limited
                    wait_sec = 3 * (retry + 1)
                    app.logger.info(f"Batch {b_idx} attempt {retry+1} failed ({err or 'empty'}). Retrying in {wait_sec}s...")
                    time_mod.sleep(wait_sec)
                app.logger.error(f"Batch {b_idx} completely failed after 4 retries.")
                return []
            # Execute all batches with safe concurrency (max 2 workers to avoid HTTP 429 quota spikes)
            combined_sections = []
            if len(batches) == 1:
                combined_sections = generate_single_batch(batches[0], 0)
            else:
                import concurrent.futures, time as time_mod
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(batches), 2)) as executor:
                    future_to_idx = {}
                    for i, b in enumerate(batches):
                        future_to_idx[executor.submit(generate_single_batch, b, i)] = i
                        time_mod.sleep(0.5) # Gentle stagger
                    results_by_idx = {}
                    for future in concurrent.futures.as_completed(future_to_idx):
                        idx = future_to_idx[future]
                        try:
                            results_by_idx[idx] = future.result()
                        except Exception as exc:
                            app.logger.error(f"Batch {idx} generated an exception: {exc}")
                            results_by_idx[idx] = []
                    # Combine in original sequence
                    for i in range(len(batches)):
                        combined_sections.extend(results_by_idx.get(i, []))
            # Merge consecutive sections of the same title (e.g. MCQ Part 1 & MCQ Part 2)
            merged_sections = []
            for sec in combined_sections:
                clean_title = re.sub(r'\s*\(Part\s*\d+\)', '', sec.get('section_title', ''), flags=re.IGNORECASE).strip()
                clean_title = re.sub(r'^Section\s+[A-Z0-9]+[\s:\-—]+', '', clean_title, flags=re.IGNORECASE).strip()
                sec['section_title'] = clean_title
                norm_key = re.sub(r'[^a-zA-Z0-9]', '', clean_title).lower()
                if merged_sections:
                    prev_norm_key = re.sub(r'[^a-zA-Z0-9]', '', merged_sections[-1].get('section_title', '')).lower()
                    if norm_key and norm_key == prev_norm_key:
                        merged_sections[-1]['questions'].extend(sec.get('questions', []))
                        continue
                merged_sections.append(sec)

        # Re-assign standard Section A..Z labels, deterministic marks_per_question, choice instructions, and sequential numbers
        q_counter = 1
        actual_generated_q = 0
        for s_idx, sec in enumerate(merged_sections):
            sec['section_label'] = f"Section {chr(ord('A') + s_idx)}"
            spec_marks = sec.pop('_spec_marks', None)
            spec_type = sec.pop('_spec_type', None)
            spec_orig = sec.pop('_spec_orig_count', None)
            if spec_marks is not None:
                sec['marks_per_question'] = int(spec_marks) if is_graded else 1
            elif not is_graded:
                sec['marks_per_question'] = 1
            else:
                try:
                    sec['marks_per_question'] = max(1, int(sec.get('marks_per_question') or 1))
                except Exception:
                    sec['marks_per_question'] = 1
            if spec_type:
                sec['question_type'] = spec_type
            q_list_sec = sec.get('questions', [])
            if spec_orig and len(q_list_sec) > spec_orig:
                cur_inst = str(sec.get('instruction') or '').strip()
                if 'attempt any' not in cur_inst.lower():
                    choice_suffix = f"Attempt any {spec_orig} out of {len(q_list_sec)}."
                    sec['instruction'] = f"{cur_inst} {choice_suffix}".strip()
            for q in q_list_sec:
                q['number'] = q_counter
                q_counter += 1
                actual_generated_q += 1
        paper_data = {'sections': merged_sections}
        if not paper_data.get('sections') or not any(s.get('questions') for s in paper_data['sections']):
            return jsonify({'status': 'error', 'message': 'Failed to generate question paper. Please check AI service or try again.'}), 500
        # Clean any raw metadata fields or trailing JSON strings from question content
        if isinstance(paper_data, dict) and 'sections' in paper_data:
            for sec in paper_data.get('sections', []):
                for q in sec.get('questions', []):
                    if isinstance(q.get('question'), str):
                        q['question'] = re.sub(r'\{"?meta(data)?"?:?.*\}', '', q['question'], flags=re.IGNORECASE).strip()
                    if isinstance(q.get('sub_questions'), list):
                        cleaned_sq = []
                        for sq in q['sub_questions']:
                            if isinstance(sq, str):
                                cleaned_sq.append(re.sub(r'\{"?meta(data)?"?:?.*\}', '', sq, flags=re.IGNORECASE).strip())
                            elif isinstance(sq, dict) and 'question' in sq and isinstance(sq['question'], str):
                                sq['question'] = re.sub(r'\{"?meta(data)?"?:?.*\}', '', sq['question'], flags=re.IGNORECASE).strip()
                                cleaned_sq.append(sq)
                            else:
                                cleaned_sq.append(sq)
                        q['sub_questions'] = cleaned_sq
        # Build logo base64 for the preview
        logo_path   = get_setting('logo_path', '')
        logo_base64 = ''
        if logo_path:
            abs_path = os.path.join(app.static_folder, logo_path)
            if os.path.exists(abs_path):
                with open(abs_path, 'rb') as f:
                    lb  = f.read()
                    ext = os.path.splitext(abs_path)[1].lower()
                    mt  = 'image/png' if ext == '.png' else 'image/jpeg'
                    logo_base64 = f"data:{mt};base64,{base64.b64encode(lb).decode()}"
        # Automatic Repository Save into paper/Class_X/Section_Y/
        teacher_name = 'Admin'
        if session.get('teacher_id') and not is_admin:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT name FROM teachers WHERE id=?", (session['teacher_id'],))
            t_row = c.fetchone()
            if t_row: teacher_name = t_row['name']
            conn.close()
        repo_meta = {
            'school_name': school_nm,
            'school_address': school_addr,
            'academic_session': academic_sess,
            'duration': duration,
            'max_marks': max_marks,
            'topic': topics,
            'full_syllabus': full_syllabus,
            'logo_path': logo_path,
            'paper_type': paper_type,
            'is_graded': is_graded
        }
        abs_path, doc_filename, rel_link, *rest = save_paper_to_repository(
            paper_data, class_, section_val, subject, exam_type, teacher_name,
            meta=repo_meta,
            paper_type=paper_type
        )
        diagram_failures = int(repo_meta.get('_failed_diagrams') or paper_data.get('_diagram_failures') or 0)
        docx_rel_link = rest[0] if rest and rest[0] else rel_link
        paper_meta_out = {
            'paper_type':       paper_type,
            'is_graded':        is_graded,
            'source_mode':      source_mode,
            'provider':         used_provider,
            'school_name':      school_nm,
            'school_address':   school_addr,
            'academic_session': academic_sess,
            'exam_type':        exam_type,
            'class':            class_,
            'section':          section_val,
            'subject':          subject,
            'topic':            topics,
            'full_syllabus':    full_syllabus,
            'duration':         duration,
            'max_marks':        max_marks,
            'total_questions':  actual_generated_q,
            'logo_base64':      logo_base64,
            'logo_path':        logo_path,
            'date':             datetime.datetime.now().strftime('%d / %m / %Y'),
        }
        # Save full snapshot into test_generation_history (logo_base64 omitted from snapshot to keep DB compact)
        snapshot_meta = {k: v for k, v in paper_meta_out.items() if k != 'logo_base64'}
        paper_snapshot_json = json_lib.dumps({'paper': paper_data, 'meta': snapshot_meta}, ensure_ascii=False)
        # Record into test_generation_history table
        teacher_id_val = str(session.get('teacher_id')) if (session.get('teacher_id') and not is_admin) else 'admin'
        history_id = None
        try:
            conn = get_db()
            c = conn.cursor()
            clean_pt = paper_type.replace(' ', '_')
            c.execute("""INSERT INTO test_generation_history
                         (teacher_id, class, section, subject, chapter, test_no, output_mode,
                          total_questions, mcq_count, assertion_count, very_short_count,
                          short_count, long_count, case_study_count, remark, paper_type, board,
                          paper_json, doc_rel_path, docx_rel_path)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (teacher_id_val, class_, section_val, subject, topics or 'All Topics',
                       f"{clean_pt}_{exam_type}", 'docx', actual_generated_q or total_q, mcq_count, ar_count,
                       vs_count, sh_count, lg_count, cs_count, remarks, paper_type, board,
                       paper_snapshot_json, rel_link, docx_rel_link))
            history_id = c.lastrowid
            conn.commit()
            conn.close()
        except Exception as ex_db:
            app.logger.warning(f"Could not record paper into test_generation_history: {ex_db}")
        return jsonify({
            'status': 'success',
            'provider': used_provider,
            'history_id': history_id,
            'diagram_failures': diagram_failures,
            'paper':  paper_data,
            'doc_link': f"/api/shared_papers/download/{rel_link}",
            'docx_link': f"/api/shared_papers/download/{docx_rel_link}",
            'meta': paper_meta_out
        })
    except urllib.error.HTTPError as e:
        return jsonify({'status': 'error', 'message': f'Gemini API: {e.read().decode()}'}), 500
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/csv_template')


def download_csv_template():
    """FEAT-001: Downloadable CSV template for question paper upload."""
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Questions', 'option a', 'option b', 'option c', 'option d',
                     'correct option', 'question_type', 'marks', 'negative_mark'])
    writer.writerow([
        'What is the speed of light in vacuum?',
        '3 x 10^8 m/s', '3 x 10^6 m/s', '3 x 10^10 m/s', '3 x 10^4 m/s',
        'option a', 'MCQ', '1', '0.33'
    ])
    writer.writerow([
        'Assertion: Water boils at 100°C. Reason: Boiling point depends on atmospheric pressure.',
        'Both A and R are true and R is the correct explanation of A',
        'Both A and R are true but R is NOT the correct explanation of A',
        'A is true but R is false',
        'A is false but R is true',
        'option_a', 'Assertion-Reason', '1', '0.33'
    ])
    writer.writerow([
        'Explain the process of photosynthesis.', '', '', '', '',
        'N/A', 'Short', '3', '0'
    ])
    writer.writerow([
        'Define Newton\'s first law of motion and give two examples.', '', '', '', '',
        'N/A', 'Very Short', '2', '0'
    ])
    writer.writerow([
        'Discuss the structure and functions of DNA.', '', '', '', '',
        'N/A', 'Long', '5', '0'
    ])
    output.seek(0)
    from flask import Response
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=question_upload_template.csv'}
    )



@app.route('/api/exemplar/chapters', methods=['GET'])


def api_exemplar_chapters():
    """List available NCERT Exemplar chapters in the local bank."""
    subject = request.args.get('subject')
    class_num = request.args.get('class')
    chapters = exemplar_extractor.get_exemplar_chapters(subject=subject, class_num=class_num)
    return jsonify({'status': 'success', 'chapters': chapters, 'total': len(chapters)})



@app.route('/api/exemplar/upload', methods=['POST'])


def api_exemplar_upload():
    """Upload and process an NCERT Exemplar chapter PDF file into the tagged local bank."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    pdf_file = request.files.get('pdf_file')
    if not pdf_file or not pdf_file.filename:
        return jsonify({'status': 'error', 'message': 'Please select a PDF file'}), 400
    if not pdf_file.filename.lower().endswith('.pdf'):
        return jsonify({'status': 'error', 'message': 'Only PDF files are supported'}), 400
    subject = request.form.get('subject', 'General').strip()
    class_num = request.form.get('class', '10').strip()
    chapter_name = request.form.get('chapter', '').strip() or pdf_file.filename.rsplit('.', 1)[0]
    upload_dir = os.path.join(app.root_path, 'uploads', 'exemplar_pdfs')
    os.makedirs(upload_dir, exist_ok=True)
    temp_pdf_path = os.path.join(upload_dir, f"exemplar_{class_num}_{subject}_{chapter_name}.pdf")
    pdf_file.save(temp_pdf_path)
    try:
        chapter_entry = exemplar_extractor.process_exemplar_pdf(
            pdf_path=temp_pdf_path,
            subject=subject,
            class_num=class_num,
            chapter_name=chapter_name
        )
        return jsonify({
            'status': 'success',
            'message': f"Extracted {chapter_entry.get('total_questions', 0)} questions and {chapter_entry.get('total_images', 0)} images.",
            'data': chapter_entry
        })
    except Exception as e:
        app.logger.error(f"Exemplar extraction error: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/exemplar/generate_paper', methods=['POST'])


def api_exemplar_generate_paper():
    """Generate a test paper directly from the local NCERT Exemplar bank."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or request.form.to_dict()
    subject = data.get('subject', '').strip()
    class_num = data.get('class', '').strip()
    chapter_name = data.get('chapter', '').strip()
    mcq_count = int(data.get('mcq_count', 10) or 10)
    short_count = int(data.get('short_count', 5) or 5)
    long_count = int(data.get('long_count', 3) or 3)
    paper_data = exemplar_extractor.generate_paper_from_exemplar(
        subject=subject,
        class_num=class_num,
        chapter_name=chapter_name if chapter_name else None,
        mcq_count=mcq_count,
        short_count=short_count,
        long_count=long_count
    )
    if not paper_data.get('sections') or not any(s.get('questions') for s in paper_data['sections']):
        return jsonify({
            'status': 'error',
            'message': f"No questions found in Exemplar Bank for {subject} Class {class_num}."
        }), 404
    return jsonify({
        'status': 'success',
        'provider': 'NCERT Exemplar Bank',
        'data': paper_data,
        'paper_data': paper_data
    })



@app.route('/api/qb/subjects')


def qb_api_subjects():
    """Return subjects for board+class (used by upload form AJAX)."""
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify([])
    board = request.args.get('board', 'CBSE')
    class_num = request.args.get('class', '10')
    subjects = question_bank.get_curriculum_subjects(board, class_num)
    return jsonify(subjects)



@app.route('/api/qb/chapters')


def qb_api_chapters():
    """Return chapter suggestions for board+class+subject (autocomplete)."""
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify([])
    board = request.args.get('board', 'CBSE')
    class_num = request.args.get('class', '10')
    subject = request.args.get('subject', '')
    chapters = question_bank.get_chapter_suggestions(board, class_num, subject)
    return jsonify(chapters)



@app.route('/question-bank')


def question_bank_browse():
    """Browsable Question Bank — Admin and Teacher access."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    # Filter params
    f_board = request.args.get('board', '')
    f_class = request.args.get('class', '')
    f_subject = request.args.get('subject', '')
    f_chapter = request.args.get('chapter', '')
    f_type = request.args.get('type', '')
    # Build query for approved items
    where_clauses = ["approved = 1"]
    params = []
    if f_board:
        where_clauses.append("board = ?")
        params.append(f_board)
    if f_class:
        where_clauses.append("class = ?")
        params.append(f_class)
    if f_subject:
        where_clauses.append("subject = ?")
        params.append(f_subject)
    if f_chapter:
        where_clauses.append("chapter LIKE ?")
        params.append(f'%{f_chapter}%')
    if f_type:
        where_clauses.append("question_type = ?")
        params.append(f_type)
    where_sql = " AND ".join(where_clauses)
    c.execute(f"SELECT * FROM question_bank_items WHERE {where_sql} ORDER BY board, class, subject, chapter, question_type, id", params)
    items = [dict(r) for r in c.fetchall()]
    # Distinct filter options (only from approved items)
    c.execute("SELECT DISTINCT board FROM question_bank_items WHERE approved=1 ORDER BY board")
    boards = [r['board'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT class FROM question_bank_items WHERE approved=1 ORDER BY CAST(class AS INTEGER)")
    classes = [r['class'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT subject FROM question_bank_items WHERE approved=1 ORDER BY subject")
    subjects = [r['subject'] for r in c.fetchall()]
    c.execute("SELECT DISTINCT chapter FROM question_bank_items WHERE approved=1 ORDER BY chapter")
    chapters = [r['chapter'] for r in c.fetchall()]
    # Stats
    c.execute("SELECT COUNT(*) as cnt FROM question_bank_items WHERE approved=1")
    total_approved = c.fetchone()['cnt']
    c.execute("SELECT COUNT(*) as cnt FROM question_bank_items WHERE approved=0")
    total_pending = c.fetchone()['cnt']
    c.execute("SELECT COUNT(*) as cnt FROM question_bank_papers")
    total_papers = c.fetchone()['cnt']
    conn.close()
    return render_template('question_bank.html',
        items=items, boards=boards, classes=classes, subjects=subjects, chapters=chapters,
        f_board=f_board, f_class=f_class, f_subject=f_subject, f_chapter=f_chapter, f_type=f_type,
        total_approved=total_approved, total_pending=total_pending, total_papers=total_papers,
        is_admin=is_admin, is_teacher=is_teacher,
        all_boards=question_bank.get_curriculum_boards()
    )



@app.route('/question-bank/upload', methods=['GET', 'POST'])


def question_bank_upload():
    """Upload a PDF to the Question Bank and trigger background extraction."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return redirect(url_for('teacher_login'))
    all_boards = question_bank.get_curriculum_boards()
    error = None
    success = None
    if request.method == 'POST':
        board = request.form.get('board', '').strip()
        class_num = request.form.get('class', '').strip()
        subject = request.form.get('subject', '').strip()
        chapter = request.form.get('chapter', '').strip()
        qtype = request.form.get('question_type', 'MCQ').strip()
        pdf_file = request.files.get('pdf_file')
        if not all([board, class_num, subject, chapter, qtype, pdf_file and pdf_file.filename]):
            error = "All fields are required, including the PDF file."
        elif not pdf_file.filename.lower().endswith('.pdf'):
            error = "Only PDF files are accepted."
        else:
            # Save PDF
            safe_fname = secure_filename(pdf_file.filename)
            pdf_path = os.path.join(QB_UPLOAD_FOLDER, safe_fname)
            pdf_file.save(pdf_path)
            # Insert paper record
            conn = get_db()
            c = conn.cursor()
            uploader = session.get('teacher_id') or 'admin'
            uploader_type = 'admin' if is_admin else 'teacher'
            c.execute("""INSERT INTO question_bank_papers
                         (uploaded_by, uploader_type, original_filename, board, class, subject, chapter, question_type, status)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'processing')""",
                      (str(uploader), uploader_type, safe_fname, board, class_num, subject, chapter, qtype))
            paper_id = c.lastrowid
            conn.commit()
            conn.close()
            log_audit_event(uploader_type, str(uploader), 'QB_UPLOAD',
                            'question_bank_papers', str(paper_id))
            # Launch background extraction thread

            def _extract_job(pdf_path, board, class_num, subject, chapter, qtype, paper_id):
                try:
                    items = question_bank.extract_questions_from_pdf(
                        pdf_path=os.path.abspath(pdf_path),
                        board=board, class_num=class_num, subject=subject,
                        chapter=chapter, question_type=qtype, paper_id=paper_id
                    )
                    conn2 = get_db()
                    c2 = conn2.cursor()
                    for item in items:
                        c2.execute("""INSERT INTO question_bank_items
                                      (paper_id, board, class, subject, chapter, question_type,
                                       raw_question_text, raw_options, raw_answer, image_path,
                                       ai_generated, approved, source_page)
                                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)""",
                                   (paper_id, item['board'], item['class'], item['subject'],
                                    item['chapter'], item['question_type'],
                                    item['raw_question_text'], item['raw_options'],
                                    item['raw_answer'], item['image_path'],
                                    item['source_page']))
                    c2.execute("UPDATE question_bank_papers SET status='processed' WHERE id=?", (paper_id,))
                    conn2.commit()
                    conn2.close()
                    app.logger.info(f"[QB] Extracted {len(items)} questions for paper_id={paper_id}")
                except Exception as e:
                    app.logger.error(f"[QB] Extraction failed paper_id={paper_id}: {e}")
                    try:
                        conn3 = get_db()
                        c3 = conn3.cursor()
                        c3.execute("UPDATE question_bank_papers SET status='failed' WHERE id=?", (paper_id,))
                        conn3.commit()
                        conn3.close()
                    except Exception:
                        pass
            t = threading.Thread(target=_extract_job, daemon=True,
                                 args=(pdf_path, board, class_num, subject, chapter, qtype, paper_id))
            t.start()
            return redirect(url_for('question_bank_review', paper_id=paper_id))
    return render_template('question_bank_upload.html',
        all_boards=all_boards, error=error, success=success,
        is_admin=is_admin, is_teacher=is_teacher
    )



@app.route('/question-bank/review/<int:paper_id>')


def question_bank_review(paper_id):
    """Per-question review & tagging screen for a specific upload."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return redirect(url_for('teacher_login'))
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM question_bank_papers WHERE id=?", (paper_id,))
    paper_row = c.fetchone()
    if not paper_row:
        conn.close()
        return "Paper not found", 404
    paper = dict(paper_row)
    c.execute("SELECT * FROM question_bank_items WHERE paper_id=? ORDER BY source_page, id", (paper_id,))
    items = [dict(r) for r in c.fetchall()]
    conn.close()
    all_boards = question_bank.get_curriculum_boards()
    status = paper['status']
    return render_template('question_bank_review.html',
        paper=paper, items=items, status=status,
        all_boards=all_boards, is_admin=is_admin, is_teacher=is_teacher
    )



@app.route('/question-bank/review/<int:paper_id>/status')


def question_bank_review_status(paper_id):
    """AJAX polling — returns extraction status and question count."""
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify({'status': 'error'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT status FROM question_bank_papers WHERE id=?", (paper_id,))
    row = c.fetchone()
    c.execute("SELECT COUNT(*) as cnt FROM question_bank_items WHERE paper_id=?", (paper_id,))
    count_row = c.fetchone()
    conn.close()
    if not row:
        return jsonify({'status': 'not_found'})
    return jsonify({'status': row['status'], 'count': count_row['cnt']})



@app.route('/question-bank/review/save', methods=['POST'])


def question_bank_review_save():
    """Save per-question edits and bulk approve selected items."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    data = request.get_json(force=True) or {}
    paper_id = data.get('paper_id')
    edits = data.get('edits', [])   # list of {id, chapter, question_type, approved}
    approve_all = data.get('approve_all', False)
    approver = str(session.get('teacher_id') or 'admin')
    now = datetime.datetime.now().isoformat()
    conn = get_db()
    c = conn.cursor()
    if approve_all:
        c.execute("""UPDATE question_bank_items SET approved=1, approved_by=?, approved_at=?
                     WHERE paper_id=?""", (approver, now, paper_id))
    else:
        for edit in edits:
            item_id = edit.get('id')
            if not item_id:
                continue
            chapter = edit.get('chapter', '').strip()
            qtype = edit.get('question_type', 'MCQ').strip()
            approved = 1 if edit.get('approved') else 0
            approved_by = approver if approved else ''
            approved_at = now if approved else None
            c.execute("""UPDATE question_bank_items
                         SET chapter=?, question_type=?, approved=?, approved_by=?, approved_at=?
                         WHERE id=?""",
                      (chapter, qtype, approved, approved_by, approved_at, item_id))
    conn.commit()
    c.execute("SELECT COUNT(*) as cnt FROM question_bank_items WHERE paper_id=? AND approved=1", (paper_id,))
    approved_count = c.fetchone()['cnt']
    conn.close()
    log_audit_event('admin' if is_admin else 'teacher', approver,
                    'QB_APPROVE', 'question_bank_items', str(paper_id))
    return jsonify({'status': 'ok', 'approved_count': approved_count})



@app.route('/question-bank/item/delete', methods=['POST'])


def question_bank_item_delete():
    """Delete a single question bank item."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return jsonify({'status': 'error'}), 401
    data = request.get_json(force=True) or {}
    item_id = data.get('id')
    if not item_id:
        return jsonify({'status': 'error', 'message': 'No item id'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM question_bank_items WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok'})



@app.route('/question-bank/generate', methods=['GET', 'POST'])


def question_bank_generate():
    """AI generation of new questions using Question Bank items as reference context."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return redirect(url_for('teacher_login'))
    all_boards = question_bank.get_curriculum_boards()
    result_items = []
    error = None
    provider_used = None
    form_data = {}
    if request.method == 'POST':
        board = request.form.get('board', '').strip()
        class_num = request.form.get('class', '').strip()
        subject = request.form.get('subject', '').strip()
        chapter = request.form.get('chapter', '').strip()
        qtype = request.form.get('question_type', 'MCQ').strip()
        try:
            count = max(1, min(20, int(request.form.get('count', '5'))))
        except ValueError:
            count = 5
        form_data = {'board': board, 'class': class_num, 'subject': subject,
                     'chapter': chapter, 'question_type': qtype, 'count': count}
        # Fetch reference items from question_bank_items
        conn = get_db()
        c = conn.cursor()
        c.execute("""SELECT raw_question_text, raw_options FROM question_bank_items
                     WHERE approved=1 AND board=? AND class=? AND subject=?
                     AND chapter LIKE ? AND question_type=?
                     ORDER BY RANDOM() LIMIT 15""",
                  (board, class_num, subject, f'%{chapter}%', qtype))
        ref_items = [dict(r) for r in c.fetchall()]
        conn.close()
        # Build prompt and call AI
        prompt = question_bank.build_generation_prompt(
            ref_items, board, class_num, subject, chapter, qtype, count
        )
        res_dict, provider_used, err_msg = generate_ai_content(prompt, timeout=90)
        log_audit_event('admin' if is_admin else 'teacher',
                        str(session.get('teacher_id') or 'admin'),
                        f'QB_GENERATE via {provider_used or "none"}',
                        'question_bank_items', '')
        if not res_dict:
            error = err_msg or "AI generation failed. Please try again."
        else:
            raw_text = res_dict['candidates'][0]['content']['parts'][0]['text'].strip()
            result_items = question_bank.parse_ai_question_response(
                raw_text, qtype, board, class_num, subject, chapter
            )
            if not result_items:
                error = "AI returned a response but no valid questions could be parsed."
    return render_template('question_bank_generate.html',
        all_boards=all_boards, result_items=result_items,
        error=error, provider_used=provider_used, form_data=form_data,
        is_admin=is_admin, is_teacher=is_teacher
    )



@app.route('/question-bank/generate/save', methods=['POST'])


def question_bank_generate_save():
    """Save selected AI-generated questions into question_bank_items (pending review)."""
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return jsonify({'status': 'error'}), 401
    data = request.get_json(force=True) or {}
    questions = data.get('questions', [])
    if not questions:
        return jsonify({'status': 'error', 'message': 'No questions provided'}), 400
    conn = get_db()
    c = conn.cursor()
    saved = 0
    for q in questions:
        q_text = q.get('raw_question_text', '').strip()
        if not q_text:
            continue
        c.execute("""INSERT INTO question_bank_items
                     (paper_id, board, class, subject, chapter, question_type,
                      raw_question_text, raw_options, raw_answer, image_path, diagram_json,
                      ai_generated, approved, source_page)
                     VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 1, 0, 0)""",
                  (q.get('board', ''), q.get('class', ''), q.get('subject', ''),
                   q.get('chapter', ''), q.get('question_type', 'MCQ'),
                   q_text, q.get('raw_options', '[]'), q.get('raw_answer', ''),
                   _serialize_diagram_json(q.get('diagram') or q.get('diagram_json'))))
        saved += 1
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'saved': saved,
                    'message': f'{saved} question(s) saved to Question Bank (pending review)'})



@app.route('/question-bank/export/word', methods=['POST'])


def question_bank_export_word():
    """
    Export selected approved Question Bank items as a Word document
    with native OMML equations (not plain text or images).
    """
    is_admin = session.get('admin_logged_in')
    is_teacher = session.get('teacher_logged_in')
    if not (is_admin or is_teacher):
        return jsonify({'status': 'error'}), 401
    data = request.get_json(force=True) or {}
    item_ids = data.get('item_ids', [])
    title = data.get('title', 'Question Bank Export')
    if not item_ids:
        return jsonify({'status': 'error', 'message': 'No items selected'}), 400
    conn = get_db()
    c = conn.cursor()
    placeholders = ','.join(['?'] * len(item_ids))
    c.execute(f"SELECT * FROM question_bank_items WHERE id IN ({placeholders}) AND approved=1 ORDER BY chapter, question_type, id",
              item_ids)
    items = [dict(r) for r in c.fetchall()]
    conn.close()
    if not items:
        return jsonify({'status': 'error', 'message': 'No approved items found for given IDs'}), 404
    try:
        import docx as _docx
        from docx.shared import Pt, RGBColor, Inches, Mm
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.enum.table import WD_TABLE_ALIGNMENT
    except ImportError:
        return jsonify({'status': 'error', 'message': 'python-docx not installed'}), 500
    doc = _docx.Document()
    # A4 setup
    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(18)
        sec.bottom_margin = Mm(18)
        sec.left_margin = Mm(20)
        sec.right_margin = Mm(20)
    # Title
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_title = p_title.add_run(title)
    r_title.bold = True
    r_title.font.size = Pt(16)
    r_title.font.color.rgb = RGBColor(26, 35, 126)
    school = get_setting('school_name', 'RRB Group of Schools')
    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_sub = p_sub.add_run(f"{school}  |  Question Bank Export")
    r_sub.font.size = Pt(10)
    r_sub.font.color.rgb = RGBColor(100, 116, 139)
    doc.add_paragraph()  # spacer
    # Group by chapter
    chapters_seen = {}
    for item in items:
        ch = item['chapter']
        if ch not in chapters_seen:
            chapters_seen[ch] = []
        chapters_seen[ch].append(item)
    q_global = 1
    for chapter_name, ch_items in chapters_seen.items():
        # Chapter header
        p_ch = doc.add_paragraph()
        p_ch.paragraph_format.space_before = Pt(14)
        p_ch.paragraph_format.keep_with_next = True
        r_ch = p_ch.add_run(f"Chapter: {chapter_name}")
        r_ch.bold = True
        r_ch.font.size = Pt(12)
        r_ch.font.color.rgb = RGBColor(26, 35, 126)
        for item in ch_items:
            q_text = item.get('raw_question_text', '')
            q_type = item.get('question_type', 'MCQ')
            # Question paragraph with math-aware runs
            p_q = doc.add_paragraph()
            p_q.paragraph_format.space_before = Pt(8)
            p_q.paragraph_format.space_after = Pt(2)
            # Question prefix run
            r_prefix = p_q.add_run(f"Q{q_global}. [{q_type}]  ")
            r_prefix.bold = True
            r_prefix.font.size = Pt(11)
            # Add question text with OMML math support
            question_bank.add_math_aware_runs(p_q, q_text, base_font_size=11)
            # Diagram or Image (if any) directly below question and BEFORE options
            diag_spec = item.get('diagram_json') or item.get('diagram')
            if diag_spec:
                from docx_diagrams import add_diagram_below
                add_diagram_below(doc, p_q, diag_spec, context_info=f"QB#{item.get('id', q_global)}")
            else:
                img_path = item.get('image_path', '')
                if img_path:
                    abs_img = os.path.join(os.path.dirname(os.path.abspath(__file__)), img_path)
                    if os.path.exists(abs_img) and os.path.getsize(abs_img) > 0:
                        try:
                            p_img = doc.add_paragraph()
                            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            doc.add_picture(abs_img, width=Inches(3.0))
                        except Exception:
                            pass
            # MCQ options with math support
            raw_opts = item.get('raw_options', '[]')
            try:
                opts = json.loads(raw_opts) if raw_opts else []
            except Exception:
                opts = []
            for opt in opts:
                p_opt = doc.add_paragraph()
                p_opt.paragraph_format.left_indent = Mm(10)
                p_opt.paragraph_format.space_before = Pt(1)
                p_opt.paragraph_format.space_after = Pt(1)
                question_bank.add_math_aware_runs(p_opt, str(opt), base_font_size=10)
            q_global += 1
    # Footer
    p_foot = doc.add_paragraph()
    p_foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_foot.paragraph_format.space_before = Pt(24)
    r_foot = p_foot.add_run(f"*** End of Question Bank Export ***\nGenerated by RRB CBT School System | {datetime.datetime.now().strftime('%d/%m/%Y')}")
    r_foot.italic = True
    r_foot.font.size = Pt(8.5)
    r_foot.font.color.rgb = RGBColor(150, 150, 150)
    # Save
    fname = f"QB_Export_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.docx"
    out_path = os.path.join(EXPORT_FOLDER, fname)
    doc.save(out_path)
    return send_file(out_path, as_attachment=True, download_name=fname,
                     mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')



@app.route('/question-bank/papers')


@admin_required


def question_bank_papers_list():
    """Admin view of all uploaded Question Bank papers."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM question_bank_papers ORDER BY upload_date DESC")
    papers = c.fetchall()
    conn.close()
    return render_template('question_bank.html', view='papers', papers=papers,
                           is_admin=True, is_teacher=False,
                           all_boards=question_bank.get_curriculum_boards())



@app.route('/question-bank/papers/<int:paper_id>/delete', methods=['POST'])


@admin_required


def question_bank_paper_delete(paper_id):
    """Admin: delete a paper and all its extracted questions."""
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM question_bank_items WHERE paper_id=?", (paper_id,))
    c.execute("DELETE FROM question_bank_papers WHERE id=?", (paper_id,))
    conn.commit()
    conn.close()
    log_audit_event('admin', 'admin', 'QB_DELETE_PAPER', 'question_bank_papers', str(paper_id))
    return jsonify({'status': 'ok'})



@app.route('/api/qb/topics')


def qb_api_topics():
    """Return topic suggestions for board+class+subject+chapter."""
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify([])
    board = request.args.get('board', 'CBSE')
    class_num = request.args.get('class', '10')
    subject = request.args.get('subject', '')
    chapter = request.args.get('chapter', '')
    topics = []
    try:
        import curriculum_data
        chs = curriculum_data.get_chapters_and_topics(class_num, subject, board)
        for ch in (chs or []):
            if isinstance(ch, dict):
                ch_name = ch.get('chapter', '')
                if chapter and chapter.lower() in ch_name.lower():
                    topics = list(ch.get('topics', []))
                    break
                elif not chapter:
                    topics.extend(ch.get('topics', []))
    except Exception:
        pass
    try:
        conn = get_db()
        c = conn.cursor()
        q = ("SELECT DISTINCT topic FROM question_bank_items "
             "WHERE topic IS NOT NULL AND TRIM(topic)!='' AND class=? AND LOWER(subject)=LOWER(?)")
        params = [str(class_num), subject]
        if chapter:
            q += " AND chapter LIKE ?"
            params.append(f'%{chapter}%')
        c.execute(q, params)
        for r in c.fetchall():
            t = (r['topic'] or '').strip()
            if t and t not in topics:
                topics.append(t)
        conn.close()
    except Exception:
        pass
    return jsonify(topics)



@app.route('/api/qb/questions')


def qb_api_questions():
    """Return questions filtered by hierarchy (for question bank picker UI)."""
    if not (session.get('admin_logged_in') or session.get('teacher_logged_in')):
        return jsonify([])
    board = request.args.get('board', '')
    class_num = request.args.get('class', '')
    subject = request.args.get('subject', '')
    chapter = request.args.get('chapter', '')
    topic = request.args.get('topic', '')
    qtype = request.args.get('type', '')
    where = ['approved=1']
    params = []
    if board:
        where.append('board=?'); params.append(board)
    if class_num:
        where.append('class=?'); params.append(class_num)
    if subject:
        where.append('LOWER(subject)=LOWER(?)'); params.append(subject)
    if chapter:
        where.append('chapter LIKE ?'); params.append(f'%{chapter}%')
    if topic:
        where.append('(topic LIKE ? OR chapter LIKE ?)'); params.extend([f'%{topic}%', f'%{topic}%'])
    if qtype:
        where.append('question_type=?'); params.append(qtype)
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute(
            "SELECT id,board,class,subject,chapter,question_type,"
            "raw_question_text,raw_options,raw_answer,ai_generated "
            "FROM question_bank_items WHERE " + ' AND '.join(where) +
            " ORDER BY chapter,id LIMIT 300",
            params
        )
        rows = [dict(r) for r in c.fetchall()]
        conn.close()
        return jsonify(rows)
    except Exception:
        return jsonify([])



@app.route('/api/download_question_template', methods=['GET', 'POST'])


def api_download_question_template():
    """
    Downloads an Excel question template (.xlsx) customized to the toggled question types.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    mcq = request.args.get('mcq', '1') in ('1', 'true', 'True')
    true_false = request.args.get('true_false', '0') in ('1', 'true', 'True')
    fill_blank = request.args.get('fill_blank', '0') in ('1', 'true', 'True')
    one_word = request.args.get('one_word', '0') in ('1', 'true', 'True')
    enabled_types = {
        'mcq': mcq,
        'true_false': true_false,
        'fill_blank': fill_blank,
        'one_word': one_word
    }
    # If all off, default to all enabled
    if not any(enabled_types.values()):
        enabled_types = {'mcq': True, 'true_false': True, 'fill_blank': True, 'one_word': True}
    bio = excel_question_manager.generate_question_template(enabled_types)
    return send_file(
        bio,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name='Question_Upload_Template.xlsx'
    )



@app.route('/api/upload_questions_xlsx', methods=['POST'])


def api_upload_questions_xlsx():
    """
    Parses an uploaded questions Excel (.xlsx) file, validates row-by-row,
    and returns valid + flagged rows for interactive teacher review.
    Does NOT save directly - preview and review first!
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    file = request.files.get('file') or request.files.get('excel_file')
    if not file or not file.filename:
        return jsonify({'status': 'error', 'message': 'No Excel file uploaded.'}), 400
    if not file.filename.lower().endswith(('.xlsx', '.xlsm')):
        return jsonify({'status': 'error', 'message': 'Only .xlsx Excel files are supported.'}), 400
    try:
        result = excel_question_manager.parse_and_validate_questions_xlsx(file.stream)
        return jsonify({
            'status': 'success',
            'summary': result['summary'],
            'valid_rows': result['valid_rows'],
            'flagged_rows': result['flagged_rows']
        })
    except Exception as e:
        app.logger.error(f"Error parsing questions Excel: {e}")
        return jsonify({'status': 'error', 'message': f'Failed to process Excel file: {str(e)}'}), 500



@app.route('/api/suggest_alternates_ai', methods=['POST'])


def api_suggest_alternates_ai():
    """
    Uses the configured AI engine to suggest 3-6 accurate alternative acceptable answers
    for a question and its primary answer during Excel upload or review.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    data = request.get_json() or {}
    question = (data.get('question') or '').strip()
    primary_answer = (data.get('answer') or '').strip()
    q_type = data.get('question_type', 'one_word')
    if not question or not primary_answer:
        return jsonify({'status': 'error', 'message': 'Question and primary answer are required.'}), 400
    prompt = f"""You are an expert exam question grader and curriculum validator.
Question: "{question}"
Primary Answer: "{primary_answer}"
Question Type: {q_type}

Suggest all other 100% correct alternative acceptable answers, synonyms, abbreviations, acronyms, standard aliases, singular/plural, with and without articles, or common alternate spellings for this exact question.

CRITICAL RULES:
1. ONLY return answers that are completely and indisputably correct for this question. A plausible but incorrect answer is strictly forbidden.
2. Return ONLY a valid JSON array of strings, e.g. ["alternate 1", "alternate 2"].
3. Do not include markdown code fences or explanations. Return ONLY the JSON array starting with [ and ending with ]."""
    try:
        result, provider, err = generate_ai_content(prompt, timeout=30)
        if not result:
            return jsonify({'status': 'error', 'message': err or 'AI did not return suggestions.'}), 500
        raw_text = result['candidates'][0]['content']['parts'][0]['text'].strip()
        parsed = safe_json_loads(raw_text)
        if isinstance(parsed, list):
            # Clean and filter duplicates
            cleaned = []
            seen = {normalize_answer(primary_answer)}
            for item in parsed:
                s = str(item).strip()
                norm = normalize_answer(s)
                if norm and norm not in seen:
                    seen.add(norm)
                    cleaned.append(s)
            return jsonify({'status': 'success', 'suggestions': cleaned})
        else:
            return jsonify({'status': 'success', 'suggestions': []})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/save_reviewed_questions', methods=['POST'])


def api_save_reviewed_questions():
    """
    Saves validated and reviewed questions from Excel upload into questions & question_answers tables.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    data = request.get_json() or {}
    questions = data.get('questions') or []
    class_ = (data.get('class') or '').strip()
    section = (data.get('section') or '').strip()
    subject = (data.get('subject') or '').strip()
    chapter = (data.get('chapter') or '').strip()
    test_no = (data.get('test_no') or '').strip()
    board = (data.get('board') or 'CBSE').strip()
    output_mode = data.get('output_mode', 'cbt')
    if not questions:
        return jsonify({'status': 'error', 'message': 'No questions to save.'}), 400
    if not class_ or not subject:
        return jsonify({'status': 'error', 'message': 'Class and Subject are required.'}), 400
    conn = get_db()
    c = conn.cursor()
    is_avail, conflict = validate_test_number_availability(test_no, class_, subject, board=board, section=section, db_conn=conn)
    if not is_avail:
        conn.close()
        return jsonify({
            'status': 'error',
            'code': 'DUPLICATE_TEST_NO',
            'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}.",
            'conflict': conflict
        }), 409
    try:
        inserted_count = 0
        for q in questions:
            qid = save_question_with_answers(
                c, q, class_, section, subject, chapter or test_no, test_no, board=board, approved=1
            )
            inserted_count += 1
        uploader_type = 'admin' if session.get('admin_logged_in') else 'teacher'
        uploader_id = 'admin' if uploader_type == 'admin' else str(session.get('teacher_id') or '0')
        teacher_name = session.get('teacher_name') or uploader_type.capitalize()
        t_id = session.get('teacher_id')
        # Insert test generation & paper history
        c.execute("""INSERT INTO test_generation_history
                     (teacher_id, class, section, subject, chapter, test_no, output_mode,
                      total_questions, mcq_count, assertion_count, very_short_count,
                      short_count, long_count, case_study_count, remark, board)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (uploader_id, class_, section, subject, chapter or test_no, test_no, output_mode,
                   inserted_count, inserted_count, 0, 0, 0, 0, 0, 'Excel Upload (Multi-Type)', board))
        c.execute("""INSERT INTO mcq_test_history (teacher_id, teacher_name, class, section, subject, test_no, question_count)
                     VALUES (?,?,?,?,?,?,?)""",
                  (t_id or 0, teacher_name, class_, section, subject, test_no, inserted_count))
        if output_mode in ('cbt', 'both'):
            c_no = canonical_test_no(test_no)
            c.execute("""INSERT INTO test_papers
                         (filename, class, section, subject, test_no, canonical_test_no, chapter,
                          uploaded_by, uploader_type, requested_by_id, requested_by_name,
                          question_count, is_active, status, board)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?)""",
                      (f"{class_}{section}_{subject}_{test_no}", class_, section, subject, test_no,
                       c_no, chapter or test_no, uploader_id, uploader_type, str(t_id or '0'),
                       teacher_name, inserted_count, board))
        conn.commit()
        conn.close()
        return jsonify({
            'status': 'success',
            'message': f'{inserted_count} questions saved successfully!',
            'test_no': test_no
        })
    except Exception as e:
        conn.rollback()
        conn.close()
        app.logger.error(f"Error saving reviewed questions: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/accept_alternate_answer', methods=['POST'])


def api_accept_alternate_answer():
    """
    Accepts a student's answer as an alternate acceptable answer for a question,
    and automatically re-evaluates all student responses for that test!
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    data = request.get_json() or {}
    question_id = data.get('question_id')
    blank_index = int(data.get('blank_index', 0))
    alternate_text = (data.get('alternate_text') or '').strip()
    test_no = (data.get('test_no') or '').strip()
    if not question_id or not alternate_text:
        return jsonify({'status': 'error', 'message': 'Question ID and alternate text required.'}), 400
    conn = get_db()
    c = conn.cursor()
    # 1. Insert new alternate answer
    norm = normalize_answer(alternate_text)
    c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                 VALUES (?, ?, ?, ?, 0)""",
              (question_id, blank_index, alternate_text, norm))
    conn.commit()
    # 2. Re-evaluate all students who took this test
    # Find all students who answered this test_no
    c.execute("SELECT DISTINCT s.student_id, s.name, s.class, s.section, s.subject, s.test_no FROM students s WHERE s.test_no=?", (test_no,))
    students = [dict(r) for r in c.fetchall()]
    c.execute("SELECT negative_marking, negative_value FROM exam_control WHERE id=1")
    ec = c.fetchone()
    neg_enabled = bool(ec['negative_marking']) if ec else False
    neg_value = float(ec['negative_value']) if ec else 0.33
    updated_count = 0
    for st in students:
        st_id = st['student_id']
        c.execute("""SELECT q.id, q.question_type, q.correct_answer, q.option_a, q.option_b, q.option_c, q.option_d, r.selected_option
                     FROM shuffled_questions sq
                     JOIN questions q ON q.id = sq.question_id
                     LEFT JOIN responses r ON q.id = r.question_id AND r.student_id = ?
                     WHERE sq.student_id = ?""",
                  (st_id, st_id))
        rows = c.fetchall()
        if not rows:
            continue
        raw_score = 0.0
        total_q = len(rows)
        for r in rows:
            is_att, is_cor, marks_awarded, cor_display, det = score_student_question(
                r, r['selected_option'], conn, pos_m=1.0, neg_m=neg_value, neg_enabled=neg_enabled
            )
            raw_score += marks_awarded
        new_score = max(0.0, raw_score)
        new_pct = round((new_score / total_q * 100), 2) if total_q > 0 else 0.0
        c.execute("""UPDATE results
                     SET score=?, percentage=?
                     WHERE student_id=? AND (chapter=? OR test_no=? OR chapter IS NULL)""",
                  (round(new_score, 2), new_pct, st_id, test_no, test_no))
        updated_count += 1
    conn.commit()
    conn.close()
    return jsonify({
        'status': 'success',
        'message': f'Accepted "{alternate_text}" as valid alternate answer! Re-evaluated {updated_count} student attempts.'
    })



@app.route('/api/question/<int:qid>/approve', methods=['POST'])


def api_approve_question(qid):
    """
    Teacher/Admin approval for an AI-generated question.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE questions SET approved=1 WHERE id=?", (qid,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Question approved!'})



@app.route('/api/question/<int:qid>/explanation', methods=['GET', 'POST'])


def api_get_question_explanation(qid):
    """
    On-demand single question explanation endpoint.
    Checks DB cache first; generates and persists via AI if missing.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, question, option_a, option_b, option_c, option_d, correct_answer, question_type, explanation FROM questions WHERE id=?", (qid,))
    row = c.fetchone()
    if not row:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Question not found'}), 404
    existing_exp = (row['explanation'] or '').strip()
    if existing_exp and existing_exp.lower() != 'explanation not available':
        conn.close()
        return jsonify({'status': 'success', 'explanation': existing_exp, 'source': 'database'})
    q_dict = dict(row)
    exp = generate_and_store_question_explanation(q_dict, conn)
    conn.close()
    return jsonify({
        'status': 'success',
        'explanation': exp if exp else 'Explanation not available',
        'source': 'ai_generated' if exp else 'none'
    })

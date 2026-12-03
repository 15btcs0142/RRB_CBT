"""Auto-modularized from app.py -> modules/coding_exams.py"""

import re
import uuid
from coding_runner import evaluate_submission, run_code
from flask import flash, jsonify, redirect, render_template, request, session, url_for
from test_register_manager import canonical_test_no, validate_test_number_availability
from core.ai_providers import generate_ai_content
from core.auth import student_required
from core.database import get_active_session_for_student, get_db, get_setting
from core.extensions import app
from core.utils import _save_or_update_result, safe_json_loads


@app.route('/api/test_coding_runner', methods=['POST'])


def api_test_coding_runner():
    """
    Test endpoint for executing and evaluating student code snippets.
    Supports Python, Java, C, and C++.
    """
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in') and not session.get('student_id'):
        return jsonify({'status': 'error', 'message': 'Authentication required'}), 401
    data = request.get_json(silent=True) or request.form
    code = data.get('code', '')
    language = data.get('language', 'python')
    stdin_input = data.get('stdin_input', '')
    timeout_seconds = int(data.get('timeout_seconds', 5))
    test_cases = data.get('test_cases', [])
    if not code:
        return jsonify({'status': 'error', 'message': 'Code snippet is required'}), 400
    if test_cases and isinstance(test_cases, list):
        eval_result = evaluate_submission(code, language, test_cases, timeout_seconds=timeout_seconds)
        return jsonify(eval_result)
    else:
        run_result = run_code(code, language, stdin_input, timeout_seconds=timeout_seconds)
        return jsonify(run_result)



@app.route('/api/generate_coding_questions', methods=['POST'])


def api_generate_coding_questions():
    """Generate programming coding questions & test cases via Gemini AI and save as unapproved drafts."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    conn = None
    try:
        board = request.form.get('board', 'CBSE').strip() or 'CBSE'
        class_ = request.form.get('class', '').strip()
        section = request.form.get('section', '').strip()
        subject = request.form.get('subject', '').strip()
        topic = request.form.get('chapter', '').strip() or request.form.get('topic', '').strip() or 'Programming Fundamentals'
        test_no = request.form.get('test_no', '').strip() or f"CODING_{uuid.uuid4().hex[:6].upper()}"
        is_avail, conflict = validate_test_number_availability(test_no, class_, subject, board=board, section=section)
        if not is_avail:
            return jsonify({
                'status': 'error',
                'code': 'DUPLICATE_TEST_NO',
                'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}.",
                'conflict': conflict
            }), 409
        try:
            coding_count = int(request.form.get('coding_count', 5) or 5)
        except Exception:
            coding_count = 5
        try:
            coding_marks = float(request.form.get('coding_marks', 10) or 10)
        except Exception:
            coding_marks = 10.0
        coding_difficulty = request.form.get('coding_difficulty', 'medium').strip()
        allowed_langs_list = request.form.getlist('allowed_languages')
        if not allowed_langs_list:
            allowed_langs_list = ['python', 'java', 'c', 'cpp']
        allowed_langs = ','.join(allowed_langs_list)
        prompt = f"""You are an expert Computer Science teacher and coding problem author for {board} Class {class_} ({subject}).
Generate EXACTLY {coding_count} practical programming/coding problems for Topic/Syllabus: "{topic}".
Difficulty Level: {coding_difficulty.upper()}.
Target Languages: {allowed_langs}.

Return ONLY a valid JSON array of {coding_count} problem objects. DO NOT include markdown backticks around JSON if possible, or format strictly as ```json ... ```.

Each object MUST have the following structure:
[
  {{
    "title": "Short descriptive title of problem",
    "problem_statement": "Clear detailed statement of the problem, background scenario, and requirement.",
    "input_format": "Description of input format expected from stdin",
    "output_format": "Description of output format expected on stdout",
    "constraints": "Space/Time and Input bounds constraints e.g. 1 <= N <= 1000",
    "sample_input": "First sample input string",
    "sample_output": "First sample output string",
    "test_cases": [
      {{"input": "Sample input 1", "expected_output": "Expected output 1", "is_hidden": 0, "marks_weight": 1.0}},
      {{"input": "Sample input 2", "expected_output": "Expected output 2", "is_hidden": 0, "marks_weight": 1.0}},
      {{"input": "Hidden test input 1", "expected_output": "Hidden expected output 1", "is_hidden": 1, "marks_weight": 1.0}},
      {{"input": "Hidden test input 2", "expected_output": "Hidden expected output 2", "is_hidden": 1, "marks_weight": 1.0}}
    ]
  }}
]
"""
        res_dict, provider_used, err = generate_ai_content(prompt, timeout=90)
        if not res_dict:
            return jsonify({'status': 'error', 'message': f'AI Generation Error: {err or "No response from AI generator"}'}), 500
        raw_res = ""
        try:
            raw_res = res_dict['candidates'][0]['content']['parts'][0]['text'].strip()
        except Exception:
            raw_res = str(res_dict)
        parsed = safe_json_loads(raw_res)
        if isinstance(parsed, dict):
            for k in ['coding_questions', 'questions', 'problems', 'data', 'items']:
                if isinstance(parsed.get(k), list):
                    parsed = parsed[k]
                    break
            if isinstance(parsed, dict):
                parsed = [parsed]
        if not parsed or not isinstance(parsed, list):
            raw_problems = re.findall(r'\{\s*"title"\s*:\s*"(.*?)"\s*,\s*"problem_statement"\s*:\s*"(.*?)"', raw_res, re.DOTALL)
            if raw_problems:
                parsed = []
                for t_match, p_match in raw_problems:
                    parsed.append({
                        "title": t_match.strip(),
                        "problem_statement": p_match.strip(),
                        "sample_input": "",
                        "sample_output": "",
                        "test_cases": []
                    })
        if not parsed or not isinstance(parsed, list):
            return jsonify({'status': 'error', 'message': 'Failed to parse AI response into structured coding problems. Please try again.'}), 500
        uploader_type = 'admin' if session.get('admin_logged_in') else 'teacher'
        uploaded_by = 'admin' if uploader_type == 'admin' else str(session.get('teacher_id') or 'teacher')
        conn = get_db()
        c = conn.cursor()
        inserted_ids = []
        for q in parsed:
            if not isinstance(q, dict) or not q.get('problem_statement'):
                continue
            title = q.get('title', 'Coding Challenge').strip()
            statement = q.get('problem_statement', '').strip()
            inp_fmt = q.get('input_format', '').strip()
            out_fmt = q.get('output_format', '').strip()
            constraints = q.get('constraints', '').strip()
            sample_in = q.get('sample_input', '').strip()
            sample_out = q.get('sample_output', '').strip()
            c.execute("""INSERT INTO coding_questions
                         (test_no, class, section, subject, title, problem_statement,
                          allowed_languages, sample_input, sample_output, total_marks,
                          created_by, topic, difficulty, input_format, output_format,
                          constraints, ai_generated, approved)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0)""",
                      (test_no, class_, section, subject, title, statement,
                       allowed_langs, sample_in, sample_out, coding_marks,
                       uploaded_by, topic, coding_difficulty, inp_fmt, out_fmt, constraints))
            qid = c.lastrowid
            inserted_ids.append(qid)
            # Insert draft test cases
            tc_list = q.get('test_cases', [])
            if not tc_list and (sample_in or sample_out):
                tc_list = [{'input': sample_in, 'expected_output': sample_out, 'is_hidden': 0, 'marks_weight': 1.0}]
            for tc in tc_list:
                c.execute("""INSERT INTO coding_test_cases
                             (question_id, input, expected_output, is_hidden, marks_weight)
                             VALUES (?,?,?,?,?)""",
                          (qid, tc.get('input', ''), tc.get('expected_output', ''),
                           1 if tc.get('is_hidden') else 0, float(tc.get('marks_weight', 1.0))))
        # Register entry in test_papers repository
        c_no = canonical_test_no(test_no)
        c.execute("""INSERT INTO test_papers
                     (filename, class, section, subject, test_no, canonical_test_no, chapter,
                      uploaded_by, uploader_type, is_active, status, question_count, paper_type)
                     VALUES (?,?,?,?,?,?,?,?,?,0,'active',?,'Coding Test')""",
                  (f"{class_}{section}_{subject}_{test_no}_Coding", class_, section, subject, test_no,
                   c_no, topic, uploaded_by, uploader_type, len(inserted_ids)))
        conn.commit()
    except Exception as e:
        if conn:
            try:
                conn.rollback()
                conn.close()
            except Exception:
                pass
        return jsonify({'status': 'error', 'message': f'Server error saving coding questions: {str(e)}'}), 500
    conn.close()
    return jsonify({
        'status': 'success',
        'test_no': test_no,
        'count': len(inserted_ids),
        'redirect_url': f'/teacher/coding_review?test_no={test_no}',
        'message': f'Successfully generated {len(inserted_ids)} AI coding questions draft for Test {test_no}! Redirecting to Teacher Review screen...'
    })



@app.route('/teacher/coding_review')


def teacher_coding_review():
    """Teacher/Admin review, edit, and approval dashboard for draft coding questions."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return redirect(url_for('teacher_login'))
    test_no = request.args.get('test_no', '').strip()
    conn = get_db()
    c = conn.cursor()
    if test_no:
        c.execute("SELECT * FROM coding_questions WHERE test_no=? ORDER BY id ASC", (test_no,))
    else:
        c.execute("SELECT * FROM coding_questions WHERE approved=0 ORDER BY created_at DESC, id ASC")
    q_rows = [dict(r) for r in c.fetchall()]
    for q in q_rows:
        c.execute("SELECT * FROM coding_test_cases WHERE question_id=? ORDER BY id ASC", (q['id'],))
        q['test_cases'] = [dict(tc) for tc in c.fetchall()]
    conn.close()
    return render_template('coding_review.html', questions=q_rows, test_no=test_no, is_admin=bool(session.get('admin_logged_in')))



@app.route('/api/coding_questions/<int:qid>/update', methods=['POST'])


def api_update_coding_question(qid):
    """Update a draft coding question and its test cases."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    data = request.get_json(silent=True) or request.form
    title = data.get('title', '').strip()
    topic = data.get('topic', '').strip()
    difficulty = data.get('difficulty', 'medium').strip()
    statement = data.get('problem_statement', '').strip()
    inp_fmt = data.get('input_format', '').strip()
    out_fmt = data.get('output_format', '').strip()
    constraints = data.get('constraints', '').strip()
    sample_in = data.get('sample_input', '').strip()
    sample_out = data.get('sample_output', '').strip()
    total_marks = float(data.get('total_marks', 10))
    test_cases = data.get('test_cases', [])
    conn = get_db()
    c = conn.cursor()
    c.execute("""UPDATE coding_questions SET
                 title=?, topic=?, difficulty=?, problem_statement=?,
                 input_format=?, output_format=?, constraints=?,
                 sample_input=?, sample_output=?, total_marks=?
                 WHERE id=?""",
              (title, topic, difficulty, statement, inp_fmt, out_fmt, constraints, sample_in, sample_out, total_marks, qid))
    if test_cases and isinstance(test_cases, list):
        c.execute("DELETE FROM coding_test_cases WHERE question_id=?", (qid,))
        for tc in test_cases:
            c.execute("""INSERT INTO coding_test_cases
                         (question_id, input, expected_output, is_hidden, marks_weight)
                         VALUES (?,?,?,?,?)""",
                      (qid, tc.get('input', ''), tc.get('expected_output', ''),
                       1 if tc.get('is_hidden') else 0, float(tc.get('marks_weight', 1.0))))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Coding question updated successfully.'})



@app.route('/api/coding_questions/<int:qid>/approve', methods=['POST'])


def api_approve_coding_question(qid):
    """Approve a draft coding question, setting approved = 1 and marking test paper active."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE coding_questions SET approved=1 WHERE id=?", (qid,))
    c.execute("SELECT test_no FROM coding_questions WHERE id=?", (qid,))
    row = c.fetchone()
    if row and row['test_no']:
        c.execute("UPDATE test_papers SET is_active=1 WHERE test_no=?", (row['test_no'],))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': f'Coding Question #{qid} approved!'})



@app.route('/api/coding_questions/approve_all', methods=['POST'])


def api_approve_all_coding_questions():
    """Approve all draft coding questions for a specific test number or subject and activate paper."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    data = request.get_json(silent=True) or request.form
    test_no = data.get('test_no', '').strip()
    conn = get_db()
    c = conn.cursor()
    if test_no:
        c.execute("UPDATE coding_questions SET approved=1 WHERE test_no=?", (test_no,))
        c.execute("UPDATE test_papers SET is_active=1 WHERE test_no=?", (test_no,))
    else:
        c.execute("UPDATE coding_questions SET approved=1 WHERE approved=0")
        c.execute("UPDATE test_papers SET is_active=1 WHERE paper_type='Coding Test'")
    count = c.rowcount
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': f'Approved {count} coding questions and published test paper!'})



@app.route('/api/coding_questions/<int:qid>/delete', methods=['DELETE', 'POST'])


def api_delete_coding_question(qid):
    """Delete a coding question and its test cases."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized'}), 403
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM coding_questions WHERE id=?", (qid,))
    c.execute("DELETE FROM coding_test_cases WHERE question_id=?", (qid,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Coding question deleted.'})



@app.route('/coding_exam_list')


@student_required


def coding_exam_list():
    """
    Render student question list view for a Coding Test session.
    """
    if not session.get('guidelines_accepted'):
        return redirect(url_for('guidelines'))
    student_id = session.get('student_id')
    conn = get_db()
    c = conn.cursor()
    active_sess = get_active_session_for_student(student_id=student_id, conn=conn)
    is_active = (active_sess is not None and active_sess.get('status') in ('running', 'paused'))
    if not is_active:
        c.execute("SELECT is_active FROM exam_control WHERE id=1")
        row = c.fetchone()
        if not row or not row['is_active']:
            conn.close()
            return redirect(url_for('waiting'))
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return redirect(url_for('index'))
    if student['status'] == 'Submitted':
        conn.close()
        return redirect(url_for('submitted'))
    if student['status'] == 'Not Started':
        c.execute("UPDATE students SET status='In Progress', exam_started_at=CURRENT_TIMESTAMP WHERE student_id=?", (student_id,))
        conn.commit()
    # Fetch ordered questions for student
    c.execute("""SELECT cq.*, sq.shuffled_index 
                 FROM shuffled_questions sq
                 JOIN coding_questions cq ON sq.question_id = cq.id
                 WHERE sq.student_id = ? AND cq.approved = 1
                 ORDER BY sq.shuffled_index""", (student_id,))
    questions = [dict(r) for r in c.fetchall()]
    if not questions:
        clean_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        c.execute("""SELECT * FROM coding_questions 
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND test_no=? AND approved=1
                     ORDER BY id""",
                  (student['class'], f"%{clean_cls}%", student['subject'], student['test_no']))
        questions = [dict(r) for r in c.fetchall()]
    # Submission status mapping if table exists
    submissions_by_qid = {}
    try:
        c.execute("SELECT question_id, score, status FROM coding_submissions WHERE student_id=?", (student_id,))
        submissions_by_qid = {r['question_id']: dict(r) for r in c.fetchall()}
    except Exception:
        pass
    for q in questions:
        q['submission'] = submissions_by_qid.get(q['id'])
    conn.close()
    return render_template('coding_exam_list.html',
                           student=dict(student),
                           questions=questions,
                           active_sess=active_sess,
                           school_name=get_setting('school_name', 'RRB Group of Schools'),
                           logo_path=get_setting('logo_path', ''))



@app.route('/coding_editor/<int:question_id>')


@student_required


def coding_editor(question_id):
    """
    Render student split-screen Monaco code editor view for Phase 4.
    """
    if not session.get('guidelines_accepted'):
        return redirect(url_for('guidelines'))
    student_id = session.get('student_id')
    conn = get_db()
    c = conn.cursor()
    active_sess = get_active_session_for_student(student_id=student_id, conn=conn)
    is_active = (active_sess is not None and active_sess.get('status') in ('running', 'paused'))
    if not is_active:
        c.execute("SELECT is_active FROM exam_control WHERE id=1")
        row = c.fetchone()
        if not row or not row['is_active']:
            conn.close()
            return redirect(url_for('waiting'))
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student or student['status'] == 'Submitted':
        conn.close()
        return redirect(url_for('submitted'))
    c.execute("SELECT * FROM coding_questions WHERE id=? AND approved=1", (question_id,))
    question = c.fetchone()
    if not question:
        conn.close()
        flash("Coding question not found or not approved.", "danger")
        return redirect(url_for('coding_exam_list'))
    # Strictly fetch VISIBLE test cases ONLY (is_hidden = 0). Hidden test cases are NEVER exposed.
    c.execute("SELECT input, expected_output FROM coding_test_cases WHERE question_id=? AND is_hidden=0 ORDER BY id", (question_id,))
    sample_cases = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('coding_editor.html',
                           student=dict(student),
                           question=dict(question),
                           sample_cases=sample_cases,
                           active_sess=active_sess)



@app.route('/api/coding_drafts/save', methods=['POST'])


@student_required


def api_save_coding_draft():
    """Autosave or explicitly save code draft per student + question + language."""
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Student session required'}), 401
    data = request.get_json(silent=True) or request.form
    question_id = data.get('question_id')
    language = (data.get('language') or 'python').strip().lower()
    code = data.get('code', '')
    if not question_id:
        return jsonify({'status': 'error', 'message': 'question_id is required'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("""INSERT INTO coding_drafts (student_id, question_id, language, code, updated_at)
                 VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                 ON CONFLICT(student_id, question_id, language) DO UPDATE SET
                     code = excluded.code,
                     updated_at = CURRENT_TIMESTAMP""",
              (student_id, int(question_id), language, code))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Draft saved successfully'})



@app.route('/api/coding_drafts/get/<int:question_id>', methods=['GET'])


@student_required


def api_get_coding_draft(question_id):
    """Retrieve saved code draft for a student + question + language."""
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Student session required'}), 401
    language = request.args.get('lang', 'python').strip().lower()
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT code, updated_at FROM coding_drafts 
                 WHERE student_id=? AND question_id=? AND language=?""",
              (student_id, question_id, language))
    row = c.fetchone()
    conn.close()
    if row:
        return jsonify({'status': 'success', 'code': row['code'], 'updated_at': str(row['updated_at'])})
    return jsonify({'status': 'not_found', 'code': ''})



@app.route('/api/coding_run', methods=['POST'])


@student_required


def api_coding_run():
    """
    Execute student code snippet against custom/sample stdin input via Phase 1 runner.
    Does NOT compute grades or marks.
    """
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Authentication required'}), 401
    data = request.get_json(silent=True) or request.form
    code = data.get('code', '')
    language = (data.get('language') or 'python').strip().lower()
    stdin_input = data.get('stdin_input', '')
    if not code:
        return jsonify({'status': 'error', 'message': 'Code snippet is empty'}), 400
    run_result = run_code(code, language, stdin_input, timeout_seconds=5)
    return jsonify(run_result)



@app.route('/api/coding_submit', methods=['POST'])


@student_required


def api_coding_submit():
    """
    Save student submission into coding_submissions and run Phase 5 evaluation engine.
    Computes test cases passed, marks awarded, per-case results breakdown,
    and aggregates total score into existing results table.
    """
    import json
    student_id = session.get('student_id')
    if not student_id:
        return jsonify({'status': 'error', 'message': 'Authentication required'}), 401
    data = request.get_json(silent=True) or request.form
    question_id = data.get('question_id')
    language = (data.get('language') or 'python').strip().lower()
    code = data.get('code', '')
    if not question_id or not code:
        return jsonify({'status': 'error', 'message': 'question_id and code are required'}), 400
    conn = get_db()
    c = conn.cursor()
    # 1. Fetch student & question info
    c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
    student = c.fetchone()
    if not student:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Student profile not found'}), 404
    c.execute("SELECT * FROM coding_questions WHERE id=? AND approved=1", (int(question_id),))
    question = c.fetchone()
    if not question:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Coding question not found or not approved'}), 404
    question_marks = float(question['total_marks'] or 10.0)
    # 2. Fetch ALL test cases (visible + hidden) for evaluation
    c.execute("""SELECT id, input, expected_output, is_hidden, marks_weight 
                 FROM coding_test_cases 
                 WHERE question_id=? 
                 ORDER BY id""", (int(question_id),))
    tc_rows = [dict(r) for r in c.fetchall()]
    if not tc_rows:
        sample_in = question['sample_input'] or ''
        sample_out = question['sample_output'] or ''
        tc_rows = [{'id': 1, 'input': sample_in, 'expected_output': sample_out, 'is_hidden': 0, 'marks_weight': 1.0}]
    # 3. Save to coding_drafts first
    c.execute("""INSERT INTO coding_drafts (student_id, question_id, language, code, updated_at)
                 VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                 ON CONFLICT(student_id, question_id, language) DO UPDATE SET
                     code = excluded.code,
                     updated_at = CURRENT_TIMESTAMP""",
              (student_id, int(question_id), language, code))
    # 4. Run Evaluation Engine
    eval_res = evaluate_submission(code, language, tc_rows, question_marks=question_marks, timeout_seconds=5)
    # 5. Sanitize results for DB storage & student UI (hide inputs/outputs for hidden test cases)
    sanitized_case_results = []
    for r in eval_res['results']:
        is_h = bool(r.get('is_hidden'))
        sanitized_case_results.append({
            'test_case_id': r.get('test_case_id'),
            'is_hidden': is_h,
            'passed': bool(r.get('passed')),
            'status': r.get('status'),
            'input': '[Hidden]' if is_h else r.get('input'),
            'expected_output': '[Hidden]' if is_h else r.get('expected_output'),
            'actual_output': '[Hidden]' if is_h else r.get('actual_output'),
            'execution_time_ms': round(float(r.get('execution_time_ms', 0)), 1),
            'stderr': '[Hidden]' if is_h else r.get('stderr')
        })
    json_results_str = json.dumps(sanitized_case_results)
    # 6. Save or update coding_submissions
    c.execute("SELECT id FROM coding_submissions WHERE student_id=? AND question_id=?", (student_id, int(question_id)))
    existing = c.fetchone()
    if existing:
        c.execute("""UPDATE coding_submissions 
                     SET code=?, language=?, test_cases_passed=?, total_test_cases=?, marks_awarded=?,
                         status=?, stdout_output=?, stderr_output=?, submitted_at=CURRENT_TIMESTAMP
                     WHERE id=?""",
                  (code, language, eval_res['passed_count'], eval_res['total_test_cases'], eval_res['marks_awarded'],
                   eval_res['status'], json_results_str, '', existing['id']))
    else:
        c.execute("""INSERT INTO coding_submissions 
                     (student_id, question_id, code, language, test_cases_passed, total_test_cases, marks_awarded, status, stdout_output, stderr_output, submitted_at)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                  (student_id, int(question_id), code, language, eval_res['passed_count'], eval_res['total_test_cases'], eval_res['marks_awarded'], eval_res['status'], json_results_str, ''))
    # 7. Aggregate Total Score across all coding questions in this test_no
    test_no = student['test_no'] or session.get('test_no', '')
    clean_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    c.execute("""SELECT id, total_marks FROM coding_questions
                 WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR topic=? OR test_no='') AND approved=1""",
              (student['class'], f"%{clean_cls}%", student['subject'], test_no, test_no))
    approved_qs = c.fetchall()
    total_test_marks = sum(float(q['total_marks'] or 10.0) for q in approved_qs) or 10.0
    total_q_count = len(approved_qs) or 1
    approved_qids = [q['id'] for q in approved_qs]
    score_sum = 0.0
    if approved_qids:
        placeholders = ','.join(['?'] * len(approved_qids))
        c.execute(f"""SELECT SUM(marks_awarded) as total_score FROM coding_submissions
                       WHERE student_id=? AND question_id IN ({placeholders})""",
                   [student_id] + approved_qids)
        row_score = c.fetchone()
        if row_score and row_score['total_score'] is not None:
            score_sum = float(row_score['total_score'])
    percentage = round((score_sum / total_test_marks) * 100, 2)
    # 8. Save/Update result in reporting pipeline table `results`
    _save_or_update_result(c, student_id, student['name'], student['class'], student['section'],
                           student['subject'], score_sum, total_q_count, percentage, test_no)
    conn.commit()
    conn.close()
    return jsonify({
        'status': 'success',
        'message': 'Evaluation complete!',
        'eval_status': eval_res['status'],
        'passed_count': eval_res['passed_count'],
        'total_test_cases': eval_res['total_test_cases'],
        'marks_awarded': eval_res['marks_awarded'],
        'question_marks': question_marks,
        'case_results': sanitized_case_results
    })

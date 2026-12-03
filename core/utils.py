"""Auto-modularized from app.py -> core/utils.py"""

import ast
import base64
import datetime
import html as _html
import image_handler
import json
import os
import random
import re
import shutil
import threading
import time
import uuid
from coding_runner import evaluate_submission
from evaluation import evaluate_fill_blank_answers, evaluate_true_false_answer, evaluate_typed_answer, normalize_answer
from exam_lifecycle import sweep_disconnected_students
from flask import render_template
from core.database import get_db, get_session_remaining_seconds, get_setting, get_site_config
from core.extensions import ALLOWED_IMAGE_EXTENSIONS, STUDENT_PIC_FOLDER, TEACHER_PIC_FOLDER, app


def safe_json_loads(text):
    r"""
    Ultra-resilient JSON parser for AI-generated question papers.
    Handles:
      1. Markdown fences & wrapping text.
      2. LaTeX commands (\frac, \Omega, \mu, \times, \Delta, \theta, etc.).
      3. Unescaped quotes inside JSON string values.
      4. Literal unescaped newlines/tabs inside string values.
      5. Trailing commas before ] and }.
      6. Truncated / cut-off JSON (auto-closes braces and brackets).
      7. Python dict syntax (single quotes, True/False/None).
      8. Regex-based heuristic structural recovery fallback.
    """
    if not text:
        return None
    # Step 1: Strip outer markdown code fences
    s = re.sub(r'^\s*```(?:json|JSON)?\s*\n?', '', text)
    s = re.sub(r'\n?```\s*$', '', s)
    s = s.strip()
    # Step 2: Extract JSON candidate { ... } or [ ... ]
    match = re.search(r'(\{.*\}|\[.*\])', s, re.DOTALL)
    candidate = match.group(1) if match else s
    # Helper: repair single backslashes in LaTeX

    def repair_latex(val):
        if not val:
            return val
        # Fix control characters that got converted by python/json
        val = re.sub(r'\x0c(?=rac|orall|orce|lat|rown)', r'\\f', val)
        val = re.sub(r'\x09(?=ext|imes|heta|au|an|o|op|riangle|ilde)', r'\\t', val)
        val = re.sub(r'\x0d(?=ho|ight|ad|eal)', r'\\r', val)
        val = re.sub(r'\x08(?=eta|ar|inom|egin)', r'\\b', val)

        def _fix(m):
            cmd = m.group(1)
            if cmd in ('"', '\\', '/'):
                return '\\' + cmd
            if cmd in ('n', 'r', 't', 'b', 'f'):
                return '\\' + cmd
            if cmd.startswith('u') and len(cmd) == 5 and all(c in '0123456789abcdefABCDEF' for c in cmd[1:]):
                return '\\' + cmd
            return '\\\\' + cmd
        pattern = r'(?<!\\)\\((\(|\)|\[|\]|\{|\}|[a-zA-Z]+|[+\-=\-><\$%\&#\^~\'"]))'
        return re.sub(pattern, _fix, val)
    # Helper: auto-close truncated JSON

    def auto_close_json(raw_json):
        t = raw_json.strip()
        stack = []
        in_string = False
        escape = False
        cleaned_chars = []
        for char in t:
            if in_string:
                if escape:
                    escape = False
                elif char == '\\':
                    escape = True
                elif char == '"':
                    in_string = False
            else:
                if char == '"':
                    in_string = True
                elif char in ('{', '['):
                    stack.append(char)
                elif char == '}':
                    if stack and stack[-1] == '{': stack.pop()
                elif char == ']':
                    if stack and stack[-1] == '[': stack.pop()
            cleaned_chars.append(char)
        repaired = "".join(cleaned_chars)
        if in_string:
            repaired += '"'
        repaired = re.sub(r',\s*$', '', repaired.strip())
        while stack:
            opener = stack.pop()
            if opener == '{':
                repaired = re.sub(r',\s*$', '', repaired.strip()) + '}'
            elif opener == '[':
                repaired = re.sub(r',\s*$', '', repaired.strip()) + ']'
        return repaired
    # Helper: fix unescaped internal quotes inside JSON string fields

    def fix_unescaped_internal_quotes(json_str):

        def _fix_line(m):
            prefix = m.group(1)
            content = m.group(2)
            suffix = m.group(3)
            escaped_content = re.sub(r'(?<!\\)"', r'\"', content)
            return f'{prefix}{escaped_content}{suffix}'
        line_pattern = r'("(?:question|instruction|section_title|section_label|exam_type|subject|title|problem_statement|input_format|output_format|constraints|sample_input|sample_output|input|expected_output)":\s*")(.*?)("(?:\s*,\s*|\s*\}|\s*\]|\s*$))'
        return re.sub(line_pattern, _fix_line, json_str, flags=re.DOTALL)
    # Strategy 1: Direct JSON parse with strict=False
    try:
        return json.loads(candidate, strict=False)
    except Exception:
        pass
    # Strategy 2: LaTeX repaired
    repaired_s = candidate
    try:
        repaired_s = repair_latex(candidate)
        return json.loads(repaired_s, strict=False)
    except Exception:
        pass
    # Strategy 3: Clean trailing commas & LaTeX repair
    clean_s = repaired_s
    try:
        clean_s = re.sub(r',\s*([\]}])', r'\1', repaired_s)
        return json.loads(clean_s, strict=False)
    except Exception:
        pass
    # Strategy 4: Fix unescaped internal quotes + LaTeX repair
    try:
        fixed_quotes = fix_unescaped_internal_quotes(clean_s)
        return json.loads(fixed_quotes, strict=False)
    except Exception:
        pass
    # Strategy 5: Auto-close truncated JSON
    try:
        closed = auto_close_json(clean_s)
        return json.loads(closed, strict=False)
    except Exception:
        pass
    try:
        closed_q = auto_close_json(fix_unescaped_internal_quotes(clean_s))
        return json.loads(closed_q, strict=False)
    except Exception:
        pass
    # Strategy 6: ast.literal_eval for Python-like representations
    try:
        py_literal = clean_s.replace('null', 'None').replace('true', 'True').replace('false', 'False')
        res = ast.literal_eval(py_literal)
        if isinstance(res, (dict, list)):
            return res
    except Exception:
        pass
    # Strategy 7: Fallback Structural Regex Extraction (recovers questions if JSON is severely mangled)
    try:
        sections_found = []
        sec_blocks = re.findall(r'\{\s*"section_label"\s*:\s*"([^"]+)"\s*,\s*"section_title"\s*:\s*"([^"]+)"(.*?)(?=\{\s*"section_label"|\Z)', s, re.DOTALL)
        for label, title, body in sec_blocks:
            questions_found = []
            q_matches = re.findall(r'\{\s*"number"\s*:\s*(\d+)\s*,\s*"question"\s*:\s*"(.*?)"\s*,\s*"options"\s*:\s*\[(.*?)\]', body, re.DOTALL)
            for q_num, q_text, opts_raw in q_matches:
                opts = [o.strip(' "\'') for o in opts_raw.split(',') if o.strip(' "\'')]
                questions_found.append({
                    "number": int(q_num),
                    "question": q_text.strip(),
                    "options": opts,
                    "sub_questions": [],
                    "needs_image": False,
                    "image_category": "none",
                    "circuit_type": None,
                    "params": {},
                    "image_keywords": []
                })
            if questions_found:
                sections_found.append({
                    "section_label": label,
                    "section_title": title,
                    "marks_per_question": 1,
                    "instruction": "Answer all questions.",
                    "questions": questions_found
                })
        if sections_found:
            return {"sections": sections_found}
    except Exception:
        pass
    return None



def parse_question_csv_row(row):
    """
    Flexible CSV parser supporting column headers:
    Questions, option a, option b, option c, option d, correct option
    (and all common variations like option_a, question, correct_answer).
    """
    if not isinstance(row, dict):
        return None
    # Case-insensitive normalized map
    norm = {}
    for k, v in row.items():
        if k is not None and str(k).strip():
            k_clean = str(k).strip().lower().replace('_', ' ')
            norm[k_clean] = str(v).strip() if v is not None else ''

    def get_val(*keys):
        for k in keys:
            k_clean = k.strip().lower().replace('_', ' ')
            if k_clean in norm and norm[k_clean]:
                return norm[k_clean]
        return ''
    q = get_val('questions', 'question', 'question text', 'q')
    if not q:
        return None
    opt_a = get_val('option a', 'optiona', 'a', 'option 1', 'option1')
    opt_b = get_val('option b', 'optionb', 'b', 'option 2', 'option2')
    opt_c = get_val('option c', 'optionc', 'c', 'option 3', 'option3')
    opt_d = get_val('option d', 'optiond', 'd', 'option 4', 'option4')
    raw_ans = get_val('correct option', 'correct answer', 'correct_answer', 'correctoption', 'answer', 'correct')
    # Normalize correct_answer to option_a, option_b, option_c, option_d
    ans_clean = raw_ans.lower().replace('_', ' ').strip()
    correct_ans = 'option_a'
    if ans_clean in ('option a', 'optiona', 'a', '1', 'option 1', 'option1'):
        correct_ans = 'option_a'
    elif ans_clean in ('option b', 'optionb', 'b', '2', 'option 2', 'option2'):
        correct_ans = 'option_b'
    elif ans_clean in ('option c', 'optionc', 'c', '3', 'option 3', 'option3'):
        correct_ans = 'option_c'
    elif ans_clean in ('option d', 'optiond', 'd', '4', 'option 4', 'option4'):
        correct_ans = 'option_d'
    elif raw_ans and opt_a and raw_ans == opt_a:
        correct_ans = 'option_a'
    elif raw_ans and opt_b and raw_ans == opt_b:
        correct_ans = 'option_b'
    elif raw_ans and opt_c and raw_ans == opt_c:
        correct_ans = 'option_c'
    elif raw_ans and opt_d and raw_ans == opt_d:
        correct_ans = 'option_d'
    elif raw_ans:
        correct_ans = raw_ans
    q_type = get_val('question type', 'type') or ('MCQ' if (opt_a or opt_b) else 'Short')
    marks = get_val('marks', 'mark') or '1'
    neg_mark = get_val('negative mark', 'negative marks') or '0.33'
    return {
        'question': q,
        'option_a': opt_a,
        'option_b': opt_b,
        'option_c': opt_c,
        'option_d': opt_d,
        'correct_answer': correct_ans,
        'question_type': q_type,
        'marks': marks,
        'negative_mark': neg_mark
    }



def _serialize_diagram_json(raw_diag) -> str:
    """Safely normalize a diagram spec dict/JSON string into canonical JSON string or ''."""
    if not raw_diag:
        return ''
    try:
        obj = json.loads(raw_diag) if isinstance(raw_diag, str) else raw_diag
        if isinstance(obj, dict) and obj.get('type'):
            return json.dumps(obj, sort_keys=True)
    except Exception as e:
        app.logger.warning(f"Ignoring malformed diagram spec during serialization: {e}")
    return ''


def _deserialize_diagram_json(raw_val):
    """Safely parse stored diagram_json column back into dict or None."""
    if not raw_val:
        return None
    try:
        obj = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
        if isinstance(obj, dict) and obj.get('type'):
            return obj
    except Exception as e:
        app.logger.warning(f"Ignoring malformed stored diagram_json: {e}")
    return None


def save_question_with_answers(c, q_data, class_, section, subject, chapter, test_no, board='CBSE', approved=1, section_id=None):
    """
    Unified function to save ANY question (MCQ, Assertion-Reason, true_false, fill_blank, one_word)
    and its answers/alternates to questions and question_answers tables.
    Guarantees AI generation, Excel upload, and manual entry share the exact same schema.
    Returns: question_id
    """
    raw_type = (q_data.get('question_type') or 'MCQ').strip()
    norm_type = raw_type.lower().replace(' ', '_').replace('-', '_')
    if 'true_false' in norm_type or 'true/false' in norm_type or 'tf' == norm_type:
        q_type = 'true_false'
    elif 'fill' in norm_type or 'blank' in norm_type:
        q_type = 'fill_blank'
    elif 'one_word' in norm_type or 'oneword' in norm_type:
        q_type = 'one_word'
    elif 'assertion' in norm_type:
        q_type = 'Assertion-Reason'
    else:
        q_type = 'MCQ'
    question = (q_data.get('question') or '').strip()
    question_hi = (q_data.get('question_hi') or '').strip()
    image_path = q_data.get('image_path') or ''
    board_val = board or 'CBSE'
    chapter_val = chapter or test_no or ''
    test_no_val = test_no or ''
    # Clean question text if blanks use ____
    if q_type == 'fill_blank':
        # Replace runs of 3+ underscores with {{1}}, {{2}}... if not already present
        if not re.search(r'\{\{\d+\}\}', question) and re.search(r'_{3,}', question):
            b_count = 0

            def _repl(match):
                nonlocal b_count
                b_count += 1
                return f"{{{{{b_count}}}}}"
            question = re.sub(r'_{3,}', _repl, question)
    opt_a = (q_data.get('option_a') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_b = (q_data.get('option_b') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_c = (q_data.get('option_c') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_d = (q_data.get('option_d') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_a_hi = (q_data.get('option_a_hi') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_b_hi = (q_data.get('option_b_hi') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_c_hi = (q_data.get('option_c_hi') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    opt_d_hi = (q_data.get('option_d_hi') or '').strip() if q_type in ('MCQ', 'Assertion-Reason') else ''
    # Determine correct_answer column value
    if q_type in ('MCQ', 'Assertion-Reason'):
        cor_raw = q_data.get('correct_answer') or ''
        cor_letter = _normalize_correct_answer(cor_raw, opt_a, opt_b, opt_c, opt_d)
        correct_answer_val = f"option_{cor_letter.lower()}" if cor_letter in ('A','B','C','D') else cor_raw
    elif q_type == 'true_false':
        c_val = q_data.get('correct')
        if c_val is None:
            c_val = q_data.get('correct_answer') or q_data.get('answer') or 'True'
        c_norm = str(c_val).strip().lower()
        correct_answer_val = 'True' if c_norm in ('true', 't', '1', 'yes', 'सही', 'सत्य') else 'False'
    elif q_type == 'one_word':
        correct_answer_val = (q_data.get('answer') or q_data.get('correct_answer') or '').strip()
    elif q_type == 'fill_blank':
        # Primary summary for correct_answer field
        blanks = q_data.get('blanks') or []
        if blanks:
            correct_answer_val = " | ".join(str(b.get('answer', '')).strip() for b in blanks if b.get('answer'))
        else:
            correct_answer_val = (q_data.get('correct_answer') or q_data.get('answer') or '').strip()
    else:
        correct_answer_val = ''
    explanation = (q_data.get('explanation') or q_data.get('solution') or '').strip()
    diagram_json_val = _serialize_diagram_json(q_data.get('diagram') or q_data.get('diagram_json'))
    c.execute("""INSERT INTO questions
                 (class, section, subject, chapter, test_no, question_type, question, question_hi,
                  option_a, option_a_hi, option_b, option_b_hi, option_c, option_c_hi, option_d, option_d_hi,
                  correct_answer, image_path, board, approved, section_id, explanation, diagram_json)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (class_, section, subject, chapter_val, test_no_val, q_type, question, question_hi,
               opt_a, opt_a_hi, opt_b, opt_b_hi, opt_c, opt_c_hi, opt_d, opt_d_hi,
               correct_answer_val, image_path, board_val, approved, section_id, explanation, diagram_json_val))
    qid = c.lastrowid
    # Insert into question_answers
    if q_type == 'true_false':
        c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                     VALUES (?, 0, ?, ?, 1)""",
                  (qid, correct_answer_val, normalize_answer(correct_answer_val)))
    elif q_type == 'one_word':
        primary_ans = correct_answer_val
        if primary_ans:
            c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                         VALUES (?, 0, ?, ?, 1)""",
                      (qid, primary_ans, normalize_answer(primary_ans)))
        alts = q_data.get('alternates') or []
        if isinstance(alts, str):
            alts = [a.strip() for a in alts.split('|') if a.strip()]
        for alt in alts:
            alt_clean = str(alt).strip()
            if alt_clean and normalize_answer(alt_clean) != normalize_answer(primary_ans):
                c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                             VALUES (?, 0, ?, ?, 0)""",
                          (qid, alt_clean, normalize_answer(alt_clean)))
    elif q_type == 'fill_blank':
        blanks = q_data.get('blanks') or []
        if not blanks and 'blanks_dict' in q_data:
            b_dict = q_data['blanks_dict']
            blanks = [{'index': k, 'answer': v.get('answer',''), 'alternates': v.get('alternates',[])} for k, v in b_dict.items()]
        if not blanks:
            raw_c = str(correct_answer_val).strip()
            if '|' in raw_c:
                parts = [p.strip() for p in raw_c.split('|') if p.strip()]
            else:
                parts = [raw_c] if raw_c else []
            alts_raw = q_data.get('alternates') or []
            if isinstance(alts_raw, str):
                alts_raw = [a.strip() for a in alts_raw.split('|') if a.strip()]
            for b_idx, part in enumerate(parts, start=1):
                b_alts = alts_raw if len(parts) == 1 else []
                blanks.append({'index': b_idx, 'answer': part, 'alternates': b_alts})
        for b in blanks:
            b_idx = int(b.get('index', 1))
            b_ans = str(b.get('answer', '')).strip()
            if b_ans:
                c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                             VALUES (?, ?, ?, ?, 1)""",
                          (qid, b_idx, b_ans, normalize_answer(b_ans)))
            b_alts = b.get('alternates') or []
            if isinstance(b_alts, str):
                b_alts = [a.strip() for a in b_alts.split('|') if a.strip()]
            for alt in b_alts:
                alt_clean = str(alt).strip()
                if alt_clean and normalize_answer(alt_clean) != normalize_answer(b_ans):
                    c.execute("""INSERT INTO question_answers (question_id, blank_index, answer_text, normalized_text, is_primary)
                                 VALUES (?, ?, ?, ?, 0)""",
                              (qid, b_idx, alt_clean, normalize_answer(alt_clean)))
    return qid



def get_question_answers_for_question(c, question_id):
    """
    Retrieves all primary and alternate answers for a question from question_answers.
    Returns:
      {
        'primary': str,
        'alternates': [str, ...],
        'blanks': {
           1: {'primary': str, 'alternates': [str, ...], 'all_accepted': [str, ...]}, ...
        },
        'all_accepted': [str, ...]
      }
    """
    c.execute("""SELECT blank_index, answer_text, normalized_text, is_primary
                 FROM question_answers WHERE question_id=? ORDER BY blank_index ASC, is_primary DESC, id ASC""",
              (question_id,))
    rows = [dict(r) for r in c.fetchall()]
    result = {
        'primary': '',
        'alternates': [],
        'blanks': {},
        'all_accepted': []
    }
    for r in rows:
        b_idx = r['blank_index']
        ans = r['answer_text']
        is_prim = bool(r['is_primary'])
        result['all_accepted'].append(ans)
        if b_idx == 0:
            if is_prim and not result['primary']:
                result['primary'] = ans
            else:
                result['alternates'].append(ans)
        else:
            if b_idx not in result['blanks']:
                result['blanks'][b_idx] = {'primary': '', 'alternates': [], 'all_accepted': []}
            result['blanks'][b_idx]['all_accepted'].append(ans)
            if is_prim and not result['blanks'][b_idx]['primary']:
                result['blanks'][b_idx]['primary'] = ans
            else:
                result['blanks'][b_idx]['alternates'].append(ans)
    if not result['primary'] and result['blanks']:
        result['primary'] = " | ".join(result['blanks'][b]['primary'] for b in sorted(result['blanks'].keys()))
    return result



def score_student_question(q_row, selected_val, conn, pos_m=1.0, neg_m=0.0, neg_enabled=False):
    """
    Evaluates a single student question attempt for MCQ, Assertion-Reason, true_false, one_word, or fill_blank.
    Returns:
      (is_attempted, is_correct, marks_awarded, correct_display, details_dict)
    """
    if hasattr(q_row, 'keys'):
        q_row = dict(q_row)
    q_type = (q_row.get('question_type') or 'MCQ').strip()
    norm_type = q_type.lower().replace(' ', '_').replace('-', '_')
    # 1. MCQ & Assertion-Reason
    if norm_type in ('mcq', 'assertion_reason'):
        sel = (selected_val or '').strip().upper()
        cor = _normalize_correct_answer(q_row['correct_answer'], q_row['option_a'], q_row['option_b'], q_row['option_c'], q_row['option_d'])
        if not sel:
            return (False, False, 0.0, cor, {})
        if cor and sel == cor:
            return (True, True, pos_m, cor, {})
        else:
            deduct = neg_m if neg_enabled else 0.0
            return (True, False, -deduct, cor, {})
    # 2. True / False
    elif norm_type == 'true_false':
        c = conn.cursor()
        c.execute("SELECT answer_text FROM question_answers WHERE question_id=? AND is_primary=1 LIMIT 1", (q_row['id'],))
        row = c.fetchone()
        expected = row['answer_text'] if row else (q_row['correct_answer'] or 'True')
        exp_lower = str(expected).strip().lower()
        if exp_lower in ('option_a', 'a') and q_row.get('option_a'):
            expected = q_row['option_a']
        elif exp_lower in ('option_b', 'b') and q_row.get('option_b'):
            expected = q_row['option_b']
        elif exp_lower in ('option_a', 'a'):
            expected = 'True'
        elif exp_lower in ('option_b', 'b'):
            expected = 'False'
        sel = (selected_val or '').strip()
        if not sel:
            return (False, False, 0.0, expected, {})
        if sel.upper() == 'A':
            sel = 'True'
        elif sel.upper() == 'B':
            sel = 'False'
        is_corr = evaluate_true_false_answer(sel, expected)
        if is_corr:
            return (True, True, pos_m, expected, {})
        else:
            deduct = neg_m if neg_enabled else 0.0
            return (True, False, -deduct, expected, {})
    # 3. One-Word
    elif norm_type == 'one_word':
        c = conn.cursor()
        c.execute("SELECT answer_text, normalized_text, is_primary FROM question_answers WHERE question_id=?", (q_row['id'],))
        qa_rows = [dict(r) for r in c.fetchall()]
        if not qa_rows and q_row['correct_answer']:
            qa_rows = [{'answer_text': q_row['correct_answer'], 'normalized_text': normalize_answer(q_row['correct_answer']), 'is_primary': 1}]
        primary = next((r['answer_text'] for r in qa_rows if r['is_primary']), '')
        if not primary and qa_rows:
            primary = qa_rows[0]['answer_text']
        sel = (selected_val or '').strip()
        if not sel:
            return (False, False, 0.0, primary, {'all_accepted': [r['answer_text'] for r in qa_rows]})
        is_corr = evaluate_typed_answer(sel, qa_rows, question_text=(q_row.get('question') or ''))
        # Negative marking defaults to 0 for typed questions as confirmed in design
        return (True, is_corr, pos_m if is_corr else 0.0, primary, {'all_accepted': [r['answer_text'] for r in qa_rows]})
    # 4. Fill in the Blank (Multiple blanks allowed, proportional partial credit)
    elif norm_type == 'fill_blank':
        c = conn.cursor()
        c.execute("SELECT blank_index, answer_text, normalized_text, is_primary FROM question_answers WHERE question_id=?", (q_row['id'],))
        qa_rows = [dict(r) for r in c.fetchall()]
        blanks_dict = {}
        for r in qa_rows:
            b_idx = r['blank_index']
            if b_idx not in blanks_dict:
                blanks_dict[b_idx] = []
            blanks_dict[b_idx].append(r)
        # Fallback to questions.correct_answer if question_answers has no rows
        if not blanks_dict and q_row.get('correct_answer'):
            raw_c = str(q_row['correct_answer']).strip()
            if raw_c.startswith('[') and raw_c.endswith(']'):
                try:
                    parts = json.loads(raw_c)
                except Exception:
                    parts = [raw_c]
            elif '|' in raw_c:
                parts = [p.strip() for p in raw_c.split('|')]
            else:
                parts = [raw_c]
            for b_idx, part in enumerate(parts, 1):
                part_str = str(part).strip()
                blanks_dict[b_idx] = [{
                    'blank_index': b_idx,
                    'answer_text': part_str,
                    'normalized_text': normalize_answer(part_str),
                    'is_primary': 1
                }]
        # Parse student answer: could be JSON array e.g. ["ans1", "ans2"] or string
        student_answers = []
        raw_sel = (selected_val or '').strip()
        if raw_sel:
            if raw_sel.startswith('[') and raw_sel.endswith(']'):
                try:
                    parsed = json.loads(raw_sel)
                    if isinstance(parsed, list):
                        student_answers = [str(x).strip() for x in parsed]
                except Exception:
                    student_answers = [raw_sel]
            elif '|' in raw_sel:
                student_answers = [x.strip() for x in raw_sel.split('|')]
            else:
                student_answers = [raw_sel]
        # Check if attempted
        is_attempted = any(bool(a) for a in student_answers)
        primary_summary = " | ".join(
            next((r['answer_text'] for r in blanks_dict[k] if r['is_primary']), (blanks_dict[k][0]['answer_text'] if blanks_dict[k] else ''))
            for k in sorted(blanks_dict.keys())
        )
        if not is_attempted or not blanks_dict:
            return (False, False, 0.0, primary_summary, {'blanks': blanks_dict})
        frac, correct_blanks, total_blanks = evaluate_fill_blank_answers(student_answers, blanks_dict, question_text=(q_row.get('question') or ''))
        marks_earned = round(pos_m * frac, 2)
        is_all_correct = (correct_blanks == total_blanks and total_blanks > 0)
        return (True, is_all_correct, marks_earned, primary_summary, {
            'fraction': frac,
            'correct_blanks': correct_blanks,
            'total_blanks': total_blanks,
            'blanks': blanks_dict
        })
    # Fallback to MCQ
    return (False, False, 0.0, '', {})



def _normalize_correct_answer(correct_raw, opt_a='', opt_b='', opt_c='', opt_d=''):
    """
    Normalize any correct_answer representation ('A', 'a', 'option_a', 'Option A', '1', or actual option text)
    to a standard uppercase letter ('A', 'B', 'C', 'D').
    """
    if not correct_raw:
        return ''
    c_str = str(correct_raw).strip()
    c_upper = c_str.upper()
    # 1. Single letter 'A', 'B', 'C', 'D'
    if c_upper in ('A', 'B', 'C', 'D'):
        return c_upper
    # 2. Number string '1', '2', '3', '4'
    if c_str in ('1', '2', '3', '4'):
        return chr(ord('A') + int(c_str) - 1)
    # 3. 'OPTION_A', 'OPTION A', 'OPT_A', 'OPTION_B', etc.
    c_clean = c_upper.replace(' ', '_')
    if c_clean in ('OPTION_A', 'OPT_A'):
        return 'A'
    if c_clean in ('OPTION_B', 'OPT_B'):
        return 'B'
    if c_clean in ('OPTION_C', 'OPT_C'):
        return 'C'
    if c_clean in ('OPTION_D', 'OPT_D'):
        return 'D'
    # 4. Text match against option_a, option_b, option_c, option_d
    c_lower = c_str.lower()
    if opt_a and str(opt_a).strip().lower() == c_lower:
        return 'A'
    if opt_b and str(opt_b).strip().lower() == c_lower:
        return 'B'
    if opt_c and str(opt_c).strip().lower() == c_lower:
        return 'C'
    if opt_d and str(opt_d).strip().lower() == c_lower:
        return 'D'
    return ''



def _save_or_update_result(c, student_id, name, class_, section, subject, score, total_questions, percentage, chapter, section_breakdown=None):
    """Save new result or update existing result row for (student_id, subject, chapter), optionally storing section_breakdown JSON."""
    c.execute("""SELECT id FROM results 
                 WHERE student_id=? AND LOWER(subject)=LOWER(?) AND (chapter=? OR (chapter IS NULL AND ?=''))""",
              (student_id, subject, chapter or '', chapter or ''))
    existing = c.fetchone()
    if existing:
        if section_breakdown is not None:
            c.execute("""UPDATE results 
                         SET name=?, class=?, section=?, score=?, total_questions=?, percentage=?, section_breakdown=?, test_date=CURRENT_TIMESTAMP
                         WHERE id=?""",
                      (name, class_, section or '', round(score, 2), total_questions, percentage, section_breakdown, existing['id']))
        else:
            c.execute("""UPDATE results 
                         SET name=?, class=?, section=?, score=?, total_questions=?, percentage=?, test_date=CURRENT_TIMESTAMP
                         WHERE id=?""",
                      (name, class_, section or '', round(score, 2), total_questions, percentage, existing['id']))
    else:
        c.execute("""INSERT INTO results 
                     (student_id, name, class, section, subject, score, total_questions, percentage, chapter, section_breakdown, test_date)
                     VALUES (?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)""",
                  (student_id, name, class_, section or '', subject, round(score, 2), total_questions, percentage, chapter or '', section_breakdown))



def _get_multi_section_info(class_, subject, test_no, conn):
    """Return test paper & config dict if (class_, subject, test_no) corresponds to an active Multi-Section Test."""
    if not (class_ and subject and test_no):
        return None
    c = conn.cursor()
    clean_cls = class_.replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    c.execute("""SELECT tp.id as tp_id, tp.subject as title, tp.test_no, tp.class,
                        tsc.timing_mode, tsc.shuffle_sections, tsc.two_stage_instructions
                 FROM test_papers tp
                 JOIN test_section_config tsc ON tp.id = tsc.test_paper_id
                 WHERE (tp.class=? OR tp.class LIKE ?) AND LOWER(tp.subject)=LOWER(?) AND tp.test_no=? AND tp.paper_type='multi_section'
                 LIMIT 1""",
              (class_, f"%{clean_cls}%", subject, test_no))
    row = c.fetchone()
    return dict(row) if row else None



def save_student_picture(file, student_id):
    """
    Save a student profile picture to the file system and return the file path.
    """
    if not file or file.filename == '':
        return None
    if not allowed_image_file(file.filename):
        return None
    ext = file.filename.rsplit('.', 1)[1].lower()
    filename = f"student_{student_id}.{ext}"
    filepath = os.path.join(STUDENT_PIC_FOLDER, filename)
    # Remove old picture if different extension
    for old_ext in ALLOWED_IMAGE_EXTENSIONS:
        old_path = os.path.join(STUDENT_PIC_FOLDER, f"student_{student_id}.{old_ext}")
        if os.path.exists(old_path) and old_path != filepath:
            os.remove(old_path)
    file.save(filepath)
    return os.path.join('student_profile_pic', filename).replace('\\', '/')



def save_teacher_picture(file, teacher_id):
    """
    Save a teacher profile picture to the file system and return the file path.
    """
    if not file or file.filename == '':
        return None
    if not allowed_image_file(file.filename):
        return None
    ext = file.filename.rsplit('.', 1)[1].lower()
    filename = f"teacher_{teacher_id}.{ext}"
    filepath = os.path.join(TEACHER_PIC_FOLDER, filename)
    for old_ext in ALLOWED_IMAGE_EXTENSIONS:
        old_path = os.path.join(TEACHER_PIC_FOLDER, f"teacher_{teacher_id}.{old_ext}")
        if os.path.exists(old_path) and old_path != filepath:
            os.remove(old_path)
    file.save(filepath)
    return os.path.join('Teacher_profile_picture', filename).replace('\\', '/')



def allowed_image_file(filename):
    """
    Check if a filename has an allowed image extension (png, jpg, jpeg, gif, webp).
    """
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS



def save_question_image(file, class_, subject, question_id, opt_key=None):
    """
    Save a question image to the appropriate folder based on class and subject.
    """
    if not file or file.filename == '':
        return None
    if not allowed_image_file(file.filename):
        return None
    folder_name = f"{class_.strip()}_{subject.strip()}".replace(' ', '_')
    folder_path = os.path.join('static', 'uploads', folder_name)
    os.makedirs(folder_path, exist_ok=True)
    ext = file.filename.rsplit('.', 1)[1].lower()
    filename = f"{folder_name}_{question_id}_opt_{opt_key.lower()}.{ext}" if opt_key else f"{folder_name}_{question_id}.{ext}"
    filepath = os.path.join(folder_path, filename)
    if os.path.exists(filepath):
        os.remove(filepath)
    file.save(filepath)
    return os.path.join('uploads', folder_name, filename).replace('\\', '/')



# the real options it refers to are now at (c) and (d)).
_REFERENTIAL_OPT_RE = re.compile(
    r'\b(both|all\s+of\s+(the|these)|none\s+of\s+(the|these)|except|only)\b'
    r'|'
    r'\b[a-d]\b|\([a-d]\)',
    re.IGNORECASE
)



def _shuffle_options_safe(qid, cursor):
    """
    Returns a 4-char option_order string (a permutation of 'ABCD') for the
    question with the given id.

    Referential options — those whose text references other options by
    letter/position (e.g. "Both a and b", "None of these") — are kept at
    their ORIGINAL position so their meaning stays valid after the shuffle.
    Only non-referential options are shuffled among the remaining slots.
    """
    cursor.execute(
        "SELECT option_a, option_b, option_c, option_d FROM questions WHERE id=?",
        (qid,)
    )
    row = cursor.fetchone()
    if not row:
        return 'ABCD'  # Fallback: identity order if question not found
    letters = ['A', 'B', 'C', 'D']
    opt_texts = {
        'A': row['option_a'] or '',
        'B': row['option_b'] or '',
        'C': row['option_c'] or '',
        'D': row['option_d'] or '',
    }
    # Classify each slot: pinned (referential) stays, free gets shuffled.
    pinned = {letter for letter, text in opt_texts.items()
              if _REFERENTIAL_OPT_RE.search(text)}
    free_letters  = [l for l in letters if l not in pinned]
    free_shuffled = free_letters[:]
    random.shuffle(free_shuffled)
    # Rebuild full order: pinned slots keep original letter; free slots
    # receive shuffled letters in order.
    result = []
    free_iter = iter(free_shuffled)
    for letter in letters:
        if letter in pinned:
            result.append(letter)
        else:
            result.append(next(free_iter))
    return ''.join(result)



def is_language_subject(subj):
    """Return True if the subject represents a language subject (English, Hindi, Sanskrit, etc.)."""
    if not subj:
        return False
    s = str(subj).strip().lower()
    lang_keywords = [
        'english', 'अंग्रेजी', 'अंग्रेज़ी',
        'hindi', 'हिन्दी', 'हिंदी',
        'sanskrit', 'संस्कृत',
        'urdu', 'उर्दू',
        'french', 'français',
        'german', 'deutsch',
        'spanish', 'español',
        'bengali', 'bangla', 'বাংলা',
        'marathi', 'मराठी',
        'gujarati', 'ગુજરાતી',
        'tamil', 'தமிழ்',
        'telugu', 'తెలుగు',
        'kannada', 'ಕನ್ನಡ',
        'malayalam', 'മലയാളം',
        'punjabi', 'ਪੰਜਾਬੀ',
        'odia', 'oriya', 'ଓଡ଼ିଆ',
        'assamese', 'অসমীয়া',
        'maithili', 'मैथिली',
        'kashmiri', 'कॉशुर',
        'nepali', 'नेपाली',
        'konkani', 'कोंकणी',
        'sindhi', 'سنڌي',
        'manipuri', 'meitei',
        'arabic', 'عربي',
        'persian', 'فارسی',
        'russian', 'русский',
        'japanese', '日本語',
        'chinese', 'mandarin', '中文',
        'korean', '한국어',
        'latin',
        'language', 'literature', 'vyakaran', 'sahitya', 'grammar', 'bhasha'
    ]
    return any(kw in s for kw in lang_keywords)



def process_coding_auto_submissions(student_ids, conn=None):
    """
    Auto-submit last-autosaved code drafts for students when their exam session expires or is ended.
    Evaluates un-submitted drafts and records 0 marks for unattempted questions, then updates results table.
    """
    if not student_ids:
        return
    close_db = False
    if conn is None:
        conn = get_db()
        close_db = True
    try:
        import json
        c = conn.cursor()
        for sid in student_ids:
            c.execute("SELECT * FROM students WHERE student_id=?", (sid,))
            student = c.fetchone()
            if not student:
                continue
            test_no = student['test_no'] or ''
            clean_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            # Fetch all approved coding questions for this test
            c.execute("""SELECT id, total_marks, sample_input, sample_output FROM coding_questions
                         WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR topic=? OR test_no='') AND approved=1""",
                      (student['class'], f"%{clean_cls}%", student['subject'], test_no, test_no))
            questions = c.fetchall()
            if not questions:
                continue
            for q in questions:
                qid = q['id']
                qmarks = float(q['total_marks'] or 10.0)
                # Check if submission already exists
                c.execute("SELECT id FROM coding_submissions WHERE student_id=? AND question_id=?", (sid, qid))
                sub_row = c.fetchone()
                if sub_row:
                    continue
                # Check if draft exists for this student + question
                c.execute("""SELECT language, code FROM coding_drafts 
                             WHERE student_id=? AND question_id=? AND code != '' 
                             ORDER BY updated_at DESC LIMIT 1""", (sid, qid))
                draft_row = c.fetchone()
                if draft_row and draft_row['code'].strip():
                    lang = draft_row['language']
                    code = draft_row['code']
                    c.execute("""SELECT id, input, expected_output, is_hidden, marks_weight 
                                 FROM coding_test_cases WHERE question_id=? ORDER BY id""", (qid,))
                    tc_rows = [dict(r) for r in c.fetchall()]
                    if not tc_rows:
                        tc_rows = [{'id': 1, 'input': q['sample_input'] or '', 'expected_output': q['sample_output'] or '', 'is_hidden': 0, 'marks_weight': 1.0}]
                    eval_res = evaluate_submission(code, lang, tc_rows, question_marks=qmarks, timeout_seconds=5)
                    sanitized_results = []
                    for r in eval_res['results']:
                        is_h = bool(r.get('is_hidden'))
                        sanitized_results.append({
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
                    c.execute("""INSERT INTO coding_submissions 
                                 (student_id, question_id, code, language, test_cases_passed, total_test_cases, marks_awarded, status, stdout_output, stderr_output, submitted_at)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                              (sid, qid, code, lang, eval_res['passed_count'], eval_res['total_test_cases'], eval_res['marks_awarded'], 'Auto-Submitted', json.dumps(sanitized_results), ''))
                else:
                    c.execute("""SELECT COUNT(*) FROM coding_test_cases WHERE question_id=?""", (qid,))
                    tc_cnt = c.fetchone()[0] or 1
                    c.execute("""INSERT INTO coding_submissions 
                                 (student_id, question_id, code, language, test_cases_passed, total_test_cases, marks_awarded, status, stdout_output, stderr_output, submitted_at)
                                 VALUES (?, ?, ?, ?, 0, ?, 0.0, 'Unattempted', '[]', '', CURRENT_TIMESTAMP)""",
                              (sid, qid, '', 'python', tc_cnt))
            sync_student_coding_results(sid, conn=conn)
        conn.commit()
    except Exception as e:
        app.logger.error(f"Error in process_coding_auto_submissions: {e}")
    finally:
        if close_db:
            conn.close()



_last_auto_submit_time = 0.0



_auto_submit_lock = threading.Lock()



def auto_submit_expired_exams(force=False):
    """
    Auto-submit exams that have exceeded their allotted time.
    Throttled to run at most once every 15 seconds to eliminate SQLite lock contention across multiple lab computers.
    """
    global _last_auto_submit_time
    now = time.time()
    if not force and (now - _last_auto_submit_time < 15.0):
        return
    with _auto_submit_lock:
        if not force and (now - _last_auto_submit_time < 15.0):
            return
        _last_auto_submit_time = now
        _do_auto_submit_expired_exams()



def _do_auto_submit_expired_exams():
    """
    Auto-submit exams that have exceeded their allotted time.
    Handles per-session expiry and pause awareness, and falls back to global exam_control.
    """
    conn = get_db()
    c = conn.cursor()
    try:
        # Sweep disconnected students (freeze time, gap refunded)
        sweep_disconnected_students(conn, disconnect_timeout_seconds=60)

        # ── 1. Per-Session Auto-Submit ────────────────────────────────────
        c.execute("SELECT * FROM exam_sessions WHERE status IN ('running', 'paused')")
        active_sessions = [dict(r) for r in c.fetchall()]
        for sess in active_sessions:
            if sess.get('status') == 'paused':
                continue
            rem_secs = get_session_remaining_seconds(sess)
            cls = sess.get('class', '')
            clean_cls = str(cls).replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
            sec = sess.get('section', '')
            subj = sess.get('subject', '')
            tno = sess.get('test_no', '')
            scope_where = "(class=? OR class=? OR ? LIKE '%' || class || '%') AND LOWER(subject)=LOWER(?)"
            scope_params = [cls, clean_cls, cls, subj]
            if sec:
                scope_where += " AND LOWER(section)=LOWER(?)"
                scope_params.append(sec)
            if tno:
                scope_where += " AND (test_no=? OR test_no='' OR test_no IS NULL)"
                scope_params.append(tno)
            if rem_secs <= 0:
                c.execute("""UPDATE exam_sessions 
                             SET status='ended', end_time=CURRENT_TIMESTAMP, end_reason='time_expired' 
                             WHERE id=?""", (sess['id'],))
                c.execute(f"SELECT student_id FROM students WHERE status='In Progress' AND {scope_where}", scope_params)
                expired_sids = [r['student_id'] for r in c.fetchall()]
                c.execute(f"UPDATE students SET status='Submitted' WHERE status='In Progress' AND {scope_where}", scope_params)
                if expired_sids:
                    process_coding_auto_submissions(expired_sids, conn=conn)
            else:
                tot_paused_mins = int((sess.get('total_paused_secs') or 0) // 60)
                allowed_mins = int(sess.get('allotted_duration') or 60) + tot_paused_mins
                c.execute(f"""
                    SELECT student_id FROM students 
                    WHERE status='In Progress'
                      AND exam_started_at IS NOT NULL
                      AND {scope_where}
                      AND (remaining_seconds IS NULL OR remaining_seconds <= 0) AND datetime(exam_started_at, ? || ' minutes') < datetime('now')
                """, tuple(scope_params + [str(allowed_mins)]))
                indiv_sids = [r['student_id'] for r in c.fetchall()]
                c.execute(f"""
                    UPDATE students 
                    SET status='Submitted'
                    WHERE status='In Progress'
                      AND exam_started_at IS NOT NULL
                      AND {scope_where}
                      AND (remaining_seconds IS NULL OR remaining_seconds <= 0) AND datetime(exam_started_at, ? || ' minutes') < datetime('now')
                """, tuple(scope_params + [str(allowed_mins)]))
                if indiv_sids:
                    process_coding_auto_submissions(indiv_sids, conn=conn)

        # ── 2. Legacy Global Auto-Submit (Fallback) ───────────────────────
        c.execute("SELECT id, duration, is_active FROM exam_control WHERE id=1")
        exam = c.fetchone()
        if exam and exam['duration'] and exam['is_active']:
            duration = exam['duration']
            c.execute("""
                SELECT student_id FROM students 
                WHERE status='In Progress'
                AND exam_started_at IS NOT NULL
                AND (remaining_seconds IS NULL OR remaining_seconds <= 0) AND datetime(exam_started_at, ? || ' minutes') < datetime('now')
            """, (str(duration),))
            glob_sids = [r['student_id'] for r in c.fetchall()]
            c.execute("""
                UPDATE students 
                SET status='Submitted'
                WHERE status='In Progress'
                AND exam_started_at IS NOT NULL
                AND (remaining_seconds IS NULL OR remaining_seconds <= 0) AND datetime(exam_started_at, ? || ' minutes') < datetime('now')
            """, (str(duration),))
            if glob_sids:
                process_coding_auto_submissions(glob_sids, conn=conn)
        conn.commit()
    except Exception as e:
        app.logger.error(f"Error in auto_submit_expired_exams: {e}")
    finally:
        conn.close()



def process_cbt_question_image(q, class_, section, subject, chapter, output_dir=None):
    """
    Unified automatic diagram & image insertion pipeline for CBT questions.
    Feature parity with descriptive paper generator:
      1. Schemdraw: Electrical circuits (resistors, switches, capacitors, RLC, logic gates)
      2. RDKit: 2D Chemical structures from SMILES or compound names
      3. NCERT Local Bank: Handcrafted & curriculum diagrams
      4. Wikimedia Commons: Live API diagram search and caching
      5. Fallback: Clean styled callout placeholder image
    Returns relative path within /static/ (e.g. 'images/generated/...' or 'images/ncert/...')
    """
    if not isinstance(q, dict):
        return None
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if not output_dir:
        output_dir = os.path.join(script_dir, 'static', 'images', 'generated')
    os.makedirs(output_dir, exist_ok=True)
    clean_cls = re.sub(r'[^a-zA-Z0-9]', '', str(class_ or ''))
    clean_sec = re.sub(r'[^a-zA-Z0-9]', '', str(section or ''))
    clean_sub = re.sub(r'[^a-zA-Z0-9]', '', str(subject or ''))
    uid = uuid.uuid4().hex[:8]
    # 0. OFFLINE DIAGRAM SPEC (highest priority when question carries `diagram`)
    if q.get('diagram') or q.get('diagram_json'):
        try:
            from diagrams import render_diagram
            diag_spec = q.get('diagram') or q.get('diagram_json')
            d_res = render_diagram(diag_spec, context_info=f"CBT {class_} {subject}")
            if d_res.ok and d_res.path and os.path.exists(d_res.path):
                filename = f"cbt_diag_{clean_cls}_{clean_sec}_{clean_sub}_{uid}.png"
                out_path = os.path.join(output_dir, filename)
                shutil.copyfile(str(d_res.path), out_path)
                return f"images/generated/{filename}"
            return None
        except Exception as e:
            app.logger.warning(f"Error rendering offline CBT diagram: {e}")
            return None
    # 1. ELECTRICAL CIRCUIT (Schemdraw)
    circuit_type = q.get('circuit_type') or q.get('params', {}).get('circuit_type')
    is_circuit_cat = str(q.get('image_category', '')).lower() == 'circuit'
    q_text_lower = str(q.get('question', '')).lower()
    has_circuit_words = any(w in q_text_lower for w in ['circuit diagram', 'given circuit', 'resistors in series', 'resistors in parallel', 'wheatstone bridge', 'schematic diagram'])
    if circuit_type or is_circuit_cat or (has_circuit_words and ('physics' in str(subject).lower() or 'science' in str(subject).lower())):
        c_type = circuit_type or ('parallel_resistors' if 'parallel' in q_text_lower else 'series_resistors')
        params = q.get('params') or {}
        filename = f"cbt_circuit_{clean_cls}_{clean_sec}_{clean_sub}_{uid}.png"
        out_path = os.path.join(output_dir, filename)
        try:
            res_c = image_handler.generate_circuit(c_type, params, out_path)
            if res_c and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                return f"images/generated/{filename}"
        except Exception as e:
            app.logger.warning(f"Error generating CBT circuit diagram: {e}")
    # 2. CHEMISTRY MOLECULE STRUCTURE (RDKit)
    smiles_val = q.get('smiles') or q.get('compound_name') or q.get('params', {}).get('smiles') or q.get('params', {}).get('compound_name')
    if smiles_val and str(smiles_val).startswith('__smiles__'):
        smiles_val = smiles_val[10:]
    is_chem_cat = str(q.get('image_category', '')).lower() == 'chemistry'
    if smiles_val or is_chem_cat:
        chem_id = smiles_val or q.get('image_prompt') or q.get('image_keywords')
        if isinstance(chem_id, list) and chem_id:
            chem_id = chem_id[0]
        if chem_id:
            filename = f"cbt_chem_{clean_cls}_{clean_sec}_{clean_sub}_{uid}.png"
            out_path = os.path.join(output_dir, filename)
            try:
                res_m = image_handler.generate_molecule_structure(str(chem_id), out_path)
                if res_m and os.path.exists(res_m) and os.path.getsize(res_m) > 0:
                    return f"images/generated/{filename}"
            except Exception as e:
                app.logger.warning(f"Error generating CBT molecular structure: {e}")
    # 3. DIAGRAMS (NCERT Image Bank -> Wikimedia Commons API)
    kws = q.get('image_keywords') or []
    if isinstance(kws, str):
        kws = [kws]
    if not kws and q.get('image_prompt'):
        kws = [q['image_prompt']]
    # Infer keywords from question text if explicitly visual
    needs_img = q.get('needs_image') or bool(kws) or any(phrase in q_text_lower for phrase in ['in the given diagram', 'in the figure below', 'shown in the figure', 'refer to the diagram', 'label the diagram', 'identify the part in the diagram'])
    if needs_img and not kws:
        kws = [str(chapter or subject)]
    if kws:
        try:
            # 3a. Search Local NCERT Bank
            matched_bank = image_handler.find_from_bank(kws)
            if matched_bank and os.path.exists(matched_bank):
                matched_norm = matched_bank.replace('\\', '/')
                if 'static/' in matched_norm:
                    return matched_norm.split('static/', 1)[1]
                return matched_norm
        except Exception as e:
            app.logger.warning(f"Error searching image bank for CBT: {e}")
        try:
            # 3b. Fetch from Wikimedia Commons API
            matched_wiki = image_handler.fetch_and_save_wikimedia_diagram(kws, topic=chapter, class_=class_, subject=subject)
            if matched_wiki and os.path.exists(matched_wiki):
                matched_norm = matched_wiki.replace('\\', '/')
                if 'static/' in matched_norm:
                    return matched_norm.split('static/', 1)[1]
                return matched_norm
        except Exception as e:
            app.logger.warning(f"Error fetching Wikimedia diagram for CBT: {e}")
    # 4. FALLBACK CALLOUT PLACEHOLDER (Only if an image was genuinely needed/requested)
    if needs_img and kws:
        try:
            kw_text = ", ".join([str(k) for k in kws[:3]]) if isinstance(kws, list) else str(kws)
            filename = f"cbt_ph_{clean_cls}_{clean_sec}_{uid}.png"
            out_path = os.path.join(output_dir, filename)
            from PIL import Image, ImageDraw
            img = Image.new('RGB', (460, 90), color='#f8fafc')
            draw = ImageDraw.Draw(img)
            draw.rectangle([1, 1, 458, 88], outline='#c7d2fe', width=2)
            draw.rectangle([4, 4, 455, 85], fill='#eef2ff')
            draw.text((20, 22), '[ DIAGRAM PLACEHOLDER ]', fill='#3730a3')
            draw.text((20, 48), f"Reference: {kw_text[:45]}", fill='#6366f1')
            img.save(out_path, format='PNG')
            if os.path.exists(out_path):
                return f"images/generated/{filename}"
        except Exception as e:
            app.logger.warning(f"Error generating CBT placeholder image: {e}")
    return None



def _fetch_paper_questions(c, class_, subject, test_no, section=''):
    clean_cls = str(class_ or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
    sec = str(section or '').strip()
    subj = str(subject or '').strip()
    tno = str(test_no or '').strip()
    c.execute("""
        SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
               q.option_a, q.option_b, q.option_c, q.option_d,
               q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image, q.correct_answer,
               q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
               CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END as question_type,
               GROUP_CONCAT(qa.answer_text, ' | ') as alternate_answers
        FROM questions q
        LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0
        WHERE (q.class=? OR q.class=? OR q.class LIKE ?)
          AND (? = '' OR q.section=? OR q.section LIKE ?)
          AND (LOWER(q.subject)=LOWER(?) OR q.subject LIKE ?)
          AND (? = '' OR q.test_no=? OR q.chapter=? OR q.test_no LIKE ? OR q.chapter LIKE ?)
        GROUP BY q.id
        ORDER BY q.id
    """, (class_, clean_cls, f"%{clean_cls}%",
          sec, sec, f"%{sec}%",
          subj, f"%{subj}%",
          tno, tno, tno, f"%{tno}%", f"%{tno}%"))
    questions = [dict(r) for r in c.fetchall()]
    if not questions:
        c.execute("""
            SELECT q.id, q.class, q.section, q.subject, q.question, q.question_hi,
                   q.option_a, q.option_b, q.option_c, q.option_d,
                   q.option_a_image, q.option_b_image, q.option_c_image, q.option_d_image, q.correct_answer,
                   q.image_path, q.diagram_json, q.test_no, q.chapter, q.approved,
                   CASE WHEN q.question_type IS NULL OR trim(q.question_type) = '' THEN 'MCQ' ELSE q.question_type END as question_type,
                   GROUP_CONCAT(qa.answer_text, ' | ') as alternate_answers
            FROM questions q
            LEFT JOIN question_answers qa ON q.id = qa.question_id AND qa.is_primary = 0
            WHERE (LOWER(q.class)=LOWER(?) OR LOWER(q.class)=LOWER(?) OR q.class LIKE ?)
              AND (LOWER(q.subject)=LOWER(?) OR q.subject LIKE ?)
            GROUP BY q.id
            ORDER BY q.id
        """, (class_, clean_cls, f"%{clean_cls}%", subj, f"%{subj}%"))
        questions = [dict(r) for r in c.fetchall()]
    for q in questions:
        q['diagram'] = _deserialize_diagram_json(q.get('diagram_json'))
    return questions



def _group_questions_by_type(questions):
    grouped = {
        'mcq': [],
        'true_false': [],
        'fill_blank': [],
        'one_word': [],
        'other': []
    }
    for q in questions:
        raw_type = (q.get('question_type') or 'MCQ').strip().lower().replace('-', '_')
        if 'true' in raw_type or 'tf' in raw_type:
            grouped['true_false'].append(q)
        elif 'fill' in raw_type or 'blank' in raw_type:
            grouped['fill_blank'].append(q)
        elif 'one' in raw_type or 'word' in raw_type:
            grouped['one_word'].append(q)
        elif 'mcq' in raw_type or 'choice' in raw_type:
            grouped['mcq'].append(q)
        else:
            grouped['other'].append(q)
    return grouped



def latex_to_html_math(text):
    """
    Converts LaTeX math expressions into native HTML formatting (fractions, square roots,
    Greek symbols, exponents, subscripts) suitable for MS Word (.doc) document export.
    """
    if not text or not isinstance(text, str):
        return text

    # ── mhchem \ce{...} chemical equations → HTML ─────────────────────────────

    def _convert_ce(m):
        eq = m.group(1)
        # State symbols: (s) (l) (g) (aq) → subscript
        eq = re.sub(r'\(s\)', '<sub>(s)</sub>', eq)
        eq = re.sub(r'\(l\)', '<sub>(l)</sub>', eq)
        eq = re.sub(r'\(g\)', '<sub>(g)</sub>', eq)
        eq = re.sub(r'\(aq\)', '<sub>(aq)</sub>', eq)
        # Arrows
        eq = eq.replace('<=>', ' &#8652; ')   # ⇌ equilibrium
        eq = eq.replace('->', ' &rarr; ')      # →
        eq = eq.replace('<-', ' &larr; ')      # ←
        # Ion charges: Fe^{2+} → Fe<sup>2+</sup>
        eq = re.sub(r'\^\{([^}]+)\}', r'<sup>\1</sup>', eq)
        eq = re.sub(r'\^([+\-\d])', r'<sup>\1</sup>', eq)
        # Subscripts: numeric digits after letter groups
        eq = re.sub(r'([A-Za-z)\]]+)(\d+)', r'\1<sub>\2</sub>', eq)
        # Electrons: e- → e<sup>-</sup>
        eq = re.sub(r'\be-\b', 'e<sup>-</sup>', eq)
        return eq
    text = re.sub(r'\\ce\{((?:[^{}]|\{[^{}]*\})+)\}', _convert_ce, text)
    replacements = [
        # Fractions: \frac{a}{b} -> inline fraction block
        (r'\\frac\{([^{}]+)\}\{([^{}]+)\}', r'<span style="display:inline-block;vertical-align:-0.4em;text-align:center;margin:0 2px;"><span style="border-bottom:1px solid #000;display:block;padding:0 2px;font-size:0.9em;">\1</span><span style="display:block;padding:0 2px;font-size:0.9em;">\2</span></span>'),
        # Square root: \sqrt{x}
        (r'\\sqrt\{([^{}]+)\}', r'&radic;<span style="border-top:1px solid #000;padding-top:1px;margin-left:1px;">\1</span>'),
        # Math functions (render as text)
        (r'\\int', '&#8747;'),
        (r'\\sum', '&#8721;'),
        (r'\\prod', '&#8719;'),
        (r'\\lim', 'lim'),
        (r'\\sin', 'sin'),
        (r'\\cos', 'cos'),
        (r'\\tan', 'tan'),
        (r'\\cot', 'cot'),
        (r'\\sec', 'sec'),
        (r'\\cosec|\\csc', 'cosec'),
        (r'\\log', 'log'),
        (r'\\ln', 'ln'),
        (r'\\hat\{([^{}]+)\}', r'\1&#x0302;'),
        # Vectors & bold text: \vec{E}, \mathbf{B}
        (r'\\vec\{([^{}]+)\}', r'<b>\1&#8407;</b>'),
        (r'\\mathbf\{([^{}]+)\}', r'<b>\1</b>'),
        (r'\\text\{([^{}]+)\}', r'\1'),
        # Spacing
        (r'\\[,;]', ' '),
        (r'\\quad', '&nbsp;&nbsp;'),
        # Proportional to
        (r'\\propto', '&prop;'),
        # Greek capital letters
        (r'\\Phi', '&Phi;'),
        (r'\\Psi', '&Psi;'),
        (r'\\Sigma', '&Sigma;'),
        (r'\\Pi', '&Pi;'),
        (r'\\Omega', '&Omega;'),
        (r'\\Gamma', '&Gamma;'),
        (r'\\Theta', '&Theta;'),
        (r'\\Lambda', '&Lambda;'),
        (r'\\Delta', '&Delta;'),
        # Greek lowercase letters
        (r'\\alpha', '&alpha;'),
        (r'\\beta', '&beta;'),
        (r'\\gamma', '&gamma;'),
        (r'\\delta', '&delta;'),
        (r'\\varepsilon_0|\\epsilon_0', '&epsilon;<sub>0</sub>'),
        (r'\\varepsilon|\\epsilon', '&epsilon;'),
        (r'\\theta', '&theta;'),
        (r'\\lambda', '&lambda;'),
        (r'\\mu_0', '&mu;<sub>0</sub>'),
        (r'\\mu', '&mu;'),
        (r'\\pi', '&pi;'),
        (r'\\rho', '&rho;'),
        (r'\\sigma', '&sigma;'),
        (r'\\tau', '&tau;'),
        (r'\\chi_m|\\chi', '&chi;'),
        (r'\\phi', '&phi;'),
        (r'\\omega', '&omega;'),
        (r'\\infty', '&infin;'),
        # Operators & symbols
        (r'\\pm', '&plusmn;'),
        (r'\\times', '&times;'),
        (r'\\div', '&divide;'),
        (r'\\leq?', '&le;'),
        (r'\\geq?', '&ge;'),
        (r'\\neq', '&ne;'),
        (r'\\approx', '&approx;'),
        (r'\\degree|(?<=\^)\\circ', '&deg;'),
        (r'\\cdot', '&middot;'),
        (r'\\rightarrow|\\to', '&rarr;'),
        (r'\\leftarrow', '&larr;'),
        (r'\\leftrightarrow', '&harr;'),
        (r'\\Rightarrow', '&rArr;'),
    ]

    def replace_exp(m):
        return f"{m.group(1)}<sup>{m.group(2)}</sup>"

    def replace_sub(m):
        return f"{m.group(1)}<sub>{m.group(2)}</sub>"
    result = text
    for _ in range(3):
        for pattern, repl in replacements:
            result = re.sub(pattern, repl, result)
    result = re.sub(r'([a-zA-Z0-9&;\>\}\)]+)\^\{([^}]+)\}', replace_exp, result)
    result = re.sub(r'([a-zA-Z0-9&;\>\}\)]+)\^([0-9a-zA-Z])', replace_exp, result)
    result = re.sub(r'([a-zA-Z0-9&;\>\}\)]+)_\{([^}]+)\}', replace_sub, result)
    result = re.sub(r'([a-zA-Z0-9&;\>\}\)]+)_([0-9a-zA-Z])', replace_sub, result)
    result = re.sub(r'\\\[|\\\]|\\\(|\\\)', '', result)
    result = re.sub(r'\$\$|\$', '', result)
    return result



def save_paper_to_repository(paper_data, class_, section, subject, exam_type, teacher_name, meta=None, paper_type=None):
    """
    Saves generated paper into structured folder hierarchy:
    paper/Class_<N>/Section_<X>/<class>_<section>_<subject>_<paper_type>_<exam>_<teacher>_<timestamp>_<id>.docx / .doc
    Generates circuits, checks image bank, and creates DOCX and HTML documents.
    """
    def _safe_slug(val, fallback):
        cleaned = re.sub(r'[^A-Za-z0-9_-]+', '_', str(val or fallback).strip()).strip('_')
        return cleaned or fallback

    clean_cls = _safe_slug(class_, 'General')
    clean_sec = _safe_slug(section, 'A')
    clean_sub = _safe_slug(subject, 'Subject')
    clean_exam = _safe_slug(exam_type, 'Exam')
    clean_teacher = _safe_slug(teacher_name, 'Teacher')
    meta_info = meta or {}
    paper_type = paper_type or meta_info.get('paper_type') or 'Descriptive Paper'
    clean_paper_type = _safe_slug(paper_type, 'Descriptive_Paper')
    is_graded = meta_info.get('is_graded') if 'is_graded' in meta_info else (paper_type in ('Descriptive Paper', 'DPP'))
    cls_folder = f"Class_{clean_cls}"
    sec_folder = f"Section_{clean_sec}"
    rel_dir = os.path.join('paper', cls_folder, sec_folder)
    abs_dir = os.path.join(app.root_path, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    # 1. Process question images (circuits with schemdraw, NCERT image bank, placeholders)
    try:
        image_handler.process_question_images(paper_data, output_dir=abs_dir)
    except Exception as e:
        app.logger.error(f"Error processing question images: {e}")
    # Ensure any question referencing image_path also carries base64 for web preview & .doc HTML embedding
    if isinstance(paper_data, dict):
        for sec in paper_data.get('sections', []):
            for q in sec.get('questions', []):
                img_path = q.get('image_path')
                if img_path and not q.get('image_base64'):
                    cand_img = img_path if os.path.isabs(img_path) else os.path.join(app.root_path, img_path.lstrip('/\\'))
                    if os.path.exists(cand_img) and os.path.getsize(cand_img) > 0:
                        try:
                            ext = os.path.splitext(cand_img)[1].lower().lstrip('.')
                            mime = 'image/svg+xml' if ext == 'svg' else ('image/jpeg' if ext == 'jpg' else f'image/{ext or "png"}')
                            with open(cand_img, 'rb') as imf:
                                q['image_base64'] = f"data:{mime};base64,{base64.b64encode(imf.read()).decode()}"
                        except Exception:
                            pass
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    unique_tag = uuid.uuid4().hex[:4]
    base_filename = f"{clean_cls}_{clean_sec}_{clean_sub}_{clean_paper_type}_{clean_exam}_{clean_teacher}_{stamp}_{unique_tag}"
    filename = f"{base_filename}.doc"
    abs_file_path = os.path.join(abs_dir, filename)
    rel_link = f"Class_{clean_cls}/Section_{clean_sec}/{filename}"
    meta_full = {
        'school_name': meta_info.get('school_name') or get_setting('school_name', 'RRB Group of Schools'),
        'school_address': meta_info.get('school_address') or get_setting('school_address', ''),
        'academic_session': meta_info.get('academic_session') or get_setting('academic_session', ''),
        'exam_type': exam_type,
        'paper_type': paper_type,
        'is_graded': is_graded,
        'class': class_,
        'subject': subject,
        'topic': meta_info.get('topic') or meta_info.get('topics') or '',
        'full_syllabus': meta_info.get('full_syllabus', False),
        'duration': meta_info.get('duration') or '3 Hours',
        'max_marks': meta_info.get('max_marks') or ('30' if is_graded else ''),
        'teacher_name': (teacher_name or 'Teacher').strip(),
        'logo_path': meta_info.get('logo_path') or get_setting('logo_path', '')
    }
    # 2. Build native .docx using python-docx with formatting, circuits, and highlighted placeholders
    docx_filename = f"{base_filename}.docx"
    abs_docx_path = os.path.join(abs_dir, docx_filename)
    docx_rel_link = f"Class_{clean_cls}/Section_{clean_sec}/{docx_filename}"
    try:
        image_handler.create_paper_docx(paper_data, meta_full, abs_docx_path)
    except Exception as e:
        app.logger.error(f"Error creating docx paper: {e}")
        docx_rel_link = None
    if meta is not None and isinstance(meta, dict):
        meta['_failed_diagrams'] = max(
            int(meta_full.get('_failed_diagrams') or 0),
            int(paper_data.get('_diagram_failures') or 0) if isinstance(paper_data, dict) else 0,
        )
    school_name = meta_full['school_name']
    school_addr = meta_full['school_address']
    academic_sess = meta_full['academic_session']
    duration = meta_full['duration']
    max_marks = meta_full['max_marks']
    topic_str = str(meta_full['topic']).strip()
    is_full_syl = meta_full['full_syllabus'] in (True, 'yes', 'true', '1') or topic_str.lower() in ('full syllabus', 'complete syllabus', 'all chapters', 'whole syllabus', 'none', '')

    def _format_html_code_and_math(text_val):
        if not text_val:
            return ""
        s = str(text_val)
        # 1. Parse multi-line code blocks ```lang ... ```
        code_pat = re.compile(r'```(?:([a-zA-Z0-9_+-]+))?\s*\n?(.*?)\n?```', re.DOTALL)
        code_blocks = []

        def _stash_code(m):
            lang = (m.group(1) or '').strip().upper()
            lang_badge = f"<div style='background:#1e1b4b;color:#a5b4fc;font-size:7.5pt;font-weight:bold;padding:1px 8px;display:inline-block;border-radius:3px 3px 0 0;'>{lang}</div>" if lang else ""
            escaped_code = m.group(2).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            code_blocks.append(f"<div style='margin:6px 0;'>{lang_badge}<pre style='background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #4f46e5;border-radius:4px;padding:8px 12px;font-family:\"Consolas\",\"Courier New\",monospace;font-size:9.5pt;line-height:1.4;white-space:pre-wrap;overflow-x:auto;margin:0;text-align:left;color:#0f172a;'><code>{escaped_code}</code></pre></div>")
            return f"__CODE_BLOCK_{len(code_blocks)-1}__"
        s_stashed = code_pat.sub(_stash_code, s)
        # 2. Parse inline code `...`
        inline_code_pat = re.compile(r'`([^`\n]+)`')
        inline_blocks = []

        def _stash_inline(m):
            escaped = m.group(1).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            inline_blocks.append(f"<code style='background:#f1f5f9;color:#1e1b4b;border:1px solid #cbd5e1;padding:1px 4px;border-radius:3px;font-family:\"Consolas\",\"Courier New\",monospace;font-size:9.5pt;font-weight:600;'>{escaped}</code>")
            return f"__INLINE_CODE_{len(inline_blocks)-1}__"
        s_stashed = inline_code_pat.sub(_stash_inline, s_stashed)
        # 3. Convert math & chemistry on remaining text
        s_math = latex_to_html_math(s_stashed)
        # 4. Restore code blocks & inline code
        for idx, cb in enumerate(code_blocks):
            s_math = s_math.replace(f"__CODE_BLOCK_{idx}__", cb)
        for idx, ib in enumerate(inline_blocks):
            s_math = s_math.replace(f"__INLINE_CODE_{idx}__", ib)
        return s_math
    sections_html = ""
    if isinstance(paper_data, dict) and 'sections' in paper_data:
        for sec in paper_data.get('sections', []):
            label = _format_html_code_and_math(sec.get('section_label', ''))
            title = _format_html_code_and_math(sec.get('section_title', ''))
            instruction = _format_html_code_and_math(sec.get('instruction', ''))
            sections_html += f"<h3 class='sec-banner' style='margin-top:16px;color:#1e1b4b;border-bottom:1px solid #ddd;padding-bottom:4px;page-break-after:avoid;'>{label}: {title}</h3>"
            if instruction:
                sections_html += f"<p style='font-style:italic;color:#555;margin-bottom:8px;page-break-after:avoid;'>Note: {instruction}</p>"
            for q in sec.get('questions', []):
                q_num = q.get('number', '')
                q_text = _format_html_code_and_math(q.get('question', ''))
                marks_badge = f"<span style='float:right;font-weight:bold;color:#475569;'>[{sec.get('marks_per_question', 1)}M]</span>" if is_graded else ""
                sections_html += f"<div class='q-item' style='margin-bottom:10px;page-break-inside:avoid;'><strong>Q{q_num}.</strong> {q_text} {marks_badge}</div>"
                # Render generated circuit / NCERT image or placeholder in HTML doc
                img_b64_doc = q.get('image_base64')
                if not img_b64_doc and q.get('image_path'):
                    _cand_doc_img = q['image_path'] if os.path.isabs(q['image_path']) else os.path.join(app.root_path, str(q['image_path']).lstrip('/\\'))
                    if os.path.exists(_cand_doc_img) and os.path.getsize(_cand_doc_img) > 0:
                        try:
                            _ext = os.path.splitext(_cand_doc_img)[1].lower().lstrip('.')
                            _mime = 'image/svg+xml' if _ext == 'svg' else ('image/jpeg' if _ext == 'jpg' else f'image/{_ext or "png"}')
                            with open(_cand_doc_img, 'rb') as _imf:
                                img_b64_doc = f"data:{_mime};base64,{base64.b64encode(_imf.read()).decode()}"
                        except Exception:
                            pass
                if img_b64_doc:
                    sections_html += f"<div style='text-align:center;margin:8px 0;'><img src='{img_b64_doc}' style='max-width:320px;max-height:220px;' alt='Diagram'></div>"
                elif q.get('image_placeholder'):
                    sections_html += f"<div style='background:#fef08a;color:#854d0e;padding:6px 12px;border-radius:4px;display:inline-block;font-weight:bold;margin:6px 0;'>[IMAGE NEEDED: {q['image_placeholder']}]</div>"
                elif q.get('needs_image'):
                    sections_html += f"<div style='background:#fef08a;color:#854d0e;padding:6px 12px;border-radius:4px;display:inline-block;font-weight:bold;margin:6px 0;'>[IMAGE NEEDED: Diagram for Question {q_num}]</div>"
                opts = q.get('options', [])
                if opts:
                    sections_html += "<ul style='list-style-type:none;padding-left:15px;margin-top:4px;'>"
                    for opt in opts:
                        opt_text = _format_html_code_and_math(opt)
                        sections_html += f"<li style='margin-bottom:2px;'>{opt_text}</li>"
                    sections_html += "</ul>"
                sub_qs = q.get('sub_questions', [])
                if sub_qs:
                    sections_html += "<ol style='padding-left:20px;margin-top:4px;'>"
                    for sq in sub_qs:
                        sq_raw = sq if isinstance(sq, str) else sq.get('question', '')
                        sq_text = _format_html_code_and_math(sq_raw)
                        sections_html += f"<li>{sq_text}</li>"
                    sections_html += "</ol>"
    topic_html_line = f"<div style='font-size:10pt;font-weight:bold;color:#475569;margin-top:2px;'>TOPIC / CHAPTER: {topic_str}</div>" if (not is_full_syl and topic_str) else ""
    exam_header_title = f"{paper_type.upper()}{' — ' + exam_type.upper() if exam_type and exam_type.lower() != paper_type.lower() else ''}{f' (Academic Session: {academic_sess})' if academic_sess else ''}"
    marks_header_td = f"<td align='right'>Maximum Marks (MM): {max_marks}</td>" if is_graded and max_marks else "<td></td>"
    doc_html = f"""<html xmlns:o='urn:schemas-microsoft-com:office:office' xmlns:w='urn:schemas-microsoft-com:office:word' xmlns='http://www.w3.org/TR/REC-html40'>
<head><meta charset='utf-8'><title>{subject} {paper_type}</title>
<style>
body {{ font-family: Arial, 'Times New Roman', serif; font-size: 11pt; line-height: 1.45; margin: 20px; color: #000; }}
.header {{ text-align: center; margin-bottom: 16px; border-bottom: 2px solid #000; padding-bottom: 10px; }}
.p-school {{ font-size: 16pt; font-weight: bold; text-transform: uppercase; color: #1e1b4b; margin-bottom: 2px; }}
.p-addr {{ font-size: 9.5pt; color: #475569; margin-bottom: 4px; }}
.p-exam {{ font-size: 11pt; font-weight: bold; margin-bottom: 2px; }}
.p-cls {{ font-size: 11pt; font-weight: bold; color: #1e1b4b; }}
pre, code {{ font-family: 'Consolas', 'Courier New', monospace; }}
@media print {{ body {{ margin: 10mm; }} .q-item {{ page-break-inside: avoid; }} .sec-banner {{ page-break-after: avoid; }} }}
</style>
</head>
<body>
<div class='header'>
    <div class='p-school'>{school_name}</div>
    {f"<div class='p-addr'>{school_addr}</div>" if school_addr else ""}
    <div class='p-exam'>{exam_header_title}</div>
    <div class='p-cls'>CLASS: {class_} &nbsp;|&nbsp; SUBJECT: {subject.upper()}</div>
    {topic_html_line}
</div>
<table width='100%' style='margin-bottom:15px;font-weight:bold;font-size:10pt;border-top:1px solid #000;border-bottom:1px solid #000;padding:5px 0;'>
    <tr>
        <td>Time Allowed: {duration}</td>
        {marks_header_td}
    </tr>
    <tr>
        <td>Teacher: {(teacher_name or 'Teacher').strip()}</td>
        <td align='right'>Date: {datetime.datetime.now().strftime('%d/%m/%Y')}</td>
    </tr>
</table>
{sections_html}
<div style='margin-top:30px;text-align:center;font-size:9pt;font-style:italic;color:#666;border-top:1px solid #ccc;padding-top:8px;'>
    *** End of {paper_type} ***<br>Generated by RRB CBT &nbsp;&middot;&nbsp; {_html.escape(get_site_config()['developer_credit'])}
</div>
</body>
</html>"""
    try:
        with open(abs_file_path, 'w', encoding='utf-8') as f:
            f.write(doc_html)
    except Exception as e:
        app.logger.error(f"Error saving paper doc: {e}")
    return abs_file_path, filename, rel_link, docx_rel_link



def save_paper_questions_to_bank(paper_data, board, class_num, subject, chapter='', approved=1):
    """
    Save generated paper questions that have diagrams/images (circuits, molecules,
    NCERT diagrams, Wikimedia figures, etc.) into question_bank_items so they can
    be reused directly in the Question Bank without needing to regenerate them from AI.
    """
    if not isinstance(paper_data, dict) or 'sections' not in paper_data:
        return 0
    saved_count = 0
    script_dir = os.path.dirname(os.path.abspath(__file__))
    now = datetime.datetime.now().isoformat()
    try:
        conn = get_db()
        c = conn.cursor()
        for sec in paper_data.get('sections', []):
            sec_title = sec.get('section_title', '')
            for q in sec.get('questions', []):
                q_text = (q.get('question') or '').strip()
                if not q_text:
                    continue
                raw_img = (q.get('image_path') or '').strip()
                img_path_rel = ''
                if raw_img:
                    norm = raw_img.replace('\\', '/')
                    if 'static/' in norm:
                        img_path_rel = 'static/' + norm.split('static/', 1)[1]
                    elif 'question_bank_images/' in norm:
                        img_path_rel = 'question_bank_images/' + norm.split('question_bank_images/', 1)[1]
                    elif os.path.isabs(raw_img) and os.path.exists(raw_img):
                        try:
                            img_path_rel = os.path.relpath(raw_img, script_dir).replace('\\', '/')
                        except Exception:
                            img_path_rel = raw_img
                    else:
                        img_path_rel = raw_img
                opts = q.get('options') or []
                if opts and len(opts) >= 2:
                    q_type = 'MCQ'
                elif 'numerical' in sec_title.lower():
                    q_type = 'Numerical'
                elif 'coding' in sec_title.lower() or 'program' in sec_title.lower():
                    q_type = 'Coding'
                else:
                    q_type = 'Descriptive'
                opts_json = json.dumps(opts) if opts else '[]'
                ans = str(q.get('answer') or q.get('correct_answer') or '')
                diag_json = _serialize_diagram_json(q.get('diagram') or q.get('diagram_json'))
                # Check if exact question already exists in question_bank_items
                c.execute("""
                    SELECT id, image_path, diagram_json FROM question_bank_items 
                    WHERE class=? AND LOWER(subject)=LOWER(?) AND raw_question_text=?
                    LIMIT 1
                """, (str(class_num), str(subject), q_text))
                row = c.fetchone()
                if row:
                    # Update image_path or diagram_json if previously missing
                    if (img_path_rel and not row['image_path']) or (diag_json and not row['diagram_json']):
                        c.execute("""
                            UPDATE question_bank_items 
                            SET image_path=COALESCE(NULLIF(image_path,''), ?),
                                diagram_json=COALESCE(NULLIF(diagram_json,''), ?),
                                approved=1, approved_by='auto_qp', approved_at=?
                            WHERE id=?
                        """, (img_path_rel, diag_json, now, row['id']))
                        saved_count += 1
                else:
                    # Insert into question bank: questions with diagrams or valuable generated questions
                    c.execute("""
                        INSERT INTO question_bank_items
                        (board, class, subject, chapter, question_type, raw_question_text,
                         raw_options, raw_answer, image_path, diagram_json, ai_generated, approved,
                         approved_by, approved_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'auto_qp', ?)
                    """, (board, str(class_num), str(subject), chapter or 'General Syllabus',
                          q_type, q_text, opts_json, ans, img_path_rel, diag_json, approved, now))
                    saved_count += 1
        conn.commit()
        conn.close()
    except Exception as e:
        app.logger.warning(f"Error auto-saving paper questions to Question Bank: {e}")
    return saved_count



def sync_student_coding_results(student_id, conn=None):
    """
    Recalculates total coding score for a student and updates the results reporting table.
    """
    close_db = False
    if conn is None:
        conn = get_db()
        close_db = True
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
        student = c.fetchone()
        if not student:
            return
        test_no = student['test_no'] or ''
        clean_cls = (student['class'] or '').replace('th','').replace('st','').replace('nd','').replace('rd','').strip()
        c.execute("""SELECT id, total_marks FROM coding_questions
                     WHERE (class=? OR class LIKE ?) AND LOWER(subject)=LOWER(?) AND (test_no=? OR topic=? OR test_no='') AND approved=1""",
                  (student['class'], f"%{clean_cls}%", student['subject'], test_no, test_no))
        approved_qs = c.fetchall()
        if not approved_qs:
            return
        total_test_marks = sum(float(q['total_marks'] or 10.0) for q in approved_qs) or 10.0
        total_q_count = len(approved_qs)
        approved_qids = [q['id'] for q in approved_qs]
        placeholders = ','.join(['?'] * len(approved_qids))
        c.execute(f"""SELECT SUM(marks_awarded) as total_score FROM coding_submissions
                       WHERE student_id=? AND question_id IN ({placeholders})""",
                   [student_id] + approved_qids)
        row_score = c.fetchone()
        score_sum = float(row_score['total_score']) if (row_score and row_score['total_score'] is not None) else 0.0
        percentage = round((score_sum / total_test_marks) * 100, 2)
        _save_or_update_result(c, student_id, student['name'], student['class'], student['section'],
                               student['subject'], score_sum, total_q_count, percentage, test_no)
        conn.commit()
    except Exception as e:
        app.logger.error(f"Error in sync_student_coding_results: {e}")
    finally:
        if close_db:
            conn.close()



def render_unmatched_answers_view(test_no, is_admin=True):
    conn = get_db()
    c = conn.cursor()
    # Find all typed questions for this test_no
    c.execute("""SELECT id, question, question_type, class, subject
                 FROM questions
                 WHERE (test_no=? OR chapter=?) AND question_type IN ('one_word', 'fill_blank')
                 ORDER BY id ASC""",
              (test_no, test_no))
    questions = [dict(r) for r in c.fetchall()]
    unmatched_list = []
    for q in questions:
        qid = q['id']
        q_type = q['question_type']
        # Get existing accepted answers
        answers_info = get_question_answers_for_question(c, qid)
        # Get all student responses for this question
        c.execute("""SELECT r.student_id, r.selected_option, s.name as student_name
                     FROM responses r
                     JOIN students s ON r.student_id = s.student_id
                     WHERE r.question_id=? AND r.selected_option IS NOT NULL AND r.selected_option != ''""",
                  (qid,))
        resps = [dict(r) for r in c.fetchall()]
        # Check which answers didn't match
        freq_map = {}
        for resp in resps:
            raw_ans = (resp['selected_option'] or '').strip()
            if not raw_ans:
                continue
            if q_type == 'one_word':
                c.execute("SELECT answer_text, normalized_text, is_primary FROM question_answers WHERE question_id=?", (qid,))
                qa_rows = [dict(r) for r in c.fetchall()]
                matched = evaluate_typed_answer(raw_ans, qa_rows, question_text=(q.get('question') or ''))
                if not matched:
                    key = (raw_ans, 0)
                    freq_map[key] = freq_map.get(key, 0) + 1
            elif q_type == 'fill_blank':
                # Check each blank
                blanks_dict = answers_info['blanks']
                answers_arr = []
                if raw_ans.startswith('[') and raw_ans.endswith(']'):
                    try:
                        answers_arr = json.loads(raw_ans)
                    except Exception:
                        answers_arr = [raw_ans]
                else:
                    answers_arr = [raw_ans]
                for b_idx in sorted(blanks_dict.keys()):
                    student_blank_val = answers_arr[b_idx - 1] if (b_idx - 1) < len(answers_arr) else ''
                    if student_blank_val:
                        matched = evaluate_typed_answer(student_blank_val, blanks_dict[b_idx]['all_accepted'], question_text=(q.get('question') or ''), blank_idx=b_idx)
                        if not matched:
                            key = (student_blank_val, b_idx)
                            freq_map[key] = freq_map.get(key, 0) + 1
        for (ans_text, b_idx), count in freq_map.items():
            unmatched_list.append({
                'question_id': qid,
                'question': q['question'],
                'question_type': q_type,
                'blank_index': b_idx,
                'student_answer': ans_text,
                'count': count,
                'current_primary': answers_info['primary']
            })
    # Sort by frequency DESC
    unmatched_list.sort(key=lambda x: x['count'], reverse=True)
    conn.close()
    return render_template(
        'unmatched_answers.html',
        test_no=test_no,
        unmatched_list=unmatched_list,
        is_admin=is_admin
    )

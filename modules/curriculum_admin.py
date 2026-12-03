"""Admin Curriculum, Board Blueprint & Export Management routes."""

import base64
import datetime
import html as _html
import io
import json
import os
import re
from urllib.parse import urlencode

from flask import Response, jsonify, render_template, request, send_file, session

import curriculum_data
from core.auth import admin_required
from core.database import get_db, get_setting, get_site_config, log_audit_event
from core.extensions import BASE_DIR, app
from core.utils import (
    _deserialize_diagram_json,
    _serialize_diagram_json,
    latex_to_html_math,
    save_question_with_answers,
)
from curriculum_blueprints import (
    _parse_class_int,
    normalize_blueprint_board,
    resolve_section_attempt,
    seed_official_blueprints,
)
from diagrams import available_types, render_diagram, validate_diagram_spec
from diagrams.errors import DiagramSpecError
from docx_diagrams import add_diagram_below

try:
    import question_bank as _qb_math_helper
except Exception:
    _qb_math_helper = None


# Canonical mapping between blueprint section codes and question repository types
SECTION_TYPES = {
    'mcq': ('MCQ', ['MCQ', 'MULTIPLE CHOICE']),
    'ar':  ('Assertion - Reason', ['AR', 'ASSERTION_REASON', 'ASSERTION-REASON', 'ASSERTION REASON']),
    'fib': ('Fill in the Blank', ['FIB', 'FILL_IN_BLANK', 'FILL_BLANK', 'FILL IN THE BLANK']),
    'tf':  ('True / False', ['TF', 'TRUE_FALSE', 'TRUE/FALSE']),
    'vs':  ('Very Short Answer (VSA)', ['VSA', 'VS', 'VERY_SHORT', 'VERY SHORT ANSWER']),
    'sh':  ('Short Answer (SA)', ['SA', 'SH', 'SHORT', 'SHORT ANSWER']),
    'lg':  ('Long Answer (LA)', ['LA', 'LG', 'LONG', 'LONG ANSWER']),
    'cs':  ('Case Study', ['CASE_STUDY', 'CS', 'CASE STUDY', 'PASSAGE']),
}


def _normalize_section_type(raw_type: str) -> str:
    t = str(raw_type or '').strip().lower()
    if t in SECTION_TYPES:
        return t
    if t in ('custom', 'other', '__other__'):
        return 'custom'
    upper = t.upper()
    for code, (label, aliases) in SECTION_TYPES.items():
        if upper == label.upper() or upper in aliases or upper.replace('-', '_').replace(' ', '_') in aliases:
            return code
    return 'custom' if t else 'mcq'


def _section_type_label(code: str, custom_label: str = '') -> str:
    norm = _normalize_section_type(code)
    if norm == 'custom':
        lbl = str(custom_label or code or 'Custom Question Type').strip()
        return lbl if lbl.lower() not in ('custom', 'other', '__other__') else 'Custom Question Type'
    return SECTION_TYPES.get(norm, ('Questions', []))[0]


def _type_aliases_for(code: str, custom_label: str = '') -> list:
    norm = _normalize_section_type(code)
    if norm == 'custom':
        lbl = str(custom_label or code or '').strip().upper()
        return [lbl] if lbl and lbl not in ('CUSTOM', 'OTHER', '__OTHER__') else []
    return list(SECTION_TYPES.get(norm, ('MCQ', ['MCQ']))[1])


def _clean_cls(cls_val) -> str:
    raw = str(cls_val or '').strip()
    m = re.search(r'(\d{1,2})', raw)
    return m.group(1) if m else raw


def _blueprint_board_variants(board: str) -> list:
    b = str(board or '').strip()
    low = b.lower()
    if not low:
        return []
    if low in ('icse / isc', 'icse/isc', 'cisce'):
        return ['icse', 'isc', 'icse / isc', 'cisce']
    if 'state' in low or 'other' in low:
        return ['state / other board', 'state board', 'state', 'other']
    return [low]


def _syllabus_board_variants(board: str) -> list:
    b = str(board or '').strip()
    low = b.lower()
    if not low:
        return []
    if low in ('icse', 'isc', 'icse / isc', 'cisce'):
        return ['icse', 'isc', 'icse / isc', 'cisce']
    if 'state' in low or 'other' in low:
        return ['state / other board', 'state board', 'state', 'other']
    return [low]


def _subject_variants(subj: str) -> list:
    s = str(subj or '').strip().lower()
    if not s:
        return []
    aliases = curriculum_data.SUBJECT_ALIASES
    canonical = aliases.get(s, s)
    variants = {s, canonical}
    for k, v in aliases.items():
        if v == canonical or k == s:
            variants.add(k)
    return sorted(variants)


def _safe_filename(name: str, ext: str) -> str:
    stem = re.sub(r'[^A-Za-z0-9._-]+', '_', str(name or 'blueprint').strip()).strip('._-') or 'blueprint'
    return f"{stem[:80]}.{ext.lstrip('.')}"


def _compute_bp_totals(sections: list) -> tuple:
    """Compute blueprint section stats using effective attempt counts (supporting 'Attempt any N out of M')."""
    total_q = 0
    attempt_q = 0
    total_m = 0
    printed_m = 0
    enriched = []
    for sec in (sections or []):
        if not isinstance(sec, dict):
            continue
        raw_t = str(sec.get('type') or 'mcq').strip()
        code = _normalize_section_type(raw_t)
        custom_lbl = str(sec.get('custom_type') or sec.get('type_label') or (raw_t if code == 'custom' else '')).strip()
        type_lbl = _section_type_label(code, custom_lbl)
        cnt = max(0, int(sec.get('count') or 0))
        att = resolve_section_attempt(sec)
        mks = max(0, int(sec.get('marks') or 0))
        sub = att * mks
        p_sub = cnt * mks
        total_q += cnt
        attempt_q += att
        total_m += sub
        printed_m += p_sub
        item = {
            'label': str(sec.get('label') or 'Section A').strip(),
            'type': code,
            'type_label': type_lbl,
            'title': str(sec.get('title') or type_lbl).strip(),
            'count': cnt,
            'attempt': att,
            'marks': mks,
            'subtotal': sub,
            'printed_subtotal': p_sub,
            'instruction': str(sec.get('instruction') or '').strip(),
        }
        if code == 'custom':
            item['custom_type'] = type_lbl
        enriched.append(item)
    return enriched, total_q, total_m, attempt_q, printed_m


def _resolve_local_image_path(img_path: str) -> str:
    raw = str(img_path or '').strip().lstrip('/\\')
    if not raw:
        return ''
    candidates = [
        os.path.join(BASE_DIR, raw),
        os.path.join(BASE_DIR, 'static', raw),
        raw,
    ]
    for cand in candidates:
        if os.path.isfile(cand) and os.path.getsize(cand) > 0:
            return cand
    return ''


def _render_media_data_uri(diag_spec, image_path: str = '') -> str:
    """Render offline 2D diagram or resolve uploaded image into a base64 PNG/image data URI (fail-safe)."""
    try:
        if diag_spec:
            res = render_diagram(diag_spec)
            if res.ok and res.path and res.path.is_file():
                with open(res.path, 'rb') as f:
                    b64 = base64.b64encode(f.read()).decode('ascii')
                return f"data:image/png;base64,{b64}"
    except Exception:
        pass
    abs_img = _resolve_local_image_path(image_path)
    if abs_img:
        try:
            ext = os.path.splitext(abs_img)[1].lower().lstrip('.') or 'png'
            mime = 'jpeg' if ext == 'jpg' else ext
            with open(abs_img, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode('ascii')
            return f"data:image/{mime};base64,{b64}"
        except Exception:
            pass
    return ''


def _text_to_html(text: str) -> str:
    raw = str(text or '')
    if not raw:
        return ''
    try:
        return latex_to_html_math(raw)
    except Exception:
        return _html.escape(raw)


def _query_matching_questions(
    conn,
    board: str = '',
    class_level: str = '',
    subject: str = '',
    chapter: str = '',
    question_type: str = '',
    search: str = '',
    source_filter: str = 'all',
    limit: int = 200,
) -> list:
    """Query questions uniformly from both `questions` and `question_bank_items`."""
    c = conn.cursor()
    b_vars = _syllabus_board_variants(board)
    cls_clean = _clean_cls(class_level)
    s_vars = _subject_variants(subject)
    chap_q = str(chapter or '').strip().lower()
    qt_norm = str(question_type or '').strip().upper()
    qt_aliases = _type_aliases_for(qt_norm, qt_norm) if qt_norm else []
    q_kw = str(search or '').strip().lower()

    results = []

    if source_filter in ('all', 'questions'):
        sql_q = ["COALESCE(approved, 1) = 1"]
        params_q = []
        if b_vars:
            sql_q.append(f"(LOWER(TRIM(COALESCE(board, 'cbse'))) IN ({','.join(['?']*len(b_vars))}))")
            params_q.extend(b_vars)
        if cls_clean:
            sql_q.append("(TRIM(class) = ? OR LOWER(TRIM(class)) = ?)")
            params_q.extend([cls_clean, f"class {cls_clean}".lower()])
        if s_vars:
            sql_q.append(f"LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})")
            params_q.extend(s_vars)
        if chap_q:
            sql_q.append("LOWER(COALESCE(chapter, '')) LIKE ?")
            params_q.append(f"%{chap_q}%")
        if qt_aliases:
            sql_q.append(f"UPPER(TRIM(COALESCE(question_type, 'MCQ'))) IN ({','.join(['?']*len(qt_aliases))})")
            params_q.extend(qt_aliases)
        if q_kw:
            sql_q.append("(LOWER(question) LIKE ? OR LOWER(COALESCE(chapter, '')) LIKE ?)")
            params_q.extend([f"%{q_kw}%", f"%{q_kw}%"])

        rows = c.execute(
            f"""SELECT id, board, class, subject, chapter, question_type, question,
                       option_a, option_b, option_c, option_d, correct_answer,
                       explanation, image_path, diagram_json, approved
                FROM questions
                WHERE {' AND '.join(sql_q)}
                ORDER BY id DESC LIMIT ?""",
            (*params_q, int(limit)),
        ).fetchall()
        for r in rows:
            opts = [str(r[k]).strip() for k in ('option_a', 'option_b', 'option_c', 'option_d') if str(r[k] or '').strip()]
            diag = _deserialize_diagram_json(r['diagram_json'])
            results.append({
                'id': r['id'],
                'source': 'questions',
                'board': r['board'] or 'CBSE',
                'class_level': _clean_cls(r['class']),
                'subject': r['subject'] or '',
                'chapter': r['chapter'] or '',
                'question_type': (r['question_type'] or 'MCQ').upper(),
                'question': r['question'] or '',
                'options': opts,
                'answer': r['correct_answer'] or '',
                'explanation': r['explanation'] or '',
                'image_path': r['image_path'] or '',
                'diagram': diag,
                'approved': int(r['approved'] if r['approved'] is not None else 1),
                'created_at': '',
            })

    if source_filter in ('all', 'bank'):
        sql_b = ["1=1"]
        params_b = []
        if b_vars:
            sql_b.append(f"LOWER(TRIM(board)) IN ({','.join(['?']*len(b_vars))})")
            params_b.extend(b_vars)
        if cls_clean:
            sql_b.append("(TRIM(class) = ? OR LOWER(TRIM(class)) = ?)")
            params_b.extend([cls_clean, f"class {cls_clean}".lower()])
        if s_vars:
            sql_b.append(f"LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})")
            params_b.extend(s_vars)
        if chap_q:
            sql_b.append("LOWER(COALESCE(chapter, '')) LIKE ?")
            params_b.append(f"%{chap_q}%")
        if qt_aliases:
            sql_b.append(f"UPPER(TRIM(question_type)) IN ({','.join(['?']*len(qt_aliases))})")
            params_b.extend(qt_aliases)
        if q_kw:
            sql_b.append("(LOWER(raw_question_text) LIKE ? OR LOWER(COALESCE(chapter, '')) LIKE ?)")
            params_b.extend([f"%{q_kw}%", f"%{q_kw}%"])

        rows_b = c.execute(
            f"""SELECT id, board, class, subject, chapter, question_type, raw_question_text,
                       raw_options, raw_answer, image_path, diagram_json, approved, created_at
                FROM question_bank_items
                WHERE {' AND '.join(sql_b)}
                ORDER BY id DESC LIMIT ?""",
            (*params_b, int(limit)),
        ).fetchall()
        for r in rows_b:
            try:
                opts = json.loads(r['raw_options'] or '[]')
                if not isinstance(opts, list):
                    opts = []
            except Exception:
                opts = []
            diag = _deserialize_diagram_json(r['diagram_json'])
            results.append({
                'id': r['id'],
                'source': 'bank',
                'board': r['board'] or 'CBSE',
                'class_level': _clean_cls(r['class']),
                'subject': r['subject'] or '',
                'chapter': r['chapter'] or '',
                'question_type': (r['question_type'] or 'SA').upper(),
                'question': r['raw_question_text'] or '',
                'options': [str(o) for o in opts if str(o or '').strip()],
                'answer': r['raw_answer'] or '',
                'explanation': '',
                'image_path': r['image_path'] or '',
                'diagram': diag,
                'approved': int(r['approved'] or 0),
                'created_at': str(r['created_at'] or ''),
            })

    return results[:limit]


def _serialize_bp_row(row, conn=None) -> dict:
    try:
        raw_secs = json.loads(row['sections_json'] or '[]')
    except Exception:
        raw_secs = []
    sections, total_q, total_m, attempt_q, printed_m = _compute_bp_totals(raw_secs)
    ch_cnt = 0
    q_cnt = 0
    try:
        chs = curriculum_data.get_chapters_and_topics(row['class_level'], row['subject'], row['board'])
        ch_cnt = len(chs)
    except Exception:
        pass
    if conn is not None:
        try:
            q_cnt = len(_query_matching_questions(
                conn,
                board=row['board'],
                class_level=row['class_level'],
                subject=row['subject'],
                limit=500,
            ))
        except Exception:
            pass
    return {
        'id': row['id'],
        'board': row['board'],
        'class_level': str(row['class_level']),
        'subject': row['subject'],
        'exam_type': row['exam_type'] or 'Board Exam',
        'title': row['title'],
        'duration': row['duration'] or '3 Hours',
        'max_marks': int(row['max_marks'] or total_m or 80),
        'sections': sections,
        'total_questions': total_q,
        'attempt_questions': attempt_q,
        'total_marks': total_m,
        'printed_marks': printed_m,
        'chapter_count': ch_cnt,
        'question_count': q_cnt,
        'is_default': int(row['is_default'] or 0),
        'is_active': int(row['is_active'] if row['is_active'] is not None else 1),
        'updated_by': row['updated_by'] or 'system',
        'updated_at': str(row['updated_at'] or ''),
    }


def _get_admin_chapters_state(conn, board: str, cls: str, subj: str) -> list:
    """Return merged syllabus chapters + hidden tombstone markers for admin management."""
    norm_board = curriculum_data.normalize_curriculum_board(board)
    clean_cls = curriculum_data._clean_curriculum_class(cls)
    subj_raw = str(subj or '').strip()
    s_vars = _subject_variants(subj_raw)
    b_vars = _syllabus_board_variants(norm_board)

    builtin = curriculum_data._lookup_builtin_chapters(clean_cls, subj_raw, norm_board)
    builtin_names = {str(ch.get('chapter', '')).strip().lower() for ch in builtin if ch.get('chapter')}
    items = []
    by_key = {}

    for idx, ch in enumerate(builtin):
        cname = str(ch.get('chapter', '')).strip()
        if not cname:
            continue
        key = cname.lower()
        by_key[key] = len(items)
        items.append({
            'id': None,
            'board': norm_board,
            'class_level': clean_cls,
            'subject': subj_raw,
            'chapter': cname,
            'topics': list(ch.get('topics', [])),
            'source': 'builtin',
            'is_active': 1,
            'sort_order': idx + 1,
        })

    rows = conn.execute(
        f"""SELECT id, board, chapter, topics_json, sort_order, is_active
            FROM curriculum_chapters
            WHERE class=? AND LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})
            ORDER BY sort_order ASC, id ASC""",
        (clean_cls, *s_vars),
    ).fetchall() if s_vars else []

    for r in rows:
        if str(r['board'] or '').strip().lower() not in b_vars:
            continue
        cname = str(r['chapter'] or '').strip()
        if not cname:
            continue
        key = cname.lower()
        try:
            tlist = json.loads(r['topics_json'] or '[]')
            if not isinstance(tlist, list):
                tlist = []
        except Exception:
            tlist = []
        is_act = int(r['is_active'] if r['is_active'] is not None else 1)
        src = 'hidden' if not is_act else ('edited' if key in builtin_names else 'custom')
        entry = {
            'id': r['id'],
            'board': norm_board,
            'class_level': clean_cls,
            'subject': subj_raw,
            'chapter': cname,
            'topics': [str(t) for t in tlist if str(t or '').strip()],
            'source': src,
            'is_active': is_act,
            'sort_order': int(r['sort_order'] or 0),
        }
        if key in by_key:
            items[by_key[key]] = entry
        else:
            by_key[key] = len(items)
            items.append(entry)

    return items


def _gather_blueprint_export_payload(conn, bp_id: int, args) -> dict:
    """Single source of truth for View, PDF, DOCX, and DOC blueprint exports."""
    row = conn.execute("SELECT * FROM board_blueprints WHERE id=?", (bp_id,)).fetchone()
    if not row:
        return None
    bp = _serialize_bp_row(row, conn=None)

    def _flag(name, default='0'):
        return str(args.get(name, default)).strip().lower() in ('1', 'true', 'yes', 'on')

    include_chapters = _flag('include_chapters', '1')
    include_questions = _flag('include_questions', '0')
    include_answers = _flag('include_answers', '1')
    match_blueprint = _flag('match_blueprint', '1')

    class_level = _clean_cls(args.get('class_level') or bp['class_level'])
    subject = str(args.get('subject') or bp['subject']).strip()
    chapter_filter = str(args.get('chapter') or '').strip()
    title = str(args.get('title') or bp['title']).strip()
    exam_type = str(args.get('exam_type') or bp['exam_type'] or 'Board Exam').strip()
    school_name = str(args.get('school_name') or get_setting('school_name', 'RRB Group of Schools')).strip()
    academic_session = str(args.get('academic_session') or get_setting('academic_session', '')).strip()
    instructions = str(args.get('instructions') or '').strip()

    chapters = []
    if include_chapters:
        try:
            chapters = curriculum_data.get_chapters_and_topics(class_level, subject, bp['board'])
        except Exception:
            chapters = []

    selected_questions = []
    if include_questions:
        pool = _query_matching_questions(
            conn,
            board=bp['board'],
            class_level=class_level,
            subject=subject,
            chapter=chapter_filter,
            limit=300,
        )
        if match_blueprint and bp['sections']:
            used_keys = set()
            for sec in bp['sections']:
                aliases = set(_type_aliases_for(sec['type'], sec.get('custom_type') or sec.get('type_label', '')))
                needed = int(sec['count'] or 0)
                if needed <= 0:
                    continue
                taken = 0
                for q in pool:
                    q_key = (q['source'], q['id'])
                    if q_key in used_keys:
                        continue
                    q_up = str(q['question_type'] or 'MCQ').upper()
                    q_norm_t = _normalize_section_type(q_up)
                    matched = (q_up in aliases) or (sec['type'] != 'custom' and q_norm_t == sec['type'])
                    if matched:
                        q_copy = dict(q)
                        q_copy['section_label'] = sec['label']
                        q_copy['marks'] = sec['marks']
                        selected_questions.append(q_copy)
                        used_keys.add(q_key)
                        taken += 1
                        if taken >= needed:
                            break
        else:
            for q in pool[:100]:
                q_copy = dict(q)
                q_copy['section_label'] = 'Repository'
                q_copy['marks'] = ''
                selected_questions.append(q_copy)

        for q in selected_questions:
            q['raw_options_plain'] = list(q.get('options') or [])
            q['question_html'] = _text_to_html(q.get('question', ''))
            q['answer_html'] = _text_to_html(q.get('answer', ''))
            q['explanation_html'] = _text_to_html(q.get('explanation', ''))
            q['options_html'] = [_text_to_html(o) for o in q['raw_options_plain']]
            q['options'] = q['options_html']
            q['media_data_uri'] = _render_media_data_uri(q.get('diagram'), q.get('image_path', ''))

    qs_dict = {
        'include_chapters': '1' if include_chapters else '0',
        'include_questions': '1' if include_questions else '0',
        'include_answers': '1' if include_answers else '0',
        'match_blueprint': '1' if match_blueprint else '0',
    }
    for k in ('title', 'school_name', 'chapter', 'instructions', 'exam_type'):
        val = str(args.get(k) or '').strip()
        if val:
            qs_dict[k] = val

    return {
        'id': bp['id'],
        'board': bp['board'],
        'class_level': class_level,
        'subject': subject,
        'exam_type': exam_type,
        'title': title,
        'duration': bp['duration'],
        'max_marks': bp['max_marks'],
        'sections': bp['sections'],
        'total_questions': bp['total_questions'],
        'attempt_questions': bp['attempt_questions'],
        'total_marks': bp['total_marks'],
        'printed_marks': bp['printed_marks'],
        'school_name': school_name,
        'academic_session': academic_session,
        'instructions': instructions,
        'include_chapters': include_chapters,
        'include_questions': include_questions,
        'include_answers': include_answers,
        'chapters': chapters,
        'questions': selected_questions,
        'query_string': urlencode(qs_dict),
    }


@app.route('/admin/curriculum_blueprints')
@admin_required
def admin_curriculum_blueprints():
    """Render Admin Board Blueprint, Curriculum Syllabus & Question Repository Portal."""
    diag_list = [
        {'name': dt.name, 'subject': dt.subject, 'params': dt.params, 'example': dt.example}
        for dt in available_types()
    ]
    return render_template(
        'admin_curriculum_blueprints.html',
        boards=['CBSE', 'ICSE', 'ISC', 'ICSE / ISC', 'State / Other Board'],
        classes=[str(i) for i in range(1, 13)],
        diagram_types=diag_list,
        site_config=get_site_config(),
    )


@app.route('/api/admin/blueprints', methods=['GET'])
@admin_required
def api_admin_list_blueprints():
    board = (request.args.get('board') or '').strip()
    cls = _clean_cls(request.args.get('class_level') or request.args.get('class') or '')
    subj = (request.args.get('subject') or '').strip()
    search = (request.args.get('q') or '').strip().lower()
    inc_inactive = str(request.args.get('include_inactive', '0')).lower() in ('1', 'true')

    clauses = ["1=1" if inc_inactive else "is_active=1"]
    params = []
    if board:
        b_vars = _blueprint_board_variants(board)
        clauses.append(f"LOWER(TRIM(board)) IN ({','.join(['?']*len(b_vars))})")
        params.extend(b_vars)
    if cls:
        clauses.append("TRIM(class_level) = ?")
        params.append(cls)
    if subj:
        clauses.append("LOWER(subject) LIKE ?")
        params.append(f"%{subj.lower()}%")
    if search:
        clauses.append("(LOWER(title) LIKE ? OR LOWER(subject) LIKE ? OR LOWER(COALESCE(exam_type, '')) LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    conn = get_db()
    rows = conn.execute(
        f"""SELECT * FROM board_blueprints
            WHERE {' AND '.join(clauses)}
            ORDER BY board ASC, CAST(class_level AS INTEGER) ASC, subject ASC, id ASC""",
        params,
    ).fetchall()
    out = [_serialize_bp_row(r, conn=conn) for r in rows]
    conn.close()
    return jsonify({'status': 'success', 'blueprints': out})


@app.route('/api/admin/blueprints', methods=['POST'])
@admin_required
def api_admin_save_blueprint():
    data = request.get_json(silent=True) or {}
    bp_id = data.get('id')
    raw_board = str(data.get('board') or 'CBSE').strip()
    cls_str = _clean_cls(data.get('class_level') or data.get('class') or '10')
    cls_int = _parse_class_int(cls_str, 10)
    board = normalize_blueprint_board(raw_board, cls_int) if raw_board else 'CBSE'
    subject = str(data.get('subject') or '').strip()
    exam_type = str(data.get('exam_type') or 'Board Exam').strip()
    title = str(data.get('title') or '').strip()
    duration = str(data.get('duration') or '3 Hours').strip()
    sections_raw = data.get('sections') or []

    if not subject or not title:
        return jsonify({'status': 'error', 'message': 'Subject and Blueprint Title are required.'}), 400
    if not isinstance(sections_raw, list) or not sections_raw:
        return jsonify({'status': 'error', 'message': 'At least one section row is required.'}), 400

    sections, total_q, calc_marks, _, _ = _compute_bp_totals(sections_raw)
    if total_q <= 0:
        return jsonify({'status': 'error', 'message': 'Blueprint must contain at least 1 question.'}), 400

    try:
        max_marks = int(data.get('max_marks') or calc_marks or 80)
    except Exception:
        max_marks = calc_marks or 80
    if max_marks <= 0:
        max_marks = calc_marks or 80

    admin_user = session.get('admin_username') or 'admin'
    conn = get_db()
    c = conn.cursor()
    if bp_id:
        c.execute(
            """UPDATE board_blueprints
               SET board=?, class_level=?, subject=?, exam_type=?, title=?, duration=?,
                   max_marks=?, sections_json=?, updated_by=?, updated_at=CURRENT_TIMESTAMP
               WHERE id=?""",
            (board, cls_str, subject, exam_type, title, duration, max_marks,
             json.dumps(sections), admin_user, int(bp_id)),
        )
        if c.rowcount == 0:
            conn.close()
            return jsonify({'status': 'error', 'message': 'Blueprint not found.'}), 404
        saved_id = int(bp_id)
        action = 'update_board_blueprint'
    else:
        c.execute(
            """INSERT INTO board_blueprints
               (board, class_level, subject, exam_type, title, duration, max_marks,
                sections_json, is_default, is_active, updated_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?)""",
            (board, cls_str, subject, exam_type, title, duration, max_marks,
             json.dumps(sections), admin_user),
        )
        saved_id = c.lastrowid
        action = 'create_board_blueprint'

    conn.commit()
    row = conn.execute("SELECT * FROM board_blueprints WHERE id=?", (saved_id,)).fetchone()
    bp_out = _serialize_bp_row(row, conn=conn) if row else None
    conn.close()
    log_audit_event('admin', admin_user, action, 'board_blueprints', str(saved_id), request.remote_addr or '')
    return jsonify({'status': 'success', 'id': saved_id, 'message': 'Blueprint saved successfully.', 'blueprint': bp_out})


@app.route('/api/admin/blueprints/<int:bp_id>', methods=['DELETE'])
@admin_required
def api_admin_delete_blueprint(bp_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM board_blueprints WHERE id=?", (bp_id,))
    deleted = c.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        return jsonify({'status': 'error', 'message': 'Blueprint not found.'}), 404
    log_audit_event('admin', session.get('admin_username') or 'admin', 'delete_board_blueprint', 'board_blueprints', str(bp_id), request.remote_addr or '')
    return jsonify({'status': 'success', 'message': 'Blueprint deleted.'})


@app.route('/api/admin/blueprints/reset_defaults', methods=['POST'])
@admin_required
def api_admin_reset_default_blueprints():
    conn = get_db()
    inserted = seed_official_blueprints(conn, force=True)
    conn.close()
    log_audit_event('admin', session.get('admin_username') or 'admin', 'reset_official_blueprints', 'board_blueprints', '', request.remote_addr or '')
    return jsonify({'status': 'success', 'count': inserted, 'message': f'Official defaults synchronized ({inserted} record(s) processed).'})


@app.route('/api/admin/curriculum_chapters', methods=['GET'])
@admin_required
def api_admin_list_chapters():
    board = (request.args.get('board') or 'CBSE').strip()
    cls = _clean_cls(request.args.get('class_level') or request.args.get('class') or '10')
    subj = (request.args.get('subject') or 'Science').strip()
    conn = get_db()
    chapters = _get_admin_chapters_state(conn, board, cls, subj)
    conn.close()
    avail_subjs = curriculum_data.get_subjects_for_class(cls, board)
    return jsonify({
        'status': 'success',
        'board': curriculum_data.normalize_curriculum_board(board),
        'class_level': cls,
        'subject': subj,
        'chapters': chapters,
        'available_subjects': avail_subjs,
    })


@app.route('/api/admin/curriculum_chapters', methods=['POST'])
@admin_required
def api_admin_save_chapter():
    data = request.get_json(silent=True) or {}
    ch_id = data.get('id')
    board = curriculum_data.normalize_curriculum_board(data.get('board') or 'CBSE')
    cls = _clean_cls(data.get('class_level') or data.get('class') or '10')
    subj = str(data.get('subject') or '').strip()
    chapter = str(data.get('chapter') or '').strip()
    orig_chapter = str(data.get('orig_chapter') or '').strip()
    sort_order = int(data.get('sort_order') or 0)

    raw_topics = data.get('topics', [])
    if isinstance(raw_topics, str):
        topics = [t.strip() for t in re.split(r'[\n,]+', raw_topics) if t.strip()]
    elif isinstance(raw_topics, list):
        topics = [str(t).strip() for t in raw_topics if str(t or '').strip()]
    else:
        topics = []

    if not subj or not chapter:
        return jsonify({'status': 'error', 'message': 'Subject and Chapter name are required.'}), 400

    conn = get_db()
    c = conn.cursor()
    b_vars = _syllabus_board_variants(board)
    s_vars = _subject_variants(subj)

    if ch_id:
        c.execute(
            """UPDATE curriculum_chapters
               SET board=?, class=?, subject=?, chapter=?, topics_json=?, sort_order=?, is_active=1,
                   updated_at=CURRENT_TIMESTAMP
               WHERE id=?""",
            (board, cls, subj, chapter, json.dumps(topics), sort_order, int(ch_id)),
        )
    else:
        existing = None
        if b_vars and s_vars:
            lookup_name = (orig_chapter or chapter).lower()
            rows = c.execute(
                f"""SELECT id, board FROM curriculum_chapters
                    WHERE class=? AND LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})
                      AND LOWER(TRIM(chapter))=?""",
                (cls, *s_vars, lookup_name),
            ).fetchall()
            for r in rows:
                if str(r['board'] or '').strip().lower() in b_vars:
                    existing = r['id']
                    break
        if existing:
            c.execute(
                """UPDATE curriculum_chapters
                   SET chapter=?, topics_json=?, sort_order=?, is_active=1, updated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (chapter, json.dumps(topics), sort_order, existing),
            )
        else:
            c.execute(
                """INSERT INTO curriculum_chapters (board, class, subject, chapter, topics_json, sort_order, is_active)
                   VALUES (?, ?, ?, ?, ?, ?, 1)""",
                (board, cls, subj, chapter, json.dumps(topics), sort_order),
            )

    # If renaming a built-in chapter, tombstone the old name so both don't appear
    if orig_chapter and orig_chapter.lower() != chapter.lower():
        builtin_names = {
            str(ch.get('chapter', '')).strip().lower()
            for ch in curriculum_data._lookup_builtin_chapters(cls, subj, board)
        }
        if orig_chapter.lower() in builtin_names:
            c.execute(
                """INSERT INTO curriculum_chapters (board, class, subject, chapter, topics_json, sort_order, is_active)
                   VALUES (?, ?, ?, ?, '[]', 0, 0)""",
                (board, cls, subj, orig_chapter),
            )

    conn.commit()
    chapters = _get_admin_chapters_state(conn, board, cls, subj)
    conn.close()
    log_audit_event('admin', session.get('admin_username') or 'admin', 'save_curriculum_chapter', 'curriculum_chapters', chapter, request.remote_addr or '')
    return jsonify({'status': 'success', 'message': 'Chapter saved.', 'chapters': chapters})


@app.route('/api/admin/curriculum_chapters/delete', methods=['POST'])
@admin_required
def api_admin_delete_chapter():
    data = request.get_json(silent=True) or {}
    ch_id = data.get('id')
    board = curriculum_data.normalize_curriculum_board(data.get('board') or 'CBSE')
    cls = _clean_cls(data.get('class_level') or data.get('class') or '10')
    subj = str(data.get('subject') or '').strip()
    chapter = str(data.get('chapter') or '').strip()
    action = str(data.get('action') or 'delete').strip().lower()

    if not subj or not chapter:
        return jsonify({'status': 'error', 'message': 'Subject and chapter are required.'}), 400

    builtin_names = {
        str(ch.get('chapter', '')).strip().lower()
        for ch in curriculum_data._lookup_builtin_chapters(cls, subj, board)
    }
    is_builtin = chapter.lower() in builtin_names
    b_vars = _syllabus_board_variants(board)
    s_vars = _subject_variants(subj)

    conn = get_db()
    c = conn.cursor()
    if action == 'restore':
        if ch_id and is_builtin:
            c.execute("UPDATE curriculum_chapters SET is_active=1 WHERE id=?", (int(ch_id),))
        elif s_vars:
            rows = c.execute(
                f"""SELECT id, board FROM curriculum_chapters
                    WHERE class=? AND LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})
                      AND LOWER(TRIM(chapter))=?""",
                (cls, *s_vars, chapter.lower()),
            ).fetchall()
            for r in rows:
                if str(r['board'] or '').strip().lower() in b_vars:
                    c.execute("DELETE FROM curriculum_chapters WHERE id=?", (r['id'],))
    else:
        if is_builtin:
            existing_id = ch_id
            if not existing_id and s_vars:
                rows = c.execute(
                    f"""SELECT id, board FROM curriculum_chapters
                        WHERE class=? AND LOWER(TRIM(subject)) IN ({','.join(['?']*len(s_vars))})
                          AND LOWER(TRIM(chapter))=?""",
                    (cls, *s_vars, chapter.lower()),
                ).fetchall()
                for r in rows:
                    if str(r['board'] or '').strip().lower() in b_vars:
                        existing_id = r['id']
                        break
            if existing_id:
                c.execute("UPDATE curriculum_chapters SET is_active=0 WHERE id=?", (int(existing_id),))
            else:
                c.execute(
                    """INSERT INTO curriculum_chapters (board, class, subject, chapter, topics_json, sort_order, is_active)
                       VALUES (?, ?, ?, ?, '[]', 0, 0)""",
                    (board, cls, subj, chapter),
                )
        elif ch_id:
            c.execute("DELETE FROM curriculum_chapters WHERE id=?", (int(ch_id),))

    conn.commit()
    chapters = _get_admin_chapters_state(conn, board, cls, subj)
    conn.close()
    log_audit_event('admin', session.get('admin_username') or 'admin', f'{action}_curriculum_chapter', 'curriculum_chapters', chapter, request.remote_addr or '')
    return jsonify({'status': 'success', 'message': 'Chapter updated.', 'chapters': chapters})


@app.route('/api/admin/curriculum_questions', methods=['GET'])
@admin_required
def api_admin_list_questions():
    conn = get_db()
    items = _query_matching_questions(
        conn,
        board=(request.args.get('board') or '').strip(),
        class_level=(request.args.get('class_level') or request.args.get('class') or '').strip(),
        subject=(request.args.get('subject') or '').strip(),
        chapter=(request.args.get('chapter') or '').strip(),
        question_type=(request.args.get('question_type') or '').strip(),
        search=(request.args.get('q') or '').strip(),
        source_filter=(request.args.get('source') or 'all').strip(),
        limit=250,
    )
    conn.close()
    return jsonify({'status': 'success', 'questions': items})


@app.route('/api/admin/curriculum_questions/add', methods=['POST'])
@admin_required
def api_admin_add_question():
    data = request.get_json(silent=True) or {}
    board = str(data.get('board') or 'CBSE').strip()
    cls = _clean_cls(data.get('class_level') or data.get('class') or '10')
    subject = str(data.get('subject') or '').strip()
    chapter = str(data.get('chapter') or '').strip()
    q_type = str(data.get('question_type') or 'MCQ').strip().upper()
    q_text = str(data.get('question') or '').strip()
    options = data.get('options') or []
    if not isinstance(options, list):
        options = []
    options = [str(o).strip() for o in options if str(o or '').strip()]
    answer = str(data.get('answer') or '').strip()
    explanation = str(data.get('explanation') or '').strip()
    save_to = str(data.get('save_to') or 'auto').strip().lower()

    if not subject or not q_text:
        return jsonify({'status': 'error', 'message': 'Subject and Question Text are required.'}), 400

    raw_diag = data.get('diagram') or data.get('diagram_json')
    diag_spec = None
    if raw_diag:
        try:
            diag_spec = validate_diagram_spec(raw_diag)
        except DiagramSpecError as exc:
            return jsonify({'status': 'error', 'message': f'Invalid diagram spec: {exc}'}), 400
    diag_json_str = _serialize_diagram_json(diag_spec) if diag_spec else ''

    # Determine destination table ('questions' for CBT/objective types, 'question_bank_items' for descriptive)
    obj_types = {'MCQ', 'AR', 'FIB', 'TF', 'ASSERTION_REASON', 'FILL_IN_BLANK', 'TRUE_FALSE'}
    use_questions_tbl = (save_to == 'questions') or (save_to == 'auto' and q_type in obj_types)

    cls_int = _parse_class_int(cls, 10)
    norm_board = normalize_blueprint_board(board, cls_int) if board else 'CBSE'

    conn = get_db()
    c = conn.cursor()
    if use_questions_tbl:
        q_payload = {
            'question': q_text,
            'option_a': options[0] if len(options) > 0 else '',
            'option_b': options[1] if len(options) > 1 else '',
            'option_c': options[2] if len(options) > 2 else '',
            'option_d': options[3] if len(options) > 3 else '',
            'correct_answer': answer or (options[0] if options else ''),
            'question_type': q_type,
            'explanation': explanation,
            'diagram': diag_spec,
            'image_path': '',
        }
        qid = save_question_with_answers(
            c, q_payload, cls, '', subject, chapter or subject, '',
            board=norm_board, approved=1,
        )
        source_used = 'questions'
    else:
        c.execute(
            """INSERT INTO question_bank_items
               (paper_id, board, class, subject, chapter, question_type, raw_question_text,
                raw_options, raw_answer, image_path, ai_generated, approved, approved_by, diagram_json)
               VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, '', 0, 1, ?, ?)""",
            (
                norm_board, cls, subject, chapter or subject, q_type, q_text,
                json.dumps(options), answer, session.get('admin_username') or 'admin', diag_json_str,
            ),
        )
        qid = c.lastrowid
        source_used = 'bank'

    conn.commit()
    conn.close()
    log_audit_event('admin', session.get('admin_username') or 'admin', 'add_curriculum_question', source_used, str(qid), request.remote_addr or '')
    return jsonify({
        'status': 'success',
        'id': qid,
        'source': source_used,
        'message': f'Question added (#{qid}) successfully.',
    })


@app.route('/api/admin/curriculum_questions/<int:qid>', methods=['DELETE'])
@admin_required
def api_admin_delete_question(qid: int):
    source = (request.args.get('source') or 'questions').strip().lower()
    conn = get_db()
    c = conn.cursor()
    deleted = 0
    if source == 'bank':
        c.execute("DELETE FROM question_bank_items WHERE id=?", (qid,))
        deleted = c.rowcount
    else:
        c.execute("DELETE FROM question_answers WHERE question_id=?", (qid,))
        c.execute("DELETE FROM questions WHERE id=?", (qid,))
        deleted = c.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        return jsonify({'status': 'error', 'message': 'Question not found.'}), 404
    log_audit_event('admin', session.get('admin_username') or 'admin', 'delete_curriculum_question', source, str(qid), request.remote_addr or '')
    return jsonify({'status': 'success', 'message': 'Question deleted.'})


@app.route('/admin/curriculum_blueprint/<int:bp_id>/view')
@admin_required
def view_curriculum_blueprint(bp_id: int):
    conn = get_db()
    payload = _gather_blueprint_export_payload(conn, bp_id, request.args)
    conn.close()
    if not payload:
        return "Blueprint not found", 404
    return render_template('blueprint_export_view.html', payload=payload, export_mode='view')


@app.route('/admin/curriculum_blueprint/<int:bp_id>/export/pdf')
@admin_required
def export_curriculum_blueprint_pdf(bp_id: int):
    conn = get_db()
    payload = _gather_blueprint_export_payload(conn, bp_id, request.args)
    conn.close()
    if not payload:
        return jsonify({'status': 'error', 'message': 'Blueprint not found.'}), 404
    try:
        from weasyprint import HTML
    except ImportError:
        return jsonify({'status': 'error', 'message': 'WeasyPrint is not installed on the server.'}), 500

    html_str = render_template('blueprint_export_view.html', payload=payload, export_mode='pdf')
    pdf_bytes = HTML(string=html_str, base_url=BASE_DIR).write_pdf()
    fname = _safe_filename(f"{payload['board']}_Class_{payload['class_level']}_{payload['subject']}_Blueprint", 'pdf')
    return Response(
        pdf_bytes,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{fname}"'},
    )


@app.route('/admin/curriculum_blueprint/<int:bp_id>/export/doc')
@admin_required
def export_curriculum_blueprint_doc(bp_id: int):
    conn = get_db()
    payload = _gather_blueprint_export_payload(conn, bp_id, request.args)
    conn.close()
    if not payload:
        return jsonify({'status': 'error', 'message': 'Blueprint not found.'}), 404

    html_str = render_template('blueprint_export_view.html', payload=payload, export_mode='doc')
    fname = _safe_filename(f"{payload['board']}_Class_{payload['class_level']}_{payload['subject']}_Blueprint", 'doc')
    return Response(
        html_str,
        mimetype='application/msword',
        headers={'Content-Disposition': f'attachment; filename="{fname}"'},
    )


def _add_docx_rich_runs(p, text: str, font_size: int = 11):
    if _qb_math_helper and hasattr(_qb_math_helper, 'add_math_aware_runs'):
        try:
            _qb_math_helper.add_math_aware_runs(p, str(text or ''), base_font_size=font_size)
            return
        except Exception:
            pass
    run = p.add_run(str(text or ''))
    run.font.size = __import__('docx.shared', fromlist=['Pt']).Pt(font_size)


@app.route('/admin/curriculum_blueprint/<int:bp_id>/export/docx')
@admin_required
def export_curriculum_blueprint_docx(bp_id: int):
    conn = get_db()
    payload = _gather_blueprint_export_payload(conn, bp_id, request.args)
    conn.close()
    if not payload:
        return jsonify({'status': 'error', 'message': 'Blueprint not found.'}), 404

    try:
        import docx as _docx
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches, Mm, Pt, RGBColor
    except ImportError:
        return jsonify({'status': 'error', 'message': 'python-docx not installed.'}), 500

    doc = _docx.Document()
    for sec in doc.sections:
        sec.page_width = Mm(210)
        sec.page_height = Mm(297)
        sec.top_margin = Mm(18)
        sec.bottom_margin = Mm(18)
        sec.left_margin = Mm(20)
        sec.right_margin = Mm(20)

    navy = RGBColor(26, 35, 126)
    muted = RGBColor(100, 116, 139)

    p_school = doc.add_paragraph()
    p_school.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_school.paragraph_format.space_after = Pt(2)
    r_sch = p_school.add_run(payload['school_name'])
    r_sch.bold = True
    r_sch.font.size = Pt(15)
    r_sch.font.color.rgb = navy

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_after = Pt(4)
    r_tit = p_title.add_run(payload['title'])
    r_tit.bold = True
    r_tit.font.size = Pt(12)

    p_meta = doc.add_paragraph()
    p_meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_meta.paragraph_format.space_after = Pt(10)
    r_meta = p_meta.add_run(
        f"{payload['board']}  |  Class {payload['class_level']}  |  {payload['subject']}  |  "
        f"{payload['exam_type']}  |  Duration: {payload['duration']}  |  Max Marks: {payload['max_marks']}"
    )
    r_meta.font.size = Pt(10)
    r_meta.font.color.rgb = muted

    if payload['instructions']:
        p_ins = doc.add_paragraph()
        p_ins.paragraph_format.space_after = Pt(8)
        r_il = p_ins.add_run('General Instructions: ')
        r_il.bold = True
        r_il.font.size = Pt(10)
        r_it = p_ins.add_run(payload['instructions'])
        r_it.font.size = Pt(10)

    # Blueprint Sections Table
    p_sh = doc.add_paragraph()
    p_sh.paragraph_format.space_before = Pt(6)
    p_sh.paragraph_format.keep_with_next = True
    r_sh = p_sh.add_run('Section-wise Blueprint Distribution')
    r_sh.bold = True
    r_sh.font.size = Pt(12)
    r_sh.font.color.rgb = navy

    tbl = doc.add_table(rows=1, cols=7)
    tbl.style = 'Table Grid'
    headers = ['Section', 'Type', 'Description', 'Printed Qs', 'Attempt', 'Marks/Q', 'Subtotal']
    for idx, htxt in enumerate(headers):
        cell = tbl.rows[0].cells[idx]
        cell.text = htxt
        for r in cell.paragraphs[0].runs:
            r.bold = True
            r.font.size = Pt(10)

    for sec in payload['sections']:
        row_cells = tbl.add_row().cells
        row_cells[0].text = str(sec['label'])
        row_cells[1].text = str(sec['type_label'])
        row_cells[2].text = str(sec['title'])
        row_cells[3].text = str(sec['count'])
        row_cells[4].text = str(sec.get('attempt', sec['count']))
        row_cells[5].text = str(sec['marks'])
        row_cells[6].text = str(sec['subtotal'])

    tot_cells = tbl.add_row().cells
    tot_cells[0].text = 'TOTAL'
    tot_cells[2].text = 'Grand Total'
    tot_cells[3].text = str(payload['total_questions'])
    tot_cells[4].text = str(payload.get('attempt_questions', payload['total_questions']))
    tot_cells[5].text = '-'
    tot_cells[6].text = str(payload['total_marks'])
    for c_cell in tot_cells:
        for r in c_cell.paragraphs[0].runs:
            r.bold = True

    if payload['include_chapters']:
        p_ch_hdr = doc.add_paragraph()
        p_ch_hdr.paragraph_format.space_before = Pt(14)
        p_ch_hdr.paragraph_format.keep_with_next = True
        r_ch = p_ch_hdr.add_run(f"Board Curriculum Syllabus ({payload['board']} Class {payload['class_level']} {payload['subject']})")
        r_ch.bold = True
        r_ch.font.size = Pt(12)
        r_ch.font.color.rgb = navy
        if payload['chapters']:
            ctbl = doc.add_table(rows=1, cols=3)
            ctbl.style = 'Table Grid'
            for idx, htxt in enumerate(['#', 'Chapter', 'Topics']):
                c_cell = ctbl.rows[0].cells[idx]
                c_cell.text = htxt
                for r in c_cell.paragraphs[0].runs:
                    r.bold = True
            for i, ch in enumerate(payload['chapters'], 1):
                rc = ctbl.add_row().cells
                rc[0].text = str(i)
                rc[1].text = str(ch.get('chapter', ''))
                rc[2].text = ', '.join(ch.get('topics', []) or []) or '(No topics listed)'
        else:
            doc.add_paragraph('No chapters configured for this selection.')

    if payload['include_questions']:
        p_qh = doc.add_paragraph()
        p_qh.paragraph_format.space_before = Pt(14)
        p_qh.paragraph_format.keep_with_next = True
        r_qh = p_qh.add_run(f"Question Paper Set ({len(payload['questions'])} Questions)")
        r_qh.bold = True
        r_qh.font.size = Pt(12)
        r_qh.font.color.rgb = navy

        if payload['questions']:
            for idx, q in enumerate(payload['questions'], 1):
                p_q = doc.add_paragraph()
                p_q.paragraph_format.space_before = Pt(8)
                p_q.paragraph_format.space_after = Pt(2)
                marks_txt = f" ({q['marks']}m)" if q.get('marks') else ''
                r_pre = p_q.add_run(f"Q{idx}. [{q['section_label']} | {q['question_type']}{marks_txt}]  ")
                r_pre.bold = True
                r_pre.font.size = Pt(11)
                _add_docx_rich_runs(p_q, q.get('question', ''), font_size=11)

                # Offline 2D diagram inserted immediately after p_q BEFORE options
                diag_spec = q.get('diagram')
                if diag_spec:
                    add_diagram_below(doc, p_q, diag_spec, context_info=f"BP#{bp_id}-Q{idx}")
                elif q.get('image_path'):
                    abs_img = _resolve_local_image_path(q['image_path'])
                    if abs_img:
                        try:
                            p_img = doc.add_paragraph()
                            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            p_img.add_run().add_picture(abs_img, width=Inches(3.0))
                        except Exception:
                            pass

                for o_idx, opt in enumerate(q.get('raw_options_plain') or q.get('options') or []):
                    lbl = 'ABCD'[o_idx] if o_idx < 4 else str(o_idx + 1)
                    p_opt = doc.add_paragraph()
                    p_opt.paragraph_format.left_indent = Mm(8)
                    p_opt.paragraph_format.space_after = Pt(1)
                    r_ol = p_opt.add_run(f"({lbl}) ")
                    r_ol.bold = True
                    r_ol.font.size = Pt(10)
                    _add_docx_rich_runs(p_opt, str(opt or ''), font_size=10)

            if payload['include_answers']:
                p_ak = doc.add_paragraph()
                p_ak.paragraph_format.space_before = Pt(14)
                p_ak.paragraph_format.keep_with_next = True
                r_ak = p_ak.add_run('Answer Key')
                r_ak.bold = True
                r_ak.font.size = Pt(12)
                r_ak.font.color.rgb = navy
                for idx, q in enumerate(payload['questions'], 1):
                    p_ans = doc.add_paragraph()
                    p_ans.paragraph_format.space_after = Pt(2)
                    r_an = p_ans.add_run(f"Q{idx}: ")
                    r_an.bold = True
                    r_an.font.size = Pt(10)
                    _add_docx_rich_runs(p_ans, q.get('answer', '') or '(See rubric)', font_size=10)
        else:
            doc.add_paragraph('No matching questions found in repository.')

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    fname = _safe_filename(f"{payload['board']}_Class_{payload['class_level']}_{payload['subject']}_Blueprint", 'docx')
    return send_file(
        buf,
        as_attachment=True,
        download_name=fname,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )

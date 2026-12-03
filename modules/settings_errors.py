"""Auto-modularized from app.py -> modules/settings_errors.py"""

import html
import os
from flask import jsonify, redirect, render_template, request, session, url_for
from core.auth import _is_api_request, admin_required, teacher_required
from core.database import _DEFAULT_SETTINGS, _DEFAULT_THEME_SETTINGS, _GOOGLE_FONTS_MAP, get_db, get_maintenance_state, get_setting, get_site_config, set_setting
from core.extensions import ALLOWED_IMAGE_EXTENSIONS, app
from core.utils import allowed_image_file


@app.route('/admin/logout')


def admin_logout():
    """
    Handle admin logout.
    """
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))



@app.route('/admin/exam_settings')


@admin_required


def admin_exam_settings():
    """Return current exam control settings as JSON — used by admin dashboard."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT duration, negative_marking, negative_value FROM exam_control WHERE id=1")
    row = c.fetchone()
    conn.close()
    if row:
        return jsonify({'duration': row['duration'],
                        'negative_marking': bool(row['negative_marking']),
                        'negative_value': row['negative_value']})
    return jsonify({'duration': 60, 'negative_marking': False, 'negative_value': 0.33})



@app.route('/teacher/exam_settings')


@teacher_required


def teacher_exam_settings():
    """Return current exam control settings as JSON — used by teacher dashboard."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_active, duration, negative_marking, negative_value FROM exam_control WHERE id=1")
    row = c.fetchone()
    conn.close()
    if row:
        return jsonify({'is_active': bool(row['is_active']),
                        'duration': row['duration'],
                        'negative_marking': bool(row['negative_marking']),
                        'negative_value': row['negative_value']})
    return jsonify({'is_active': False, 'duration': 60, 'negative_marking': False, 'negative_value': 0.33})



@app.route('/admin/settings', methods=['GET', 'POST'])


@admin_required


def admin_settings():
    """
    Render and handle admin settings page (school name, logo, etc).
    """
    if request.method == 'POST':
        for field in ['school_name', 'school_address', 'academic_session']:
            val = request.form.get(field, '').strip()
            if val:
                set_setting(field, val)
        logo_file = request.files.get('logo')
        if logo_file and logo_file.filename != '' and allowed_image_file(logo_file.filename):
            ext = logo_file.filename.rsplit('.', 1)[1].lower()
            filename = f"school_logo.{ext}"
            filepath = os.path.join(app.config['BRANDING_FOLDER'], filename)
            for old_ext in ALLOWED_IMAGE_EXTENSIONS:
                old_path = os.path.join(app.config['BRANDING_FOLDER'], f"school_logo.{old_ext}")
                if os.path.exists(old_path) and old_path != filepath:
                    os.remove(old_path)
            logo_file.save(filepath)
            set_setting('logo_path', os.path.join('uploads', 'branding', filename).replace('\\', '/'))
        return redirect(url_for('admin_settings'))
    school_name      = get_setting('school_name', 'RRB Group of Schools')
    school_address   = get_setting('school_address', '')
    academic_session = get_setting('academic_session', '')
    logo_path        = get_setting('logo_path', '')
    return render_template('settings.html',
                           school_name=school_name,
                           school_address=school_address,
                           academic_session=academic_session,
                           logo_path=logo_path)



@app.route('/teacher/logout')


def teacher_logout():
    """
    Handle teacher logout.
    """
    session.pop('teacher_logged_in', None)
    session.pop('teacher_id', None)
    session.pop('teacher_name', None)
    session.pop('teacher_mobile', None)
    return redirect(url_for('teacher_login'))



@app.route('/theme.css')


def serve_theme_css():
    """Serves dynamic CSS with :root variables from the settings table."""
    cfg = get_site_config()
    primary   = cfg['theme_primary']
    secondary = cfg['theme_secondary']
    accent    = cfg['theme_accent']
    student   = cfg['theme_student']
    font_web  = cfg['theme_font_web']

    def _darken(hex_col, factor=0.75):
        hex_col = hex_col.lstrip('#')
        try:
            r, g, b = int(hex_col[0:2], 16), int(hex_col[2:4], 16), int(hex_col[4:6], 16)
            return '#{:02x}{:02x}{:02x}'.format(int(r*factor), int(g*factor), int(b*factor))
        except Exception:
            return '#0d1457'
    css_font = f"'{font_web}', sans-serif" if font_web in _GOOGLE_FONTS_MAP else f'{font_web}, sans-serif'
    css = f""":root {{
  --primary:        {primary};
  --primary-light:  {secondary};
  --primary-lighter:{secondary};
  --primary-dark:   {_darken(primary)};
  --accent:         {accent};
  --green-dk:       {student};
  --green:          {student};
  --theme-font:     {css_font};
}}
body {{ font-family: {css_font}; }}
"""
    from flask import Response
    return Response(css, mimetype='text/css',
                    headers={'Cache-Control': 'no-store'})



@app.route('/admin/save_theme', methods=['POST'])


def admin_save_theme():
    """Save white-label theme, font, credit, and active language settings."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized. Please log in as Admin.'}), 403
    data = request.get_json(silent=True) or request.form
    allowed_keys = [
        'theme_primary', 'theme_secondary', 'theme_accent', 'theme_student',
        'theme_icon_color', 'theme_btn_bg', 'theme_btn_text',
        'theme_heading_color', 'theme_body_text', 'theme_muted_text',
        'theme_page_bg', 'theme_card_bg', 'theme_sidebar_bg',
        'theme_link_color', 'theme_hover_color', 'theme_border_color',
        'theme_success_color', 'theme_warning_color', 'theme_danger_color',
        'theme_font_web', 'theme_font_export', 'developer_credit', 'active_language'
    ]
    for key in allowed_keys:
        if key in data:
            val = str(data[key]).strip()
            if key == 'developer_credit':
                val = html.unescape(val)
            if val or key in ('developer_credit',):
                set_setting(key, val)
    return jsonify({'status': 'success', 'message': 'Theme settings saved successfully.'})



@app.route('/admin/reset_theme', methods=['POST'])


def admin_reset_theme():
    """Revert only theme colors, fonts, and developer credit to factory defaults."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized. Please log in as Admin.'}), 403
    for key, val in _DEFAULT_THEME_SETTINGS.items():
        set_setting(key, val)
    return jsonify({'status': 'success', 'message': 'Theme reset to factory defaults successfully.'})



@app.route('/admin/reset_settings', methods=['POST'])


def admin_reset_settings():
    """Revert all white-label settings to factory defaults in one click."""
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authorized. Please log in as Admin.'}), 403
    for key, val in _DEFAULT_SETTINGS.items():
        set_setting(key, val)
    return jsonify({'status': 'success', 'message': 'All settings reset to defaults.'})



@app.route('/privacy-policy')


@app.route('/privacy')


def privacy_policy():
    """Institutional Privacy Policy (DPDP Act 2023 & IT Act 2000 compliant)."""
    return render_template('privacy_policy.html')



@app.route('/terms-and-conditions')


@app.route('/terms')


def terms_and_conditions():
    """Terms and Conditions of Use."""
    return render_template('terms_and_conditions.html')



@app.errorhandler(404)


def page_not_found(e):
    if _is_api_request():
        return jsonify({'status': 'error', 'message': 'Endpoint not found'}), 404
    return render_template('404.html'), 404



@app.route('/error_404_preview')


def error_404_preview():
    return render_template('404.html'), 404



@app.errorhandler(403)
def permission_denied(e):
    if _is_api_request():
        return jsonify({'status': 'error', 'message': 'Forbidden: Permission denied'}), 403
    return render_template('403.html'), 403



@app.route('/error_403_preview')
def error_403_preview():
    return render_template('403.html'), 403



@app.errorhandler(500)
def server_error(e):
    if _is_api_request():
        return jsonify({'status': 'error', 'message': 'Internal server error'}), 500
    return render_template('500.html'), 500



@app.route('/error_500_preview')
def error_500_preview():
    return render_template('500.html'), 500



@app.before_request
def enforce_maintenance_mode():
    """Block student portal entry points while maintenance mode is enabled (Admin/Teacher remain accessible)."""
    if request.path in ('/', '/student_login', '/waiting', '/guidelines', '/accept_guidelines'):
        state = get_maintenance_state()
        if state['maintenance']:
            if _is_api_request():
                return jsonify({'status': 'maintenance', 'message': state['message'], 'eta': state['eta']}), 503
            return render_template('maintenance.html', message=state['message'], eta=state['eta']), 503



@app.route('/api/maintenance_status')
def api_maintenance_status():
    return jsonify(get_maintenance_state())



@app.route('/api/admin/maintenance', methods=['GET', 'POST'])
@admin_required
def api_admin_maintenance():
    if request.method == 'GET':
        return jsonify(get_maintenance_state())
    data = request.get_json(silent=True) or {}
    enabled = bool(data.get('maintenance', False))
    msg = (data.get('message') or 'The exam portal is temporarily under maintenance. Please wait a few minutes.').strip()
    eta = (data.get('eta') or '').strip()
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('maintenance_mode', ?)", ('1' if enabled else '0',))
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('maintenance_message', ?)", (msg,))
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('maintenance_eta', ?)", (eta,))
    conn.commit()
    conn.close()
    res = get_maintenance_state()
    res['status'] = 'success'
    return jsonify(res)



@app.route('/admin/test_settings')


@app.route('/admin/test_settings/<int:paper_id>')


@admin_required


def admin_test_settings(paper_id=None):
    """
    Renders the Test Settings management page in the Admin Panel.
    Settings are configured per-test with multi-field filtering.
    """
    if paper_id is None:
        p_arg = request.args.get('paper_id')
        if p_arg and p_arg.isdigit():
            paper_id = int(p_arg)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT tp.id, tp.filename, tp.class, tp.section, tp.subject, tp.test_no,
               tp.chapter, tp.created_at, tp.uploaded_by, tp.uploader_type,
               tp.requested_by_id, tp.requested_by_name,
               tp.question_count, tp.is_active,
               COALESCE(t.name, tp.requested_by_name, (CASE WHEN tp.uploader_type='admin' THEN 'Admin' ELSE tp.uploaded_by END), 'Admin') as teacher_name,
               COALESCE(ts.show_analysis, tp.show_analysis, 0) as show_analysis,
               COALESCE(ts.allow_student_pause, tp.allow_student_pause, 0) as allow_student_pause
        FROM test_papers tp
        LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
        LEFT JOIN teachers t ON (tp.uploaded_by = CAST(t.id AS TEXT) OR tp.uploaded_by = t.id) AND tp.uploader_type = 'teacher'
        ORDER BY tp.created_at DESC
    """)
    papers = [dict(r) for r in c.fetchall()]
    for p in papers:
        c_at = str(p.get('created_at') or '')
        p['created_date'] = c_at[:10] if len(c_at) >= 10 else ''
        p['teacher_name'] = str(p.get('teacher_name') or 'Admin').strip()
        p['chapter'] = str(p.get('chapter') or '').strip()
        p['test_no'] = str(p.get('test_no') or '').strip()
        p['class'] = str(p.get('class') or '').strip()
        p['subject'] = str(p.get('subject') or '').strip()
        p['show_analysis'] = int(p.get('show_analysis') or 0)
        p['allow_student_pause'] = int(p.get('allow_student_pause') or 0)
    selected_paper = None
    if paper_id:
        for p in papers:
            if p['id'] == paper_id:
                selected_paper = p
                break
        if not selected_paper:
            c.execute("""
                SELECT tp.*,
                       COALESCE(t.name, tp.requested_by_name, (CASE WHEN tp.uploader_type='admin' THEN 'Admin' ELSE tp.uploaded_by END), 'Admin') as teacher_name,
                       COALESCE(ts.show_analysis, tp.show_analysis, 0) as show_analysis,
                       COALESCE(ts.allow_student_pause, tp.allow_student_pause, 0) as allow_student_pause
                FROM test_papers tp
                LEFT JOIN test_settings ts ON tp.id = ts.test_paper_id
                LEFT JOIN teachers t ON (tp.uploaded_by = CAST(t.id AS TEXT) OR tp.uploaded_by = t.id) AND tp.uploader_type = 'teacher'
                WHERE tp.id=?
            """, (paper_id,))
            row = c.fetchone()
            if row:
                selected_paper = dict(row)
                c_at = str(selected_paper.get('created_at') or '')
                selected_paper['created_date'] = c_at[:10] if len(c_at) >= 10 else ''
                selected_paper['teacher_name'] = str(selected_paper.get('teacher_name') or 'Admin').strip()
                selected_paper['chapter'] = str(selected_paper.get('chapter') or '').strip()
                selected_paper['test_no'] = str(selected_paper.get('test_no') or '').strip()
                selected_paper['class'] = str(selected_paper.get('class') or '').strip()
                selected_paper['subject'] = str(selected_paper.get('subject') or '').strip()
                selected_paper['show_analysis'] = int(selected_paper.get('show_analysis') or 0)
                selected_paper['allow_student_pause'] = int(selected_paper.get('allow_student_pause') or 0)
    classes = sorted(list({p['class'] for p in papers if p['class']}), key=lambda x: (int(x) if x.isdigit() else 999, x))
    subjects = sorted(list({p['subject'] for p in papers if p['subject']}))
    teachers = sorted(list({p['teacher_name'] for p in papers if p['teacher_name']}))
    conn.close()
    return render_template('admin_test_settings.html',
                           papers=papers,
                           selected_paper=selected_paper,
                           classes=classes,
                           subjects=subjects,
                           teachers=teachers)



@app.route('/api/admin/test_settings/<int:paper_id>', methods=['POST'])


@admin_required


def api_admin_save_test_settings(paper_id):
    """
    Persists test settings for a specific test paper.
    Updates both the test_settings table and test_papers.show_analysis column.
    """
    data = request.get_json() or {}
    show_analysis = 1 if data.get('show_analysis') else 0
    allow_student_pause = 1 if data.get('allow_student_pause') else 0
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute("SELECT id FROM test_papers WHERE id=?", (paper_id,))
        if not c.fetchone():
            conn.close()
            return jsonify({'status': 'error', 'message': 'Test paper not found'}), 404
        # Upsert into test_settings
        c.execute("""
            INSERT INTO test_settings (test_paper_id, show_analysis, allow_student_pause, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(test_paper_id) DO UPDATE SET
                show_analysis = excluded.show_analysis,
                allow_student_pause = excluded.allow_student_pause,
                updated_at = CURRENT_TIMESTAMP
        """, (paper_id, show_analysis, allow_student_pause))
        # Update test_papers columns
        c.execute(
            "UPDATE test_papers SET show_analysis=?, allow_student_pause=? WHERE id=?",
            (show_analysis, allow_student_pause, paper_id),
        )
        conn.commit()
        conn.close()
        status_text = "enabled" if show_analysis else "disabled"
        pause_text = "enabled" if allow_student_pause else "disabled"
        return jsonify({
            'status': 'success',
            'message': f'Settings saved! Analysis is {status_text} and Student Pause is {pause_text}.',
            'show_analysis': bool(show_analysis),
            'allow_student_pause': bool(allow_student_pause),
        })
    except Exception as e:
        conn.rollback()
        conn.close()
        app.logger.error(f"Error saving test settings for paper {paper_id}: {e}")
        return jsonify({'status': 'error', 'message': f'Failed to save settings: {str(e)}'}), 500

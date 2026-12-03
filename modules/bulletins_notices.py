"""Auto-modularized from app.py -> modules/bulletins_notices.py"""

from flask import jsonify, render_template, request, session
from core.auth import admin_required
from core.database import get_db, get_setting
from core.extensions import app


@app.route('/api/bulletins')


def api_bulletins():
    conn = get_db()
    c = conn.cursor()
    class_filter = request.args.get('class', '')
    query = """SELECT b.id, b.title, b.content, b.poster_type, b.target_class, b.created_at,
                      COALESCE(t.name,'Admin') as poster_name
               FROM bulletins b
               LEFT JOIN teachers t ON b.posted_by=t.id AND b.poster_type='teacher'
               WHERE b.is_active=1"""
    params = []
    if class_filter:
        query += " AND (b.target_class='' OR b.target_class=?)"
        params.append(class_filter)
    query += " ORDER BY b.created_at DESC LIMIT 15"
    c.execute(query, params)
    bulletins = [dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({'bulletins': bulletins})



@app.route('/api/bulletins/post', methods=['POST'])


def post_bulletin():
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error', 'message': 'Not authenticated'}), 401
    title   = request.form.get('title','').strip()
    content = request.form.get('content','').strip()
    target  = request.form.get('target_class','').strip()
    if not title or not content:
        return jsonify({'status': 'error', 'message': 'Title and content required'}), 400
    if session.get('admin_logged_in'):
        posted_by   = 'admin'
        poster_type = 'admin'
    else:
        posted_by   = str(session.get('teacher_id'))
        poster_type = 'teacher'
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO bulletins (title, content, posted_by, poster_type, target_class) VALUES (?,?,?,?,?)",
              (title, content, posted_by, poster_type, target))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success', 'message': 'Bulletin posted'})



@app.route('/api/bulletins/<int:bid>/delete', methods=['DELETE'])


def delete_bulletin(bid):
    if not session.get('admin_logged_in') and not session.get('teacher_logged_in'):
        return jsonify({'status': 'error'}), 401
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE bulletins SET is_active=0 WHERE id=?", (bid,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})



@app.route('/admin/bulletins')


@admin_required


def admin_bulletins_page():
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT b.*, COALESCE(t.name,'Admin') as poster_name
                 FROM bulletins b LEFT JOIN teachers t ON b.posted_by=t.id AND b.poster_type='teacher'
                 WHERE b.is_active=1 ORDER BY b.created_at DESC""")
    bulletins = [dict(r) for r in c.fetchall()]
    conn.close()
    return render_template('admin_bulletins.html', bulletins=bulletins)



@app.route('/announcement/<int:bid>')


def announcement_permalink(bid):
    """FEAT-005: Permanent link to a single announcement."""
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT b.*, COALESCE(t.name,'Admin') as poster_name
                 FROM bulletins b LEFT JOIN teachers t ON b.posted_by=t.id AND b.poster_type='teacher'
                 WHERE b.id=? AND b.is_active=1""", (bid,))
    bulletin = c.fetchone()
    conn.close()
    if not bulletin:
        return "Announcement not found or has been removed.", 404
    bulletin = dict(bulletin)
    school_name = get_setting('school_name', 'RRB Group of Schools')
    logo_path   = get_setting('logo_path', '')
    return render_template('announcement_permalink.html',
                           bulletin=bulletin, school_name=school_name, logo_path=logo_path)

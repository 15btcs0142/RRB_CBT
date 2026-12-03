"""Auto-modularized from app.py -> modules/test_register.py"""

import datetime
from flask import jsonify, render_template, request, send_file
from test_register_manager import canonical_test_no, export_test_register_to_excel, find_sequence_gaps, get_active_teachers_list, get_test_register_records, get_used_test_numbers, suggest_next_test_number, validate_test_number_availability
from core.auth import admin_required
from core.database import get_db
from core.extensions import app


@app.route('/api/test_register/check_duplicate', methods=['GET'])


def api_test_register_check_duplicate():
    """Checks if a test number is available or duplicate for a given class + subject."""
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    test_no = request.args.get('test_no', '').strip()
    board = request.args.get('board', '').strip()
    section = request.args.get('section', '').strip()
    exclude_id = request.args.get('exclude_id', type=int)
    if not class_ or not subject or not test_no:
        return jsonify({'status': 'error', 'message': 'Class, Subject, and Test Number are required'}), 400
    conn = get_db()
    is_avail, conflict = validate_test_number_availability(
        test_no, class_, subject, board=board, section=section, exclude_paper_id=exclude_id, db_conn=conn
    )
    conn.close()
    if is_avail:
        return jsonify({
            'status': 'success',
            'available': True,
            'canonical': canonical_test_no(test_no),
            'message': f"Test number '{test_no}' is available."
        })
    else:
        return jsonify({
            'status': 'error',
            'available': False,
            'code': 'DUPLICATE_TEST_NO',
            'conflict': conflict,
            'message': f"Test number '{test_no}' is already used for Class {class_} - {subject}."
        })



@app.route('/api/test_register/used_numbers', methods=['GET'])


def api_test_register_used_numbers():
    """Returns used test numbers and metadata for a class + subject."""
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    if not class_ or not subject:
        return jsonify({'status': 'success', 'used': [], 'count': 0})
    conn = get_db()
    used = get_used_test_numbers(class_, subject, db_conn=conn)
    conn.close()
    return jsonify({'status': 'success', 'used': used, 'count': len(used)})



@app.route('/api/test_register/suggest_next', methods=['GET'])


def api_test_register_suggest_next():
    """Suggests the next sequential test number for a class + subject."""
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    prefix = request.args.get('prefix', 'Test').strip() or 'Test'
    conn = get_db()
    suggested = suggest_next_test_number(class_, subject, prefix=prefix, db_conn=conn)
    conn.close()
    return jsonify({'status': 'success', 'suggested': suggested})



@app.route('/api/test_register/teachers_list', methods=['GET'])


def api_test_register_teachers_list():
    """Returns active teachers list for autocomplete suggestions."""
    conn = get_db()
    teachers = get_active_teachers_list(db_conn=conn)
    conn.close()
    return jsonify({'status': 'success', 'teachers': teachers})



@app.route('/admin/test_register', methods=['GET'])


@admin_required


def admin_test_register():
    """Dedicated Official Test Register page for Admin."""
    return render_template('admin_test_register.html')



@app.route('/api/admin/test_register/data', methods=['GET'])


@admin_required


def api_admin_test_register_data():
    """Returns filtered test register records with stats, newest first."""
    filters = {
        'board': request.args.get('board', '').strip(),
        'class': request.args.get('class', '').strip(),
        'section': request.args.get('section', '').strip(),
        'subject': request.args.get('subject', '').strip(),
        'teacher': request.args.get('teacher', '').strip(),
        'date_from': request.args.get('date_from', '').strip(),
        'date_to': request.args.get('date_to', '').strip(),
        'status': request.args.get('status', '').strip(),
        'paper_type': request.args.get('paper_type', '').strip(),
        'search': request.args.get('search', '').strip()
    }
    conn = get_db()
    data = get_test_register_records(filters, db_conn=conn)
    conn.close()
    return jsonify({
        'status': 'success',
        'records': data['records'],
        'filtered_count': data['filtered_count'],
        'total_count': data['total_count'],
        'today_count': data['today_count'],
        'active_count': data['active_count'],
        'deleted_count': data['deleted_count']
    })



@app.route('/api/admin/test_register/gap_analysis', methods=['GET'])


@admin_required


def api_admin_test_register_gap_analysis():
    """Calculates sequence gaps for a chosen class + subject."""
    class_ = request.args.get('class', '').strip()
    subject = request.args.get('subject', '').strip()
    if not class_ or not subject:
        return jsonify({'status': 'error', 'message': 'Class and Subject are required for gap analysis'}), 400
    conn = get_db()
    analysis = find_sequence_gaps(class_, subject, db_conn=conn)
    conn.close()
    return jsonify({'status': 'success', 'analysis': analysis})



@app.route('/api/admin/test_register/export_excel', methods=['GET'])


@admin_required


def api_admin_test_register_export_excel():
    """Exports the filtered Test Register to a styled .xlsx spreadsheet."""
    filters = {
        'board': request.args.get('board', '').strip(),
        'class': request.args.get('class', '').strip(),
        'section': request.args.get('section', '').strip(),
        'subject': request.args.get('subject', '').strip(),
        'teacher': request.args.get('teacher', '').strip(),
        'date_from': request.args.get('date_from', '').strip(),
        'date_to': request.args.get('date_to', '').strip(),
        'status': request.args.get('status', '').strip(),
        'paper_type': request.args.get('paper_type', '').strip(),
        'search': request.args.get('search', '').strip()
    }
    conn = get_db()
    buf = export_test_register_to_excel(filters, db_conn=conn)
    conn.close()
    filename = f"Official_Test_Register_{datetime.date.today().strftime('%Y%m%d')}.xlsx"
    return send_file(
        buf,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=filename
    )

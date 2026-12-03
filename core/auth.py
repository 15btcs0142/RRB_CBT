"""Auto-modularized from app.py -> core/auth.py"""

import datetime
import hashlib
import jwt
from flask import g, has_request_context, jsonify, redirect, request, session, url_for
from functools import wraps
from core.database import get_db
from core.extensions import JWT_EXPIRATION_HOURS, JWT_SECRET_KEY, app


def generate_jwt_token(identity, role, name=None, expires_in_hours=None):
    """
    Generate a signed JWT token using PyJWT.
    Claims: sub (identity), role (admin/teacher/student), name, iat, exp.
    """
    if expires_in_hours is None:
        expires_in_hours = JWT_EXPIRATION_HOURS
    now = datetime.datetime.now(datetime.timezone.utc)
    expiration = now + datetime.timedelta(hours=expires_in_hours)
    payload = {
        'sub': str(identity),
        'role': role,
        'name': name or str(identity),
        'iat': int(now.timestamp()),
        'exp': int(expiration.timestamp())
    }
    token = jwt.encode(payload, JWT_SECRET_KEY, algorithm='HS256')
    return token, int(expiration.timestamp())



def decode_jwt_token(token):
    """
    Decode and validate a signed JWT token using PyJWT.
    Returns payload dict if valid, or raises PyJWT exception if invalid/expired.
    """
    return jwt.decode(token, JWT_SECRET_KEY, algorithms=['HS256'])



def jwt_required(allowed_roles=None):
    """
    Decorator for API-only routes.
    Validates Authorization: Bearer <token> header.
    Attaches decoded payload to Flask context g.jwt_payload & g.jwt_user.
    Returns HTTP 401 Unauthorized if missing, expired, or invalid.
    """

    def decorator(f):
        @wraps(f)

        def decorated(*args, **kwargs):
            auth_header = request.headers.get('Authorization')
            if not auth_header:
                return jsonify({'status': 'error', 'message': 'Missing Authorization header'}), 401
            parts = auth_header.split()
            if len(parts) != 2 or parts[0].lower() != 'bearer':
                return jsonify({'status': 'error', 'message': 'Authorization header format must be Bearer <token>'}), 401
            token = parts[1]
            try:
                payload = decode_jwt_token(token)
                g.jwt_payload = payload
                g.jwt_user = {
                    'id': payload.get('sub'),
                    'role': payload.get('role'),
                    'name': payload.get('name')
                }
                if allowed_roles:
                    roles_list = [allowed_roles] if isinstance(allowed_roles, str) else allowed_roles
                    if payload.get('role') not in roles_list:
                        return jsonify({'status': 'error', 'message': 'Forbidden: Insufficient privileges'}), 403
            except jwt.ExpiredSignatureError:
                return jsonify({'status': 'error', 'message': 'Token has expired'}), 401
            except jwt.InvalidTokenError as e:
                return jsonify({'status': 'error', 'message': f'Invalid token: {str(e)}'}), 401
            return f(*args, **kwargs)
        return decorated
    return decorator



@app.errorhandler(429)


def ratelimit_handler(e):
    retry_after = getattr(e, 'retry_after', 60) or 60
    return jsonify({
        'status': 'error',
        'rate_limit': True,
        'retry_after': int(retry_after),
        'message': f'Server rate limit reached (13 requests per minute). Please wait {int(retry_after)} seconds before trying again.'
    }), 429



def hash_password(password):
    """
    Hash a password using SHA256 encryption.
    """
    return hashlib.sha256(password.encode()).hexdigest()



def verify_password(password, hashed):
    """
    Verify if a provided password matches its hashed version.
    """
    return hash_password(password) == hashed



def _is_api_request():
    return request.path.startswith('/api/') or request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest'



def admin_required(f):
    """
    Decorator to enforce admin login requirement on routes.
    Returns 401 JSON for API requests, redirects to admin_login for browser requests.
    """
    @wraps(f)

    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            if _is_api_request():
                return jsonify({'status': 'error', 'message': 'Unauthorized. Admin login required.'}), 401
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function



def student_required(f):
    """
    Decorator to enforce student login requirement on routes.
    Returns 401 JSON for API requests, redirects to index for browser requests.
    """
    @wraps(f)

    def decorated_function(*args, **kwargs):
        if not session.get('student_id'):
            if _is_api_request():
                return jsonify({'status': 'error', 'message': 'Unauthorized. Student session required.'}), 401
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function



def teacher_required(f):
    """
    Decorator to enforce teacher login requirement on routes.
    Returns 401 JSON for API requests, redirects to teacher_login for browser requests.
    """
    @wraps(f)

    def decorated_function(*args, **kwargs):
        if not session.get('teacher_logged_in'):
            if _is_api_request():
                return jsonify({'status': 'error', 'message': 'Unauthorized. Teacher login required.'}), 401
            return redirect(url_for('teacher_login'))
        return f(*args, **kwargs)
    return decorated_function



def teacher_has_access(teacher_id, class_name, subject_name):
    """
    Check if a teacher is allotted to the given class and subject.
    Admins are always granted access.
    """
    if has_request_context() and session.get('admin_logged_in'):
        return True
    if not teacher_id:
        return False
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""SELECT id FROM teacher_assignments 
                     WHERE teacher_id=? AND class=? AND LOWER(subject)=LOWER(?) LIMIT 1""",
                  (teacher_id, str(class_name).strip(), str(subject_name).strip()))
        row = c.fetchone()
        conn.close()
        return bool(row)
    except Exception as e:
        app.logger.error(f"Error checking teacher access: {e}")
        return True

"""
RRB CBT — Clean Modular Application Entrypoint
"""
import os
import threading

from core.extensions import (
    app,
    limiter,
    BASE_DIR,
    DB_PATH,
    UPLOAD_FOLDER,
    EXPORT_FOLDER,
    QB_UPLOAD_FOLDER,
    BRANDING_FOLDER,
    STUDENT_PIC_FOLDER,
    TEACHER_PIC_FOLDER,
    ALLOWED_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    JWT_SECRET_KEY,
    JWT_EXPIRATION_HOURS,
)
from core.database import (
    EnhancedRow,
    get_db,
    init_db,
    reset_exam_on_startup,
    get_setting,
    set_setting,
    get_site_config,
    get_maintenance_state,
    inject_branding,
    log_audit_event,
)
from core.auth import (
    admin_required,
    student_required,
    teacher_required,
    jwt_required,
    hash_password,
    verify_password,
)
from core.ai_providers import (
    init_redis_queue,
    ai_paper_thread_worker,
    generate_ai_content,
)

# Register all domain route modules onto `app`
import modules.student_exam
import modules.reattempts_lifecycle
import modules.admin_core
import modules.teacher_portal
import modules.question_bank
import modules.test_generator_ai
import modules.results_reports
import modules.coding_exams
import modules.scheduler
import modules.test_register
import modules.bulletins_notices
import modules.settings_errors
import modules.curriculum_admin
import modules.test_reset
import modules.admin_lists

# Initialize database & background AI paper worker
init_db()
init_redis_queue()
if not any(t.name == 'ai_paper_thread_worker' for t in threading.enumerate()):
    thread_daemon = threading.Thread(
        target=ai_paper_thread_worker,
        name='ai_paper_thread_worker',
        daemon=True,
    )
    thread_daemon.start()


if __name__ == '__main__':
    host = os.environ.get('HOST', '0.0.0.0')
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1', 'yes')

    if debug_mode:
        app.run(host=host, port=port, debug=True)
    else:
        try:
            from waitress import serve
            threads = int(os.environ.get('WAITRESS_THREADS', 64))
            print(f" * Starting Waitress WSGI server on http://{host}:{port} (threads={threads})")
            serve(app, host=host, port=port, threads=threads)
        except ImportError:
            app.run(host=host, port=port, debug=False, threaded=True)

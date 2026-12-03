"""Auto-modularized from app.py -> core/extensions.py"""

import os
import pydyf
import weasyprint
import weasyprint.pdf
import weasyprint.pdf.stream
from dotenv import load_dotenv
from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


# 1. Patch pydyf.PDF.__init__ compatibility with WeasyPrint 60.0 & pydyf 0.12+
_orig_pydyf_pdf_init = pydyf.PDF.__init__



def _patched_pydyf_pdf_init(self, version='1.7', identifier=None, *args, **kwargs):
    _orig_pydyf_pdf_init(self)
    if version:
        self.version = version.encode('ascii') if isinstance(version, str) else version
    else:
        self.version = b'1.7'
    if identifier:
        self.identifier = identifier.encode('ascii') if isinstance(identifier, str) else identifier



pydyf.PDF.__init__ = _patched_pydyf_pdf_init



def _patched_stream_transform(self, a=1, b=0, c=0, d=1, e=0, f=0):
    if hasattr(self, 'set_matrix'):
        self.set_matrix(a, b, c, d, e, f)
    else:
        self._matrix = (a, b, c, d, e, f)



weasyprint.pdf.stream.Stream.transform = _patched_stream_transform



# 3. Patch Stream.text_matrix alias compatibility with pydyf 0.12+
if not hasattr(weasyprint.pdf.stream.Stream, 'text_matrix'):

    def _stream_text_matrix(self, a=1, b=0, c=0, d=1, e=0, f=0):
        if hasattr(self, 'set_matrix'):
            self.set_matrix(a, b, c, d, e, f)
        elif hasattr(self, 'set_text_matrix'):
            self.set_text_matrix(a, b, c, d, e, f)
        else:
            self._matrix = (a, b, c, d, e, f)
    weasyprint.pdf.stream.Stream.text_matrix = _stream_text_matrix



load_dotenv('.env')



load_dotenv('apikey.env')



BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = Flask(
    'app',
    root_path=BASE_DIR,
    template_folder=os.path.join(BASE_DIR, 'templates'),
    static_folder=os.path.join(BASE_DIR, 'static'),
)



app.secret_key = os.environ.get('SECRET_KEY') or os.environ.get('FLASK_SECRET_KEY') or 'rrb-cbt-v104-secret-key-2024'



app.config['TEMPLATES_AUTO_RELOAD'] = True



app.config['SESSION_COOKIE_HTTPONLY'] = True



app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'



JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY', 'rrb_cbt_jwt_secret_key_2026_x98f72a')



JWT_EXPIRATION_HOURS = int(os.environ.get('JWT_EXPIRATION_HOURS', 24))



limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://"
)



# Configuration
UPLOAD_FOLDER = 'uploads'



EXPORT_FOLDER = 'exports'



QB_UPLOAD_FOLDER = 'question_bank_uploads'  # Raw PDFs for Question Bank



BRANDING_FOLDER = os.path.join('static', 'uploads', 'branding')



STUDENT_PIC_FOLDER = os.path.join('static', 'student_profile_pic')



TEACHER_PIC_FOLDER = os.path.join('static', 'Teacher_profile_picture')



ALLOWED_EXTENSIONS = {'csv'}



ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}



os.makedirs(UPLOAD_FOLDER, exist_ok=True)



os.makedirs(EXPORT_FOLDER, exist_ok=True)



os.makedirs(QB_UPLOAD_FOLDER, exist_ok=True)



os.makedirs('question_bank_images', exist_ok=True)



os.makedirs(os.path.join('static', 'uploads'), exist_ok=True)



os.makedirs(BRANDING_FOLDER, exist_ok=True)



os.makedirs(STUDENT_PIC_FOLDER, exist_ok=True)



os.makedirs(TEACHER_PIC_FOLDER, exist_ok=True)



app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER



app.config['EXPORT_FOLDER'] = EXPORT_FOLDER



app.config['BRANDING_FOLDER'] = BRANDING_FOLDER



app.config['STUDENT_PIC_FOLDER'] = STUDENT_PIC_FOLDER



app.config['TEACHER_PIC_FOLDER'] = TEACHER_PIC_FOLDER



app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max upload



# Database initialization
DB_PATH = os.path.join(BASE_DIR, 'database.db')

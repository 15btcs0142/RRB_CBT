import io
import re
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from evaluation import normalize_answer

TEMPLATE_VERSION = "CBT-v1.10-QTYPES-2026-BLOCK"

def generate_question_template(enabled_types=None) -> io.BytesIO:
    """
    Generates an Excel (.xlsx) question template with Block Layout:
    - English columns first (Cols A to G)
    - Hindi columns second (Cols H to N) in the exact same order for easy 1-to-1 copy-paste
    - Common settings at the end (Marks, Chapter, Difficulty)
    """
    if enabled_types is None:
        enabled_types = {'mcq': True, 'true_false': True, 'fill_blank': True, 'one_word': True}
    elif isinstance(enabled_types, (list, tuple, set)):
        enabled_types = {str(k).lower(): True for k in enabled_types}

    wb = openpyxl.Workbook()
    default_sheet = wb.active

    # Styling palettes
    hdr_eng = PatternFill("solid", fgColor="1E40AF")    # Rich Blue for English
    hdr_hi = PatternFill("solid", fgColor="C2410C")     # Deep Orange/Amber for Hindi
    hdr_meta = PatternFill("solid", fgColor="047857")   # Forest Green for Settings
    hdr_navy = PatternFill("solid", fgColor="1A237E")   # Dark Navy for Instructions

    hdr_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    text_font = Font(name="Segoe UI", size=10)
    example_font = Font(name="Segoe UI", size=10, italic=True, color="4B5563")
    example_fill = PatternFill("solid", fgColor="F8FAFC")

    thin_border = Border(
        left=Side(style="thin", color="D1D5DB"),
        right=Side(style="thin", color="D1D5DB"),
        top=Side(style="thin", color="D1D5DB"),
        bottom=Side(style="thin", color="D1D5DB")
    )

    def _apply_headers(ws, headers_list):
        for c_idx, (hdr, w, cat) in enumerate(headers_list, start=1):
            cell = ws.cell(row=1, column=c_idx, value=hdr)
            cell.font = hdr_font
            if cat == 'eng':
                cell.fill = hdr_eng
            elif cat == 'hi':
                cell.fill = hdr_hi
            else:
                cell.fill = hdr_meta
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border
            ws.column_dimensions[openpyxl.utils.get_column_letter(c_idx)].width = w

    def _apply_example(ws, ex_row):
        for c_idx, val in enumerate(ex_row, start=1):
            cell = ws.cell(row=2, column=c_idx, value=val)
            cell.font = example_font
            cell.fill = example_fill
            cell.border = thin_border
            cell.number_format = "@"

    # ─────────────────────────────────────────────────────────────
    # 1. INSTRUCTIONS SHEET
    # ─────────────────────────────────────────────────────────────
    ws_inst = wb.create_sheet(title="Instructions", index=0)
    ws_inst.views.sheetView[0].showGridLines = True

    instructions_data = [
        ["RRB CBT - OFFLINE QUESTION IMPORT TEMPLATE", "", ""],
        [f"Template Version: {TEMPLATE_VERSION}", "", ""],
        ["", "", ""],
        ["📋 EASY COPY-PASTE WORKFLOW (ENGLISH FIRST, THEN HINDI):", "", ""],
        ["• English Columns First:", "All English columns are grouped together first (A to G). You can select and paste your entire English question table directly!", ""],
        ["• Hindi Columns Second:", "All Hindi columns follow in the exact same format (H to N). You can select and paste your entire Hindi table directly!", ""],
        ["• No Shuffling Needed:", "You no longer need to alternate columns manually. Copy English in one go, then copy Hindi in one go!", ""],
        ["• English Only Option:", "If you don't have Hindi questions, leave the Hindi columns blank — the AI engine will auto-translate for Hindi-medium students.", ""],
        ["• Pipe Separator '|':", "For Fill in the Blank and One-Word synonyms, separate multiple answers with '|' (e.g. CPU | Central Processor).", ""],
        ["", "", ""],
        ["SHEET-BY-SHEET SPECIFICATIONS:", "", ""],
        ["Sheet Name", "Description", "Required & Supported Columns"],
        [
            "MCQ",
            "Multiple Choice Questions with 4 options.",
            "English: Question, Option A, Option B, Option C, Option D, Correct Answer, Explanation | Hindi: Question_Hindi, Option A_Hindi, Option B_Hindi, Option C_Hindi, Option D_Hindi, Correct Answer_Hindi, Explanation_Hindi | Settings: Marks, Chapter, Difficulty"
        ],
        [
            "True_False",
            "True or False statements with dropdown validation.",
            "English: Question, Correct Answer, Explanation | Hindi: Question_Hindi, Correct Answer_Hindi, Explanation_Hindi | Settings: Marks, Chapter, Difficulty"
        ],
        [
            "Fill_Blank",
            "Questions with 1 to 5 blanks. Write blanks as {{1}}, {{2}} or ____ (3+ underscores).",
            "English: Question, Blank 1 Answer, Blank 1 Alternates, Blank 2 Answer, Blank 2 Alternates, Explanation | Hindi: Question_Hindi, Blank 1 Answer_Hindi, Blank 1 Alternates_Hindi, Blank 2 Answer_Hindi, Blank 2 Alternates_Hindi, Explanation_Hindi | Settings: Marks, Chapter, Difficulty"
        ],
        [
            "One_Word",
            "Questions requiring student to type a short/one-word answer.",
            "English: Question, Answer, Alternates, Explanation | Hindi: Question_Hindi, Answer_Hindi, Alternates_Hindi, Explanation_Hindi | Settings: Marks, Chapter, Difficulty"
        ],
    ]

    for r_idx, row in enumerate(instructions_data, start=1):
        for c_idx, val in enumerate(row, start=1):
            cell = ws_inst.cell(row=r_idx, column=c_idx, value=val)
            if r_idx == 1:
                cell.font = Font(name="Segoe UI", size=14, bold=True, color="1A237E")
            elif r_idx in (2, 4, 11):
                cell.font = Font(name="Segoe UI", size=11, bold=True, color="374151")
            elif r_idx == 12:
                cell.font = hdr_font
                cell.fill = hdr_navy
                cell.alignment = Alignment(horizontal="left", vertical="center")
            else:
                cell.font = text_font
                if r_idx > 12:
                    cell.border = thin_border

    ws_inst.column_dimensions["A"].width = 22
    ws_inst.column_dimensions["B"].width = 45
    ws_inst.column_dimensions["C"].width = 85

    # ─────────────────────────────────────────────────────────────
    # 2. MCQ SHEET
    # ─────────────────────────────────────────────────────────────
    if enabled_types.get('mcq', True):
        ws_mcq = wb.create_sheet(title="MCQ")
        ws_mcq.views.sheetView[0].showGridLines = True
        ws_mcq.freeze_panes = "A2"

        mcq_headers = [
            # English Block
            ("Question", 45, 'eng'),
            ("Option A", 24, 'eng'),
            ("Option B", 24, 'eng'),
            ("Option C", 24, 'eng'),
            ("Option D", 24, 'eng'),
            ("Correct Answer", 18, 'eng'),
            ("Explanation", 30, 'eng'),

            # Hindi Block (Identical order for copy-paste)
            ("Question_Hindi", 45, 'hi'),
            ("Option A_Hindi", 24, 'hi'),
            ("Option B_Hindi", 24, 'hi'),
            ("Option C_Hindi", 24, 'hi'),
            ("Option D_Hindi", 24, 'hi'),
            ("Correct Answer_Hindi", 18, 'hi'),
            ("Explanation_Hindi", 30, 'hi'),

            # Settings
            ("Marks", 10, 'meta'),
            ("Chapter", 20, 'meta'),
            ("Difficulty", 14, 'meta')
        ]
        _apply_headers(ws_mcq, mcq_headers)

        ex_mcq = [
            # English
            "[EXAMPLE - DELETE OR EDIT] What is the powerhouse of the cell?",
            "Ribosome", "Mitochondria", "Nucleus", "Chloroplast",
            "B", "Mitochondria produce ATP for cellular energy.",
            # Hindi
            "कोशिका का पावरहाउस किसे कहा जाता है?",
            "राइबोसोम", "माइटोकॉन्ड्रिया", "नाभिक (केंद्रक)", "क्लोरोप्लास्ट",
            "B", "माइटोकॉन्ड्रिया कोशिकीय ऊर्जा के लिए एटीपी उत्पन्न करता है।",
            # Settings
            1, "Cell Biology", "Easy"
        ]
        _apply_example(ws_mcq, ex_mcq)

    # ─────────────────────────────────────────────────────────────
    # 3. TRUE / FALSE SHEET
    # ─────────────────────────────────────────────────────────────
    if enabled_types.get('true_false', True):
        ws_tf = wb.create_sheet(title="True_False")
        ws_tf.views.sheetView[0].showGridLines = True
        ws_tf.freeze_panes = "A2"

        tf_headers = [
            # English Block
            ("Question", 50, 'eng'),
            ("Correct Answer", 18, 'eng'),
            ("Explanation", 35, 'eng'),

            # Hindi Block
            ("Question_Hindi", 50, 'hi'),
            ("Correct Answer_Hindi", 18, 'hi'),
            ("Explanation_Hindi", 35, 'hi'),

            # Settings
            ("Marks", 10, 'meta'),
            ("Chapter", 20, 'meta'),
            ("Difficulty", 14, 'meta')
        ]
        _apply_headers(ws_tf, tf_headers)

        # Dropdown validation for Correct Answer (Col B)
        dv = DataValidation(type="list", formula1='"True,False"', allow_blank=False)
        dv.error = "Please choose True or False."
        dv.errorTitle = "Invalid Answer"
        ws_tf.add_data_validation(dv)
        dv.add("B2:B500")

        ex_tf = [
            # English
            "[EXAMPLE - DELETE OR EDIT] Sound travels faster in solids than in air.",
            "True", "Sound requires a medium and travels faster through denser molecular structures.",
            # Hindi
            "ध्वनि वायु की तुलना में ठोस में तेजी से यात्रा करती है।",
            "True", "ध्वनि को माध्यम की आवश्यकता होती है और यह सघन आणविक संरचनाओं में तेजी से यात्रा करती है।",
            # Settings
            1, "Sound", "Easy"
        ]
        _apply_example(ws_tf, ex_tf)

    # ─────────────────────────────────────────────────────────────
    # 4. FILL IN THE BLANK SHEET
    # ─────────────────────────────────────────────────────────────
    if enabled_types.get('fill_blank', True):
        ws_fb = wb.create_sheet(title="Fill_Blank")
        ws_fb.views.sheetView[0].showGridLines = True
        ws_fb.freeze_panes = "A2"

        fb_headers = [
            # English Block
            ("Question", 50, 'eng'),
            ("Blank 1 Answer", 20, 'eng'),
            ("Blank 1 Alternates", 26, 'eng'),
            ("Blank 2 Answer", 20, 'eng'),
            ("Blank 2 Alternates", 26, 'eng'),
            ("Explanation", 30, 'eng'),

            # Hindi Block
            ("Question_Hindi", 50, 'hi'),
            ("Blank 1 Answer_Hindi", 20, 'hi'),
            ("Blank 1 Alternates_Hindi", 26, 'hi'),
            ("Blank 2 Answer_Hindi", 20, 'hi'),
            ("Blank 2 Alternates_Hindi", 26, 'hi'),
            ("Explanation_Hindi", 30, 'hi'),

            # Settings
            ("Marks", 10, 'meta'),
            ("Chapter", 20, 'meta'),
            ("Difficulty", 14, 'meta')
        ]
        _apply_headers(ws_fb, fb_headers)

        ex_fb = [
            # English
            "[EXAMPLE - DELETE OR EDIT] Plants absorb water through {{1}} and transport it via {{2}} tissue.",
            "roots", "root hairs | root system",
            "xylem", "xylem vessels | xylem tissue",
            "Water absorption and transport in plants.",
            # Hindi
            "पौधे {{1}} के माध्यम से पानी अवशोषित करते हैं और {{2}} ऊतक के माध्यम से इसका परिवहन करते हैं।",
            "जड़ें", "जड़ों | मूल",
            "जाइलम", "जाइलम ऊतक | दारू",
            "पौधों में जल अवशोषण और परिवहन।",
            # Settings
            2, "Life Processes", "Medium"
        ]
        _apply_example(ws_fb, ex_fb)

    # ─────────────────────────────────────────────────────────────
    # 5. ONE-WORD SHEET
    # ─────────────────────────────────────────────────────────────
    if enabled_types.get('one_word', True):
        ws_ow = wb.create_sheet(title="One_Word")
        ws_ow.views.sheetView[0].showGridLines = True
        ws_ow.freeze_panes = "A2"

        ow_headers = [
            # English Block
            ("Question", 50, 'eng'),
            ("Answer", 22, 'eng'),
            ("Alternates", 32, 'eng'),
            ("Explanation", 32, 'eng'),

            # Hindi Block
            ("Question_Hindi", 50, 'hi'),
            ("Answer_Hindi", 22, 'hi'),
            ("Alternates_Hindi", 32, 'hi'),
            ("Explanation_Hindi", 32, 'hi'),

            # Settings
            ("Marks", 10, 'meta'),
            ("Chapter", 20, 'meta'),
            ("Difficulty", 14, 'meta')
        ]
        _apply_headers(ws_ow, ow_headers)

        ex_ow = [
            # English
            "[EXAMPLE - DELETE OR EDIT] What is the chemical symbol for gold?",
            "Au", "Aurum | au", "Au comes from the Latin word Aurum.",
            # Hindi
            "सोने का रासायनिक प्रतीक क्या है?",
            "Au", "Aurum | सोना", "सोने का लैटिन नाम ऑरम (Aurum) है।",
            # Settings
            1, "Elements", "Easy"
        ]
        _apply_example(ws_ow, ex_ow)

    # Remove default sheet
    if default_sheet in wb.worksheets and len(wb.worksheets) > 1:
        wb.remove(default_sheet)

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def parse_and_validate_questions_xlsx(file_content_or_path, enabled_types=None):
    """
    Parses an uploaded Excel workbook by sheet name and column headers.
    Supports both Block Layout (all English columns then all Hindi columns)
    and legacy/interleaved formats.
    """
    if isinstance(file_content_or_path, (bytes, bytearray)):
        bio = io.BytesIO(file_content_or_path)
        wb = openpyxl.load_workbook(bio, data_only=True)
    elif hasattr(file_content_or_path, 'read'):
        wb = openpyxl.load_workbook(file_content_or_path, data_only=True)
    else:
        wb = openpyxl.load_workbook(file_content_or_path, data_only=True)

    summary = {
        'MCQ': 0,
        'True_False': 0,
        'Fill_Blank': 0,
        'One_Word': 0,
        'total_valid': 0,
        'total_flagged': 0
    }

    valid_rows = []
    flagged_rows = []

    sheet_names = {s.strip().lower(): s for s in wb.sheetnames}

    def _c(val):
        if val is None:
            return ""
        s = str(val).strip()
        return re.sub(r"[\u200b\u200c\u200d\ufeff]", "", s)

    def _find_col(row, header_map, candidate_keys):
        for k in candidate_keys:
            norm_k = k.lower().replace(' ', '_')
            if norm_k in header_map:
                idx = header_map[norm_k]
                if idx < len(row) and row[idx] is not None:
                    val = _c(row[idx])
                    if val:
                        return val
        return ""

    # ─────────────────────────────────────────────────────────
    # 1. PARSE MCQ SHEET
    # ─────────────────────────────────────────────────────────
    mcq_key = next((k for k in sheet_names if k in ('mcq', 'multiple_choice', 'mcqs')), None)
    if mcq_key:
        ws = wb[sheet_names[mcq_key]]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header_map = {}
            for col_idx, col_name in enumerate(rows[0]):
                if col_name:
                    norm_h = _c(col_name).lower().replace(' ', '_')
                    header_map[norm_h] = col_idx

            for r_idx, r in enumerate(rows[1:], start=2):
                if not r or all(_c(cell) == '' for cell in r):
                    continue

                q_text = _find_col(r, header_map, ['question', 'questions', 'question_text', 'q'])
                if not q_text or '[example' in q_text.lower():
                    continue

                opt_a = _find_col(r, header_map, ['option_a', 'optiona', 'a', 'option_1', 'option1'])
                opt_b = _find_col(r, header_map, ['option_b', 'optionb', 'b', 'option_2', 'option2'])
                opt_c = _find_col(r, header_map, ['option_c', 'optionc', 'c', 'option_3', 'option3'])
                opt_d = _find_col(r, header_map, ['option_d', 'optiond', 'd', 'option_4', 'option4'])
                explanation = _find_col(r, header_map, ['explanation', 'solution', 'explain', 'rationale'])

                # Hindi columns
                q_hi = _find_col(r, header_map, ['question_hindi', 'question_hi', 'hindi_question', 'questions_hindi', 'question_(hindi)'])
                opt_a_hi = _find_col(r, header_map, ['option_a_hindi', 'option_a_hi', 'hindi_option_a', 'optiona_hindi', 'a_hindi', 'option_a_(hindi)'])
                opt_b_hi = _find_col(r, header_map, ['option_b_hindi', 'option_b_hi', 'hindi_option_b', 'optionb_hindi', 'b_hindi', 'option_b_(hindi)'])
                opt_c_hi = _find_col(r, header_map, ['option_c_hindi', 'option_c_hi', 'hindi_option_c', 'optionc_hindi', 'c_hindi', 'option_c_(hindi)'])
                opt_d_hi = _find_col(r, header_map, ['option_d_hindi', 'option_d_hi', 'hindi_option_d', 'optiond_hindi', 'd_hindi', 'option_d_(hindi)'])
                explanation_hi = _find_col(r, header_map, ['explanation_hindi', 'explanation_hi', 'hindi_explanation', 'solution_hindi', 'explanation_(hindi)'])

                # Correct answer (English preferred, fallback to Hindi if provided)
                ans_raw = _find_col(r, header_map, ['correct_answer', 'correct_option', 'answer', 'correct', 'correctoption', 'ans'])
                if not ans_raw:
                    ans_raw = _find_col(r, header_map, ['correct_answer_hindi', 'correct_option_hindi', 'answer_hindi', 'correct_hindi'])

                chapter = _find_col(r, header_map, ['chapter', 'topic', 'unit'])
                marks_val = _find_col(r, header_map, ['marks', 'mark', 'points'])
                try:
                    marks = int(float(marks_val)) if marks_val else 1
                except Exception:
                    marks = 1

                # Validation
                errs = []
                if not q_text:
                    errs.append("Question text is empty.")
                if not (opt_a and opt_b):
                    errs.append("At least Option A and Option B are required.")
                if not ans_raw:
                    errs.append("Correct answer is missing.")

                if errs:
                    flagged_rows.append({
                        'sheet': 'MCQ', 'row': r_idx, 'error': " ".join(errs),
                        'question': q_text, 'data': {'question': q_text, 'option_a': opt_a, 'option_b': opt_b, 'option_c': opt_c, 'option_d': opt_d, 'correct_answer': ans_raw}
                    })
                    summary['total_flagged'] += 1
                else:
                    valid_rows.append({
                        'question_type': 'MCQ',
                        'question': q_text,
                        'question_hi': q_hi,
                        'option_a': opt_a,
                        'option_a_hi': opt_a_hi,
                        'option_b': opt_b,
                        'option_b_hi': opt_b_hi,
                        'option_c': opt_c,
                        'option_c_hi': opt_c_hi,
                        'option_d': opt_d,
                        'option_d_hi': opt_d_hi,
                        'correct_answer': ans_raw,
                        'explanation': explanation,
                        'explanation_hi': explanation_hi,
                        'chapter': chapter,
                        'marks': marks
                    })
                    summary['MCQ'] += 1
                    summary['total_valid'] += 1

    # ─────────────────────────────────────────────────────────
    # 2. PARSE TRUE / FALSE SHEET
    # ─────────────────────────────────────────────────────────
    tf_key = next((k for k in sheet_names if k in ('true_false', 'truefalse', 'tf', 'true-false')), None)
    if tf_key:
        ws = wb[sheet_names[tf_key]]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header_map = {}
            for col_idx, col_name in enumerate(rows[0]):
                if col_name:
                    norm_h = _c(col_name).lower().replace(' ', '_')
                    header_map[norm_h] = col_idx

            for r_idx, r in enumerate(rows[1:], start=2):
                if not r or all(_c(cell) == '' for cell in r):
                    continue

                q_text = _find_col(r, header_map, ['question', 'questions', 'question_text'])
                if not q_text or '[example' in q_text.lower():
                    continue

                q_hi = _find_col(r, header_map, ['question_hindi', 'question_hi', 'hindi_question', 'question_(hindi)'])
                ans_raw = _find_col(r, header_map, ['correct_answer', 'correct', 'answer', 'correct_(true/false)'])
                if not ans_raw:
                    ans_raw = _find_col(r, header_map, ['correct_answer_hindi', 'correct_hindi', 'correct_hindi_(सत्य/असत्य)', 'answer_hindi'])

                explanation = _find_col(r, header_map, ['explanation', 'solution'])
                explanation_hi = _find_col(r, header_map, ['explanation_hindi', 'explanation_hi', 'hindi_explanation', 'explanation_(hindi)'])
                chapter = _find_col(r, header_map, ['chapter', 'topic'])
                marks_val = _find_col(r, header_map, ['marks', 'mark'])
                try:
                    marks = int(float(marks_val)) if marks_val else 1
                except Exception:
                    marks = 1

                errs = []
                if not q_text:
                    errs.append("Question text is empty.")

                ans_norm = ans_raw.lower()
                true_vals = {'true', 't', '1', 'yes', 'सही', 'सत्य'}
                false_vals = {'false', 'f', '0', 'no', 'गलत', 'असत्य'}
                parsed_bool = None

                if ans_norm in true_vals:
                    parsed_bool = True
                elif ans_norm in false_vals:
                    parsed_bool = False
                else:
                    errs.append(f"Unrecognized True/False answer '{ans_raw}'. Must be True, False, T, F, or सही/गलत.")

                if errs:
                    flagged_rows.append({
                        'sheet': 'True_False', 'row': r_idx, 'error': " ".join(errs),
                        'question': q_text, 'data': {'question': q_text, 'correct_answer': ans_raw, 'explanation': explanation}
                    })
                    summary['total_flagged'] += 1
                else:
                    valid_rows.append({
                        'question_type': 'true_false',
                        'question': q_text,
                        'question_hi': q_hi,
                        'correct': parsed_bool,
                        'correct_answer': 'True' if parsed_bool else 'False',
                        'explanation': explanation,
                        'explanation_hi': explanation_hi,
                        'chapter': chapter,
                        'marks': marks
                    })
                    summary['True_False'] += 1
                    summary['total_valid'] += 1

    # ─────────────────────────────────────────────────────────
    # 3. PARSE FILL IN THE BLANK SHEET
    # ─────────────────────────────────────────────────────────
    fb_key = next((k for k in sheet_names if k in ('fill_blank', 'fillblank', 'fib', 'fill-blank', 'fill_in_the_blank')), None)
    if fb_key:
        ws = wb[sheet_names[fb_key]]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header_map = {}
            for col_idx, col_name in enumerate(rows[0]):
                if col_name:
                    norm_h = _c(col_name).lower().replace(' ', '_')
                    header_map[norm_h] = col_idx

            for r_idx, r in enumerate(rows[1:], start=2):
                if not r or all(_c(cell) == '' for cell in r):
                    continue

                q_text = _find_col(r, header_map, ['question', 'questions', 'question_text'])
                if not q_text or '[example' in q_text.lower():
                    continue

                q_hi = _find_col(r, header_map, ['question_hindi', 'question_hi', 'hindi_question', 'question_(hindi)'])
                explanation = _find_col(r, header_map, ['explanation', 'solution'])
                explanation_hi = _find_col(r, header_map, ['explanation_hindi', 'explanation_hi', 'hindi_explanation', 'explanation_(hindi)'])
                chapter = _find_col(r, header_map, ['chapter', 'topic'])

                # Normalize blanks: convert runs of 3+ underscores into {{1}}, {{2}}...
                if not re.search(r'\{\{\d+\}\}', q_text) and re.search(r'_{3,}', q_text):
                    b_counter = 0
                    def _repl(m):
                        nonlocal b_counter
                        b_counter += 1
                        return f"{{{{{b_counter}}}}}"
                    q_text = re.sub(r'_{3,}', _repl, q_text)

                placeholder_indices = sorted(list(set(int(m) for m in re.findall(r'\{\{(\d+)\}\}', q_text))))

                blanks = []
                errs = []
                for b_num in range(1, 6):
                    b_ans = _find_col(r, header_map, [f'blank_{b_num}_answer', f'blank{b_num}_answer', f'blank_{b_num}'])
                    b_ans_hi = _find_col(r, header_map, [f'blank_{b_num}_answer_hindi', f'blank{b_num}_answer_hindi', f'blank_{b_num}_hi', f'blank_{b_num}_hindi'])
                    b_alts_raw = _find_col(r, header_map, [f'blank_{b_num}_alternates', f'blank{b_num}_alternates', f'blank_{b_num}_alt'])
                    b_alts_hi_raw = _find_col(r, header_map, [f'blank_{b_num}_alternates_hindi', f'blank{b_num}_alternates_hindi', f'blank_{b_num}_alt_hi'])

                    primary_b_ans = b_ans or b_ans_hi
                    if primary_b_ans or b_alts_raw or b_alts_hi_raw or (placeholder_indices and b_num in placeholder_indices):
                        if not primary_b_ans:
                            errs.append(f"Blank {b_num} answer is missing.")
                        alts = [a.strip() for a in b_alts_raw.split('|') if a.strip()] if b_alts_raw else []
                        if b_alts_hi_raw:
                            alts.extend([a.strip() for a in b_alts_hi_raw.split('|') if a.strip()])
                        if b_ans_hi and b_ans_hi != primary_b_ans and b_ans_hi not in alts:
                            alts.append(b_ans_hi)

                        seen_alts = set()
                        deduped_alts = []
                        for a in alts:
                            norm_a = normalize_answer(a)
                            if norm_a and norm_a != normalize_answer(primary_b_ans) and norm_a not in seen_alts:
                                seen_alts.add(norm_a)
                                deduped_alts.append(a)

                        blanks.append({
                            'index': b_num,
                            'answer': primary_b_ans,
                            'alternates': deduped_alts
                        })

                if placeholder_indices:
                    if len(placeholder_indices) != len(blanks):
                        errs.append(f"Blank placeholder count ({len(placeholder_indices)}) does not match answers given ({len(blanks)}).")
                elif blanks:
                    if len(blanks) == 1:
                        q_text = f"{q_text} {{{{1}}}}"
                    else:
                        errs.append("Question text does not contain {{1}}, {{2}} placeholders for the blanks.")
                else:
                    errs.append("No blank answers provided.")

                if errs:
                    flagged_rows.append({
                        'sheet': 'Fill_Blank', 'row': r_idx, 'error': " ".join(errs),
                        'question': q_text, 'data': {'question': q_text, 'blanks': blanks, 'explanation': explanation}
                    })
                    summary['total_flagged'] += 1
                else:
                    valid_rows.append({
                        'question_type': 'fill_blank',
                        'question': q_text,
                        'question_hi': q_hi,
                        'blanks': blanks,
                        'explanation': explanation,
                        'explanation_hi': explanation_hi,
                        'chapter': chapter,
                        'marks': max(1, len(blanks))
                    })
                    summary['Fill_Blank'] += 1
                    summary['total_valid'] += 1

    # ─────────────────────────────────────────────────────────
    # 4. PARSE ONE-WORD SHEET
    # ─────────────────────────────────────────────────────────
    ow_key = next((k for k in sheet_names if k in ('one_word', 'oneword', 'short_answer', 'one-word')), None)
    if ow_key:
        ws = wb[sheet_names[ow_key]]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header_map = {}
            for col_idx, col_name in enumerate(rows[0]):
                if col_name:
                    norm_h = _c(col_name).lower().replace(' ', '_')
                    header_map[norm_h] = col_idx

            for r_idx, r in enumerate(rows[1:], start=2):
                if not r or all(_c(cell) == '' for cell in r):
                    continue

                q_text = _find_col(r, header_map, ['question', 'questions', 'question_text'])
                if not q_text or '[example' in q_text.lower():
                    continue

                q_hi = _find_col(r, header_map, ['question_hindi', 'question_hi', 'hindi_question', 'question_(hindi)'])
                ans = _find_col(r, header_map, ['answer', 'correct_answer', 'correct'])
                ans_hi = _find_col(r, header_map, ['answer_hindi', 'correct_answer_hindi', 'hindi_answer'])
                primary_ans = ans or ans_hi

                alts_raw = _find_col(r, header_map, ['alternates', 'alternate_answers', 'synonyms'])
                alts_hi_raw = _find_col(r, header_map, ['alternates_hindi', 'alternate_answers_hindi'])

                explanation = _find_col(r, header_map, ['explanation', 'solution'])
                explanation_hi = _find_col(r, header_map, ['explanation_hindi', 'explanation_hi', 'hindi_explanation', 'explanation_(hindi)'])
                chapter = _find_col(r, header_map, ['chapter', 'topic'])
                marks_val = _find_col(r, header_map, ['marks', 'mark'])
                try:
                    marks = int(float(marks_val)) if marks_val else 1
                except Exception:
                    marks = 1

                errs = []
                if not q_text:
                    errs.append("Question text is empty.")
                if not primary_ans:
                    errs.append("Primary answer is missing.")

                alts = [a.strip() for a in alts_raw.split('|') if a.strip()] if alts_raw else []
                if alts_hi_raw:
                    alts.extend([a.strip() for a in alts_hi_raw.split('|') if a.strip()])
                if ans_hi and ans_hi != primary_ans and ans_hi not in alts:
                    alts.append(ans_hi)

                seen_alts = set()
                deduped_alts = []
                for a in alts:
                    norm_a = normalize_answer(a)
                    if norm_a and norm_a != normalize_answer(primary_ans) and norm_a not in seen_alts:
                        seen_alts.add(norm_a)
                        deduped_alts.append(a)

                if errs:
                    flagged_rows.append({
                        'sheet': 'One_Word', 'row': r_idx, 'error': " ".join(errs),
                        'question': q_text, 'data': {'question': q_text, 'answer': primary_ans, 'alternates': deduped_alts, 'explanation': explanation}
                    })
                    summary['total_flagged'] += 1
                else:
                    valid_rows.append({
                        'question_type': 'one_word',
                        'question': q_text,
                        'question_hi': q_hi,
                        'answer': primary_ans,
                        'alternates': deduped_alts,
                        'explanation': explanation,
                        'explanation_hi': explanation_hi,
                        'chapter': chapter,
                        'marks': marks
                    })
                    summary['One_Word'] += 1
                    summary['total_valid'] += 1

    return {
        'summary': summary,
        'valid_rows': valid_rows,
        'flagged_rows': flagged_rows
    }

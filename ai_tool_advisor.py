"""
AI Tool Advisor for RRB CBT Exams
Analyzes subject, class, curriculum guidelines, and question content
to determine assistive tools (GATE-style Scientific Calculator, Basic Calculator,
Math/Science Symbol Palette, Periodic Table) permitted for each exam.
"""

import re
import os
from typing import Dict, Any, Optional, List


def _extract_grade(class_name: Optional[str]) -> int:
    """Extract numeric grade (1-12, or 13 for higher/engineering/GATE) from class string."""
    if not class_name:
        return 10
    c_str = str(class_name).strip().lower()
    
    if any(k in c_str for k in ('gate', 'jee', 'neet', 'b.tech', 'btech', 'engineering', 'college', 'higher', 'university')):
        return 13
    
    # Roman numerals for grades
    roman_map = {'xii': 12, 'xi': 11, 'x': 10, 'ix': 9, 'viii': 8, 'vii': 7, 'vi': 6, 'v': 5}
    for r, num in roman_map.items():
        if re.search(r'\b' + r + r'\b', c_str):
            return num
            
    # Digits like "Class 12", "12th", "Grade 12"
    m = re.search(r'(\d+)', c_str)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
            
    return 10


def _classify_subject(subject_name: Optional[str]) -> str:
    """Classifies subject into canonical domain category."""
    if not subject_name:
        return 'general'
    s = str(subject_name).strip().lower()

    # Physics
    if any(k in s for k in ('physic', 'भौतिक', 'mechanic', 'electrodynamic', 'thermodynamic', 'optics')):
        return 'physics'

    # Chemistry
    if any(k in s for k in ('chemist', 'रसायन', 'organic chem', 'inorganic', 'physical chem')):
        return 'chemistry'

    # Mathematics
    if any(k in s for k in ('math', 'गणित', 'calculus', 'algebra', 'trigonometry', 'statistic', 'quant')):
        return 'mathematics'

    # Commerce / Accounts
    if any(k in s for k in ('account', 'लेखाशास्त्र', 'busi', 'commerce', 'finance', 'taxation', 'costing')):
        return 'commerce'

    # Engineering / Competitive
    if any(k in s for k in ('gate', 'jee', 'engineering', 'aptitude', 'technical', 'reasoning')):
        return 'engineering'

    # Biology
    if any(k in s for k in ('bio', 'जीवविज्ञान', 'zoology', 'botany', 'life science')):
        return 'biology'

    # Languages
    if any(k in s for k in ('english', 'hindi', 'sanskrit', 'urdu', 'french', 'german', 'language', 'literature', 'vyakaran')):
        return 'language'

    # Humanities / Social
    if any(k in s for k in ('history', 'geography', 'civic', 'politi', 'social', 'इतिहास', 'भूगोल', 'नागरिक')):
        return 'humanities'

    # General Science
    if any(k in s for k in ('science', 'विज्ञान')):
        return 'science'

    return 'general'


def _inspect_question_content(questions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Inspects question texts and answers for calculation and formula intensity."""
    if not questions:
        return {'calc_intensity': 0.0, 'has_formulas': False, 'has_chemistry': False, 'sample_count': 0}

    calc_keywords = re.compile(
        r'\b(calculate|compute|evaluate|find the value|magnitude|velocity|acceleration|resistance|'
        r'frequency|capacitance|inductance|wavelength|molarity|molality|half-life|work done|power|'
        r'percentage|interest|ratio|mean|median|variance|standard deviation|integral|derivative)\b',
        re.IGNORECASE
    )
    math_symbols = re.compile(r'[\^√∫∑∂ΔπλθμΩ±≈≠≤≥×÷%]|\\frac|\\sqrt|\\times|10\^|x\^2|sin\(|cos\(|tan\(|log\(|ln\(')
    chem_symbols = re.compile(r'(?:H2SO4|CO2|H2O|NaCl|KMnO4|HCl|NaOH|CaCO3|Fe2O3|CH4|C6H12O6|→|⇌|\(aq\)|\(s\)|\(g\)|\(l\))')

    total = len(questions)
    calc_hits = 0
    formula_hits = 0
    chem_hits = 0

    for q in questions:
        q_text = str(q.get('question') or '') + ' ' + str(q.get('correct_answer') or '')
        opts = ' '.join(str(q.get(f'option_{k}') or '') for k in ('a', 'b', 'c', 'd'))
        full_text = q_text + ' ' + opts

        if calc_keywords.search(full_text) or re.search(r'\d+\s*[\+\-\*\/\^]\s*\d+', full_text):
            calc_hits += 1
        if math_symbols.search(full_text):
            formula_hits += 1
        if chem_symbols.search(full_text):
            chem_hits += 1

    return {
        'calc_intensity': round(calc_hits / total, 2) if total > 0 else 0.0,
        'has_formulas': formula_hits > 0,
        'has_chemistry': chem_hits > 0,
        'sample_count': total
    }


def determine_exam_tools(
    class_name: Optional[str],
    subject: Optional[str],
    test_no: Optional[str] = "",
    questions_sample: Optional[List[Dict[str, Any]]] = None,
    gemini_key: Optional[str] = None
) -> Dict[str, Any]:
    """
    Intelligently analyzes the exam context and decides which tools
    (GATE Scientific Calculator, Basic Calculator, Math/Science Symbol Palette, Periodic Table)
    should be unlocked for the candidate during the exam.
    
    Returns:
    {
        "calculator": "scientific" | "basic" | "none",
        "symbol_palette": bool,
        "periodic_table": bool,
        "ai_reason": str,
        "tool_label": str
    }
    """
    grade = _extract_grade(class_name)
    category = _classify_subject(subject)
    content_meta = _inspect_question_content(questions_sample or [])

    # Default tool config
    tool_cfg = {
        'calculator': 'none',
        'symbol_palette': False,
        'periodic_table': False,
        'ai_reason': '',
        'tool_label': 'None'
    }

    # 1. Senior Secondary & Higher (Class 11, 12, Engineering, GATE, JEE)
    if grade >= 11:
        if category in ('physics', 'engineering'):
            tool_cfg['calculator'] = 'scientific'
            tool_cfg['symbol_palette'] = True
            tool_cfg['tool_label'] = 'GATE Scientific Calculator & Math Palette'
            tool_cfg['ai_reason'] = (
                f"Class {grade} {subject or 'Physics'}: Numerical problems and formula derivations detected. "
                "GATE-style Virtual Scientific Calculator and Scientific Symbol Palette enabled."
            )
            return tool_cfg

        elif category == 'mathematics':
            tool_cfg['calculator'] = 'scientific'
            tool_cfg['symbol_palette'] = True
            tool_cfg['tool_label'] = 'GATE Scientific Calculator & Math Palette'
            tool_cfg['ai_reason'] = (
                f"Class {grade} {subject or 'Mathematics'}: Calculus, trigonometry, and complex numerical evaluations. "
                "GATE-style Virtual Scientific Calculator and Mathematical Symbol Palette enabled."
            )
            return tool_cfg

        elif category == 'chemistry':
            tool_cfg['calculator'] = 'scientific'
            tool_cfg['symbol_palette'] = True
            tool_cfg['periodic_table'] = True
            tool_cfg['tool_label'] = 'GATE Scientific Calculator & Chemical Formula Palette'
            tool_cfg['ai_reason'] = (
                f"Class {grade} {subject or 'Chemistry'}: Stoichiometry, thermodynamics, and molecular formulas. "
                "GATE-style Virtual Scientific Calculator and Chemical Subscript/Superscript Palette enabled."
            )
            return tool_cfg

        elif category == 'commerce':
            tool_cfg['calculator'] = 'basic'
            tool_cfg['symbol_palette'] = False
            tool_cfg['tool_label'] = 'Standard Financial Calculator'
            tool_cfg['ai_reason'] = (
                f"Class {grade} {subject or 'Accountancy'}: Accounting and balance sheet computations. "
                "Standard 4-Function Calculator enabled."
            )
            return tool_cfg

        elif category in ('biology', 'language', 'humanities'):
            tool_cfg['calculator'] = 'none'
            tool_cfg['symbol_palette'] = (category == 'biology')  # Biology may use sub/superscripts e.g. CO2, O2
            tool_cfg['tool_label'] = 'Formula Palette Only' if tool_cfg['symbol_palette'] else 'No Assistive Tools'
            tool_cfg['ai_reason'] = (
                f"Class {grade} {subject}: Theoretical and qualitative syllabus. Calculator not permitted as per exam rules."
            )
            return tool_cfg

        elif content_meta['calc_intensity'] >= 0.35:
            tool_cfg['calculator'] = 'scientific'
            tool_cfg['symbol_palette'] = True
            tool_cfg['tool_label'] = 'GATE Scientific Calculator'
            tool_cfg['ai_reason'] = (
                f"AI Content Analysis: Detected calculation-intensive questions ({int(content_meta['calc_intensity']*100)}% density). "
                "Assistive Scientific Calculator enabled."
            )
            return tool_cfg

    # 2. Secondary (Class 9 - 10)
    elif grade in (9, 10):
        # Always provide symbol palette for Science and Math so students can easily write H2O, x^2, etc.
        if category in ('physics', 'chemistry', 'mathematics', 'science'):
            tool_cfg['symbol_palette'] = True
            # Check if calculation intensity is unusually high (e.g. specialized numerical practice)
            if content_meta['calc_intensity'] >= 0.40:
                tool_cfg['calculator'] = 'scientific'
                tool_cfg['tool_label'] = 'GATE Scientific Calculator & Symbol Palette'
                tool_cfg['ai_reason'] = (
                    f"Class {grade} {subject}: AI detected heavy numerical calculations in test paper. "
                    "Scientific Calculator & Symbol Palette enabled."
                )
            else:
                tool_cfg['calculator'] = 'none'
                tool_cfg['tool_label'] = 'Symbol & Sub/Superscript Palette'
                tool_cfg['ai_reason'] = (
                    f"Class {grade} {subject}: Standard Board syllabus requires mental arithmetic. "
                    "Calculator disabled; Math & Chemical Symbol Palette enabled for typing answers."
                )
            return tool_cfg

    # 3. Middle / Primary (Class 1 - 8)
    else:
        if category in ('mathematics', 'science'):
            tool_cfg['symbol_palette'] = True
            tool_cfg['calculator'] = 'none'
            tool_cfg['tool_label'] = 'Symbol Palette'
            tool_cfg['ai_reason'] = f"Class {grade} {subject}: Foundational arithmetic syllabus. Calculator disabled."
            return tool_cfg

    # 4. Default / Fallback
    tool_cfg['ai_reason'] = f"Syllabus for {subject or 'Exam'} (Class {grade}): Standard exam environment."
    return tool_cfg


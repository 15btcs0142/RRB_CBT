"""
evaluation.py - Evaluation, normalization, fuzzy matching, and scoring
for typed question types (True/False, Fill in the Blank, One-Word).
Supports English and Hindi (Devanagari), with typo tolerance, alternate answers,
context word trimming, light stemming, and proportional partial credit.
"""

import re
import unicodedata
from typing import List, Dict, Union, Any, Tuple


def normalize_answer(text: str) -> str:
    """
    Normalizes a student answer or accepted answer for comparison.
    1. Unicode NFC normalization (handles decomposed Devanagari accents/vowels).
    2. Removes zero-width characters (ZWSP, ZWJ, ZWNJ, BOM).
    3. Lowercase.
    4. Trims leading and trailing whitespace and punctuation.
    5. Collapses internal consecutive whitespace to a single space.
    """
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)

    # 1. Unicode NFC
    text = unicodedata.normalize("NFC", text)

    # 2. Remove zero-width characters: \u200B (ZWSP), \u200C (ZWNJ), \u200D (ZWJ), \uFEFF (BOM)
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)

    # 3. Lowercase
    text = text.lower()

    # 4. Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()

    # 5. Strip leading & trailing common punctuation (e.g. .,;:!?-—'"()[]{}।॥)
    # Note: Keep internal punctuation (e.g. 'c++' or 'in-vivo' or '3.14') intact, only strip edges
    text = text.strip(" \t\n\r.,;:!?-—'\"`~()[]{}।॥*#")

    return text


def damerau_levenshtein_distance(s1: str, s2: str) -> int:
    """
    Computes Damerau-Levenshtein distance between s1 and s2:
    Counts insertions, deletions, substitutions, and transpositions of adjacent characters.
    """
    len1, len2 = len(s1), len(s2)
    if len1 == 0:
        return len2
    if len2 == 0:
        return len1

    inf = len1 + len2
    da = {}
    d = [[0] * (len2 + 2) for _ in range(len1 + 2)]

    d[0][0] = inf
    for i in range(len1 + 1):
        d[i + 1][0] = inf
        d[i + 1][1] = i
    for j in range(len2 + 1):
        d[0][j + 1] = inf
        d[1][j + 1] = j

    for i in range(1, len1 + 1):
        db = 0
        for j in range(1, len2 + 1):
            i1 = da.get(s2[j - 1], 0)
            j1 = db
            cost = 0 if s1[i - 1] == s2[j - 1] else 1
            if cost == 0:
                db = j

            d[i + 1][j + 1] = min(
                d[i][j + 1] + 1,        # deletion
                d[i + 1][j] + 1,        # insertion
                d[i][j] + cost,         # substitution
                d[i1][j1] + (i - i1 - 1) + 1 + (j - j1 - 1)  # transposition
            )
        da[s1[i - 1]] = i

    return d[len1 + 1][len2 + 1]


def fuzzy_match(student_norm: str, accepted_norm: str) -> bool:
    """
    Fuzzy tolerance matching based on agreed rules:
    - If either contains any digits (0-9 or Hindi numerals): exact match only.
    - Length 1 to 3 characters: exact match only (avoids 'cat' matching 'car').
    - Length 4 to 7 characters: allows 1 edit (insertion/deletion/sub/transposition).
    - Length 8 or more characters: allows 2 edits.
    """
    if not student_norm or not accepted_norm:
        return False

    if student_norm == accepted_norm:
        return True

    # Rule: digits require exact match (including Devanagari numerals ०-९)
    has_digit_s = bool(re.search(r"[\d\u0966-\u096F]", student_norm))
    has_digit_a = bool(re.search(r"[\d\u0966-\u096F]", accepted_norm))
    if has_digit_s or has_digit_a:
        return False

    ref_len = max(len(student_norm), len(accepted_norm))
    len_diff = abs(len(student_norm) - len(accepted_norm))

    # Length 1-3: exact only
    if ref_len <= 3:
        return False

    # Length 4-7: 1 edit max
    if ref_len <= 7:
        if len_diff > 1:
            return False
        return damerau_levenshtein_distance(student_norm, accepted_norm) <= 1

    # Length 8+: 2 edits max
    if len_diff > 2:
        return False
    return damerau_levenshtein_distance(student_norm, accepted_norm) <= 2


# ── CONTEXT TRIMMING & LIGHT STEMMING (OPTION 1) ──────────────────────────────
# ── SCIENTIFIC & CHEMICAL FORMULA TRANSLATIONS ────────────────────────────────
UNICODE_SUBSCRIPT_MAP = str.maketrans('₀₁₂₃₄₅₆₇₈₉₊₋ₐₑₒₓ', '0123456789+-aeox')
UNICODE_SUPERSCRIPT_MAP = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ', '0123456789+-n')

GENERIC_DESCRIPTORS = {
    "loop", "statement", "operator", "clause", "command", "function", 
    "method", "class", "keyword", "tag", "property", "attribute", 
    "variable", "datatype", "type", "structure"
}


def stem_word(w: str) -> str:
    """
    Light rule-based English word stemmer to handle common inflections (-ed, -ing, -s, -es)
    while safeguarding common short words and double consonants.
    """
    w = w.lower().strip()
    if len(w) <= 3:
        return w
    # Don't strip 'ss' (class, pass, address, process)
    if w.endswith('ss'):
        return w
    # -ing (controlling -> control, sorting -> sort)
    if w.endswith('ing') and len(w) > 5:
        base = w[:-3]
        if len(base) > 2 and base[-1] == base[-2]:
            base = base[:-1]
        return base
    # -ed (controlled -> control, sorted -> sort)
    if w.endswith('ed') and len(w) > 4:
        base = w[:-2]
        if len(base) > 2 and base[-1] == base[-2]:
            base = base[:-1]
        return base
    # -es (boxes -> box, branches -> branch)
    if w.endswith('es') and len(w) > 4 and not w.endswith('sses'):
        return w[:-2]
    # -s (loops -> loop, bytes -> byte)
    if w.endswith('s') and len(w) > 3 and not w.endswith('ss'):
        return w[:-1]
    return w


def stem_text(text: str) -> str:
    """Stems each whitespace-separated word in text."""
    words = text.split()
    return ' '.join(stem_word(w) for w in words)


def get_surrounding_blank_context(q_text: str, blank_idx: int = 1) -> Tuple[str, str]:
    """
    Extracts the word immediately preceding and the word immediately following
    the specified blank in the question text.
    Handles {{1}}, {1}, or runs of underscores.
    """
    if not q_text:
        return '', ''
    idx_str = str(blank_idx)
    pat = r'(?:\{\{' + idx_str + r'\}\}|\{' + idx_str + r'\})'
    m = re.search(pat, q_text)
    if not m:
        u_matches = list(re.finditer(r'_{3,}', q_text))
        if u_matches and blank_idx <= len(u_matches):
            m = u_matches[blank_idx - 1]
    if not m:
        return '', ''
    start, end = m.span()
    before_text = q_text[:start].strip()
    after_text = q_text[end:].strip()
    
    before_words = re.findall(r'[a-zA-Z0-9]+', before_text)
    prev_word = before_words[-1].lower() if before_words else ''
    
    after_words = re.findall(r'[a-zA-Z0-9]+', after_text)
    next_word = after_words[0].lower() if after_words else ''
    
    return prev_word, next_word


def get_normalized_variants(text: str, prev_word: str = "", next_word: str = "") -> set:
    """
    Generates a set of normalized variants for a student answer or accepted answer:
    - Base Unicode NFC & lowercase
    - Hyphens/underscores/slashes as spaces and as merged
    - Context word trimming (stripping redundant following or preceding word from question sentence)
    - Leading article stripping (a, an, the)
    - Generic trailing descriptor trimming (loop, statement, method, etc.)
    - Light word stemming (exit-controlled -> exit control, exit control loop -> exit control)
    """
    if not text:
        return set()
    
    text = unicodedata.normalize("NFC", str(text))
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text).lower().strip()
    
    variants = set()
    
    def add_variant(s: str):
        s_clean = re.sub(r"\s+", " ", s).strip(" \t\n\r.,;:!?-—'\"`~()[]{}।॥*#")
        if s_clean:
            variants.add(s_clean)
            # Hyphen/underscore/slash/asterisk replaced with space
            h_space = re.sub(r"[-_/*]+", " ", s_clean)
            h_space = re.sub(r"\s+", " ", h_space).strip()
            variants.add(h_space)
            # Hyphen/underscore/slash/asterisk and whitespace removed (compact form, e.g. 45deg, 2pir)
            h_none = re.sub(r"[-_/*\s]+", "", s_clean)
            variants.add(h_none)
            # Stemmed version
            variants.add(stem_text(h_space))

    # Add raw text variants
    add_variant(text)

    # ── Scientific & Chemical Formula Normalization ──
    # 1. Unicode subscript/superscript decomposition (e.g. H₂SO₄ -> H2SO4, x² -> x2, 10⁻³ -> 10-3)
    sci_decomp = text.translate(UNICODE_SUBSCRIPT_MAP).translate(UNICODE_SUPERSCRIPT_MAP)
    if sci_decomp != text:
        add_variant(sci_decomp)

    # 2. Caret (^) and underscore (_) removal in formula/superscript contexts (x^2 -> x2, H_2SO_4 -> h2so4)
    if '^' in sci_decomp or '_' in sci_decomp:
        no_caret = re.sub(r'[\^_]', '', sci_decomp)
        add_variant(no_caret)

    # 3. Greek and common mathematical symbol transliteration
    sym_normalized = sci_decomp
    sym_replaces = [
        ('π', 'pi'), ('θ', 'theta'), ('α', 'alpha'), ('β', 'beta'),
        ('γ', 'gamma'), ('λ', 'lambda'), ('μ', 'mu'), ('Ω', 'ohm'),
        ('ω', 'ohm'), ('δ', 'delta'), ('Δ', 'delta'), ('°c', 'c'),
        ('°', 'deg'), ('→', '->'), ('⇌', '<=>'), ('×', '*'), ('÷', '/')
    ]
    has_sym = False
    for orig, rep in sym_replaces:
        if orig in sym_normalized:
            sym_normalized = sym_normalized.replace(orig, rep)
            has_sym = True
    if has_sym:
        add_variant(sym_normalized)
        sym_compact = re.sub(r'[\*\s]+', '', sym_normalized)
        add_variant(sym_compact)
    
    # Strip leading articles (a, an, the)
    no_article = re.sub(r"^(?:a|an|the)\s+", "", text).strip()
    add_variant(no_article)
    
    # Context word trimming from question
    curr = no_article
    if next_word and curr.endswith(" " + next_word):
        curr = curr[:-len(next_word)-1].strip()
        add_variant(curr)
    if prev_word and curr.startswith(prev_word + " "):
        curr = curr[len(prev_word)+1:].strip()
        add_variant(curr)
        
    # Generic trailing descriptor trimming
    for desc in GENERIC_DESCRIPTORS:
        if curr.endswith(" " + desc):
            curr_stripped = curr[:-len(desc)-1].strip()
            add_variant(curr_stripped)
            
    return variants


def evaluate_typed_answer(
    student_raw: str,
    accepted_list: List[Union[str, Dict[str, Any]]],
    question_text: str = "",
    blank_idx: int = 1
) -> bool:
    """
    Evaluates a single student typed answer against a list of accepted answers.
    `accepted_list` can be a list of strings or dicts with 'normalized_text' or 'answer_text'.
    Applies:
      1. Base normalization + direct exact match
      2. Question context trimming (strips repeated question words like 'loop')
      3. Suffix / stemming normalization (exit-controlled vs exit control)
      4. Typo tolerance via Damerau-Levenshtein distance
    """
    if student_raw is None:
        return False

    s_norm = normalize_answer(student_raw)
    if not s_norm:
        return False

    prev_w, next_w = get_surrounding_blank_context(question_text, blank_idx)
    s_variants = get_normalized_variants(student_raw, prev_w, next_w)

    for item in accepted_list:
        if isinstance(item, dict):
            raw_a = item.get("answer_text") or item.get("normalized_text") or ""
        else:
            raw_a = str(item)

        a_norm = normalize_answer(raw_a)
        if not a_norm:
            continue

        # Fast path 1: Direct normalized match
        if s_norm == a_norm:
            return True

        # Fast path 2: Direct fuzzy match
        if fuzzy_match(s_norm, a_norm):
            return True

        # Path 3: Smart variant match (handles context trimming, stemming, articles, descriptors)
        a_variants = get_normalized_variants(raw_a)
        if s_variants.intersection(a_variants):
            return True

        # Path 4: Fuzzy match across variants
        for sv in s_variants:
            for av in a_variants:
                if fuzzy_match(sv, av):
                    return True

    return False


def evaluate_true_false_answer(student_raw: str, correct_val: Union[bool, str]) -> bool:
    """
    Evaluates True/False student answer.
    Accepts: True/False, T/F, true/false, 1/0, yes/no, सही/गलत, सत्य/असत्य.
    """
    if student_raw is None:
        return False

    s_norm = normalize_answer(student_raw)
    
    true_set = {"true", "t", "1", "yes", "y", "सही", "सत्य"}
    false_set = {"false", "f", "0", "no", "n", "गलत", "असत्य"}

    if isinstance(correct_val, bool):
        expected_bool = correct_val
    else:
        c_norm = normalize_answer(str(correct_val))
        if c_norm in true_set:
            expected_bool = True
        elif c_norm in false_set:
            expected_bool = False
        else:
            expected_bool = True if "true" in c_norm else False

    if expected_bool:
        return s_norm in true_set
    else:
        return s_norm in false_set


def evaluate_fill_blank_answers(
    student_answers: List[str],
    blanks_dict: Dict[int, List[Union[str, Dict[str, Any]]]],
    question_text: str = ""
) -> Tuple[float, int, int]:
    """
    Evaluates multiple blanks in a Fill in the Blank question with proportional partial credit.
    blanks_dict maps blank_index (1-based, e.g. 1, 2) -> list of accepted answers for that blank.
    Returns:
      (score_fraction, correct_blanks_count, total_blanks_count)
      Where score_fraction is between 0.0 and 1.0 (proportional partial credit).
    """
    total_blanks = len(blanks_dict)
    if total_blanks == 0:
        return 0.0, 0, 0

    correct_count = 0
    # Sort by blank index (e.g. 1, 2, ...)
    sorted_blank_indices = sorted(blanks_dict.keys())

    for i, blank_idx in enumerate(sorted_blank_indices):
        student_ans = student_answers[i] if i < len(student_answers) else ""
        accepted_for_blank = blanks_dict[blank_idx]
        if evaluate_typed_answer(student_ans, accepted_for_blank, question_text=question_text, blank_idx=blank_idx):
            correct_count += 1

    fraction = correct_count / float(total_blanks)
    return fraction, correct_count, total_blanks

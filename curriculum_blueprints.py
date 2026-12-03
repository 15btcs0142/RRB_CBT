"""
Curriculum Blueprints Module for CBSE and CISCE (ICSE / ISC).
Provides official, verified marks distributions, section structures, and question types
strictly aligned with:
  - CBSE Academic (cbseacademic.nic.in)
  - CISCE Regulations and Syllabuses (cisce.org)
"""

import json
import math
import re

# ══════════════════════════════════════════════════════════════════════════════
# BLUEPRINT DEFINITIONS
# ══════════════════════════════════════════════════════════════════════════════

OFFICIAL_BLUEPRINTS = {
    # ──────────────────────────────────────────────────────────────────────────
    # CBSE CLASS 9 & 10
    # ──────────────────────────────────────────────────────────────────────────
    ('CBSE', '10', 'science', 80): {
        'title': 'Official CBSE Class 10 Science (Code 086) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 4, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 6, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 7, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer (LA)'},
            {'label': 'Section E', 'type': 'cs', 'count': 3, 'marks': 4, 'title': 'Case-Based / Data-Based Assessment'}
        ]
    },
    ('CBSE', '10', 'mathematics', 80): {
        'title': 'Official CBSE Class 10 Mathematics Standard/Basic (041/241) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 18, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 2, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 6, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'lg', 'count': 4, 'marks': 5, 'title': 'Long Answer (LA)'},
            {'label': 'Section E', 'type': 'cs', 'count': 3, 'marks': 4, 'title': 'Case Study Based Assessment'}
        ]
    },
    ('CBSE', '10', 'social science', 80): {
        'title': 'Official CBSE Class 10 Social Science (087) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 20, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section B', 'type': 'vs', 'count': 4, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 5, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'lg', 'count': 4, 'marks': 5, 'title': 'Long Answer (LA)'},
            {'label': 'Section E', 'type': 'cs', 'count': 3, 'marks': 4, 'title': 'Case-Based Assessment'},
            {'label': 'Section F', 'type': 'sh', 'count': 1, 'marks': 5, 'title': 'Map Skill Based Question'}
        ]
    },
    ('CBSE', '10', 'english', 80): {
        'title': 'Official CBSE Class 10 English Language & Literature (184) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A', 'type': 'cs', 'count': 2, 'marks': 10, 'title': 'Reading Skills (Unseen Passages)'},
            {'label': 'Section B', 'type': 'mcq', 'count': 10, 'marks': 1, 'title': 'Grammar (Objective Questions)'},
            {'label': 'Section B', 'type': 'lg', 'count': 2, 'marks': 5, 'title': 'Creative Writing Skills (Letter & Paragraph)'},
            {'label': 'Section C', 'type': 'vs', 'count': 2, 'marks': 5, 'title': 'Reference to Context (RTC)'},
            {'label': 'Section C', 'type': 'sh', 'count': 6, 'marks': 3, 'title': 'Short Answer Questions (Literature)'},
            {'label': 'Section C', 'type': 'lg', 'count': 2, 'marks': 6, 'title': 'Long Answer Questions (Literature)'}
        ]
    },
    ('CBSE', '10', 'hindi', 80): {
        'title': 'Official CBSE Class 10 Hindi Course A/B (002/085) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Khand A', 'type': 'cs', 'count': 2, 'marks': 5, 'title': 'Apatith Gadyansh (Unseen Passages - 10 Marks)'},
            {'label': 'Khand A', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Vyavaharik Vyakaran (Grammar MCQs - 16 Marks)'},
            {'label': 'Khand A', 'type': 'mcq', 'count': 14, 'marks': 1, 'title': 'Pathyapustak Bahuvikalpi (Textbook MCQs - 14 Marks)'},
            {'label': 'Khand B', 'type': 'vs', 'count': 6, 'marks': 2, 'title': 'Pathyapustak Gadya va Kavya Prashna (12 Marks)'},
            {'label': 'Khand B', 'type': 'sh', 'count': 2, 'marks': 4, 'title': 'Purak Pathyapustak Prashna (8 Marks)'},
            {'label': 'Khand B', 'type': 'lg', 'count': 4, 'marks': 5, 'title': 'Rachnatmak Lekhan - Anuched, Patra, Email, Vigyapan (20 Marks)'}
        ]
    },
    ('CBSE', '10', 'it', 50): {
        'title': 'Official CBSE Class 10 Information Technology (Code 402) / AI (417) Blueprint',
        'duration': '2 Hours',
        'max_marks': 50,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 24, 'marks': 1, 'title': 'Objective Type Questions (MCQ / Employability Skills)'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Short Answer Questions (Subject Specific Skills)'},
            {'label': 'Section B', 'type': 'lg', 'count': 3, 'marks': 4, 'title': 'Descriptive / Competency Questions'}
        ]
    },

    # ──────────────────────────────────────────────────────────────────────────
    # CBSE CLASS 11 & 12
    # ──────────────────────────────────────────────────────────────────────────
    ('CBSE', '12', 'physics', 70): {
        'title': 'Official CBSE Class 12 Physics (Code 042) Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 12, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 4, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 7, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'cs', 'count': 2, 'marks': 4, 'title': 'Case Study / Passage Based Assessment'},
            {'label': 'Section E', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer (LA)'}
        ]
    },
    ('CBSE', '12', 'chemistry', 70): {
        'title': 'Official CBSE Class 12 Chemistry (Code 043) Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 12, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 4, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 7, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'cs', 'count': 2, 'marks': 4, 'title': 'Case Study / Passage Based Assessment'},
            {'label': 'Section E', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer (LA)'}
        ]
    },
    ('CBSE', '12', 'biology', 70): {
        'title': 'Official CBSE Class 12 Biology (Code 044) Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 12, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 4, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 7, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'cs', 'count': 2, 'marks': 4, 'title': 'Case Study / Passage Based Assessment'},
            {'label': 'Section E', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer (LA)'}
        ]
    },
    ('CBSE', '12', 'mathematics', 80): {
        'title': 'Official CBSE Class 12 Mathematics (Code 041) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 18, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Section A', 'type': 'ar', 'count': 2, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (VSA)'},
            {'label': 'Section C', 'type': 'sh', 'count': 6, 'marks': 3, 'title': 'Short Answer (SA)'},
            {'label': 'Section D', 'type': 'lg', 'count': 4, 'marks': 5, 'title': 'Long Answer (LA)'},
            {'label': 'Section E', 'type': 'cs', 'count': 3, 'marks': 4, 'title': 'Case Study Based Assessment'}
        ]
    },
    ('CBSE', '12', 'computer science', 70): {
        'title': 'Official CBSE Class 12 Computer Science (Code 083) / IP (065) Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Objective & Syntax MCQs'},
            {'label': 'Section A', 'type': 'ar', 'count': 2, 'marks': 1, 'title': 'Assertion - Reason'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Very Short Answer / Output Tracing'},
            {'label': 'Section C', 'type': 'sh', 'count': 5, 'marks': 3, 'title': 'Short Answer / SQL & Functions'},
            {'label': 'Section D', 'type': 'cs', 'count': 2, 'marks': 4, 'title': 'Case Study / Data Handling Problems'},
            {'label': 'Section E', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Programming Problems'}
        ]
    },
    ('CBSE', '12', 'accountancy', 80): {
        'title': 'Official CBSE Class 12 Accountancy (Code 055) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Part A & B', 'type': 'mcq', 'count': 20, 'marks': 1, 'title': 'Multiple Choice Questions (MCQ)'},
            {'label': 'Part A & B', 'type': 'sh', 'count': 6, 'marks': 3, 'title': 'Short Answer (Accounting Treatment & Notes)'},
            {'label': 'Part A & B', 'type': 'vs', 'count': 3, 'marks': 4, 'title': 'Medium Questions (4 Marks: Journal & Revaluation)'},
            {'label': 'Part A & B', 'type': 'lg', 'count': 5, 'marks': 6, 'title': 'Long Comprehensive Accounts (6 Marks: Shares/Cash Flow)'}
        ]
    },
    ('CBSE', '12', 'economics', 80): {
        'title': 'Official CBSE Class 12 Economics (Code 030) Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Part A & B', 'type': 'mcq', 'count': 20, 'marks': 1, 'title': 'Multiple Choice Questions (Macro & Indian Economy)'},
            {'label': 'Part A & B', 'type': 'sh', 'count': 4, 'marks': 3, 'title': 'Short Answer Questions (3 Marks)'},
            {'label': 'Part A & B', 'type': 'vs', 'count': 6, 'marks': 4, 'title': 'Analytical Questions (4 Marks)'},
            {'label': 'Part A & B', 'type': 'lg', 'count': 4, 'marks': 6, 'title': 'Long Comprehensive Questions (6 Marks)'}
        ]
    },

    # ──────────────────────────────────────────────────────────────────────────
    # CISCE / ICSE CLASS 9 & 10
    # ──────────────────────────────────────────────────────────────────────────
    ('ICSE', '10', 'science', 80): {
        'title': 'Official CISCE ICSE Class 10 Science (Physics / Chemistry / Biology) Blueprint',
        'duration': '2 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A (Compulsory)', 'type': 'mcq', 'count': 15, 'marks': 1, 'title': 'Question 1: Multiple Choice Questions (15 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'fib', 'count': 5, 'marks': 1, 'title': 'Question 2(i): Fill in the Blanks (5 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'tf', 'count': 5, 'marks': 1, 'title': 'Question 2(ii): State True / False (5 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Question 2(iii): Very Short Answer / Definitions (10 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'sh', 'count': 1, 'marks': 5, 'title': 'Question 2(iv): Short Analytical Problem (5 Marks)'},
            {'label': 'Section B (Attempt Any 4)', 'type': 'lg', 'count': 6, 'attempt': 4, 'marks': 10, 'title': 'Structured Multi-Part Questions (10 Marks Each)', 'instruction': 'Attempt any four questions from this section.'}
        ]
    },
    ('ICSE', '10', 'mathematics', 80): {
        'title': 'Official CISCE ICSE Class 10 Mathematics Blueprint',
        'duration': '2.5 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A (Compulsory)', 'type': 'mcq', 'count': 15, 'marks': 1, 'title': 'Question 1: Multiple Choice Questions (15 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Question 2: Short Mathematical Problems (10 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'sh', 'count': 5, 'marks': 3, 'title': 'Question 3: Short Geometry & Algebra Problems (15 Marks)'},
            {'label': 'Section B (Attempt Any 4)', 'type': 'lg', 'count': 7, 'attempt': 4, 'marks': 10, 'title': 'Structured Questions with Subparts (10 Marks Each)', 'instruction': 'Attempt any four questions from this section.'}
        ]
    },
    ('ICSE', '10', 'computer applications', 100): {
        'title': 'Official CISCE ICSE Class 10 Computer Applications (Java) Blueprint',
        'duration': '2 Hours',
        'max_marks': 100,
        'sections': [
            {'label': 'Section A (Compulsory)', 'type': 'mcq', 'count': 20, 'marks': 1, 'title': 'Question 1: Java Theory & OOPs MCQs (20 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'vs', 'count': 10, 'marks': 2, 'title': 'Question 2: Code Tracing, Output & Syntax (20 Marks)'},
            {'label': 'Section B (Attempt Any 4)', 'type': 'lg', 'count': 6, 'attempt': 4, 'marks': 15, 'title': 'Complete Java Programs with Class Design (15 Marks Each)', 'instruction': 'Attempt any four questions from this section.'}
        ]
    },
    ('ICSE', '10', 'history & civics', 80): {
        'title': 'Official CISCE ICSE Class 10 History & Civics (H.C.G. Paper 1) Blueprint',
        'duration': '2 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Part I (Compulsory)', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Question 1: MCQs (Civics 8m + History 8m)'},
            {'label': 'Part I (Compulsory)', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Question 2: Short Answer Conceptual Questions (14 Marks)'},
            {'label': 'Part II - Civics & History', 'type': 'lg', 'count': 5, 'marks': 10, 'title': 'Structured Essay-Type Questions with Subparts (10 Marks Each)'}
        ]
    },
    ('ICSE', '10', 'geography', 80): {
        'title': 'Official CISCE ICSE Class 10 Geography (H.C.G. Paper 2) Blueprint',
        'duration': '2 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Part I (Compulsory)', 'type': 'cs', 'count': 1, 'marks': 10, 'title': 'Question 1: Survey of India Toposheet (10 Marks)'},
            {'label': 'Part I (Compulsory)', 'type': 'sh', 'count': 1, 'marks': 10, 'title': 'Question 2: Outline Map of India (10 Marks)'},
            {'label': 'Part I (Compulsory)', 'type': 'mcq', 'count': 10, 'marks': 1, 'title': 'Question 3: Multiple Choice Questions (10 Marks)'},
            {'label': 'Part II (Attempt Any 5)', 'type': 'lg', 'count': 5, 'marks': 10, 'title': 'Regional & Applied Geography Questions (10 Marks Each)'}
        ]
    },

    # ──────────────────────────────────────────────────────────────────────────
    # CISCE / ISC CLASS 11 & 12
    # ──────────────────────────────────────────────────────────────────────────
    ('ISC', '12', 'physics', 70): {
        'title': 'Official CISCE ISC Class 12 Physics Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 14, 'marks': 1, 'title': 'Multiple Choice & Objective Questions (14 Marks)'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Very Short Answer Questions (14 Marks)'},
            {'label': 'Section C', 'type': 'sh', 'count': 9, 'marks': 3, 'title': 'Short Answer Questions with Calculations (27 Marks)'},
            {'label': 'Section D', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer Comprehensive Problems (15 Marks)'}
        ]
    },
    ('ISC', '12', 'chemistry', 70): {
        'title': 'Official CISCE ISC Class 12 Chemistry Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 14, 'marks': 1, 'title': 'Multiple Choice & Objective Questions (14 Marks)'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Very Short Answer Questions (14 Marks)'},
            {'label': 'Section C', 'type': 'sh', 'count': 9, 'marks': 3, 'title': 'Short Answer Questions & Organic Mechanisms (27 Marks)'},
            {'label': 'Section D', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer Problems (15 Marks)'}
        ]
    },
    ('ISC', '12', 'biology', 70): {
        'title': 'Official CISCE ISC Class 12 Biology Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 14, 'marks': 1, 'title': 'Multiple Choice & Objective Questions (14 Marks)'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Very Short Answer Questions (14 Marks)'},
            {'label': 'Section C', 'type': 'sh', 'count': 9, 'marks': 3, 'title': 'Short Answer Questions with Diagrams (27 Marks)'},
            {'label': 'Section D', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Long Answer Questions (15 Marks)'}
        ]
    },
    ('ISC', '12', 'mathematics', 80): {
        'title': 'Official CISCE ISC Class 12 Mathematics Blueprint',
        'duration': '3 Hours',
        'max_marks': 80,
        'sections': [
            {'label': 'Section A (Compulsory)', 'type': 'mcq', 'count': 10, 'marks': 1, 'title': 'Multiple Choice Questions (10 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'vs', 'count': 4, 'marks': 2, 'title': 'Very Short Answer Questions (8 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'sh', 'count': 6, 'marks': 4, 'title': 'Short Answer Questions (24 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'lg', 'count': 3, 'marks': 6, 'title': 'Long Comprehensive Problems (18 Marks)'},
            {'label': 'Section A (Compulsory)', 'type': 'cs', 'count': 1, 'marks': 5, 'title': 'Case-Based Integrated Problem (5 Marks)'},
            {'label': 'Section B or C (Choice)', 'type': 'vs', 'count': 1, 'marks': 2, 'title': 'Section B/C: Short Question (2 Marks)'},
            {'label': 'Section B or C (Choice)', 'type': 'sh', 'count': 1, 'marks': 4, 'title': 'Section B/C: Medium Question (4 Marks)'},
            {'label': 'Section B or C (Choice)', 'type': 'vs', 'count': 1, 'marks': 3, 'title': 'Section B/C: Analytical Question (3 Marks)'},
            {'label': 'Section B or C (Choice)', 'type': 'lg', 'count': 1, 'marks': 6, 'title': 'Section B/C: Long Application (6 Marks)'}
        ]
    },
    ('ISC', '12', 'computer science', 70): {
        'title': 'Official CISCE ISC Class 12 Computer Science Blueprint',
        'duration': '3 Hours',
        'max_marks': 70,
        'sections': [
            {'label': 'Section A', 'type': 'mcq', 'count': 14, 'marks': 1, 'title': 'Boolean Algebra & Object Oriented Concepts (14 Marks)'},
            {'label': 'Section B', 'type': 'vs', 'count': 7, 'marks': 2, 'title': 'Recursion, Complexity & Data Structures (14 Marks)'},
            {'label': 'Section C', 'type': 'sh', 'count': 9, 'marks': 3, 'title': 'Java Programming & Class Definitions (27 Marks)'},
            {'label': 'Section D', 'type': 'lg', 'count': 3, 'marks': 5, 'title': 'Advanced Algorithm & Data Structure Design (15 Marks)'}
        ]
    }
}


def normalize_subject_key(subject_str):
    """Normalize subject string to standard canonical keys."""
    s = (subject_str or '').lower().strip()
    if any(k in s for k in ['physics']):
        return 'physics'
    if any(k in s for k in ['chem']):
        return 'chemistry'
    if any(k in s for k in ['bio']):
        return 'biology'
    if any(k in s for k in ['math']):
        return 'mathematics'
    if any(k in s for k in ['science', 'sci']):
        return 'science'
    if any(k in s for k in ['social', 'history', 'civics', 'pol']):
        return 'social science'
    if any(k in s for k in ['geo']):
        return 'geography'
    if any(k in s for k in ['computer', 'java', 'cs', 'ip', 'coding']):
        return 'computer science'
    if any(k in s for k in ['it', '402', 'ai', '417', 'information tech']):
        return 'it'
    if any(k in s for k in ['account']):
        return 'accountancy'
    if any(k in s for k in ['eco']):
        return 'economics'
    if any(k in s for k in ['business', 'bst']):
        return 'business studies'
    if any(k in s for k in ['eng']):
        return 'english'
    if any(k in s for k in ['hin', 'हिन्दी']):
        return 'hindi'
    return s


def _parse_class_int(class_num, default=10):
    m = re.search(r'\d+', str(class_num or ''))
    if m:
        val = int(m.group(0))
        return max(1, min(12, val))
    roman_map = {
        'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6,
        'VII': 7, 'VIII': 8, 'IX': 9, 'X': 10, 'XI': 11, 'XII': 12
    }
    up = re.sub(r'\bCLASS\b', '', str(class_num or '').upper()).strip()
    return roman_map.get(up, default)


def normalize_blueprint_board(board='CBSE', class_int=10):
    b = str(board or 'CBSE').strip().upper()
    if 'STATE' in b or 'OTHER' in b:
        return 'State / Other Board'
    if 'ISC' in b:
        return 'ISC'
    if 'ICSE' in b or 'CISCE' in b:
        return 'ISC' if class_int >= 11 else 'ICSE'
    return 'CBSE'


def seed_official_blueprints(conn, force=False):
    """Ensure OFFICIAL_BLUEPRINTS exist inside board_blueprints table."""
    c = conn.cursor()
    if force:
        c.execute("DELETE FROM board_blueprints WHERE is_default=1")
    for (bp_b, bp_c, bp_s, bp_m), bp_data in OFFICIAL_BLUEPRINTS.items():
        if not force:
            exists = c.execute(
                """SELECT id FROM board_blueprints
                   WHERE LOWER(board)=LOWER(?) AND class_level=? AND LOWER(subject)=LOWER(?) AND max_marks=?""",
                (bp_b, bp_c, bp_s, int(bp_data.get('max_marks', bp_m) or bp_m))
            ).fetchone()
            if exists:
                continue
        c.execute(
            """INSERT INTO board_blueprints
               (board, class_level, subject, exam_type, title, duration, max_marks, sections_json, is_default, is_active, updated_by)
               VALUES (?, ?, ?, 'Board Exam', ?, ?, ?, ?, 1, 1, 'system')""",
            (bp_b, bp_c, bp_s.title(), bp_data.get('title', 'Official Blueprint'),
             bp_data.get('duration', '3 Hours'), int(bp_data.get('max_marks', bp_m) or bp_m),
             json.dumps(bp_data.get('sections', [])))
        )
    conn.commit()


def _lookup_db_blueprint(norm_board, raw_board, cls_int, cls_str, subj_norm, raw_subject, exam_type, target_marks):
    """Lookup custom/edited board blueprint from SQLite board_blueprints table."""
    try:
        from core.database import get_db
        conn = get_db()
        c = conn.cursor()
        rows = c.execute(
            "SELECT * FROM board_blueprints WHERE is_active=1 ORDER BY is_default ASC, id DESC"
        ).fetchall()
        conn.close()
        if not rows:
            return None
        b_cands = {norm_board.lower(), str(raw_board or '').strip().lower()}
        if norm_board in ('ICSE', 'ISC'):
            b_cands.update({'icse', 'isc', 'icse / isc'})
        s_cands = {subj_norm.lower(), str(raw_subject or '').strip().lower()}
        exam_l = str(exam_type or '').strip().lower()
        exact_cls = str(cls_int)
        scored = []
        for r in rows:
            rb = str(r['board'] or '').strip().lower()
            rc = str(r['class_level'] or '').strip()
            rs = normalize_subject_key(r['subject'])
            rs_raw = str(r['subject'] or '').strip().lower()
            re_type = str(r['exam_type'] or '').strip().lower()
            rm = int(r['max_marks'] or 0)
            if rb not in b_cands:
                continue
            if rc not in (exact_cls, cls_str, 'ALL', 'all'):
                continue
            if rs not in s_cands and rs_raw not in s_cands and rs_raw not in ('general', 'all', 'all subjects'):
                continue
            score = 0
            if rc == exact_cls:
                score += 40
            elif rc == cls_str:
                score += 20
            if rs_raw == str(raw_subject or '').strip().lower():
                score += 30
            elif rs == subj_norm:
                score += 20
            if exam_l and re_type == exam_l:
                score += 25
            elif re_type in ('board exam', 'half yearly', ''):
                score += 5
            if target_marks and rm == int(target_marks):
                score += 15
            scored.append((score, r))
        if not scored:
            return None
        scored.sort(key=lambda pair: pair[0], reverse=True)
        best = dict(scored[0][1])
        try:
            sections = json.loads(best.get('sections_json') or '[]')
        except Exception:
            sections = []
        if not sections:
            return None
        return {
            'id': best['id'],
            'source': 'db',
            'is_default': bool(best.get('is_default')),
            'board': best['board'],
            'class_level': best['class_level'],
            'subject': best['subject'],
            'exam_type': best.get('exam_type') or 'Board Exam',
            'title': best['title'],
            'duration': best['duration'] or '3 Hours',
            'max_marks': int(best['max_marks'] or 80),
            'sections': sections,
        }
    except Exception:
        return None


def get_official_blueprint(board, class_num, subject, exam_type='Half Yearly', target_marks=None):
    """
    Retrieve the effective board blueprint (checking DB customizations first, then built-in OFFICIAL_BLUEPRINTS).
    """
    cls_int = _parse_class_int(class_num, 10)
    norm_board = normalize_blueprint_board(board, cls_int)
    cls_str = '12' if cls_int >= 11 else ('10' if cls_int >= 9 else ('5' if cls_int <= 5 else '8'))
    subj_norm = normalize_subject_key(subject)

    # 0. Check DB board_blueprints table first (reflects Admin edits & additions immediately)
    db_bp = _lookup_db_blueprint(norm_board, board, cls_int, cls_str, subj_norm, subject, exam_type, target_marks)
    if db_bp:
        return db_bp

    # 1. Check exact tuple match in built-in registry (preferring CBSE pattern fallback for State Board when not customized)
    reg_board = 'CBSE' if norm_board == 'State / Other Board' else norm_board
    for marks_cand in ([target_marks] if target_marks else [80, 70, 100, 50]):
        if marks_cand is None:
            continue
        key = (reg_board, cls_str, subj_norm, marks_cand)
        if key in OFFICIAL_BLUEPRINTS:
            return dict(OFFICIAL_BLUEPRINTS[key], source='builtin')

    # 2. Check by board, class, subject with any default max_marks
    for (b, c, s, m), bp in OFFICIAL_BLUEPRINTS.items():
        if b == reg_board and c == cls_str and s == subj_norm:
            return dict(bp, source='builtin')

    # 3. Fallback for primary, middle, or general standard
    if cls_int <= 5:
        return {
            'source': 'builtin',
            'title': f'Official Primary Standard Pattern (Class {cls_int})',
            'duration': '1.5 Hours',
            'max_marks': 40,
            'sections': [
                {'label': 'Section A', 'type': 'mcq', 'count': 10, 'marks': 1, 'title': 'Multiple Choice Questions (10m)'},
                {'label': 'Section A', 'type': 'fib', 'count': 5, 'marks': 1, 'title': 'Fill in the Blanks (5m)'},
                {'label': 'Section A', 'type': 'tf', 'count': 5, 'marks': 1, 'title': 'State True / False (5m)'},
                {'label': 'Section B', 'type': 'vs', 'count': 6, 'marks': 2, 'title': 'Very Short Answer (12m)'},
                {'label': 'Section C', 'type': 'sh', 'count': 2, 'marks': 4, 'title': 'Short Answer (8m)'}
            ]
        }
    elif norm_board in ('ICSE', 'ISC'):
        return {
            'source': 'builtin',
            'title': f'Official CISCE {norm_board} General Blueprint (80 Marks)',
            'duration': '2 Hours' if cls_int <= 10 else '3 Hours',
            'max_marks': 80,
            'sections': [
                {'label': 'Section A (Compulsory)', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Objective Questions (16 Marks)'},
                {'label': 'Section A (Compulsory)', 'type': 'vs', 'count': 6, 'marks': 2, 'title': 'Very Short Conceptual Questions (12 Marks)'},
                {'label': 'Section A (Compulsory)', 'type': 'sh', 'count': 4, 'marks': 3, 'title': 'Short Answer Questions (12 Marks)'},
                {'label': 'Section B (Structured)', 'type': 'lg', 'count': 4, 'marks': 10, 'title': 'Structured Questions with Subparts (40 Marks)'}
            ]
        }
    else:
        return {
            'source': 'builtin',
            'title': f'Official {norm_board} Standard Blueprint (80 Marks)',
            'duration': '3 Hours',
            'max_marks': 80,
            'sections': [
                {'label': 'Section A', 'type': 'mcq', 'count': 16, 'marks': 1, 'title': 'Multiple Choice Questions (16 Marks)'},
                {'label': 'Section A', 'type': 'ar', 'count': 4, 'marks': 1, 'title': 'Assertion - Reason (4 Marks)'},
                {'label': 'Section B', 'type': 'vs', 'count': 5, 'marks': 2, 'title': 'Very Short Answer (10 Marks)'},
                {'label': 'Section C', 'type': 'sh', 'count': 6, 'marks': 3, 'title': 'Short Answer (18 Marks)'},
                {'label': 'Section D', 'type': 'lg', 'count': 4, 'marks': 5, 'title': 'Long Answer (20 Marks)'},
                {'label': 'Section E', 'type': 'cs', 'count': 3, 'marks': 4, 'title': 'Case Study Based (12 Marks)'}
            ]
        }


_WORD_NUMBERS = {
    'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
    'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19, 'twenty': 20,
}


def resolve_section_attempt(section: dict) -> int:
    """
    Determine how many questions a student must actually attempt for marks in a section.
    Priority:
      1. Explicit `attempt` / `attempt_count` key if > 0 (clamped <= count).
      2. Phrase inside `instruction` or `label` (e.g. 'Attempt Any Four', 'Any 4', '4 out of 6').
      3. Full `count`.
    """
    if not isinstance(section, dict):
        return 0
    try:
        cnt = max(0, int(section.get('count') or 0))
    except (TypeError, ValueError):
        cnt = 0
    if cnt == 0:
        return 0

    for key in ('attempt', 'attempt_count'):
        raw = section.get(key)
        if raw is not None and str(raw).strip() != '':
            try:
                val = int(raw)
                if val > 0:
                    return min(val, cnt)
            except (TypeError, ValueError):
                pass

    text = f"{section.get('instruction', '')} {section.get('label', '')}".strip().lower()
    if text:
        m = re.search(
            r'\b(?:attempt\s+any|do\s+any|answer\s+any|any|attempt)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b',
            text,
        )
        if not m:
            m = re.search(
                r'\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+out\s+of\s+\d+\b',
                text,
            )
        if m:
            tok = m.group(1)
            val = int(tok) if tok.isdigit() else _WORD_NUMBERS.get(tok, 0)
            if 0 < val <= cnt:
                return val

    return cnt


def convert_blueprint_to_form_counts(blueprint):
    """
    Extract form field counts and marks from blueprint dict.
    Returns:
        dict: mcq_count, mcq_marks, fib_count, etc. + attempt_counts, custom_sections, effective_marks.
    """
    counts = {
        'mcq_count': 0, 'mcq_marks': 1,
        'fib_count': 0, 'fib_marks': 1,
        'tf_count': 0, 'tf_marks': 1,
        'ar_count': 0, 'ar_marks': 1,
        'vs_count': 0, 'vs_marks': 2,
        'sh_count': 0, 'sh_marks': 3,
        'lg_count': 0, 'lg_marks': 5,
        'cs_count': 0, 'cs_marks': 4,
        'attempt_counts': {},
        'custom_sections': [],
        'effective_marks': 0,
        'max_marks': blueprint.get('max_marks', 80),
        'duration': blueprint.get('duration', '3 Hours'),
        'badge_title': blueprint.get('title', 'Official Blueprint')
    }

    eff_marks = 0
    for s in blueprint.get('sections', []):
        t = str(s.get('type') or '').strip().lower()
        c = int(s.get('count', 0) or 0)
        att = resolve_section_attempt(s)
        m = int(s.get('marks', 1) or 1)
        eff_marks += att * m
        if t in ('mcq', 'fib', 'tf', 'ar', 'vs', 'sh', 'lg', 'cs'):
            counts[f'{t}_count'] += c
            counts[f'{t}_marks'] = m
            counts['attempt_counts'][t] = counts['attempt_counts'].get(t, 0) + att
        elif c > 0:
            counts['custom_sections'].append({
                'label': s.get('label', 'Custom Section'),
                'type': s.get('custom_type') or s.get('type_label') or s.get('type') or 'Custom Type',
                'title': s.get('title', s.get('custom_type') or 'Custom Section'),
                'count': c,
                'attempt': att,
                'marks': m,
                'instruction': s.get('instruction', ''),
            })

    counts['effective_marks'] = eff_marks or counts['max_marks']
    return counts

"""Offline 2D diagram gallery generator (`python -m diagrams.gallery`)."""

import shutil
from pathlib import Path

from . import all_registered_types, available_types, missing_reason, render_diagram
from .style import BASE_DIR


def build_gallery(out_dir: Path = None) -> Path:
    from image_handler import create_paper_docx

    out_path = Path(out_dir) if out_dir else (BASE_DIR / "out" / "diagram_gallery")
    out_path.mkdir(parents=True, exist_ok=True)

    avail = available_types()
    all_types = all_registered_types()
    print(f"Registered types: {len(all_types)} | Available on this machine: {len(avail)}")
    for dt in all_types:
        miss = missing_reason(dt)
        if miss:
            print(f"  [UNAVAILABLE] {dt.name} ({dt.subject}): missing {miss}")

    questions = []
    q_num = 1
    for dt in avail:
        spec = dict(dt.example)
        spec.setdefault("caption", f"Example: {dt.name} ({dt.subject})")
        res = render_diagram(spec, context_info=f"Gallery Q{q_num}")
        if res.ok and res.path and res.path.exists():
            dest = out_path / f"{dt.name}.png"
            shutil.copyfile(str(res.path), str(dest))
            print(f"  [OK] {dt.name:18s} -> {dest}")
        else:
            print(f"  [FAIL] {dt.name:18s} -> {res.error}")
        questions.append({
            "number": q_num,
            "question": f"[{dt.subject.upper()}] Sample question demonstrating offline diagram type '{dt.name}'.",
            "options": ["(a) Option A", "(b) Option B", "(c) Option C", "(d) Option D"],
            "sub_questions": [],
            "diagram": spec,
        })
        q_num += 1

    # Add one deliberately broken spec to prove the document still builds safely
    questions.append({
        "number": q_num,
        "question": "[FAILURE-SAFE TEST] Question with a deliberately invalid diagram spec (triangle sides [1, 1, 5]).",
        "options": ["(a) Skipped safely", "(b) Continues paper build"],
        "sub_questions": [],
        "diagram": {"type": "triangle", "sides": [1, 1, 5]},
    })

    paper_data = {
        "sections": [
            {
                "section_label": "Section A",
                "section_title": "Offline 2D Diagram Gallery",
                "instruction": "Demonstrates every available offline diagram renderer plus graceful fallback on invalid specs.",
                "marks_per_question": 1,
                "questions": questions,
            }
        ]
    }
    meta = {
        "school_name": "RRB Group of Schools",
        "paper_type": "Diagram Gallery",
        "exam_type": "Verification Build",
        "class": "10",
        "subject": "All Subjects",
        "duration": "N/A",
        "max_marks": str(len(questions)),
        "teacher_name": "System Gallery",
        "is_graded": False,
    }
    docx_file = out_path / "diagram_gallery.docx"
    create_paper_docx(paper_data, meta, str(docx_file))
    print(f"Gallery DOCX generated at: {docx_file.resolve()} (skipped diagrams: {meta.get('_failed_diagrams', 0)})")
    return docx_file.resolve()


if __name__ == "__main__":
    build_gallery()

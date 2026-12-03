"""Comprehensive pytest suite for offline 2D diagrams package & Word integration."""

import json
import os
import shutil
import socket
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import diagrams
from diagrams import DiagramSpecError, available_types, get_type, render_diagram
from diagrams.safe_expr import compile_safe_expr, eval_safe_expr
from diagrams.style import DPI, SIZES
from docx_diagrams import add_diagram_below


def _block_network(monkeypatch):
    def _deny(*args, **kwargs):
        raise AssertionError("Network connection attempted in offline diagram renderer")

    monkeypatch.setattr(socket.socket, "connect", _deny)


def test_all_available_examples_render_offline(monkeypatch):
    _block_network(monkeypatch)
    avail = available_types()
    assert len(avail) >= 13
    for dt in avail:
        res = render_diagram(dt.example)
        assert res.ok, f"Example for {dt.name} failed offline: {res.error}"
        assert res.path is not None and res.path.exists()
        with Image.open(res.path) as im:
            im.verify()
        with Image.open(res.path) as im2:
            assert im2.width >= 300, f"{dt.name} rendered narrower than 300px: {im2.size}"


def test_dpi_and_pixel_dimensions(monkeypatch):
    _block_network(monkeypatch)
    # 1. RDKit exact pixel dimensions = round(figsize * DPI) and 300 DPI metadata
    for name in ("molecule", "benzene", "carbon_chain"):
        dt = get_type(name)
        res = render_diagram(dt.example)
        assert res.ok
        expected_w = round(SIZES["medium"]["figsize"][0] * DPI)
        expected_h = round(SIZES["medium"]["figsize"][1] * DPI)
        with Image.open(res.path) as im:
            assert im.size == (expected_w, expected_h), f"{name}: got {im.size}, expected {(expected_w, expected_h)}"
            dx, dy = im.info.get("dpi", (0, 0))
            assert round(dx) == DPI and round(dy) == DPI

    # 2. Pillow biology diagram outputs exact DPI=(300, 300) and figsize*300 pixels
    dt_bio = get_type("labelled_diagram")
    res_bio = render_diagram(dt_bio.example)
    assert res_bio.ok
    with Image.open(res_bio.path) as im_bio:
        assert im_bio.size == (round(SIZES["medium"]["figsize"][0] * DPI), round(SIZES["medium"]["figsize"][1] * DPI))
        dx, dy = im_bio.info.get("dpi", (0, 0))
        assert round(dx) == DPI and round(dy) == DPI

    # 3. Matplotlib outputs write ~300 DPI PNG chunks and stay within canvas bounds
    for name in ("triangle", "circle", "coordinate_plane", "function_graph", "lens_ray", "mirror_ray", "force_diagram", "tree"):
        dt_m = get_type(name)
        res_m = render_diagram(dt_m.example)
        assert res_m.ok
        with Image.open(res_m.path) as im_m:
            dx, dy = im_m.info.get("dpi", (0, 0))
            assert round(dx) == DPI and round(dy) == DPI
            assert im_m.width >= 300


@pytest.mark.parametrize(
    "bad_spec",
    [
        None,
        {},
        {"type": "unknown_diagram_xyz"},
        {"type": "triangle", "sides": [1, 1, 5]},
        {"type": "molecule", "smiles": "INVALID(((SMILES"},
        "{not valid json",
        {"type": "circuit", "layout": "series", "elements": [{"el": "reactor"}]},
        {"type": "function_graph", "exprs": ["__import__('os').system('echo pwned')"]},
    ],
)
def test_bad_specs_never_raise(bad_spec):
    res = render_diagram(bad_spec)
    assert res.ok is False
    assert res.error


def test_flowchart_missing_dot_never_raises(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda *_args, **_kw: None)
    spec = {
        "type": "flowchart",
        "nodes": [{"id": "s", "kind": "start", "text": "Start"}],
        "edges": [],
    }
    res = render_diagram(spec)
    assert res.ok is False
    assert "dot" in (res.error or "").lower()


def test_cache_reuses_same_file_without_rerendering(tmp_path, monkeypatch):
    import diagrams.core as core_mod

    monkeypatch.setattr(core_mod, "CACHE_DIR", tmp_path)
    calls = {"count": 0}
    dt = get_type("triangle")
    orig_render = dt.render

    def counted_render(params, ctx):
        calls["count"] += 1
        return orig_render(params, ctx)

    monkeypatch.setattr(core_mod, "get_type", lambda name: type(dt)(
        dt.name, dt.subject, counted_render, dt.params, dt.example, dt.requires, dt.requires_bins, dt.version, dt.validate
    ))

    spec = {"type": "triangle", "sides": [5, 12, 13], "caption": "Right Triangle"}
    r1 = render_diagram(spec)
    r2 = render_diagram(spec)
    assert r1.ok and r2.ok
    assert r1.path == r2.path
    assert calls["count"] == 1


def test_docx_builds_with_valid_broken_and_empty_diagram_and_preserves_order(tmp_path):
    from docx import Document
    from image_handler import create_paper_docx

    out_docx = tmp_path / "order_test.docx"
    paper_data = {
        "sections": [
            {
                "section_label": "Section A",
                "section_title": "Mixed Questions",
                "instruction": "Answer all.",
                "marks_per_question": 1,
                "questions": [
                    {
                        "number": 1,
                        "question": "Q1 VALID DIAGRAM STEM",
                        "options": ["(a) 3 cm", "(b) 4 cm", "(c) 5 cm", "(d) 6 cm"],
                        "diagram": {"type": "triangle", "sides": [3, 4, 5]},
                    },
                    {
                        "number": 2,
                        "question": "Q2 BROKEN DIAGRAM STEM",
                        "options": ["(a) Foo", "(b) Bar"],
                        "diagram": {"type": "triangle", "sides": [1, 1, 10]},
                    },
                    {
                        "number": 3,
                        "question": "Q3 NO DIAGRAM STEM",
                        "options": ["(a) Yes", "(b) No"],
                    },
                ],
            }
        ]
    }
    meta = {
        "school_name": "Test School",
        "paper_type": "Descriptive Paper",
        "exam_type": "Unit Test",
        "class": "10",
        "subject": "Mathematics",
        "duration": "1 Hour",
        "max_marks": "3",
        "teacher_name": "Teacher",
        "is_graded": False,
    }
    create_paper_docx(paper_data, meta, str(out_docx))
    assert out_docx.exists()
    assert meta.get("_failed_diagrams") == 1

    doc = Document(str(out_docx))
    assert len(doc.inline_shapes) == 1

    # Verify ordering: question text paragraph < picture paragraph < option paragraphs
    q1_idx = None
    pic_idx = None
    opt_a_idx = None
    for idx, p in enumerate(doc.paragraphs):
        txt = p.text or ""
        has_pic = bool(p._element.xpath(".//w:drawing | .//pic:pic | .//a:blip"))
        if "Q1 VALID DIAGRAM STEM" in txt:
            q1_idx = idx
        if has_pic:
            pic_idx = idx
        if "(a) 3 cm" in txt:
            opt_a_idx = idx

    assert q1_idx is not None and pic_idx is not None and opt_a_idx is not None
    assert q1_idx < pic_idx < opt_a_idx, f"Unexpected paragraph order: q={q1_idx}, pic={pic_idx}, opt={opt_a_idx}"


def test_add_diagram_below_supports_table_cells():
    from docx import Document

    doc = Document()
    tbl = doc.add_table(rows=1, cols=1)
    cell = tbl.cell(0, 0)
    q_p = cell.paragraphs[0]
    q_p.add_run("Cell question text")
    ok = add_diagram_below(cell, q_p, {"type": "benzene"})
    assert ok is True
    assert len(doc.inline_shapes) == 1


@pytest.mark.parametrize(
    "unsafe_expr",
    [
        "__import__('os')",
        "__import__('os').system('dir')",
        "(1).__class__.__mro__",
        "x.real",
        "open('x')",
        "foo + 1",
        "[x for x in range(5)]",
        "lambda x: x",
        "sin(x, 2)",
    ],
)
def test_safe_expr_rejects_unsafe_code(unsafe_expr):
    with pytest.raises(DiagramSpecError):
        compile_safe_expr(unsafe_expr)


def test_safe_expr_valid_math():
    tree = compile_safe_expr("sin(pi * x / 2) + abs(x) - 1")
    assert abs(eval_safe_expr(tree, 1.0) - 1.0) < 1e-6


@pytest.mark.parametrize("bad_base", ["../x", "..\\x", "sub/plant_cell", "plant_cell.png", "unknown_missing_base", ""])
def test_biology_rejects_path_traversal_and_unknown_base(bad_base):
    res = render_diagram({
        "type": "labelled_diagram",
        "base": bad_base,
        "labels": [{"text": "A", "point": [0.5, 0.5], "text_at": [0.9, 0.2]}],
    })
    assert res.ok is False


def test_diagram_json_db_roundtrip(tmp_path, monkeypatch):
    from core import database as db_mod, extensions as ext_mod, utils as utils_mod

    tmp_db = str(tmp_path / "diag_roundtrip.db")
    src = sqlite3.connect(ext_mod.DB_PATH)
    dst = sqlite3.connect(tmp_db)
    for (ddl,) in src.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND type IN ('table','index') AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        try:
            dst.execute(ddl)
        except Exception:
            pass
    dst.commit()
    dst.close()
    src.close()

    monkeypatch.setattr(ext_mod, "DB_PATH", tmp_db)
    monkeypatch.setattr(db_mod, "DB_PATH", tmp_db)
    db_mod.init_db()

    spec = {"type": "triangle", "sides": [3, 4, 5]}
    conn = db_mod.get_db()
    c = conn.cursor()
    utils_mod.save_question_with_answers(
        c,
        {
            "question": "Find hypotenuse.",
            "option_a": "3",
            "option_b": "4",
            "option_c": "5",
            "option_d": "6",
            "correct_answer": "C",
            "diagram": spec,
        },
        "10",
        "A",
        "Mathematics",
        "Triangles",
        "T_DIAG_01",
    )
    conn.commit()
    rows = utils_mod._fetch_paper_questions(c, "10", "Mathematics", "T_DIAG_01", "A")
    conn.close()

    assert len(rows) == 1
    assert rows[0]["diagram"] == spec
    assert json.loads(rows[0]["diagram_json"]) == spec

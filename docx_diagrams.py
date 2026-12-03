"""Helper for inserting offline 2D diagrams into python-docx Documents and table cells."""

import logging
from PIL import Image
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor

from diagrams import render_diagram
from diagrams.style import (
    CAPTION_FONT_PT,
    CAPTION_SPACE_AFTER_PT,
    DEFAULT_ALIGN,
    DIAGRAM_KEEP_WITH_NEXT,
    DIAGRAM_SPACE_AFTER_PT,
    DIAGRAM_SPACE_BEFORE_PT,
    DPI,
    SIZES,
)

log = logging.getLogger("rrb.diagrams")
_ALIGN_MAP = {
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "left": WD_ALIGN_PARAGRAPH.LEFT,
}
_DEFAULT_WD_ALIGN = _ALIGN_MAP.get(DEFAULT_ALIGN, WD_ALIGN_PARAGRAPH.CENTER)


def add_diagram_below(container, question_paragraph, spec, context_info=None) -> bool:
    """
    Insert a rendered offline diagram PNG immediately below question_paragraph and before options.
    `container` can be a python-docx Document or table _Cell.
    Never raises; returns True if a diagram was inserted, False otherwise.
    """
    if not spec:
        return False
    try:
        res = render_diagram(spec, context_info=context_info)
        if not res.ok or res.path is None:
            log.warning("diagram skipped%s: %s", f" ({context_info})" if context_info else "", res.error)
            return False

        lim = SIZES[res.size]
        with Image.open(res.path) as im:
            w_cm, h_cm = (v / DPI * 2.54 for v in im.size)
        scale = min(1.0, lim["max_w_cm"] / max(w_cm, 1e-6), lim["max_h_cm"] / max(h_cm, 1e-6))

        if question_paragraph is not None:
            question_paragraph.paragraph_format.keep_with_next = DIAGRAM_KEEP_WITH_NEXT

        align_val = _ALIGN_MAP.get(res.align, _DEFAULT_WD_ALIGN)
        p = container.add_paragraph()
        p.alignment = align_val
        pf = p.paragraph_format
        pf.space_before = Pt(DIAGRAM_SPACE_BEFORE_PT)
        pf.space_after = Pt(DIAGRAM_SPACE_AFTER_PT if not res.caption else 2)
        pf.keep_together = True
        if res.caption:
            pf.keep_with_next = True
        p.add_run().add_picture(str(res.path), width=Cm(w_cm * scale))

        if res.caption:
            p_cap = container.add_paragraph()
            p_cap.alignment = align_val
            p_cap.paragraph_format.space_before = Pt(0)
            p_cap.paragraph_format.space_after = Pt(CAPTION_SPACE_AFTER_PT)
            p_cap.paragraph_format.keep_together = True
            r_cap = p_cap.add_run(res.caption)
            r_cap.italic = True
            r_cap.font.size = Pt(CAPTION_FONT_PT)
            r_cap.font.color.rgb = RGBColor(100, 116, 139)

        return True
    except Exception:
        log.exception("diagram insertion failed%s", f" ({context_info})" if context_info else "")
        return False

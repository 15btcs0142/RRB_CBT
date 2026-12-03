"""Design system constants, paths, and font helpers for offline 2D diagrams."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DPI = 300
CACHE_DIR = BASE_DIR / "instance" / "diagram_cache"
ASSETS_BIOLOGY_DIR = Path(__file__).resolve().parent / "assets" / "biology"
LOG_FILE = BASE_DIR / "logs" / "diagram_errors.log"

# Matches existing A4 docx layouts:
# - create_paper_docx(): A4 (210mm), 16mm left/right margins -> 17.8 cm printable width, CENTER align
# - question_bank_export_word(): A4 (210mm), 20mm left/right margins -> 17.0 cm printable width, CENTER align
DEFAULT_ALIGN = "center"
DIAGRAM_SPACE_BEFORE_PT = 4
DIAGRAM_SPACE_AFTER_PT = 6
DIAGRAM_KEEP_WITH_NEXT = True
CAPTION_FONT_PT = 8.5
CAPTION_SPACE_AFTER_PT = 4

SIZES = {
    "small": {"figsize": (2.4, 1.9), "max_w_cm": 4.5, "max_h_cm": 3.8},
    "medium": {"figsize": (3.4, 2.6), "max_w_cm": 7.0, "max_h_cm": 5.5},
    "large": {"figsize": (5.0, 3.6), "max_w_cm": 10.5, "max_h_cm": 7.5},
}

FONT_STACK = ["Cambria", "DejaVu Serif", "DejaVu Sans"]
LINE_WIDTH = 1.6


def resolve_font_path(bold: bool = False):
    """Return a valid TrueType/OpenType font file path for Pillow rendering."""
    candidates = []
    if bold:
        candidates.extend([
            Path(r"C:\Windows\Fonts\cambriab.ttf"),
            Path(r"C:\Windows\Fonts\arialbd.ttf"),
        ])
    else:
        candidates.extend([
            Path(r"C:\Windows\Fonts\cambria.ttc"),
            Path(r"C:\Windows\Fonts\arial.ttf"),
        ])
    try:
        import matplotlib

        mpl_ttf = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        if bold:
            candidates.append(mpl_ttf / "DejaVuSans-Bold.ttf")
        candidates.extend([
            mpl_ttf / "DejaVuSerif.ttf",
            mpl_ttf / "DejaVuSans.ttf",
        ])
    except Exception:
        pass

    for cand in candidates:
        if cand and os.path.exists(cand):
            return str(cand)
    return None

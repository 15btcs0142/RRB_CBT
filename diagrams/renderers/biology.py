"""Biology offline labelled diagram renderer powered by Pillow."""

import math
import re
from pathlib import Path
from ..errors import DiagramSpecError
from ..registry import register
from ..style import ASSETS_BIOLOGY_DIR, resolve_font_path

_BASE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _resolve_asset_path(base: str) -> Path:
    if not isinstance(base, str) or not _BASE_NAME_RE.match(base):
        raise DiagramSpecError("biology base must contain only letters, digits, '_' or '-'")
    assets_root = ASSETS_BIOLOGY_DIR.resolve()
    candidate = (assets_root / f"{base}.png").resolve()
    if not candidate.is_relative_to(assets_root):
        raise DiagramSpecError("invalid biology asset path")
    if not candidate.exists() or not candidate.is_file():
        raise DiagramSpecError(f"unknown biology base image {base!r} in {assets_root}")
    return candidate


def _validate_pt_pair(val, name):
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise DiagramSpecError(f"{name} must be [x, y] normalized fractions in [0, 1]")
    cleaned = []
    for coord in val:
        if isinstance(coord, bool):
            raise DiagramSpecError(f"{name} coordinates must be numbers")
        try:
            f = float(coord)
        except Exception:
            raise DiagramSpecError(f"{name} coordinates must be numbers")
        if not math.isfinite(f) or f < 0.0 or f > 1.0:
            raise DiagramSpecError(f"{name} coordinates must be between 0 and 1")
        cleaned.append(f)
    return cleaned


def _validate_labelled_diagram(p):
    base = p.get("base")
    _resolve_asset_path(base)
    labels = p.get("labels")
    if not isinstance(labels, list) or not (1 <= len(labels) <= 50):
        raise DiagramSpecError("labels must be a list of 1 to 50 items")
    clean_labels = []
    for item in labels:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
            raise DiagramSpecError("each label requires non-empty string 'text'")
        txt = item["text"].strip()
        if len(txt) > 80:
            raise DiagramSpecError("label text exceeds 80 characters")
        clean_labels.append({
            "text": txt,
            "point": _validate_pt_pair(item.get("point"), "point"),
            "text_at": _validate_pt_pair(item.get("text_at"), "text_at"),
        })
    return {"base": base, "labels": clean_labels}


@register(
    "labelled_diagram",
    "biology",
    params={
        "base": "asset PNG stem (letters/digits/_/-) in diagrams/assets/biology/",
        "labels": "list (1..50) of {text, point:[fx,fy], text_at:[tx,ty]} with normalized coords 0..1",
    },
    example={
        "type": "labelled_diagram",
        "base": "plant_cell",
        "labels": [
            {"text": "Nucleus", "point": [0.52, 0.48], "text_at": [0.88, 0.20]},
            {"text": "Cell Wall", "point": [0.16, 0.50], "text_at": [0.08, 0.16]},
        ],
    },
    requires=("PIL",),
    validate=_validate_labelled_diagram,
)
def labelled_diagram(p, ctx):
    from PIL import Image, ImageDraw, ImageFont

    norm = _validate_labelled_diagram(p)
    asset_path = _resolve_asset_path(norm["base"])

    target_w = int(round(ctx.figsize[0] * ctx.dpi))
    target_h = int(round(ctx.figsize[1] * ctx.dpi))
    canvas = Image.new("RGB", (target_w, target_h), "white")

    with Image.open(asset_path) as src:
        if src.mode in ("RGBA", "LA") or ("transparency" in src.info):
            rgba = src.convert("RGBA")
            white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            base_rgb = Image.alpha_composite(white_bg, rgba).convert("RGB")
        else:
            base_rgb = src.convert("RGB")

        pad_x = int(target_w * 0.08)
        pad_y = int(target_h * 0.06)
        avail_w = max(64, target_w - 2 * pad_x)
        avail_h = max(64, target_h - 2 * pad_y)
        scale = min(avail_w / max(1, base_rgb.width), avail_h / max(1, base_rgb.height))
        new_w = max(1, int(round(base_rgb.width * scale)))
        new_h = max(1, int(round(base_rgb.height * scale)))
        resized = base_rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)

        ox = (target_w - new_w) // 2
        oy = (target_h - new_h) // 2
        canvas.paste(resized, (ox, oy))

    draw = ImageDraw.Draw(canvas)
    font_size = max(24, int(ctx.dpi * 8.5 / 72.0))
    font_path = resolve_font_path(bold=True)
    try:
        font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    line_w = max(3, int(round(ctx.dpi / 85)))
    arrow_len = max(12, int(round(ctx.dpi * 0.055)))

    for lbl in norm["labels"]:
        px = ox + lbl["point"][0] * new_w
        py = oy + lbl["point"][1] * new_h
        tx = max(18.0, min(target_w - 18.0, lbl["text_at"][0] * target_w))
        ty = max(18.0, min(target_h - 18.0, lbl["text_at"][1] * target_h))

        bbox = draw.textbbox((0, 0), lbl["text"], font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        pad_box = max(6, int(font_size * 0.25))
        bx0 = max(4, min(target_w - tw - 2 * pad_box - 4, tx - (tw + 2 * pad_box) / 2))
        by0 = max(4, min(target_h - th - 2 * pad_box - 4, ty - (th + 2 * pad_box) / 2))
        bx1 = bx0 + tw + 2 * pad_box
        by1 = by0 + th + 2 * pad_box
        bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0

        # Pointer line + arrowhead toward target point
        dx, dy = px - bcx, py - bcy
        dist = math.hypot(dx, dy) or 1.0
        ux, uy = dx / dist, dy / dist
        sx, sy = bcx + ux * (tw * 0.35), bcy + uy * (th * 0.4)
        draw.line([(sx, sy), (px, py)], fill="black", width=line_w)

        perp_x, perp_y = -uy, ux
        tip = (px, py)
        back_x, back_y = px - ux * arrow_len, py - uy * arrow_len
        half_w = arrow_len * 0.42
        draw.polygon(
            [tip, (back_x + perp_x * half_w, back_y + perp_y * half_w), (back_x - perp_x * half_w, back_y - perp_y * half_w)],
            fill="black",
        )
        draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill="black")

        # High-contrast label badge
        draw.rectangle([bx0, by0, bx1, by1], fill="white", outline="black", width=max(2, line_w - 1))
        draw.text((bx0 + pad_box - bbox[0], by0 + pad_box - bbox[1]), lbl["text"], fill="black", font=font)

    canvas.save(ctx.out_path, format="PNG", dpi=(ctx.dpi, ctx.dpi))

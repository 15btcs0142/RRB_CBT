"""Core offline rendering pipeline, atomic PNG cache, and verification."""

import json
import hashlib
import logging
import os
import threading
from logging.handlers import RotatingFileHandler
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .errors import DiagramSpecError
from .registry import get_type
from .style import CACHE_DIR, DPI, LOG_FILE, SIZES


def _configure_logger() -> logging.Logger:
    logger = logging.getLogger("rrb.diagrams")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                str(LOG_FILE), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
            )
            logger.addHandler(handler)
        except Exception:
            pass
    return logger


log = _configure_logger()
PYPLOT_LOCK = threading.Lock()
RESERVED = {"type", "size", "caption", "align"}
ALLOWED_ALIGNS = {"left", "center"}


@dataclass
class DiagramResult:
    ok: bool
    path: Optional[Path] = None
    error: Optional[str] = None
    size: str = "medium"
    align: Optional[str] = None
    caption: Optional[str] = None


@dataclass
class RenderContext:
    size: str
    dpi: int
    figsize: tuple
    out_path: Path


def _parse(spec):
    if isinstance(spec, str):
        raw_str = spec.strip()
        if not raw_str or len(raw_str) > 20000:
            raise DiagramSpecError("diagram JSON string must be 1..20000 chars")
        try:
            spec = json.loads(raw_str)
        except json.JSONDecodeError as exc:
            raise DiagramSpecError(f"malformed diagram JSON: {exc}") from exc
    if not isinstance(spec, dict) or not isinstance(spec.get("type"), str) or not spec["type"].strip():
        raise DiagramSpecError("diagram must be an object with a non-empty string 'type'")
    dtype = get_type(spec["type"].strip())
    size = spec.get("size", "medium")
    if not isinstance(size, str) or size not in SIZES:
        raise DiagramSpecError(f"unknown size {size!r}; expected one of {sorted(SIZES)}")
    align = spec.get("align")
    if align is not None:
        if not isinstance(align, str) or align.lower() not in ALLOWED_ALIGNS:
            raise DiagramSpecError(f"unknown align {align!r}; expected 'left' or 'center'")
        align = align.lower()
    caption = spec.get("caption")
    if caption is not None:
        if not isinstance(caption, str) or len(caption) > 300:
            raise DiagramSpecError("caption must be a string up to 300 characters")
    params = {k: v for k, v in spec.items() if k not in RESERVED}
    if dtype.validate is not None:
        normalized = dtype.validate(params)
        if isinstance(normalized, dict):
            params = normalized
    spec_norm = dict(spec)
    spec_norm["align"] = align
    spec_norm["caption"] = caption
    return dtype, params, size, spec_norm


def validate_diagram_spec(spec) -> Optional[dict]:
    """Validate structure & availability without rendering; returns normalized dict or raises DiagramSpecError."""
    _, _, _, spec_norm = _parse(spec)
    return spec_norm


def _verify_png(path: Path):
    if not path.exists() or path.stat().st_size <= 0:
        raise DiagramSpecError("renderer did not produce a non-empty PNG file")
    from PIL import Image

    with Image.open(path) as im:
        im.verify()
    with Image.open(path) as im2:
        w, h = im2.size
        if w <= 0 or h <= 0:
            raise DiagramSpecError("rendered PNG has invalid dimensions")


def render_diagram(spec, context_info: Optional[str] = None) -> DiagramResult:
    """Never raises. Renders a diagram spec to a verified cached PNG and returns DiagramResult."""
    tmp = None
    try:
        dtype, params, size, spec_norm = _parse(spec)
        key = hashlib.sha256(
            json.dumps([dtype.name, dtype.version, size, DPI, params], sort_keys=True).encode("utf-8")
        ).hexdigest()[:24]
        final = CACHE_DIR / f"{key}.png"
        meta = dict(size=size, align=spec_norm.get("align"), caption=spec_norm.get("caption"))
        if final.exists() and final.stat().st_size > 0:
            return DiagramResult(True, final, **meta)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_DIR / f"{key}.{os.getpid()}.{threading.get_ident()}.tmp.png"
        dtype.render(params, RenderContext(size, DPI, SIZES[size]["figsize"], tmp))
        _verify_png(tmp)
        os.replace(tmp, final)
        return DiagramResult(True, final, **meta)
    except Exception as exc:
        ctx_tag = f" ({context_info})" if context_info else ""
        log.exception("diagram failed%s: spec=%r", ctx_tag, spec)
        return DiagramResult(False, error=f"{type(exc).__name__}: {exc}")
    finally:
        if tmp is not None and Path(tmp).exists():
            try:
                Path(tmp).unlink()
            except OSError:
                pass

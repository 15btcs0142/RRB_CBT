"""Decorator-based diagram type registry and catalog formatting."""

import importlib
import shutil
from dataclasses import dataclass
from typing import Callable, Dict, Optional
from .errors import DiagramSpecError


@dataclass(frozen=True)
class DiagramType:
    name: str
    subject: str            # chemistry | physics | maths | computer | biology
    render: Callable        # render(params: dict, ctx: RenderContext) -> None
    params: Dict[str, str]  # param -> short description
    example: dict           # valid example spec used by gallery & tests
    requires: tuple = ()    # python modules required, e.g. ("rdkit",)
    requires_bins: tuple = ()  # optional system binaries on PATH, e.g. ("dot",)
    version: int = 1        # bump to invalidate cached PNGs on renderer change
    validate: Optional[Callable] = None  # optional validator(params) -> normalized params


_REGISTRY: Dict[str, DiagramType] = {}


def register(name, subject, params, example, requires=(), requires_bins=(), version=1, validate=None):
    def deco(fn):
        _REGISTRY[name] = DiagramType(
            name=name,
            subject=subject,
            render=fn,
            params=params,
            example=example,
            requires=tuple(requires),
            requires_bins=tuple(requires_bins),
            version=version,
            validate=validate,
        )
        return fn
    return deco


def _missing(dt: DiagramType) -> Optional[str]:
    for mod in dt.requires:
        try:
            importlib.import_module(mod)
        except Exception:
            return mod
    for binary in dt.requires_bins:
        if shutil.which(binary) is None:
            return f"executable {binary!r} on PATH"
    return None


def get_type(name: str) -> DiagramType:
    dt = _REGISTRY.get(name)
    if dt is None:
        raise DiagramSpecError(f"unknown diagram type {name!r}")
    miss = _missing(dt)
    if miss:
        raise DiagramSpecError(f"type {name!r} unavailable: missing {miss}")
    return dt


def all_registered_types():
    return list(_REGISTRY.values())


def available_types():
    return [dt for dt in _REGISTRY.values() if _missing(dt) is None]


def missing_reason(dt: DiagramType) -> Optional[str]:
    return _missing(dt)


def diagram_catalog_text(subject: Optional[str] = None) -> str:
    """Return compact prompt-ready catalog of available diagram types, optionally filtered by subject."""
    import json

    subj_norm = (subject or "").strip().lower()
    items = available_types()
    if subj_norm:
        filtered = [
            dt for dt in items
            if dt.subject == subj_norm
            or (dt.subject == "maths" and any(k in subj_norm for k in ("math", "stat", "calc", "geom", "alg", "trig")))
            or (dt.subject == "chemistry" and "chem" in subj_norm)
            or (dt.subject == "physics" and ("phys" in subj_norm or "science" in subj_norm))
            or (dt.subject == "biology" and ("bio" in subj_norm or "science" in subj_norm or "botany" in subj_norm or "zoology" in subj_norm))
            or (dt.subject == "computer" and any(k in subj_norm for k in ("comp", "cs", "ip", "it", "program", "coding", "info")))
        ]
        if filtered:
            items = filtered
    lines = []
    for dt in items:
        p_desc = ", ".join(f"{k}: {v}" for k, v in dt.params.items())
        ex_str = json.dumps(dt.example, ensure_ascii=False)
        lines.append(f"- {dt.name} ({dt.subject}): params {{{p_desc}}} | example: {ex_str}")
    return "\n".join(lines)

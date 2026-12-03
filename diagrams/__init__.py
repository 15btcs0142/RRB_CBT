"""Offline 2D diagram generation package for RRB CBT."""

from . import renderers  # noqa: F401 - triggers self-registration of all subject renderers
from .core import DiagramResult, PYPLOT_LOCK, RenderContext, render_diagram, validate_diagram_spec
from .errors import DiagramSpecError
from .registry import all_registered_types, available_types, diagram_catalog_text, get_type, missing_reason

__all__ = [
    "DiagramResult",
    "DiagramSpecError",
    "PYPLOT_LOCK",
    "RenderContext",
    "all_registered_types",
    "available_types",
    "diagram_catalog_text",
    "get_type",
    "missing_reason",
    "render_diagram",
    "validate_diagram_spec",
]

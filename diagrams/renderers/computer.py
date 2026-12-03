"""Computer science offline diagram renderers (logic gates, flowcharts, trees)."""

import math
import shutil
import tempfile
from pathlib import Path
from ..core import PYPLOT_LOCK
from ..errors import DiagramSpecError
from ..registry import register
from ..style import FONT_STACK, LINE_WIDTH

_ALLOWED_GATES = {"and", "or", "not", "nand", "nor", "xor", "xnor"}


def _validate_logic_gate(p):
    gate = p.get("gate")
    if not isinstance(gate, str) or gate.lower() not in _ALLOWED_GATES:
        raise DiagramSpecError(f"gate must be one of {sorted(_ALLOWED_GATES)}")
    gate = gate.lower()
    default_in = ["A"] if gate == "not" else ["A", "B"]
    inputs = p.get("inputs", default_in)
    if not isinstance(inputs, list) or not inputs or len(inputs) > 8 or not all(isinstance(x, str) and len(x) <= 16 for x in inputs):
        raise DiagramSpecError("inputs must be a list of 1..8 short strings")
    if gate == "not" and len(inputs) != 1:
        raise DiagramSpecError("NOT gate accepts exactly 1 input")
    output = p.get("output", "Y")
    if not isinstance(output, str) or len(output) > 16:
        raise DiagramSpecError("output must be a short string")
    return {"gate": gate, "inputs": list(inputs), "output": output}


@register(
    "logic_gate",
    "computer",
    params={
        "gate": "'and' | 'or' | 'not' | 'nand' | 'nor' | 'xor' | 'xnor'",
        "inputs": "optional list of input labels, default ['A','B'] (['A'] for 'not')",
        "output": "optional output label, default 'Y'",
    },
    example={"type": "logic_gate", "gate": "and", "inputs": ["A", "B"], "output": "Y"},
    requires=("schemdraw", "matplotlib"),
    validate=_validate_logic_gate,
)
def logic_gate(p, ctx):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import schemdraw
    import schemdraw.elements as elm
    import schemdraw.logic as slog

    norm = _validate_logic_gate(p)
    gate_name = norm["gate"]
    inputs = norm["inputs"]
    output = norm["output"]

    gate_cls_map = {
        "and": slog.And,
        "or": slog.Or,
        "not": slog.Not,
        "nand": slog.Nand,
        "nor": slog.Nor,
        "xor": slog.Xor,
        "xnor": slog.Xnor,
    }
    cls = gate_cls_map[gate_name]

    with PYPLOT_LOCK:
        try:
            with schemdraw.Drawing(show=False) as d:
                d.config(fontsize=11, lw=LINE_WIDTH)
                g_el = d.add(cls()) if gate_name == "not" else d.add(cls(inputs=max(2, len(inputs))))
                for idx, lbl in enumerate(inputs, start=1):
                    anchor = getattr(g_el, f"in{idx}", None)
                    if anchor is not None:
                        d.add(elm.Line().at(anchor).left(d.unit * 0.45).label(lbl, loc="left"))
                out_anchor = getattr(g_el, "out", None) or getattr(g_el, "end", None)
                if out_anchor is not None:
                    d.add(elm.Line().at(out_anchor).right(d.unit * 0.45).label(output, loc="right"))
                d.save(str(ctx.out_path), transparent=False, dpi=ctx.dpi)
        finally:
            plt.close("all")


_FLOWCHART_KINDS = {"start", "end", "process", "io", "decision"}


def _validate_flowchart(p):
    nodes = p.get("nodes")
    edges = p.get("edges", [])
    if not isinstance(nodes, list) or not (1 <= len(nodes) <= 50):
        raise DiagramSpecError("nodes must be a list of 1 to 50 node objects")
    if not isinstance(edges, list) or len(edges) > 100:
        raise DiagramSpecError("edges must be a list of at most 100 edges")
    ids = set()
    clean_nodes = []
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"].strip():
            raise DiagramSpecError("each node requires a non-empty string 'id'")
        nid = n["id"].strip()
        if nid in ids:
            raise DiagramSpecError(f"duplicate node id: {nid!r}")
        ids.add(nid)
        kind = n.get("kind", "process")
        if kind not in _FLOWCHART_KINDS:
            raise DiagramSpecError(f"unknown node kind {kind!r}; expected one of {sorted(_FLOWCHART_KINDS)}")
        text = str(n.get("text", nid))[:120]
        clean_nodes.append({"id": nid, "kind": kind, "text": text})
    clean_edges = []
    for e in edges:
        if not isinstance(e, dict) or e.get("from") not in ids or e.get("to") not in ids:
            raise DiagramSpecError("each edge must reference valid 'from' and 'to' node ids")
        lbl = str(e.get("label", "") or "")[:40]
        clean_edges.append({"from": e["from"], "to": e["to"], "label": lbl})
    return {"nodes": clean_nodes, "edges": clean_edges}


@register(
    "flowchart",
    "computer",
    params={
        "nodes": "list (1..50) of {id, kind ('start'|'end'|'process'|'io'|'decision'), text}",
        "edges": "list (<=100) of {from, to, label?}",
    },
    example={
        "type": "flowchart",
        "nodes": [
            {"id": "s", "kind": "start", "text": "Start"},
            {"id": "d", "kind": "decision", "text": "N % 2 == 0?"},
            {"id": "e", "kind": "end", "text": "Stop"},
        ],
        "edges": [{"from": "s", "to": "d"}, {"from": "d", "to": "e", "label": "Yes"}],
    },
    requires=("graphviz",),
    requires_bins=("dot",),
    validate=_validate_flowchart,
)
def flowchart(p, ctx):
    if shutil.which("dot") is None:
        raise DiagramSpecError("Graphviz 'dot' not found on PATH")
    import graphviz

    norm = _validate_flowchart(p)
    dot = graphviz.Digraph(format="png")
    dot.attr(rankdir="TB", dpi=str(ctx.dpi), bgcolor="white", nodesep="0.35", ranksep="0.45")
    dot.attr("node", fontname="Cambria", fontsize="10", color="black", fillcolor="white", style="filled", penwidth="1.3")
    dot.attr("edge", fontname="Cambria", fontsize="9", color="black", penwidth="1.1")

    shape_map = {
        "start": ("box", "rounded,filled"),
        "end": ("box", "rounded,filled"),
        "process": ("box", "filled"),
        "io": ("parallelogram", "filled"),
        "decision": ("diamond", "filled"),
    }
    for n in norm["nodes"]:
        shp, st = shape_map[n["kind"]]
        dot.node(n["id"], label=n["text"], shape=shp, style=st)
    for e in norm["edges"]:
        dot.edge(e["from"], e["to"], label=e["label"] or "")

    with tempfile.TemporaryDirectory() as tmpd:
        out_base = str(Path(tmpd) / "flow")
        rendered_path = Path(dot.render(filename=out_base, cleanup=True))
        shutil.move(str(rendered_path), str(ctx.out_path))


def _validate_tree_node(node, depth=0, counter=None):
    if counter is None:
        counter = [0]
    if depth > 15:
        raise DiagramSpecError("tree exceeds maximum depth of 15")
    if not isinstance(node, dict) or "value" not in node:
        raise DiagramSpecError("each tree node must be a dict with 'value'")
    counter[0] += 1
    if counter[0] > 50:
        raise DiagramSpecError("tree exceeds maximum of 50 nodes")
    children_raw = node.get("children", [])
    if not isinstance(children_raw, list):
        raise DiagramSpecError("tree node 'children' must be a list")
    children = [_validate_tree_node(ch, depth + 1, counter) for ch in children_raw]
    return {"value": str(node["value"])[:24], "children": children}


@register(
    "tree",
    "computer",
    params={"root": "nested dict {value, children?: [...]} (max 50 nodes, max depth 15)"},
    example={"type": "tree", "root": {"value": "A", "children": [{"value": "B"}, {"value": "C"}]}},
    requires=("matplotlib",),
    validate=lambda p: {"root": _validate_tree_node(p.get("root"))},
)
def tree(p, ctx):
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle

    norm_root = _validate_tree_node(p.get("root"))

    # Assign tidy planar coordinates (leaves spaced sequentially; parents centered over children)
    coords = []
    edges = []
    leaf_x = [0.0]

    def layout(node, depth):
        kids = node["children"]
        if not kids:
            x = leaf_x[0]
            leaf_x[0] += 1.0
        else:
            child_coords = [layout(ch, depth + 1) for ch in kids]
            x = (child_coords[0][0] + child_coords[-1][0]) / 2.0
            for cx, cy in child_coords:
                edges.append(((x, -depth), (cx, cy)))
        pos = (x, -depth)
        coords.append((pos, node["value"]))
        return pos

    layout(norm_root, 0)

    xs = [pt[0] for pt, _ in coords]
    ys = [pt[1] for pt, _ in coords]
    x_span = max(1.0, max(xs) - min(xs))
    y_span = max(1.0, max(ys) - min(ys))
    r = min(0.24, 0.34 / max(1.0, math.sqrt(len(coords)) / 2.0))

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    for (x0, y0), (x1, y1) in edges:
        ax.plot([x0, x1], [y0, y1], color="black", lw=LINE_WIDTH * 0.9, zorder=1)

    for (nx, ny), val in coords:
        ax.add_patch(Circle((nx, ny), radius=r, facecolor="white", edgecolor="black", lw=LINE_WIDTH, zorder=2))
        ax.text(nx, ny, val, ha="center", va="center", fontsize=9.5, fontweight="bold", fontfamily=FONT_STACK, zorder=3)

    ax.set_xlim(min(xs) - max(0.6, x_span * 0.25), max(xs) + max(0.6, x_span * 0.25))
    ax.set_ylim(min(ys) - max(0.55, y_span * 0.2), max(ys) + max(0.55, y_span * 0.2))
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")

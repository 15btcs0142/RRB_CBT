"""Mathematics offline diagram renderers powered by matplotlib Figure API."""

import math
from ..errors import DiagramSpecError
from ..registry import register
from ..safe_expr import compile_safe_expr, eval_safe_expr
from ..style import FONT_STACK, LINE_WIDTH


def _finite_float(val, name="value") -> float:
    if isinstance(val, bool):
        raise DiagramSpecError(f"{name} must be a number")
    try:
        f = float(val)
    except Exception:
        raise DiagramSpecError(f"{name} must be a number")
    if not math.isfinite(f):
        raise DiagramSpecError(f"{name} must be finite")
    return f


def _setup_axes_style(ax, fig):
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")


def _validate_triangle(p):
    sides_raw = p.get("sides")
    if not isinstance(sides_raw, (list, tuple)) or len(sides_raw) != 3:
        raise DiagramSpecError("sides must be a list of three positive numbers")
    a, b, c = (_finite_float(x, "side") for x in sides_raw)
    if min(a, b, c) <= 0 or not (a + b > c and a + c > b and b + c > a):
        raise DiagramSpecError("sides do not satisfy triangle inequality")
    labels = p.get("labels", ["A", "B", "C"])
    if not isinstance(labels, (list, tuple)) or len(labels) != 3 or not all(isinstance(s, str) and len(s) <= 12 for s in labels):
        raise DiagramSpecError("labels must be 3 short strings")
    return {"sides": [a, b, c], "labels": list(labels), "show_sides": bool(p.get("show_sides", True))}


@register(
    "triangle",
    "maths",
    params={
        "sides": "[a, b, c] positive numbers (a opposite A, b opposite B, c opposite C)",
        "labels": "optional vertex labels, default ['A','B','C']",
        "show_sides": "print side lengths, default true",
    },
    example={"type": "triangle", "sides": [3, 4, 5]},
    requires=("matplotlib",),
    validate=_validate_triangle,
)
def triangle(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_triangle(p)
    a, b, c = norm["sides"]
    cx = (b * b + c * c - a * a) / (2 * c)
    cy = math.sqrt(max(b * b - cx * cx, 0.0))
    A, B, C = (0.0, 0.0), (c, 0.0), (cx, cy)
    g = ((A[0] + B[0] + C[0]) / 3, (A[1] + B[1] + C[1]) / 3)

    def out(pt, d):
        vx, vy = pt[0] - g[0], pt[1] - g[1]
        n = math.hypot(vx, vy) or 1.0
        return pt[0] + d * vx / n, pt[1] + d * vy / n

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    _setup_axes_style(ax, fig)
    ax.plot([A[0], B[0], C[0], A[0]], [A[1], B[1], C[1], A[1]], color="black", lw=LINE_WIDTH)

    # Mark right-angle square if any vertex satisfies Pythagoras
    verts = [(A, B, C), (B, A, C), (C, A, B)]
    sq_sz = 0.08 * min(a, b, c)
    for V, P, Q in verts:
        u1 = (P[0] - V[0], P[1] - V[1])
        u2 = (Q[0] - V[0], Q[1] - V[1])
        l1 = math.hypot(*u1)
        l2 = math.hypot(*u2)
        if l1 > 0 and l2 > 0 and abs((u1[0] * u2[0] + u1[1] * u2[1]) / (l1 * l2)) < 1e-4:
            e1 = (u1[0] / l1 * sq_sz, u1[1] / l1 * sq_sz)
            e2 = (u2[0] / l2 * sq_sz, u2[1] / l2 * sq_sz)
            ax.plot(
                [V[0] + e1[0], V[0] + e1[0] + e2[0], V[0] + e2[0]],
                [V[1] + e1[1], V[1] + e1[1] + e2[1], V[1] + e2[1]],
                color="black",
                lw=LINE_WIDTH * 0.75,
            )

    d = 0.09 * max(a, b, c)
    for pt, name in zip((A, B, C), norm["labels"]):
        x, y = out(pt, d)
        ax.text(x, y, name, ha="center", va="center", fontsize=11, fontfamily=FONT_STACK)
    if norm["show_sides"]:
        for (P, Q), val in (((B, C), a), ((A, C), b), ((A, B), c)):
            mx, my = out(((P[0] + Q[0]) / 2, (P[1] + Q[1]) / 2), d * 0.9)
            ax.text(mx, my, f"{val:g}", ha="center", va="center", fontsize=10, fontfamily=FONT_STACK)

    xs = [A[0], B[0], C[0]]
    ys = [A[1], B[1], C[1]]
    pad = max(a, b, c) * 0.22
    ax.set_xlim(min(xs) - pad, max(xs) + pad)
    ax.set_ylim(min(ys) - pad, max(ys) + pad)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


def _validate_circle(p):
    r = _finite_float(p.get("radius", 5), "radius")
    if r <= 0 or r > 1000:
        raise DiagramSpecError("radius must be > 0 and <= 1000")
    allowed = {"center", "radius", "diameter", "chord", "tangent"}
    show = p.get("show", ["center", "radius"])
    if not isinstance(show, list) or not all(isinstance(x, str) and x in allowed for x in show):
        raise DiagramSpecError(f"show must be a list of items from {sorted(allowed)}")
    return {"radius": r, "show": show}


@register(
    "circle",
    "maths",
    params={
        "radius": "positive number (<=1000)",
        "show": "optional list from ['center','radius','diameter','chord','tangent']",
    },
    example={"type": "circle", "radius": 5, "show": ["center", "radius", "diameter"]},
    requires=("matplotlib",),
    validate=_validate_circle,
)
def circle(p, ctx):
    from matplotlib.figure import Figure
    from matplotlib.patches import Circle

    norm = _validate_circle(p)
    r = norm["radius"]
    show = set(norm["show"])

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    _setup_axes_style(ax, fig)
    ax.add_patch(Circle((0, 0), r, fill=False, edgecolor="black", lw=LINE_WIDTH))

    if "center" in show or "radius" in show or "diameter" in show:
        ax.plot(0, 0, marker="o", markersize=4, color="black")
        ax.text(-0.08 * r, -0.09 * r, "O", fontsize=10, ha="center", va="center", fontfamily=FONT_STACK)

    if "radius" in show:
        ang = math.radians(38)
        rx, ry = r * math.cos(ang), r * math.sin(ang)
        ax.plot([0, rx], [0, ry], color="black", lw=LINE_WIDTH * 0.9)
        ax.text(rx * 0.52 - 0.08 * r, ry * 0.52 + 0.08 * r, f"r = {r:g}", fontsize=9.5, ha="center", va="center", fontfamily=FONT_STACK)

    if "diameter" in show:
        ax.plot([-r, r], [0, 0], color="black", ls="--", lw=LINE_WIDTH * 0.85)
        ax.text(0.42 * r, -0.11 * r, f"d = {2*r:g}", fontsize=9.5, ha="center", va="center", fontfamily=FONT_STACK)

    if "chord" in show:
        yc = -0.58 * r
        xc = math.sqrt(max(r * r - yc * yc, 0.0))
        ax.plot([-xc, xc], [yc, yc], color="black", ls="-.", lw=LINE_WIDTH * 0.9)
        ax.text(0, yc - 0.12 * r, "Chord", fontsize=9, ha="center", va="center", fontfamily=FONT_STACK)

    if "tangent" in show:
        ax.plot([r, r], [-0.95 * r, 0.95 * r], color="black", lw=LINE_WIDTH * 0.9)
        ax.plot(r, 0, marker="o", markersize=3.5, color="black")
        ax.text(r + 0.12 * r, 0.45 * r, "Tangent", fontsize=9, rotation=90, va="center", ha="left", fontfamily=FONT_STACK)

    pad = r * 1.35
    ax.set_xlim(-pad, pad * 1.15)
    ax.set_ylim(-pad, pad)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


def _validate_range(rng, name):
    if not isinstance(rng, (list, tuple)) or len(rng) != 2:
        raise DiagramSpecError(f"{name} must be [min, max]")
    lo, hi = _finite_float(rng[0], name), _finite_float(rng[1], name)
    if lo >= hi or (hi - lo) > 10000:
        raise DiagramSpecError(f"{name} min must be strictly less than max and span <= 10000")
    return [lo, hi]


def _validate_coord_plane(p):
    xr = _validate_range(p.get("x_range", [-5, 5]), "x_range")
    yr = _validate_range(p.get("y_range", [-5, 5]), "y_range")
    points = p.get("points", [])
    segments = p.get("segments", [])
    polygon = p.get("polygon", [])
    if not isinstance(points, list) or len(points) > 50:
        raise DiagramSpecError("points must be a list of at most 50 entries")
    if not isinstance(segments, list) or len(segments) > 50:
        raise DiagramSpecError("segments must be a list of at most 50 entries")
    if not isinstance(polygon, list) or len(polygon) > 50:
        raise DiagramSpecError("polygon must be a list of at most 50 vertices")
    clean_pts = []
    for pt in points:
        if not isinstance(pt, dict) or "x" not in pt or "y" not in pt:
            raise DiagramSpecError("each point must have 'x' and 'y'")
        lbl = pt.get("label", "")
        if not isinstance(lbl, str) or len(lbl) > 20:
            raise DiagramSpecError("point label must be short string")
        clean_pts.append({"x": _finite_float(pt["x"], "x"), "y": _finite_float(pt["y"], "y"), "label": lbl})
    clean_segs = []
    for seg in segments:
        if not isinstance(seg, dict) or not isinstance(seg.get("from"), (list, tuple)) or not isinstance(seg.get("to"), (list, tuple)) or len(seg["from"]) != 2 or len(seg["to"]) != 2:
            raise DiagramSpecError("each segment must have 'from': [x,y] and 'to': [x,y]")
        clean_segs.append({
            "from": [_finite_float(seg["from"][0], "x"), _finite_float(seg["from"][1], "y")],
            "to": [_finite_float(seg["to"][0], "x"), _finite_float(seg["to"][1], "y")],
        })
    clean_poly = []
    for vx in polygon:
        if not isinstance(vx, (list, tuple)) or len(vx) != 2:
            raise DiagramSpecError("polygon vertices must be [x, y] pairs")
        clean_poly.append([_finite_float(vx[0], "x"), _finite_float(vx[1], "y")])
    return {"x_range": xr, "y_range": yr, "points": clean_pts, "segments": clean_segs, "polygon": clean_poly, "grid": bool(p.get("grid", True))}


@register(
    "coordinate_plane",
    "maths",
    params={
        "x_range": "[xmin, xmax]",
        "y_range": "[ymin, ymax]",
        "points": "optional list (<=50) of {x, y, label?}",
        "segments": "optional list (<=50) of {from:[x,y], to:[x,y]}",
        "polygon": "optional list (<=50) of [x, y] vertices",
        "grid": "optional bool, default true",
    },
    example={
        "type": "coordinate_plane",
        "x_range": [-5, 5],
        "y_range": [-5, 5],
        "points": [{"x": 2, "y": 3, "label": "A(2,3)"}],
        "segments": [{"from": [0, 0], "to": [2, 3]}],
        "polygon": [[0, 0], [4, 0], [2, 3]],
        "grid": True,
    },
    requires=("matplotlib",),
    validate=_validate_coord_plane,
)
def coordinate_plane(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_coord_plane(p)
    xr, yr = norm["x_range"], norm["y_range"]

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    _setup_axes_style(ax, fig)
    ax.set_xlim(xr[0], xr[1])
    ax.set_ylim(yr[0], yr[1])
    if norm["grid"]:
        ax.grid(True, linestyle=":", color="#94a3b8", linewidth=0.6)

    ax.axhline(0, color="black", linewidth=LINE_WIDTH * 0.85)
    ax.axvline(0, color="black", linewidth=LINE_WIDTH * 0.85)
    ax.tick_params(labelsize=8)

    if len(norm["polygon"]) >= 3:
        px = [v[0] for v in norm["polygon"]] + [norm["polygon"][0][0]]
        py = [v[1] for v in norm["polygon"]] + [norm["polygon"][0][1]]
        ax.plot(px, py, color="black", lw=LINE_WIDTH)
        ax.fill(px, py, color="#e2e8f0", alpha=0.35)

    for seg in norm["segments"]:
        ax.plot([seg["from"][0], seg["to"][0]], [seg["from"][1], seg["to"][1]], color="black", lw=LINE_WIDTH, ls="--")

    dx = (xr[1] - xr[0]) * 0.025
    dy = (yr[1] - yr[0]) * 0.03
    for pt in norm["points"]:
        ax.plot(pt["x"], pt["y"], marker="o", markersize=4.5, color="black")
        if pt["label"]:
            ax.text(pt["x"] + dx, pt["y"] + dy, pt["label"], fontsize=8.5, fontfamily=FONT_STACK)

    ax.set_xlabel("x", fontsize=9, fontfamily=FONT_STACK)
    ax.set_ylabel("y", fontsize=9, fontfamily=FONT_STACK)
    ax.set_aspect("equal", adjustable="box")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


def _validate_function_graph(p):
    exprs = p.get("exprs")
    if not isinstance(exprs, list) or not (1 <= len(exprs) <= 10):
        raise DiagramSpecError("exprs must be a list of 1 to 10 expressions")
    cleaned = []
    for ex in exprs:
        compile_safe_expr(ex)
        cleaned.append(ex.strip())
    xr = _validate_range(p.get("x_range", [-5, 5]), "x_range")
    yr = _validate_range(p["y_range"], "y_range") if "y_range" in p and p["y_range"] is not None else None
    return {"exprs": cleaned, "x_range": xr, "y_range": yr, "grid": bool(p.get("grid", True))}


@register(
    "function_graph",
    "maths",
    params={
        "exprs": "list (1..10) of math strings in x (sin, cos, tan, sqrt, log, exp, abs, pi, e)",
        "x_range": "[xmin, xmax], default [-5, 5]",
        "y_range": "optional [ymin, ymax]",
        "grid": "optional bool, default true",
    },
    example={"type": "function_graph", "exprs": ["x**2 - 4"], "x_range": [-5, 5]},
    requires=("matplotlib",),
    validate=_validate_function_graph,
)
def function_graph(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_function_graph(p)
    xmin, xmax = norm["x_range"]
    n_samples = 400
    xs = [xmin + (xmax - xmin) * i / (n_samples - 1) for i in range(n_samples)]
    styles = ["-", "--", "-.", ":"]

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    _setup_axes_style(ax, fig)
    if norm["grid"]:
        ax.grid(True, linestyle=":", color="#94a3b8", linewidth=0.6)
    ax.axhline(0, color="black", linewidth=LINE_WIDTH * 0.8)
    ax.axvline(0, color="black", linewidth=LINE_WIDTH * 0.8)

    plotted_ys = []
    for idx, ex in enumerate(norm["exprs"]):
        tree = compile_safe_expr(ex)
        ys = []
        for x in xs:
            try:
                y = eval_safe_expr(tree, x)
                if abs(y) > 500:
                    ys.append(float("nan"))
                else:
                    ys.append(y)
                    plotted_ys.append(y)
            except Exception:
                ys.append(float("nan"))
        # Break lines on large vertical asymptote jumps
        for k in range(1, len(ys)):
            if math.isfinite(ys[k]) and math.isfinite(ys[k - 1]) and abs(ys[k] - ys[k - 1]) > max(20.0, (xmax - xmin) * 4.0):
                ys[k] = float("nan")
        ax.plot(xs, ys, linestyle=styles[idx % len(styles)], color="black", lw=LINE_WIDTH, label=f"y = {ex}")

    ax.set_xlim(xmin, xmax)
    if norm["y_range"]:
        ax.set_ylim(norm["y_range"][0], norm["y_range"][1])
    elif plotted_ys:
        ymin_d, ymax_d = min(plotted_ys), max(plotted_ys)
        span = max(ymax_d - ymin_d, 2.0)
        ax.set_ylim(ymin_d - 0.12 * span, ymax_d + 0.12 * span)

    ax.tick_params(labelsize=8)
    ax.legend(fontsize=8, frameon=True, facecolor="white", edgecolor="#cbd5e1", loc="best")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")

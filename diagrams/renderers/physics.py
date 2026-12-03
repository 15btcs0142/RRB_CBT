"""Physics offline diagram renderers (lens/mirror optics, force diagrams, schemdraw circuits)."""

import math
from ..core import PYPLOT_LOCK
from ..errors import DiagramSpecError
from ..registry import register
from ..style import FONT_STACK, LINE_WIDTH


def _pos_float(val, name, lo=1e-3, hi=1000.0) -> float:
    if isinstance(val, bool):
        raise DiagramSpecError(f"{name} must be a positive number")
    try:
        f = float(val)
    except Exception:
        raise DiagramSpecError(f"{name} must be a positive number")
    if not math.isfinite(f) or f <= lo or f > hi:
        raise DiagramSpecError(f"{name} must be between {lo} and {hi}")
    return f


def _validate_optics(p, kind_key, valid_kinds):
    kind = p.get(kind_key)
    if not isinstance(kind, str) or kind not in valid_kinds:
        raise DiagramSpecError(f"{kind_key} must be one of {sorted(valid_kinds)}")
    u_mag = _pos_float(p.get("object_distance"), "object_distance", lo=0.0, hi=500.0)
    f_mag = _pos_float(p.get("focal_length"), "focal_length", lo=0.0, hi=500.0)
    h_raw = p.get("object_height")
    h_o = _pos_float(h_raw, "object_height", lo=0.0, hi=100.0) if h_raw is not None else max(0.8, min(u_mag, f_mag) * 0.35)
    return {kind_key: kind, "object_distance": u_mag, "focal_length": f_mag, "object_height": h_o}


def _arrow_line(ax, x0, y0, x1, y1, ls="-", lw=LINE_WIDTH * 0.8, arrow_at=0.55):
    ax.plot([x0, x1], [y0, y1], color="black", linestyle=ls, linewidth=lw)
    dx, dy = x1 - x0, y1 - y0
    if ls == "-" and math.hypot(dx, dy) > 1e-6:
        px, py = x0 + arrow_at * dx, y0 + arrow_at * dy
        nx, ny = dx * 0.02, dy * 0.02
        ax.annotate(
            "",
            xy=(px + nx, py + ny),
            xytext=(px - nx, py - ny),
            arrowprops=dict(arrowstyle="->", color="black", lw=lw, shrinkA=0, shrinkB=0),
        )


@register(
    "lens_ray",
    "physics",
    params={
        "lens": "'convex' or 'concave'",
        "object_distance": "positive distance from optical center in cm",
        "focal_length": "positive focal length magnitude in cm",
        "object_height": "optional object height in cm",
    },
    example={"type": "lens_ray", "lens": "convex", "object_distance": 30, "focal_length": 10, "object_height": 3},
    requires=("matplotlib",),
    validate=lambda p: _validate_optics(p, "lens", ("convex", "concave")),
)
def lens_ray(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_optics(p, "lens", ("convex", "concave"))
    lens = norm["lens"]
    u_mag, f_mag, ho = norm["object_distance"], norm["focal_length"], norm["object_height"]

    # CBSE/ICSE New Cartesian sign convention
    u = -u_mag
    f = f_mag if lens == "convex" else -f_mag
    inv_v = (1.0 / f) + (1.0 / u)
    at_inf = abs(inv_v) < 1e-9
    v = None if at_inf else (1.0 / inv_v)
    hi = None if v is None else (v / u) * ho

    xs_ref = [abs(u), 2.2 * f_mag]
    if v is not None and abs(v) <= 6.0 * max(f_mag, u_mag):
        xs_ref.append(abs(v))
    x_span = max(xs_ref) * 1.15
    ys_ref = [ho * 1.4]
    if hi is not None and abs(hi) <= 6.0 * ho:
        ys_ref.append(abs(hi) * 1.25)
    y_span = max(ys_ref)

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    # Principal axis
    ax.plot([-x_span, x_span], [0, 0], color="black", lw=LINE_WIDTH * 0.7, ls="-.")

    # Lens symbol at x = 0
    lh = y_span * 0.88
    ax.plot([0, 0], [-lh, lh], color="black", lw=LINE_WIDTH)
    arrow_dy = 0.08 * lh
    arrow_dx = 0.03 * x_span
    if lens == "convex":
        ax.plot([-arrow_dx, 0, arrow_dx], [lh - arrow_dy, lh, lh - arrow_dy], color="black", lw=LINE_WIDTH)
        ax.plot([-arrow_dx, 0, arrow_dx], [-lh + arrow_dy, -lh, -lh + arrow_dy], color="black", lw=LINE_WIDTH)
    else:
        ax.plot([-arrow_dx, 0, arrow_dx], [lh + arrow_dy * 0.4, lh - arrow_dy * 0.5, lh + arrow_dy * 0.4], color="black", lw=LINE_WIDTH)
        ax.plot([-arrow_dx, 0, arrow_dx], [-lh - arrow_dy * 0.4, -lh + arrow_dy * 0.5, -lh - arrow_dy * 0.4], color="black", lw=LINE_WIDTH)

    # Mark O, F, 2F
    for xpos, lbl in [(-2 * f_mag, "2F1"), (-f_mag, "F1"), (0, "O"), (f_mag, "F2"), (2 * f_mag, "2F2")]:
        ax.plot(xpos, 0, marker="o", markersize=3, color="black")
        ax.text(xpos, -0.09 * y_span, lbl, ha="center", va="top", fontsize=8.5, fontfamily=FONT_STACK)

    # Object arrow
    ax.annotate("", xy=(u, ho), xytext=(u, 0), arrowprops=dict(arrowstyle="->", color="black", lw=LINE_WIDTH * 1.1))
    ax.text(u, ho + 0.06 * y_span, "A (Obj)", ha="center", va="bottom", fontsize=8.5, fontfamily=FONT_STACK)

    # 1. Parallel ray -> refracts through/from focus on image side (f)
    _arrow_line(ax, u, ho, 0, ho)
    if lens == "convex":
        if v is not None and v > 0:
            _arrow_line(ax, 0, ho, v, hi)
        else:
            # Emerging diverging ray toward F2, dashed extension back to virtual image
            slope_r = -ho / f
            ax.plot([0, x_span], [ho, ho + slope_r * x_span], color="black", lw=LINE_WIDTH * 0.8)
            if v is not None:
                ax.plot([v, 0], [hi, ho], color="black", lw=LINE_WIDTH * 0.8, ls=":")
    else:
        # Concave lens: diverges as if from left focus (-f_mag, 0)
        slope_r = ho / f_mag
        _arrow_line(ax, 0, ho, x_span, ho + slope_r * x_span)
        ax.plot([-f_mag, 0], [0, ho], color="black", lw=LINE_WIDTH * 0.8, ls=":")

    # 2. Central ray straight through optical center O(0,0)
    slope_c = ho / u  # u < 0 => negative
    _arrow_line(ax, u, ho, 0, 0)
    if v is not None and v > 0:
        _arrow_line(ax, 0, 0, v, hi)
    else:
        ax.plot([0, x_span], [0, slope_c * x_span], color="black", lw=LINE_WIDTH * 0.8)
        if v is not None:
            ax.plot([v, u], [hi, ho], color="black", lw=LINE_WIDTH * 0.8, ls=":")

    # 3. Focal ray (when finite image is distinct and doesn't clutter)
    if v is not None and not at_inf and abs(u - (-f)) > 1e-3:
        if lens == "convex" and v > 0:
            _arrow_line(ax, u, ho, 0, hi)
            _arrow_line(ax, 0, hi, v, hi)
        elif v < 0:
            # Ray aimed such that refracted ray emerges parallel at y = hi
            if abs(u) > 0:
                ax.plot([u, 0], [ho, hi], color="black", lw=LINE_WIDTH * 0.75)
                _arrow_line(ax, 0, hi, x_span, hi)
                ax.plot([v, 0], [hi, hi], color="black", lw=LINE_WIDTH * 0.75, ls=":")

    # Image arrow
    if at_inf:
        ax.text(x_span * 0.65, y_span * 0.45, "Image at infinity", fontsize=8.5, style="italic", ha="center", fontfamily=FONT_STACK)
    elif v is not None and hi is not None:
        img_ls = "-" if v > 0 else "--"
        ax.annotate(
            "",
            xy=(v, hi),
            xytext=(v, 0),
            arrowprops=dict(arrowstyle="->", color="black", lw=LINE_WIDTH * 1.1, linestyle=img_ls),
        )
        va_lbl = "top" if hi < 0 else "bottom"
        off = -0.07 * y_span if hi < 0 else 0.06 * y_span
        lbl = "I (Real)" if v > 0 else "I (Virtual)"
        ax.text(v, hi + off, lbl, ha="center", va=va_lbl, fontsize=8.5, fontfamily=FONT_STACK)

    ax.set_xlim(-x_span, x_span)
    ax.set_ylim(-y_span, y_span)
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


@register(
    "mirror_ray",
    "physics",
    params={
        "mirror": "'concave' or 'convex'",
        "object_distance": "positive distance from pole in cm",
        "focal_length": "positive focal length magnitude in cm",
        "object_height": "optional object height in cm",
    },
    example={"type": "mirror_ray", "mirror": "concave", "object_distance": 30, "focal_length": 10, "object_height": 3},
    requires=("matplotlib",),
    validate=lambda p: _validate_optics(p, "mirror", ("concave", "convex")),
)
def mirror_ray(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_optics(p, "mirror", ("concave", "convex"))
    mirror = norm["mirror"]
    u_mag, f_mag, ho = norm["object_distance"], norm["focal_length"], norm["object_height"]

    u = -u_mag
    f = -f_mag if mirror == "concave" else f_mag
    inv_v = (1.0 / f) - (1.0 / u)
    at_inf = abs(inv_v) < 1e-9
    v = None if at_inf else (1.0 / inv_v)
    hi = None if v is None else (-v / u) * ho

    left_reach = max(u_mag, 2.2 * f_mag, abs(v) if (v is not None and v < 0 and abs(v) <= 6 * max(f_mag, u_mag)) else 0) * 1.15
    right_reach = max(2.2 * f_mag if mirror == "convex" else f_mag * 0.9, abs(v) * 1.2 if (v is not None and v > 0 and v <= 6 * max(f_mag, u_mag)) else f_mag) * 1.05
    ys_ref = [ho * 1.45]
    if hi is not None and abs(hi) <= 6.0 * ho:
        ys_ref.append(abs(hi) * 1.25)
    y_span = max(ys_ref)

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    # Principal axis
    ax.plot([-left_reach, right_reach], [0, 0], color="black", lw=LINE_WIDTH * 0.7, ls="-.")

    # Spherical mirror arc + back-side hatching on non-reflecting right side
    mh = y_span * 0.85
    ys_arc = [-mh + 2 * mh * i / 40 for i in range(41)]
    curve_k = (0.06 * min(left_reach, right_reach)) / (mh * mh)
    xs_arc = [(-curve_k * y * y if mirror == "concave" else curve_k * y * y) for y in ys_arc]
    ax.plot(xs_arc, ys_arc, color="black", lw=LINE_WIDTH * 1.25)
    tick_dx = 0.025 * (left_reach + right_reach)
    tick_dy = 0.03 * mh
    for x_a, y_a in zip(xs_arc[::3], ys_arc[::3]):
        ax.plot([x_a, x_a + tick_dx], [y_a, y_a + tick_dy], color="black", lw=0.8)

    # Mark P, F, C
    for xpos, lbl in [(0.0, "P"), (f, "F"), (2 * f, "C")]:
        ax.plot(xpos, 0, marker="o", markersize=3, color="black")
        ax.text(xpos, -0.09 * y_span, lbl, ha="center", va="top", fontsize=8.5, fontfamily=FONT_STACK)

    # Object arrow
    ax.annotate("", xy=(u, ho), xytext=(u, 0), arrowprops=dict(arrowstyle="->", color="black", lw=LINE_WIDTH * 1.1))
    ax.text(u, ho + 0.06 * y_span, "A (Obj)", ha="center", va="bottom", fontsize=8.5, fontfamily=FONT_STACK)

    # Ray 1: parallel to axis -> reflects through/from focus F(f, 0)
    _arrow_line(ax, u, ho, 0, ho)
    if mirror == "concave":
        if v is not None and v < 0:
            _arrow_line(ax, 0, ho, v, hi)
        else:
            # Reflected parallel ray toward focus (f < 0), plus virtual extension if v > 0
            slope_r = ho / (-f)  # f < 0 -> positive slope from (f, 0) to (0, ho)
            _arrow_line(ax, 0, ho, -left_reach, ho + slope_r * (-left_reach))
            if v is not None and v > 0:
                ax.plot([0, v], [ho, hi], color="black", lw=LINE_WIDTH * 0.8, ls=":")
    else:
        # Convex mirror: reflects outward as if from F(f > 0, 0)
        slope_r = -ho / f
        _arrow_line(ax, 0, ho, -left_reach, ho + slope_r * (-left_reach))
        ax.plot([0, f], [ho, 0], color="black", lw=LINE_WIDTH * 0.8, ls=":")

    # Ray 2: ray striking pole P(0,0) reflects symmetrically
    _arrow_line(ax, u, ho, 0, 0)
    if v is not None and v < 0:
        _arrow_line(ax, 0, 0, v, hi)
    else:
        slope_ref = ho / (-u)  # symmetric below axis when u < 0 -> y = slope_ref * x (<0 for x<0)
        _arrow_line(ax, 0, 0, -left_reach, slope_ref * (-left_reach))
        if v is not None and v > 0:
            ax.plot([0, v], [0, hi], color="black", lw=LINE_WIDTH * 0.8, ls=":")

    # Image arrow
    if at_inf:
        ax.text(-left_reach * 0.55, y_span * 0.45, "Image at infinity", fontsize=8.5, style="italic", ha="center", fontfamily=FONT_STACK)
    elif v is not None and hi is not None:
        img_ls = "-" if v < 0 else "--"
        ax.annotate(
            "",
            xy=(v, hi),
            xytext=(v, 0),
            arrowprops=dict(arrowstyle="->", color="black", lw=LINE_WIDTH * 1.1, linestyle=img_ls),
        )
        va_lbl = "top" if hi < 0 else "bottom"
        off = -0.07 * y_span if hi < 0 else 0.06 * y_span
        lbl = "I (Real)" if v < 0 else "I (Virtual)"
        ax.text(v, hi + off, lbl, ha="center", va=va_lbl, fontsize=8.5, fontfamily=FONT_STACK)

    ax.set_xlim(-left_reach, right_reach)
    ax.set_ylim(-y_span, y_span)
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


def _validate_forces(p):
    forces = p.get("forces")
    if not isinstance(forces, list) or not (1 <= len(forces) <= 50):
        raise DiagramSpecError("forces must be a list of 1 to 50 force objects")
    cleaned = []
    for f in forces:
        if not isinstance(f, dict) or "magnitude" not in f or "angle" not in f:
            raise DiagramSpecError("each force requires 'magnitude' and 'angle'")
        mag = _pos_float(f["magnitude"], "magnitude", lo=0.0, hi=1e6)
        ang = f["angle"]
        if isinstance(ang, bool):
            raise DiagramSpecError("angle must be numeric")
        try:
            ang = float(ang)
        except Exception:
            raise DiagramSpecError("angle must be numeric")
        if not math.isfinite(ang):
            raise DiagramSpecError("angle must be finite")
        lbl = str(f.get("label") or f"{mag:g} N").strip()[:40]
        cleaned.append({"magnitude": mag, "angle": ang, "label": lbl})
    return {"forces": cleaned}


@register(
    "force_diagram",
    "physics",
    params={
        "forces": "list (1..50) of {magnitude (>0), angle (degrees from +x), label?}",
    },
    example={
        "type": "force_diagram",
        "forces": [{"magnitude": 10, "angle": 0, "label": "F1"}, {"magnitude": 6, "angle": 90, "label": "F2"}],
    },
    requires=("matplotlib",),
    validate=_validate_forces,
)
def force_diagram(p, ctx):
    from matplotlib.figure import Figure

    norm = _validate_forces(p)
    forces = norm["forces"]
    max_mag = max(f["magnitude"] for f in forces)

    fig = Figure(figsize=ctx.figsize, dpi=ctx.dpi)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    ax.plot([-1.15, 1.15], [0, 0], color="#cbd5e1", lw=0.8, ls=":")
    ax.plot([0, 0], [-1.15, 1.15], color="#cbd5e1", lw=0.8, ls=":")
    ax.plot(0, 0, marker="o", markersize=6, color="black")

    xs, ys = [0.0], [0.0]
    for f in forces:
        length = 0.28 + 0.72 * (f["magnitude"] / max_mag)
        rad = math.radians(f["angle"])
        dx, dy = length * math.cos(rad), length * math.sin(rad)
        xs.append(dx)
        ys.append(dy)
        ax.annotate(
            "",
            xy=(dx, dy),
            xytext=(0, 0),
            arrowprops=dict(arrowstyle="-|>", color="black", lw=LINE_WIDTH * 1.15, mutation_scale=13, shrinkA=0, shrinkB=0),
        )
        lx = dx + 0.14 * math.cos(rad)
        ly = dy + 0.14 * math.sin(rad)
        xs.append(lx)
        ys.append(ly)
        ha = "left" if math.cos(rad) > 0.25 else ("right" if math.cos(rad) < -0.25 else "center")
        va = "bottom" if math.sin(rad) > 0.25 else ("top" if math.sin(rad) < -0.25 else "center")
        ax.text(lx, ly, f["label"], fontsize=9, fontweight="bold", ha=ha, va=va, fontfamily=FONT_STACK)

    span = max(1.25, max(max(abs(x) for x in xs), max(abs(y) for y in ys)) * 1.2)
    ax.set_xlim(-span, span)
    ax.set_ylim(-span, span)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(ctx.out_path, dpi=ctx.dpi, bbox_inches="tight", pad_inches=0.05, facecolor="white")


_ALLOWED_CIRCUIT_ELS = {
    "battery",
    "resistor",
    "capacitor",
    "inductor",
    "switch",
    "bulb",
    "ammeter",
    "voltmeter",
}


def _validate_circuit_item(item):
    if not isinstance(item, dict):
        raise DiagramSpecError("each circuit element must be an object with 'el'")
    el = item.get("el")
    if not isinstance(el, str) or el.lower() not in _ALLOWED_CIRCUIT_ELS:
        raise DiagramSpecError(f"unsupported circuit element {el!r}; allowed: {sorted(_ALLOWED_CIRCUIT_ELS)}")
    lbl = str(item.get("label", "") or "")[:40]
    return {"el": el.lower(), "label": lbl}


def _validate_circuit(p):
    layout = p.get("layout")
    if layout == "series":
        els = p.get("elements")
        if not isinstance(els, list) or not (1 <= len(els) <= 50):
            raise DiagramSpecError("series circuit requires 1..50 'elements'")
        return {"layout": "series", "elements": [_validate_circuit_item(e) for e in els]}
    if layout == "parallel":
        branches = p.get("branches")
        if not isinstance(branches, list) or not (2 <= len(branches) <= 10):
            raise DiagramSpecError("parallel circuit requires 2..10 'branches'")
        clean_branches = []
        total = 0
        for br in branches:
            if not isinstance(br, list) or not br:
                raise DiagramSpecError("each parallel branch must be a non-empty list of elements")
            total += len(br)
            if total > 50:
                raise DiagramSpecError("parallel circuit exceeds 50 total elements")
            clean_branches.append([_validate_circuit_item(e) for e in br])
        source = _validate_circuit_item(p["source"]) if p.get("source") else {"el": "battery", "label": ""}
        return {"layout": "parallel", "branches": clean_branches, "source": source}
    raise DiagramSpecError("circuit layout must be 'series' or 'parallel'")


def _make_schemdraw_el(elm, kind: str, direction: str, label: str = ""):
    cls_map = {
        "battery": elm.Battery,
        "resistor": elm.Resistor,
        "capacitor": elm.Capacitor,
        "inductor": elm.Inductor,
        "switch": elm.Switch,
        "bulb": elm.Lamp,
        "ammeter": elm.MeterA,
        "voltmeter": elm.MeterV,
    }
    el_inst = cls_map[kind]()
    if direction == "up":
        el_inst = el_inst.up()
    elif direction == "down":
        el_inst = el_inst.down()
    elif direction == "left":
        el_inst = el_inst.left()
    else:
        el_inst = el_inst.right()
    if label:
        el_inst = el_inst.label(label)
    return el_inst


@register(
    "circuit",
    "physics",
    params={
        "layout": "'series' or 'parallel'",
        "elements": "for series: list of {el, label?} (el in battery, resistor, capacitor, inductor, switch, bulb, ammeter, voltmeter)",
        "branches": "for parallel: list of branches (each branch a list of {el, label?})",
        "source": "optional source element for parallel layout",
    },
    example={
        "type": "circuit",
        "layout": "series",
        "elements": [
            {"el": "battery", "label": "12 V"},
            {"el": "resistor", "label": "R1 = 4 ohm"},
            {"el": "switch"},
            {"el": "bulb"},
        ],
    },
    requires=("schemdraw", "matplotlib"),
    validate=_validate_circuit,
)
def circuit(p, ctx):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import schemdraw
    import schemdraw.elements as elm

    norm = _validate_circuit(p)
    with PYPLOT_LOCK:
        try:
            with schemdraw.Drawing(show=False) as d:
                d.config(fontsize=10, lw=LINE_WIDTH)
                if norm["layout"] == "series":
                    els = norm["elements"]
                    if len(els) == 1:
                        start_el = d.add(_make_schemdraw_el(elm, els[0]["el"], "right", els[0]["label"]))
                        d.add(elm.Line().down(d.unit * 0.8))
                        d.add(elm.Line().left(d.unit))
                        d.add(elm.Line().up().to(start_el.start))
                    else:
                        first = els[0]
                        rest = els[1:]
                        left_el = d.add(_make_schemdraw_el(elm, first["el"], "up", first["label"]))
                        d.add(elm.Line().right(d.unit * 0.35))
                        if len(rest) <= 3:
                            for idx_r, item in enumerate(rest):
                                if idx_r == len(rest) - 1 and len(rest) >= 2:
                                    d.add(_make_schemdraw_el(elm, item["el"], "down", item["label"]))
                                    d.add(elm.Line().left().to(left_el.start))
                                    break
                                d.add(_make_schemdraw_el(elm, item["el"], "right", item["label"]))
                            else:
                                d.add(elm.Line().down().to((d.here[0], left_el.start[1])))
                                d.add(elm.Line().left().to(left_el.start))
                        else:
                            # Split cleanly across top and bottom rails
                            split = (len(rest) + 1) // 2
                            top_els = rest[:split]
                            bot_els = rest[split:]
                            for item in top_els:
                                d.add(_make_schemdraw_el(elm, item["el"], "right", item["label"]))
                            d.add(elm.Line().down().to((d.here[0], left_el.start[1])))
                            for item in bot_els:
                                d.add(_make_schemdraw_el(elm, item["el"], "left", item["label"]))
                            if abs(d.here[0] - left_el.start[0]) > 1e-3:
                                d.add(elm.Line().left().to(left_el.start))
                else:
                    branches = norm["branches"]
                    src = norm["source"]
                    n_br = len(branches)
                    max_br_len = max(len(b) for b in branches)
                    total_h = max(1.6, 1.15 * (n_br - 1))
                    src_el = d.add(_make_schemdraw_el(elm, src["el"], "up", src["label"]))
                    if total_h > d.unit:
                        d.add(elm.Line().up(total_h - d.unit))
                    top_y = d.here[1]
                    bot_y = src_el.start[1]
                    d.add(elm.Line().right(d.unit * 0.6))
                    split_x = d.here[0]
                    end_x = split_x + d.unit * max(1.0, max_br_len)
                    step_y = (top_y - bot_y) / max(1, n_br - 1) if n_br > 1 else 0.0

                    # Vertical busbars
                    d.add(elm.Line().at((split_x, top_y)).to((split_x, bot_y)))
                    d.add(elm.Line().at((end_x, top_y)).to((end_x, bot_y)))
                    d.add(elm.Line().at((end_x, bot_y)).left().to(src_el.start))

                    for i, br in enumerate(branches):
                        by = top_y - i * step_y
                        d.here = (split_x, by)
                        if len(br) == 1:
                            d.add(elm.Line().right(d.unit * (max_br_len - 1) * 0.5))
                            d.add(_make_schemdraw_el(elm, br[0]["el"], "right", br[0]["label"]))
                            d.add(elm.Line().right().to((end_x, by)))
                        else:
                            for item in br:
                                d.add(_make_schemdraw_el(elm, item["el"], "right", item["label"]))
                            if abs(d.here[0] - end_x) > 1e-3:
                                d.add(elm.Line().right().to((end_x, by)))
                d.save(str(ctx.out_path), transparent=False, dpi=ctx.dpi)
        finally:
            plt.close("all")

# Offline 2D Diagrams Reference

This catalog is generated directly from the live `diagrams` registry.
All diagrams render 100% offline at **300 DPI** onto a print-friendly white canvas using Python libraries only.

## Quick Spec Format

Attach a `diagram` dictionary (or JSON string) to any question:

```json
{
  "type": "triangle",
  "sides": [3, 4, 5],
  "size": "medium",
  "align": "center",
  "caption": "Optional figure caption"
}
```

*Reserved keys:* `type` (required), `size` (`small` | `medium` | `large`, default `medium`), `align` (`left` | `center`), `caption` (optional).

## Registered Diagram Types

### Biology

#### `labelled_diagram` (Available)
- **Requires:** `PIL`
- **Parameters:**
  - `base`: asset PNG stem (letters/digits/_/-) in diagrams/assets/biology/
  - `labels`: list (1..50) of {text, point:[fx,fy], text_at:[tx,ty]} with normalized coords 0..1
- **Example:**
```json
{
  "type": "labelled_diagram",
  "base": "plant_cell",
  "labels": [
    {
      "text": "Nucleus",
      "point": [
        0.52,
        0.48
      ],
      "text_at": [
        0.88,
        0.2
      ]
    },
    {
      "text": "Cell Wall",
      "point": [
        0.16,
        0.5
      ],
      "text_at": [
        0.08,
        0.16
      ]
    }
  ]
}
```

### Chemistry

#### `molecule` (Available)
- **Requires:** `rdkit, PIL`
- **Parameters:**
  - `smiles`: valid SMILES string (max 300 chars), e.g. 'CC(=O)O'
  - `kekule`: optional bool (default false) to show explicit double bonds
- **Example:**
```json
{
  "type": "molecule",
  "smiles": "CC(=O)O"
}
```

#### `benzene` (Available)
- **Requires:** `rdkit, PIL`
- **Parameters:**
  - `style`: 'kekule' (alternating double bonds, default) or 'aromatic'
- **Example:**
```json
{
  "type": "benzene"
}
```

#### `carbon_chain` (Available)
- **Requires:** `rdkit, PIL`
- **Parameters:**
  - `carbons`: integer 1..20 (carbon chain length)
  - `kind`: 'alkane' | 'alkene' | 'alkyne'
  - `bond_at`: optional 1-based bond index for double/triple bond
- **Example:**
```json
{
  "type": "carbon_chain",
  "carbons": 4,
  "kind": "alkane"
}
```

### Computer

#### `logic_gate` (Available)
- **Requires:** `schemdraw, matplotlib`
- **Parameters:**
  - `gate`: 'and' | 'or' | 'not' | 'nand' | 'nor' | 'xor' | 'xnor'
  - `inputs`: optional list of input labels, default ['A','B'] (['A'] for 'not')
  - `output`: optional output label, default 'Y'
- **Example:**
```json
{
  "type": "logic_gate",
  "gate": "and",
  "inputs": [
    "A",
    "B"
  ],
  "output": "Y"
}
```

#### `flowchart` (Unavailable (missing executable 'dot' on PATH))
- **Requires:** `graphviz, bin:dot`
- **Parameters:**
  - `nodes`: list (1..50) of {id, kind ('start'|'end'|'process'|'io'|'decision'), text}
  - `edges`: list (<=100) of {from, to, label?}
- **Example:**
```json
{
  "type": "flowchart",
  "nodes": [
    {
      "id": "s",
      "kind": "start",
      "text": "Start"
    },
    {
      "id": "d",
      "kind": "decision",
      "text": "N % 2 == 0?"
    },
    {
      "id": "e",
      "kind": "end",
      "text": "Stop"
    }
  ],
  "edges": [
    {
      "from": "s",
      "to": "d"
    },
    {
      "from": "d",
      "to": "e",
      "label": "Yes"
    }
  ]
}
```

#### `tree` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `root`: nested dict {value, children?: [...]} (max 50 nodes, max depth 15)
- **Example:**
```json
{
  "type": "tree",
  "root": {
    "value": "A",
    "children": [
      {
        "value": "B"
      },
      {
        "value": "C"
      }
    ]
  }
}
```

### Maths

#### `triangle` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `sides`: [a, b, c] positive numbers (a opposite A, b opposite B, c opposite C)
  - `labels`: optional vertex labels, default ['A','B','C']
  - `show_sides`: print side lengths, default true
- **Example:**
```json
{
  "type": "triangle",
  "sides": [
    3,
    4,
    5
  ]
}
```

#### `circle` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `radius`: positive number (<=1000)
  - `show`: optional list from ['center','radius','diameter','chord','tangent']
- **Example:**
```json
{
  "type": "circle",
  "radius": 5,
  "show": [
    "center",
    "radius",
    "diameter"
  ]
}
```

#### `coordinate_plane` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `x_range`: [xmin, xmax]
  - `y_range`: [ymin, ymax]
  - `points`: optional list (<=50) of {x, y, label?}
  - `segments`: optional list (<=50) of {from:[x,y], to:[x,y]}
  - `polygon`: optional list (<=50) of [x, y] vertices
  - `grid`: optional bool, default true
- **Example:**
```json
{
  "type": "coordinate_plane",
  "x_range": [
    -5,
    5
  ],
  "y_range": [
    -5,
    5
  ],
  "points": [
    {
      "x": 2,
      "y": 3,
      "label": "A(2,3)"
    }
  ],
  "segments": [
    {
      "from": [
        0,
        0
      ],
      "to": [
        2,
        3
      ]
    }
  ],
  "polygon": [
    [
      0,
      0
    ],
    [
      4,
      0
    ],
    [
      2,
      3
    ]
  ],
  "grid": true
}
```

#### `function_graph` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `exprs`: list (1..10) of math strings in x (sin, cos, tan, sqrt, log, exp, abs, pi, e)
  - `x_range`: [xmin, xmax], default [-5, 5]
  - `y_range`: optional [ymin, ymax]
  - `grid`: optional bool, default true
- **Example:**
```json
{
  "type": "function_graph",
  "exprs": [
    "x**2 - 4"
  ],
  "x_range": [
    -5,
    5
  ]
}
```

### Physics

#### `lens_ray` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `lens`: 'convex' or 'concave'
  - `object_distance`: positive distance from optical center in cm
  - `focal_length`: positive focal length magnitude in cm
  - `object_height`: optional object height in cm
- **Example:**
```json
{
  "type": "lens_ray",
  "lens": "convex",
  "object_distance": 30,
  "focal_length": 10,
  "object_height": 3
}
```

#### `mirror_ray` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `mirror`: 'concave' or 'convex'
  - `object_distance`: positive distance from pole in cm
  - `focal_length`: positive focal length magnitude in cm
  - `object_height`: optional object height in cm
- **Example:**
```json
{
  "type": "mirror_ray",
  "mirror": "concave",
  "object_distance": 30,
  "focal_length": 10,
  "object_height": 3
}
```

#### `force_diagram` (Available)
- **Requires:** `matplotlib`
- **Parameters:**
  - `forces`: list (1..50) of {magnitude (>0), angle (degrees from +x), label?}
- **Example:**
```json
{
  "type": "force_diagram",
  "forces": [
    {
      "magnitude": 10,
      "angle": 0,
      "label": "F1"
    },
    {
      "magnitude": 6,
      "angle": 90,
      "label": "F2"
    }
  ]
}
```

#### `circuit` (Available)
- **Requires:** `schemdraw, matplotlib`
- **Parameters:**
  - `layout`: 'series' or 'parallel'
  - `elements`: for series: list of {el, label?} (el in battery, resistor, capacitor, inductor, switch, bulb, ammeter, voltmeter)
  - `branches`: for parallel: list of branches (each branch a list of {el, label?})
  - `source`: optional source element for parallel layout
- **Example:**
```json
{
  "type": "circuit",
  "layout": "series",
  "elements": [
    {
      "el": "battery",
      "label": "12 V"
    },
    {
      "el": "resistor",
      "label": "R1 = 4 ohm"
    },
    {
      "el": "switch"
    },
    {
      "el": "bulb"
    }
  ]
}
```

## How to Add a New Type in 4 Steps

1. **Write a renderer function** in `diagrams/renderers/<subject>.py` decorated with `@register(name, subject, params, example, requires=..., version=1)` that validates inputs (raising `DiagramSpecError` on invalid input) and writes a 300 DPI white-background PNG to `ctx.out_path` (using matplotlib's `Figure` API or holding `PYPLOT_LOCK` if pyplot-based).
2. **Ensure the renderer module is imported** in `diagrams/renderers/__init__.py` so the decorator runs on package import.
3. **Provide a valid `example` dict** in `@register(...)` matching the parameters.
4. **Run the gallery and tests** to verify offline rendering, DPI, caching, and Word insertion:
```bash
python -m diagrams.gallery
pytest -v tests/test_diagrams.py
```

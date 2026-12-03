"""Chemistry offline diagram renderers powered by RDKit."""

import io
from ..errors import DiagramSpecError
from ..registry import register


def _validate_smiles_str(smiles):
    if not isinstance(smiles, str) or not smiles.strip() or len(smiles) > 300:
        raise DiagramSpecError("smiles must be a non-empty string up to 300 characters")
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None:
        raise DiagramSpecError(f"invalid SMILES: {smiles!r}")
    return smiles.strip(), mol


def _draw_smiles(smiles, ctx, kekulize=False, add_hs_if_single=False):
    from rdkit import Chem
    from rdkit.Chem import rdDepictor
    from rdkit.Chem.Draw import rdMolDraw2D
    from PIL import Image

    clean_smiles, mol = _validate_smiles_str(smiles)
    if add_hs_if_single and mol.GetNumAtoms() == 1:
        mol = Chem.AddHs(mol)
    if kekulize:
        Chem.Kekulize(mol, clearAromaticFlags=True)
    rdDepictor.Compute2DCoords(mol)

    w_px = int(round(ctx.figsize[0] * ctx.dpi))
    h_px = int(round(ctx.figsize[1] * ctx.dpi))
    drawer = rdMolDraw2D.MolDraw2DCairo(w_px, h_px)
    opts = drawer.drawOptions()
    opts.useBWAtomPalette()
    opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
    opts.clearBackground = True
    opts.bondLineWidth = max(2, int(ctx.dpi / 75))
    drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    png_bytes = drawer.GetDrawingText()

    # Preserve exact pixel dimensions while recording 300x300 DPI metadata cleanly
    with Image.open(io.BytesIO(png_bytes)) as im:
        rgb = im.convert("RGB")
        rgb.save(ctx.out_path, format="PNG", dpi=(ctx.dpi, ctx.dpi))


def _validate_molecule(p):
    smiles = p.get("smiles")
    clean_smiles, _ = _validate_smiles_str(smiles)
    kekule = bool(p.get("kekule", False))
    return {"smiles": clean_smiles, "kekule": kekule}


@register(
    "molecule",
    "chemistry",
    params={
        "smiles": "valid SMILES string (max 300 chars), e.g. 'CC(=O)O'",
        "kekule": "optional bool (default false) to show explicit double bonds",
    },
    example={"type": "molecule", "smiles": "CC(=O)O"},
    requires=("rdkit", "PIL"),
    validate=_validate_molecule,
)
def molecule(p, ctx):
    _draw_smiles(p["smiles"], ctx, kekulize=bool(p.get("kekule", False)), add_hs_if_single=True)


def _validate_benzene(p):
    style = p.get("style", "kekule")
    if style not in ("kekule", "aromatic"):
        raise DiagramSpecError("style must be 'kekule' or 'aromatic'")
    return {"style": style}


@register(
    "benzene",
    "chemistry",
    params={"style": "'kekule' (alternating double bonds, default) or 'aromatic'"},
    example={"type": "benzene"},
    requires=("rdkit", "PIL"),
    validate=_validate_benzene,
)
def benzene(p, ctx):
    _draw_smiles("c1ccccc1", ctx, kekulize=(p.get("style", "kekule") == "kekule"))


def _validate_carbon_chain(p):
    raw_c = p.get("carbons")
    if isinstance(raw_c, bool) or not isinstance(raw_c, int):
        try:
            if isinstance(raw_c, bool):
                raise ValueError
            raw_c = int(raw_c)
        except Exception:
            raise DiagramSpecError("carbons must be an integer between 1 and 20")
    if raw_c < 1 or raw_c > 20:
        raise DiagramSpecError("carbons must be between 1 and 20")
    kind = p.get("kind", "alkane")
    if kind not in ("alkane", "alkene", "alkyne"):
        raise DiagramSpecError("kind must be 'alkane', 'alkene', or 'alkyne'")
    if kind in ("alkene", "alkyne") and raw_c < 2:
        raise DiagramSpecError(f"{kind} requires at least 2 carbons")
    bond_at = p.get("bond_at", 1)
    if raw_c >= 2:
        if isinstance(bond_at, bool):
            raise DiagramSpecError("bond_at must be an integer")
        try:
            bond_at = int(bond_at)
        except Exception:
            raise DiagramSpecError("bond_at must be an integer")
        if bond_at < 1 or bond_at > raw_c - 1:
            raise DiagramSpecError(f"bond_at must be between 1 and {raw_c - 1}")
    return {"carbons": raw_c, "kind": kind, "bond_at": bond_at}


def _chain_to_smiles(carbons: int, kind: str, bond_at: int) -> str:
    if carbons == 1:
        return "C"
    bond_sym = "" if kind == "alkane" else ("=" if kind == "alkene" else "#")
    parts = ["C"]
    for idx in range(1, carbons):
        if bond_sym and idx == bond_at:
            parts.append(bond_sym + "C")
        else:
            parts.append("C")
    return "".join(parts)


@register(
    "carbon_chain",
    "chemistry",
    params={
        "carbons": "integer 1..20 (carbon chain length)",
        "kind": "'alkane' | 'alkene' | 'alkyne'",
        "bond_at": "optional 1-based bond index for double/triple bond",
    },
    example={"type": "carbon_chain", "carbons": 4, "kind": "alkane"},
    requires=("rdkit", "PIL"),
    validate=_validate_carbon_chain,
)
def carbon_chain(p, ctx):
    norm = _validate_carbon_chain(p)
    smiles = _chain_to_smiles(norm["carbons"], norm["kind"], norm["bond_at"])
    _draw_smiles(smiles, ctx, kekulize=False, add_hs_if_single=True)

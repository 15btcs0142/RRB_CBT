import os
import json
import base64
import logging
import re
import threading
import hashlib
import shutil
import urllib.parse
import requests
try:
    import schemdraw
    import schemdraw.elements as elm
    SCHEMDRAW_AVAILABLE = True
except ImportError:
    SCHEMDRAW_AVAILABLE = False
    schemdraw = None
    elm = None

try:
    import docx
    from docx.shared import Inches, Pt, RGBColor, Mm
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
    from docx.enum.table import WD_TABLE_ALIGNMENT
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False
    docx = None

try:
    from rdkit import Chem
    from rdkit.Chem import Draw
    from rdkit.Chem import rdDepictor
    RDKIT_AVAILABLE = True
except ImportError:
    RDKIT_AVAILABLE = False
    Chem = None
    Draw = None
    rdDepictor = None

logger = logging.getLogger(__name__)
_index_lock = threading.Lock()
_cache_lock = threading.Lock()

# ── NCERT COMMON CHEMISTRY COMPOUNDS LOOKUP DICTIONARY ────────────────────────
NCERT_COMPOUND_SMILES = {
    # Alkanes, Alkenes, Alkynes, Cycloalkanes
    "methane": "C",
    "ethane": "CC",
    "propane": "CCC",
    "butane": "CCCC",
    "n-butane": "CCCC",
    "isobutane": "CC(C)C",
    "2-methylpropane": "CC(C)C",
    "pentane": "CCCCC",
    "n-pentane": "CCCCC",
    "isopentane": "CC(C)CC",
    "neopentane": "CC(C)(C)C",
    "hexane": "CCCCCC",
    "ethene": "C=C",
    "ethylene": "C=C",
    "propene": "CC=C",
    "propylene": "CC=C",
    "but-1-ene": "CCC=C",
    "1-butene": "CCC=C",
    "but-2-ene": "CC=CC",
    "2-butene": "CC=CC",
    "ethyne": "C#C",
    "acetylene": "C#C",
    "propyne": "CC#C",
    "but-1-yne": "CCC#C",
    "but-2-yne": "CC#CC",
    "cyclohexane": "C1CCCCC1",
    "cyclopentane": "C1CCCC1",
    "benzene": "c1ccccc1",
    "toluene": "Cc1ccccc1",
    "methylbenzene": "Cc1ccccc1",
    "naphthalene": "c1ccc2ccccc2c1",
    "anthracene": "c1ccc2cc3ccccc3cc2c1",
    "styrene": "C=Cc1ccccc1",
    "ethylbenzene": "CCc1ccccc1",
    "o-xylene": "Cc1ccccc1C",
    "m-xylene": "Cc1cccc(C)c1",
    "p-xylene": "Cc1ccc(C)cc1",

    # Alcohols, Phenols, Ethers
    "methanol": "CO",
    "methyl alcohol": "CO",
    "ethanol": "CCO",
    "ethyl alcohol": "CCO",
    "propan-1-ol": "CCCO",
    "1-propanol": "CCCO",
    "propan-2-ol": "CC(C)O",
    "2-propanol": "CC(C)O",
    "isopropyl alcohol": "CC(C)O",
    "isopropanol": "CC(C)O",
    "butan-1-ol": "CCCCO",
    "1-butanol": "CCCCO",
    "butan-2-ol": "CCC(C)O",
    "2-butanol": "CCC(C)O",
    "2-methylpropan-1-ol": "CC(C)CO",
    "isobutyl alcohol": "CC(C)CO",
    "2-methylpropan-2-ol": "CC(C)(C)O",
    "tert-butyl alcohol": "CC(C)(C)O",
    "ethylene glycol": "OCCO",
    "ethane-1,2-diol": "OCCO",
    "glycerol": "OCC(O)CO",
    "glycerine": "OCC(O)CO",
    "propane-1,2,3-triol": "OCC(O)CO",
    "phenol": "Oc1ccccc1",
    "carbolic acid": "Oc1ccccc1",
    "o-cresol": "Cc1ccccc1O",
    "2-methylphenol": "Cc1ccccc1O",
    "m-cresol": "Cc1cccc(O)c1",
    "3-methylphenol": "Cc1cccc(O)c1",
    "p-cresol": "Cc1ccc(O)cc1",
    "4-methylphenol": "Cc1ccc(O)cc1",
    "catechol": "Oc1ccccc1O",
    "resorcinol": "Oc1cccc(O)c1",
    "hydroquinone": "Oc1ccc(O)cc1",
    "quinol": "Oc1ccc(O)cc1",
    "picric acid": "Oc1c([N+](=O)[O-])cc([N+](=O)[O-])cc1[N+](=O)[O-]",
    "2,4,6-trinitrophenol": "Oc1c([N+](=O)[O-])cc([N+](=O)[O-])cc1[N+](=O)[O-]",
    "dimethyl ether": "COC",
    "methoxymethane": "COC",
    "diethyl ether": "CCOCC",
    "ethoxyethane": "CCOCC",
    "anisole": "COc1ccccc1",
    "methoxybenzene": "COc1ccccc1",
    "phenetole": "CCOc1ccccc1",
    "ethoxybenzene": "CCOc1ccccc1",

    # Aldehydes & Ketones
    "formaldehyde": "C=O",
    "methanal": "C=O",
    "acetaldehyde": "CC=O",
    "ethanal": "CC=O",
    "propionaldehyde": "CCC=O",
    "propanal": "CCC=O",
    "butyraldehyde": "CCCC=O",
    "butanal": "CCCC=O",
    "benzaldehyde": "O=Cc1ccccc1",
    "cinnamaldehyde": "O=C/C=C/c1ccccc1",
    "salicylaldehyde": "O=Cc1ccccc1O",
    "2-hydroxybenzaldehyde": "O=Cc1ccccc1O",
    "vanillin": "O=Cc1ccc(O)c(OC)c1",
    "acetone": "CC(=O)C",
    "propanone": "CC(=O)C",
    "butan-2-one": "CCC(=O)C",
    "butanone": "CCC(=O)C",
    "ethyl methyl ketone": "CCC(=O)C",
    "pentan-2-one": "CCCC(=O)C",
    "pentan-3-one": "CCC(=O)CC",
    "acetophenone": "CC(=O)c1ccccc1",
    "benzophenone": "O=C(c1ccccc1)c2ccccc2",
    "cyclohexanone": "O=C1CCCCC1",

    # Carboxylic Acids, Esters, Anhydrides & Acyl Halides
    "formic acid": "C(=O)O",
    "methanoic acid": "C(=O)O",
    "acetic acid": "CC(=O)O",
    "ethanoic acid": "CC(=O)O",
    "propanoic acid": "CCC(=O)O",
    "propionic acid": "CCC(=O)O",
    "butanoic acid": "CCCC(=O)O",
    "butyric acid": "CCCC(=O)O",
    "benzoic acid": "O=C(O)c1ccccc1",
    "oxalic acid": "O=C(O)C(=O)O",
    "ethanedioic acid": "O=C(O)C(=O)O",
    "malonic acid": "O=C(O)CC(=O)O",
    "succinic acid": "O=C(O)CCC(=O)O",
    "phthalic acid": "O=C(O)c1ccccc1C(=O)O",
    "terephthalic acid": "O=C(O)c1ccc(cc1)C(=O)O",
    "lactic acid": "CC(O)C(=O)O",
    "2-hydroxypropanoic acid": "CC(O)C(=O)O",
    "salicylic acid": "O=C(O)c1ccccc1O",
    "2-hydroxybenzoic acid": "O=C(O)c1ccccc1O",
    "acetylsalicylic acid": "CC(=O)Oc1ccccc1C(=O)O",
    "aspirin": "CC(=O)Oc1ccccc1C(=O)O",
    "methyl formate": "COC=O",
    "methyl methanoate": "COC=O",
    "ethyl formate": "CCOC=O",
    "ethyl methanoate": "CCOC=O",
    "methyl acetate": "COC(=O)C",
    "methyl ethanoate": "COC(=O)C",
    "ethyl acetate": "CCOC(=O)C",
    "ethyl ethanoate": "CCOC(=O)C",
    "phenyl acetate": "CC(=O)Oc1ccccc1",
    "acetic anhydride": "CC(=O)OC(=O)C",
    "ethanoic anhydride": "CC(=O)OC(=O)C",
    "phthalic anhydride": "O=C1OC(=O)c2ccccc12",
    "acetyl chloride": "CC(=O)Cl",
    "ethanoyl chloride": "CC(=O)Cl",
    "benzoyl chloride": "O=C(Cl)c1ccccc1",

    # Nitrogen Compounds (Amines, Amides, Cyanides, Nitro)
    "methylamine": "CN",
    "methanamine": "CN",
    "dimethylamine": "CNC",
    "trimethylamine": "CN(C)C",
    "ethylamine": "CCN",
    "ethanamine": "CCN",
    "diethylamine": "CCNCC",
    "triethylamine": "CCN(CC)CC",
    "aniline": "Nc1ccccc1",
    "benzenamine": "Nc1ccccc1",
    "n-methylaniline": "CNc1ccccc1",
    "n,n-dimethylaniline": "CN(C)c1ccccc1",
    "formamide": "NC=O",
    "methanamide": "NC=O",
    "acetamide": "CC(N)=O",
    "ethanamide": "CC(N)=O",
    "benzamide": "NC(=O)c1ccccc1",
    "acetanilide": "CC(=O)Nc1ccccc1",
    "urea": "NC(N)=O",
    "carbamide": "NC(N)=O",
    "hydrogen cyanide": "C#N",
    "acetonitrile": "CC#N",
    "methyl cyanide": "CC#N",
    "benzonitrile": "N#Cc1ccccc1",
    "phenyl cyanide": "N#Cc1ccccc1",
    "nitromethane": "C[N+](=O)[O-]",
    "nitroethane": "CC[N+](=O)[O-]",
    "nitrobenzene": "[O-][N+](=O)c1ccccc1",
    "diazomethane": "C=[N+]=[N-]",
    "benzene diazonium chloride": "[Cl-].[N+]#Nc1ccccc1",

    # Biomolecules & Pharmaceuticals
    "glucose": "OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O",
    "d-glucose": "OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O",
    "fructose": "OCC1(O)OC(CO)[C@@H](O)[C@@H]1O",
    "d-fructose": "OCC1(O)OC(CO)[C@@H](O)[C@@H]1O",
    "sucrose": "OC[C@H]1O[C@@](CO)(O[C@H]2O[C@H](CO)[C@@H](O)[C@H](O)[C@H]2O)[C@@H](O)[C@@H]1O",
    "maltose": "OC[C@H]1O[C@H](O[C@H]2[C@H](O)[C@@H](O)C(O)O[C@@H]2CO)[C@H](O)[C@@H](O)[C@@H]1O",
    "glycine": "NCC(=O)O",
    "alanine": "CC(N)C(=O)O",
    "valine": "CC(C)C(N)C(=O)O",
    "paracetamol": "CC(=O)Nc1ccc(O)cc1",
    "acetaminophen": "CC(=O)Nc1ccc(O)cc1",
    "ibuprofen": "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
    "chloroquine": "CCN(CC)CCCC(C)Nc1ccnc2cc(Cl)ccc12",

    # Haloalkanes & Haloarenes
    "chloromethane": "CCl",
    "methyl chloride": "CCl",
    "bromomethane": "CBr",
    "methyl bromide": "CBr",
    "iodomethane": "CI",
    "methyl iodide": "CI",
    "chloroethane": "CCCl",
    "ethyl chloride": "CCCl",
    "bromoethane": "CCBr",
    "ethyl bromide": "CCBr",
    "iodoethane": "CCI",
    "ethyl iodide": "CCI",
    "dichloromethane": "ClCCl",
    "methylene chloride": "ClCCl",
    "chloroform": "ClC(Cl)Cl",
    "trichloromethane": "ClC(Cl)Cl",
    "bromoform": "BrC(Br)Br",
    "iodoform": "IC(I)I",
    "carbon tetrachloride": "ClC(Cl)(Cl)Cl",
    "tetrachloromethane": "ClC(Cl)(Cl)Cl",
    "chlorobenzene": "Clc1ccccc1",
    "bromobenzene": "Brc1ccccc1",
    "iodobenzene": "Ic1ccccc1",
    "benzyl chloride": "ClCc1ccccc1",
    "freon-12": "FC(F)(Cl)Cl",
    "dichlorodifluoromethane": "FC(F)(Cl)Cl",
    "ddt": "Clc1ccc(cc1)C(c2ccc(Cl)cc2)C(Cl)(Cl)Cl"
}


# ── LOCAL CACHE UTILITIES ─────────────────────────────────────────────────────
def _get_cache_dir():
    """Return absolute path to local cache directory for images."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    cache_dir = os.path.join(script_dir, 'static', 'cache', 'images')
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def _get_cached_image(cache_key, prefix='img', ext='png'):
    """
    Check if a cached image exists for the given key string (hashed).
    Returns absolute file path if file exists and has content, else None.
    """
    if not cache_key:
        return None
    try:
        cache_dir = _get_cache_dir()
        norm_key = str(cache_key).strip().lower()
        key_hash = hashlib.md5(norm_key.encode('utf-8')).hexdigest()
        cache_filename = f"{prefix}_{key_hash}.{ext}"
        cache_path = os.path.join(cache_dir, cache_filename)
        if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
            return cache_path
    except Exception as e:
        logger.debug(f"Cache check error for key '{cache_key}': {e}")
    return None


def _save_to_cache(cache_key, source_path_or_bytes, prefix='img', ext='png'):
    """
    Save file content or copy file to the local cache directory using key hash.
    Returns absolute cached path or None on error.
    """
    if not cache_key or not source_path_or_bytes:
        return None
    try:
        cache_dir = _get_cache_dir()
        norm_key = str(cache_key).strip().lower()
        key_hash = hashlib.md5(norm_key.encode('utf-8')).hexdigest()
        cache_filename = f"{prefix}_{key_hash}.{ext}"
        cache_path = os.path.join(cache_dir, cache_filename)

        with _cache_lock:
            if isinstance(source_path_or_bytes, (bytes, bytearray)):
                with open(cache_path, 'wb') as f:
                    f.write(source_path_or_bytes)
            elif isinstance(source_path_or_bytes, str) and os.path.exists(source_path_or_bytes):
                if os.path.abspath(source_path_or_bytes) != os.path.abspath(cache_path):
                    shutil.copyfile(source_path_or_bytes, cache_path)
            return cache_path
    except Exception as e:
        logger.warning(f"Error saving to cache for '{cache_key}': {e}")
        return None


# ── LICENSE VALIDATOR HELPER ──────────────────────────────────────────────────
def _is_allowed_wikimedia_license(extmetadata):
    """
    Validate if image license from Wikimedia Commons is CC-BY, CC-BY-SA, CC0, or Public Domain.
    Returns True if allowed, False otherwise.
    """
    if not isinstance(extmetadata, dict):
        return False

    lic_short = str(extmetadata.get('LicenseShortName', {}).get('value', '')).strip().lower()
    lic = str(extmetadata.get('License', {}).get('value', '')).strip().lower()
    usage = str(extmetadata.get('UsageTerms', {}).get('value', '')).strip().lower()
    combined = f"{lic_short} {lic} {usage}"

    # Explicitly reject non-free or restricted terms
    restricted_terms = ['all rights reserved', 'fair use', 'non-free', 'copyrighted free use with restriction']
    if any(t in combined for t in restricted_terms):
        return False

    # Allowed licenses: CC-BY, CC-BY-SA, Public Domain, CC0
    allowed_terms = [
        'cc by', 'cc-by', 'cc_by',
        'cc by-sa', 'cc-by-sa', 'cc_by_sa',
        'public domain', 'pd', 'pd-self', 'pd-user', 'pd-author', 'pd-old',
        'cc0', 'cc-0', 'cc zero', 'no rights reserved'
    ]
    return any(term in combined for term in allowed_terms)


# ── SCHEMATIC CIRCUITS ────────────────────────────────────────────────────────
def _format_unit(val, default_unit):
    """Format numeric values with appropriate unit suffix if not already present."""
    if val is None:
        return ""
    val_str = str(val).strip()
    if not val_str:
        return ""
    known_units = ['v', 'volt', 'volts', 'ω', 'ohm', 'ohms', 'kω', 'kohm', 'mω', 'a', 'ma', 'cm', 'm', 'mm']
    lower_val = val_str.lower()
    if any(u in lower_val for u in known_units):
        return val_str
    return f"{val_str} {default_unit}"


def generate_circuit(circuit_type, params=None, output_path="circuit.png"):
    """
    Generate circuit diagram using schemdraw and save as PNG.
    
    Supported circuit_type:
      - 'series_resistors'
      - 'parallel_resistors'
      - 'potentiometer'
      - 'wheatstone_bridge'
      
    params: dict with voltage, resistor values, etc.
    output_path: file path to save the generated PNG.
    """
    if params is None:
        params = {}

    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    c_type = str(circuit_type or '').strip().lower().replace('-', '_').replace(' ', '_')

    # 1. SERIES RESISTORS
    if c_type == 'series_resistors':
        v = _format_unit(params.get('voltage', params.get('v', '12V')), 'V') or '12V'
        resistors = params.get('resistors') or [
            params.get('r1', '10Ω'),
            params.get('r2', '20Ω'),
            params.get('r3', params.get('r3_val', ''))
        ]
        res_list = [_format_unit(r, 'Ω') for r in resistors if str(r).strip()]
        if not res_list:
            res_list = ['10 Ω', '20 Ω']

        with schemdraw.Drawing(file=output_path, show=False) as d:
            d.config(fontsize=11)
            batt = d.add(elm.Battery().up().label(v))
            d.add(elm.Line().right(d.unit * 0.5))
            for i, r_val in enumerate(res_list):
                lbl = f"R{i+1} = {r_val}" if not str(r_val).startswith('R') else r_val
                d.add(elm.Resistor().right().label(lbl, loc='top'))
            d.add(elm.Line().down(d.unit))
            d.add(elm.Line().left().to(batt.start))

    # 2. PARALLEL RESISTORS
    elif c_type == 'parallel_resistors':
        v = _format_unit(params.get('voltage', params.get('v', '12V')), 'V') or '12V'
        resistors = params.get('resistors') or [
            params.get('r1', '10Ω'),
            params.get('r2', '20Ω'),
            params.get('r3', params.get('r3_val', ''))
        ]
        res_list = [_format_unit(r, 'Ω') for r in resistors if str(r).strip()]
        if not res_list:
            res_list = ['10 Ω', '20 Ω']

        with schemdraw.Drawing(file=output_path, show=False) as d:
            d.config(fontsize=11)
            batt = d.add(elm.Battery().up().label(v))
            d.add(elm.Line().right(d.unit * 0.8))
            
            top_start = d.here
            
            # Top Branch
            lbl1 = f"R1 = {res_list[0]}" if not str(res_list[0]).startswith('R') else res_list[0]
            d.add(elm.Line().up(d.unit * 0.6))
            d.add(elm.Resistor().right().label(lbl1, loc='top'))
            d.add(elm.Line().down(d.unit * 0.6))
            top_end = d.here

            # Bottom Branch
            d.add(elm.Line().at(top_start).down(d.unit * 0.6))
            lbl2 = f"R2 = {res_list[1]}" if len(res_list) > 1 and not str(res_list[1]).startswith('R') else (res_list[1] if len(res_list) > 1 else '20 Ω')
            d.add(elm.Resistor().right().label(lbl2, loc='bottom'))
            d.add(elm.Line().up(d.unit * 0.6))

            # Middle Branch (if 3 or more resistors)
            if len(res_list) >= 3:
                lbl3 = f"R3 = {res_list[2]}" if not str(res_list[2]).startswith('R') else res_list[2]
                d.add(elm.Resistor().at(top_start).right().label(lbl3, loc='top'))

            d.add(elm.Line().at(top_end).right(d.unit * 0.5))
            d.add(elm.Line().down(d.unit))
            d.add(elm.Line().left().to(batt.start))

    # 3. POTENTIOMETER
    elif c_type == 'potentiometer':
        v_main = _format_unit(params.get('voltage', params.get('v_driver', '6V')), 'V') or '6V'
        v_cell = _format_unit(params.get('v_cell', params.get('cell_voltage', '1.5V')), 'V') or '1.5V'
        r_wire = _format_unit(params.get('r_wire', params.get('wire_resistance', '10Ω')), 'Ω') or '10Ω'
        length = _format_unit(params.get('length', params.get('wire_length', '100 cm')), 'cm') or '100 cm'

        with schemdraw.Drawing(file=output_path, show=False) as d:
            d.config(fontsize=11)
            # Primary / Driver circuit
            d.add(elm.Battery().up().label(f"Driver ({v_main})"))
            d.add(elm.Switch().right().label('K1'))
            d.add(elm.RBox().right().label('Rheostat (Rh)'))
            d.add(elm.Line().down(d.unit * 0.8))
            
            # Potentiometer wire AB
            wire_start = d.here
            d.add(elm.Dot().label('A', loc='left'))
            d.add(elm.Line().left(d.unit * 2.5).label(f"Wire AB ({length}, {r_wire})", loc='top'))
            d.add(elm.Dot().label('B', loc='right'))
            d.add(elm.Line().up(d.unit * 0.8))

            # Secondary circuit with Test Cell & Galvanometer
            d.add(elm.Line().at(wire_start).down(d.unit * 0.9))
            d.add(elm.Battery().left().label(f"Cell ({v_cell})", loc='bottom'))
            d.add(elm.MeterV().left().label('G', loc='bottom'))
            d.add(elm.Line().left(d.unit * 0.4))
            d.add(elm.Arrow().up(d.unit * 0.9).label('Jockey (J)', loc='left'))

    # 4. WHEATSTONE BRIDGE
    elif c_type == 'wheatstone_bridge':
        v = _format_unit(params.get('voltage', params.get('v', '10V')), 'V') or '10V'
        p_val = _format_unit(params.get('p', params.get('r1', '10Ω')), 'Ω') or '10Ω'
        q_val = _format_unit(params.get('q', params.get('r2', '20Ω')), 'Ω') or '20Ω'
        r_val = _format_unit(params.get('r', params.get('r3', '15Ω')), 'Ω') or '15Ω'
        s_val = _format_unit(params.get('s', params.get('r4', '30Ω')), 'Ω') or '30Ω'

        with schemdraw.Drawing(file=output_path, show=False) as d:
            d.config(fontsize=11)
            # Power supply loop at bottom
            batt = d.add(elm.Battery().right(d.unit * 2).label(v))
            d.add(elm.Switch().right().label('Key K'))
            d.add(elm.Line().up(d.unit * 1.5))
            node_c = d.here
            d.add(elm.Dot().label('C', loc='right'))

            # Node A on the left
            d.add(elm.Line().at(batt.start).left(d.unit * 0.5))
            d.add(elm.Line().up(d.unit * 1.5))
            node_a = d.here
            d.add(elm.Dot().label('A', loc='left'))

            # Coordinate offsets for diamond
            top_offset = (node_a[0] + (node_c[0] - node_a[0]) / 2, node_a[1] + d.unit * 1.2)
            bot_offset = (node_a[0] + (node_c[0] - node_a[0]) / 2, node_a[1] - d.unit * 1.2)

            # A -> B (P / R1)
            d.add(elm.Resistor().at(node_a).to(top_offset).label(f"P = {p_val}", loc='top'))
            d.add(elm.Dot().label('B', loc='top'))

            # B -> C (Q / R2)
            d.add(elm.Resistor().at(top_offset).to(node_c).label(f"Q = {q_val}", loc='top'))

            # A -> D (R / R3)
            d.add(elm.Resistor().at(node_a).to(bot_offset).label(f"R = {r_val}", loc='bottom'))
            d.add(elm.Dot().label('D', loc='bottom'))

            # D -> C (S / R4)
            d.add(elm.Resistor().at(bot_offset).to(node_c).label(f"S = {s_val}", loc='bottom'))

            # Galvanometer between B and D
            d.add(elm.MeterV().at(top_offset).to(bot_offset).label('G', loc='right'))

    else:
        raise ValueError(f"Unsupported circuit_type: '{circuit_type}'. Supported types: 'series_resistors', 'parallel_resistors', 'potentiometer', 'wheatstone_bridge'.")

    return output_path


# ── IMAGE BANK INDEX LOOKUP & SAVE ────────────────────────────────────────────
def find_from_bank(keywords, index_path="image_bank_index.json"):
    """
    Search for a pre-tagged NCERT diagram from the JSON index file matching given keywords.
    
    Index format: [{"file": "path.png", "keywords": [...], "topic": "..."}]
    Returns: file path if matched and valid, otherwise None.
    """
    if not keywords:
        return None

    target_index = index_path
    if not os.path.isabs(target_index) and not os.path.exists(target_index):
        script_dir = os.path.dirname(os.path.abspath(__file__))
        alt_path = os.path.join(script_dir, index_path)
        if os.path.exists(alt_path):
            target_index = alt_path

    if not os.path.exists(target_index):
        logger.warning(f"Image bank index not found at: {target_index}")
        return None

    try:
        with open(target_index, 'r', encoding='utf-8') as f:
            index_data = json.load(f)
    except Exception as e:
        logger.error(f"Error reading image bank index: {e}")
        index_data = []

    if not isinstance(index_data, list):
        index_data = []

    # Also check question_bank_items database table for previously generated diagrams
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        db_path = os.path.join(script_dir, 'database.db')
        if os.path.exists(db_path):
            import sqlite3
            _conn = sqlite3.connect(db_path, timeout=5.0)
            _c = _conn.cursor()
            for kw in (keywords if isinstance(keywords, list) else [keywords]):
                kw_clean = str(kw).strip().lower()
                if len(kw_clean) < 3:
                    continue
                _c.execute("""
                    SELECT image_path, chapter FROM question_bank_items 
                    WHERE image_path IS NOT NULL AND TRIM(image_path) != ''
                    AND (LOWER(raw_question_text) LIKE ? OR LOWER(chapter) LIKE ? OR LOWER(topic) LIKE ?)
                    LIMIT 1
                """, (f'%{kw_clean}%', f'%{kw_clean}%', f'%{kw_clean}%'))
                row = _c.fetchone()
                if row and row[0]:
                    cand = row[0]
                    abs_cand = cand if os.path.isabs(cand) else os.path.join(script_dir, cand)
                    if os.path.exists(abs_cand) and os.path.getsize(abs_cand) > 0:
                        _conn.close()
                        return abs_cand
            _conn.close()
    except Exception as ex_db:
        logger.debug(f"Could not search question_bank_items for diagrams: {ex_db}")

    # Also automatically include diagrams from NCERT Exemplar Bank if available
    script_dir = os.path.dirname(os.path.abspath(__file__))
    exemplar_index_file = os.path.join(script_dir, 'exemplar_bank_index.json')
    if os.path.exists(exemplar_index_file):
        try:
            with open(exemplar_index_file, 'r', encoding='utf-8') as ef:
                ex_data = json.load(ef)
                if isinstance(ex_data, list):
                    for ch_entry in ex_data:
                        ch_kws = [w.strip().lower() for w in f"{ch_entry.get('subject', '')} {ch_entry.get('chapter', '')}".replace('_', ' ').split() if w.strip()]
                        for img_item in ch_entry.get('images', []):
                            img_f = img_item.get('file')
                            if img_f:
                                index_data.append({
                                    'file': img_f,
                                    'keywords': ch_kws,
                                    'topic': ch_entry.get('chapter', ''),
                                    'source': 'NCERT Exemplar Bank'
                                })
        except Exception as e:
            logger.debug(f"Could not load exemplar bank index in find_from_bank: {e}")

    if isinstance(keywords, str):
        query_words = [w.strip().lower() for w in keywords.replace(',', ' ').split() if w.strip()]

    elif isinstance(keywords, (list, tuple, set)):
        query_words = []
        for item in keywords:
            for w in str(item).replace(',', ' ').split():
                if w.strip():
                    query_words.append(w.strip().lower())
    else:
        query_words = []

    if not query_words:
        return None

    script_dir = os.path.dirname(os.path.abspath(__file__))
    query_phrase = " ".join(query_words).strip().lower()
    best_match = None
    max_score = 0

    for entry in index_data:
        if not isinstance(entry, dict):
            continue

        file_path = entry.get('file', '')
        if not file_path:
            continue

        resolved_cand = file_path
        if not os.path.isabs(resolved_cand):
            resolved_cand = os.path.join(script_dir, file_path)
        if not os.path.exists(resolved_cand):
            continue

        entry_keywords = [str(k).strip().lower() for k in entry.get('keywords', [])]
        topic = str(entry.get('topic', '')).strip().lower()

        score = 0
        # Boost for exact multi-word phrase matches
        if query_phrase and any(query_phrase in ek for ek in entry_keywords):
            score += 12
        elif query_phrase and query_phrase in topic:
            score += 8

        for qw in query_words:
            if qw in entry_keywords:
                score += 4
            elif any(qw in ek for ek in entry_keywords):
                score += 2
            elif qw in topic:
                score += 1

        if score > max_score:
            max_score = score
            best_match = resolved_cand

    if max_score > 0 and best_match and os.path.exists(best_match):
        return best_match

    return None


def save_to_image_bank(file_rel_path, keywords, topic="Educational Diagram", class_="General", subject="General", source="Wikimedia Commons", index_path="image_bank_index.json"):
    """
    Thread-safely append a newly downloaded/generated image to image_bank_index.json.
    Ensures persistent storage so the image is loaded locally in future without re-downloading.
    """
    if not file_rel_path:
        return False

    target_index = index_path
    if not os.path.isabs(target_index) and not os.path.exists(target_index):
        script_dir = os.path.dirname(os.path.abspath(__file__))
        alt_path = os.path.join(script_dir, index_path)
        if os.path.exists(alt_path) or os.path.exists(script_dir):
            target_index = alt_path

    # Clean keywords
    kw_list = []
    if isinstance(keywords, (list, tuple, set)):
        kw_list = [str(k).strip().lower() for k in keywords if str(k).strip()]
    elif isinstance(keywords, str):
        kw_list = [w.strip().lower() for w in keywords.replace(',', ' ').split() if w.strip()]

    with _index_lock:
        index_data = []
        if os.path.exists(target_index):
            try:
                with open(target_index, 'r', encoding='utf-8') as f:
                    index_data = json.load(f)
            except Exception as e:
                logger.error(f"Error reading index before saving: {e}")
                index_data = []

        if not isinstance(index_data, list):
            index_data = []

        norm_rel = file_rel_path.replace('\\', '/')
        # Check if already indexed
        for entry in index_data:
            if isinstance(entry, dict) and entry.get('file', '').replace('\\', '/') == norm_rel:
                # Merge any new keywords
                existing_kws = set(entry.get('keywords', []))
                for k in kw_list:
                    if k not in existing_kws:
                        entry.setdefault('keywords', []).append(k)
                try:
                    with open(target_index, 'w', encoding='utf-8') as f:
                        json.dump(index_data, f, indent=2, ensure_ascii=False)
                except Exception:
                    pass
                return True

        new_entry = {
            "file": norm_rel,
            "keywords": kw_list,
            "topic": topic or "Educational Diagram",
            "class": class_ or "General",
            "subject": subject or "General",
            "source": source
        }
        index_data.append(new_entry)

        try:
            with open(target_index, 'w', encoding='utf-8') as f:
                json.dump(index_data, f, indent=2, ensure_ascii=False)
            logger.info(f"Successfully indexed '{norm_rel}' to image bank index.")
            return True
        except Exception as e:
            logger.error(f"Failed to write image bank index: {e}")
            return False


# ── WIKIMEDIA COMMONS API FETCHING ────────────────────────────────────────────
def fetch_from_wikimedia(keywords, output_path=None, min_width=600):
    """
    Search Wikimedia Commons API (https://commons.wikimedia.org/w/api.php) for images matching keywords.
    Filters top results for resolution (min_width) and CC-BY / CC-BY-SA / Public Domain licenses.
    Strictly filters out scanned PDF/DjVu books, theses, manuscripts, and non-diagram covers.
    Downloads the image via requests and saves to output_path and local cache.
    
    Returns absolute file path if downloaded and valid, otherwise None.
    Handles network/API errors gracefully without raising unhandled exceptions.
    """
    if not keywords:
        return None

    if isinstance(keywords, (list, tuple, set)):
        clean_query = ' '.join([str(k).strip() for k in keywords if str(k).strip()])
    else:
        clean_query = str(keywords).replace('_', ' ').replace('-', ' ').strip()

    if not clean_query:
        return None

    # Step 0: Check if a high-quality pre-verified diagram exists in local bank first
    bank_match = find_from_bank(clean_query)
    if bank_match and os.path.exists(bank_match) and os.path.getsize(bank_match) > 0:
        if output_path and os.path.abspath(bank_match) != os.path.abspath(output_path):
            try:
                os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
                shutil.copyfile(bank_match, output_path)
                return output_path
            except Exception:
                pass
        return bank_match

    # Setup default output path if not provided
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if not output_path:
        sanitized_name = re.sub(r'[^a-zA-Z0-9_-]', '_', clean_query.lower())[:45].strip('_')
        output_path = os.path.join(script_dir, 'static', 'images', 'ncert', f"wiki_{sanitized_name}.png")

    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    # Check local cache first
    cached_file = _get_cached_image(clean_query, prefix='wiki', ext='png')
    if cached_file and os.path.exists(cached_file) and os.path.getsize(cached_file) > 0:
        if os.path.abspath(cached_file) != os.path.abspath(output_path):
            shutil.copyfile(cached_file, output_path)
        return output_path

    headers = {
        'User-Agent': 'RRB_CBT_Education/1.0 (https://rrbcbt.edu; educational question paper generator) Python-requests'
    }
    api_url = "https://commons.wikimedia.org/w/api.php"

    # Build smart, prioritized query candidates (simplifying verbose AI prompt keywords)
    stop_words = {'diagram', 'labeled', 'structure', 'cross', 'section', 'of', 'and', 'the', 'a', 'an', 'in', 'for', 'with', 'showing', 'representation', 'illustrates', 'study', 'below', 'pathway', 'action'}
    clean_words = [w.lower() for w in re.findall(r'[a-zA-Z0-9]+', clean_query) if w.lower() not in stop_words]

    search_terms = []
    if len(clean_words) >= 2:
        search_terms.append(f"{clean_words[0]} {clean_words[1]} diagram")
        if len(clean_words) >= 3:
            search_terms.append(f"{clean_words[0]} {clean_words[1]} {clean_words[2]} diagram")
        search_terms.append(f"{clean_words[0]} {clean_words[1]}")
    elif len(clean_words) == 1:
        search_terms.append(f"{clean_words[0]} diagram")

    if clean_query not in search_terms:
        search_terms.append(clean_query)
    if f"{clean_query} diagram" not in search_terms and "diagram" not in clean_query.lower():
        search_terms.append(f"{clean_query} diagram")

    # Document & scan file exclusions
    disallowed_exts = ('.pdf', '.djvu', '.tif', '.tiff', '.epub', '.doc', '.docx', '.ogg', '.ogv', '.webm', '.mid', '.midi')
    disallowed_tokens = ('(ia ', 'internet archive', 'manuscript', 'dissertation', 'thesis', 'book cover', 'title page', 'front cover', 'back cover', 'binding', 'spine')

    for q_term in search_terms:
        try:
            search_params = {
                'action': 'query',
                'list': 'search',
                'srsearch': q_term,
                'srnamespace': 6,  # File namespace on Wikimedia Commons
                'srlimit': 10,
                'format': 'json'
            }
            resp = requests.get(api_url, params=search_params, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue

            search_data = resp.json()
            search_results = search_data.get('query', {}).get('search', [])
            if not search_results:
                continue

            # Prioritize SVG / PNG scientific diagrams over random photos or documents
            sorted_results = []
            for item in search_results:
                t_low = str(item.get('title', '')).lower()
                # Skip disallowed documents/books
                if any(t_low.endswith(ext) for ext in disallowed_exts):
                    continue
                if any(tok in t_low for tok in disallowed_tokens):
                    continue
                
                # Priority weight: SVG diagram > PNG diagram > JPG diagram > other images
                score = 0
                if t_low.endswith('.svg'):
                    score += 5
                elif t_low.endswith('.png'):
                    score += 3
                if 'diagram' in t_low or 'schematic' in t_low or 'structure' in t_low or 'anatomy' in t_low:
                    score += 4
                if any(cw in t_low for cw in clean_words):
                    score += 3
                sorted_results.append((score, item))

            sorted_results.sort(key=lambda x: x[0], reverse=True)

            for score, item in sorted_results:
                title = item.get('title')
                if not title:
                    continue

                info_params = {
                    'action': 'query',
                    'titles': title,
                    'prop': 'imageinfo',
                    'iiprop': 'url|size|extmetadata|mime',
                    'iiurlwidth': max(int(min_width), 800),
                    'format': 'json'
                }
                info_resp = requests.get(api_url, params=info_params, headers=headers, timeout=10)
                if info_resp.status_code != 200:
                    continue

                info_data = info_resp.json()
                pages = info_data.get('query', {}).get('pages', {})
                if not pages:
                    continue

                for page_info in pages.values():
                    imageinfo = page_info.get('imageinfo', [])
                    if not imageinfo:
                        continue

                    info = imageinfo[0]
                    orig_width = int(info.get('width') or 0)
                    thumb_width = int(info.get('thumbwidth') or 0)
                    thumb_url = info.get('thumburl')
                    orig_url = info.get('url')
                    mime = str(info.get('mime', '')).lower()
                    extmetadata = info.get('extmetadata', {})

                    # Reject non-visual MIME types
                    if any(bad_mime in mime for bad_mime in ['pdf', 'djvu', 'tiff', 'audio', 'video', 'text', 'octet-stream']):
                        continue

                    # Resolution check
                    if orig_width < min_width and thumb_width < min_width:
                        continue

                    # License check (CC-BY, CC-BY-SA, Public Domain, CC0)
                    if not _is_allowed_wikimedia_license(extmetadata):
                        continue

                    # Choose download URL (prefer high-res rasterized thumbnail for SVGs or very large files)
                    download_url = thumb_url if thumb_url else orig_url
                    if not download_url:
                        continue

                    # Download image
                    img_resp = requests.get(download_url, headers=headers, timeout=15)
                    if img_resp.status_code != 200 or len(img_resp.content) == 0:
                        continue

                    # Write to output_path
                    with open(output_path, 'wb') as out_f:
                        out_f.write(img_resp.content)

                    # Save to local cache
                    _save_to_cache(clean_query, img_resp.content, prefix='wiki', ext='png')

                    # Register in image bank index under clean canonical name if saved in static
                    try:
                        rel_target = os.path.relpath(output_path, script_dir).replace('\\', '/')
                        if 'static/' in rel_target:
                            save_to_image_bank(
                                file_rel_path=rel_target,
                                keywords=clean_words or clean_query.split(),
                                topic=clean_query.title(),
                                source="Wikimedia Commons"
                            )
                    except Exception:
                        pass

                    logger.info(f"Successfully fetched clean Wikimedia image '{title}' for '{clean_query}' to {output_path}")
                    return output_path

        except Exception as e:
            logger.warning(f"Wikimedia search error for query '{q_term}': {e}")
            continue

    return None



def fetch_and_save_wikimedia_diagram(keywords, topic=None, class_=None, subject=None, target_dir=None, index_path="image_bank_index.json"):
    """
    Backward-compatible wrapper for fetching Wikimedia diagram and indexing it.
    """
    if not keywords:
        return None

    script_dir = os.path.dirname(os.path.abspath(__file__))
    if not target_dir:
        target_dir = os.path.join(script_dir, 'static', 'images', 'ncert')
    os.makedirs(target_dir, exist_ok=True)

    if isinstance(keywords, (list, tuple, set)):
        clean_query = ' '.join([str(k).strip() for k in keywords if str(k).strip()])
    else:
        clean_query = str(keywords).replace('_', ' ').replace('-', ' ').strip()

    sanitized_name = re.sub(r'[^a-zA-Z0-9_-]', '_', clean_query.lower())[:45].strip('_')
    output_path = os.path.join(target_dir, f"wiki_{sanitized_name}.png")

    res = fetch_from_wikimedia(keywords, output_path=output_path, min_width=600)
    if res and os.path.exists(res):
        rel_target = os.path.relpath(res, script_dir).replace('\\', '/')
        save_to_image_bank(
            file_rel_path=rel_target,
            keywords=clean_query.split(),
            topic=topic or clean_query.title(),
            class_=str(class_ or 'General'),
            subject=str(subject or 'General'),
            source="Wikimedia Commons",
            index_path=index_path
        )
        return res
    return None


# ── RDKIT CHEMICAL MOLECULAR STRUCTURE GENERATION ─────────────────────────────
def generate_molecule_structure(smiles_or_name, output_path=None):
    """
    Generate 2D chemical structure diagram using RDKit and save as high-resolution PNG (600x600).
    Input can be a SMILES string or common NCERT Class 10-12 chemical compound name.
    
    Returns absolute file path if generated and valid, otherwise None.
    Handles invalid SMILES or missing dependencies gracefully without raising unhandled exceptions.
    """
    if not smiles_or_name:
        return None

    raw_input = str(smiles_or_name).strip()
    if not raw_input:
        return None

    # Check NCERT lookup dictionary first
    clean_name = raw_input.lower().replace('-', ' ').replace('_', ' ').strip()
    smiles = NCERT_COMPOUND_SMILES.get(clean_name) or NCERT_COMPOUND_SMILES.get(raw_input.lower()) or raw_input

    # Setup default output path if not provided
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if not output_path:
        mol_dir = os.path.join(script_dir, 'static', 'images', 'molecules')
        os.makedirs(mol_dir, exist_ok=True)
        safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', clean_name)[:35].strip('_') or "chem"
        output_path = os.path.join(mol_dir, f"mol_{safe_name}.png")

    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    # Check local cache first
    cache_key = f"{clean_name}_{smiles}"
    cached_file = _get_cached_image(cache_key, prefix='mol', ext='png')
    if cached_file and os.path.exists(cached_file) and os.path.getsize(cached_file) > 0:
        if os.path.abspath(cached_file) != os.path.abspath(output_path):
            shutil.copyfile(cached_file, output_path)
        return output_path

    if not RDKIT_AVAILABLE or Chem is None or Draw is None:
        logger.warning(f"RDKit is not installed or available. Cannot generate structure for '{smiles_or_name}'.")
        return None

    try:
        # Build Mol object from SMILES
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            # Try sanitization recovery or alternate parsing
            mol = Chem.MolFromSmiles(smiles, sanitize=False)
            if mol is not None:
                try:
                    Chem.SanitizeMol(mol)
                except Exception:
                    pass

        if mol is None:
            logger.warning(f"Could not parse SMILES or compound name: '{smiles_or_name}' (resolved: '{smiles}')")
            return None

        # Compute 2D coordinates for clear layout
        if rdDepictor is not None:
            try:
                rdDepictor.Compute2DCoords(mol)
            except Exception:
                pass

        # Generate crisp 600x600 PNG diagram
        Draw.MolToFile(mol, output_path, size=(600, 600), fitImage=True, imageType='png')

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            _save_to_cache(cache_key, output_path, prefix='mol', ext='png')
            logger.info(f"Successfully generated molecular structure for '{smiles_or_name}' at {output_path}")
            return output_path

    except Exception as e:
        logger.warning(f"Error generating molecular structure for '{smiles_or_name}': {e}")
        return None

    return None


# ── DOCX PLACEHOLDER HELPER ───────────────────────────────────────────────────
def insert_placeholder(doc, description):
    """
    Insert a highlighted (yellow) paragraph in a python-docx Document object:
    '[IMAGE NEEDED: {description}]'
    """
    try:
        p = doc.add_paragraph()
        run = p.add_run(f"[IMAGE NEEDED: {description}]")
        run.bold = True
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        return p
    except Exception as e:
        logger.error(f"Error inserting docx placeholder: {e}")
        return None


# ── DIRECT NCERT PRE-INSTALLED DIAGRAM MATCHING ──────────────────────────────
def find_ncert_diagram_direct(keywords):
    """
    Directly match keywords against the pre-installed NCERT diagram library in static/images/ncert/.
    Provides an instant, 100% offline fallback when index scores are ambiguous or offline.
    """
    if not keywords:
        return None

    script_dir = os.path.dirname(os.path.abspath(__file__))
    ncert_dir = os.path.join(script_dir, 'static', 'images', 'ncert')
    if not os.path.isdir(ncert_dir):
        return None

    if isinstance(keywords, (list, tuple, set)):
        q_raw = " ".join([str(k) for k in keywords])
    else:
        q_raw = str(keywords)

    q_lower = q_raw.lower()
    GENERIC_STOPWORDS = {
        'structure', 'diagram', 'figure', 'setup', 'system', 'parts', 'labelled',
        'marked', 'given', 'observe', 'below', 'following', 'identify', 'name',
        'draw', 'state', 'write', 'explain', 'which', 'what', 'where', 'find',
        'show', 'shown', 'representation', 'basic', 'general', 'label', 'action'
    }
    q_words = [w.strip() for w in re.findall(r'[a-zA-Z0-9]+', q_lower) if len(w.strip()) >= 3 and w.strip() not in GENERIC_STOPWORDS]
    if not q_words:
        return None

    # Curated semantic mappings for curriculum diagrams
    SEMANTIC_DIAGRAM_MAP = [
        # Biology
        (('heart', 'cardiac', 'aorta', 'ventricle', 'atrium', 'double circulation', 'septum'), 'human_heart.png'),
        (('eye', 'cornea', 'retina', 'iris', 'pupil', 'ciliary'), 'human_eye_diagram.png'),
        (('myopia', 'hypermetropia', 'presbyopia', 'eye defect'), 'myopia_hypermetropia_correction.png'),
        (('nephron', 'bowman', 'glomerulus', 'renal tubule', 'kidney tubule', 'urine formation'), 'nephron_structure.png'),
        (('neuron', 'nerve cell', 'axon', 'dendrite', 'synapse', 'cyton'), 'neuron_structure.png'),
        (('reflex arc', 'spinal reflex', 'reflex action'), 'bio_reflex_arc.png'),
        (('stomata', 'guard cell', 'chloroplast', 'transpiration'), 'bio_stomata.png'),
        (('leaf cross section', 'cross section of leaf', 'internal structure of leaf', 'mesophyll'), 'cross_section_leaf.png'),
        (('flower', 'reproductive parts', 'carpel', 'stamen', 'pistil', 'ovary', 'anther'), 'flower_reproductive_parts.png'),
        (('brain', 'human brain', 'cerebrum', 'cerebellum', 'medulla oblongata'), 'human_brain.png'),
        (('digestive system', 'alimentary canal', 'stomach', 'small intestine', 'large intestine', 'villi'), 'human_digestive_system.png'),
        (('respiratory system', 'lungs', 'alveoli', 'bronchi', 'trachea'), 'human_respiratory_system.png'),
        (('excretory system', 'human excretory', 'ureter', 'urinary bladder', 'urethra'), 'human_excretory_system.png'),
        (('plant cell', 'animal cell', 'plant vs animal cell', 'cell wall', 'vacuole'), 'plant_vs_animal_cell.png'),
        (('dna', 'double helix', 'nucleotide', 'watson crick'), 'dna_double_helix.png'),
        (('antibody', 'antibody structure', 'immunoglobulin', 'antigen binding'), 'class12_human_antibody_structure.png'),
        (('food chain', 'trophic level', 'producer', 'primary consumer'), 'class3_4_food_chain.png'),
        (('water cycle', 'evaporation', 'condensation', 'precipitation', 'transpiration'), 'class3_4_water_cycle.png'),
        (('plant parts', 'roots', 'stem', 'leaf', 'flower basic'), 'class1_2_parts_of_plant_basic.png'),
        (('tap root', 'fibrous root', 'reticulate venation', 'parallel venation'), 'class6_types_of_roots_venation.png'),

        # Physics
        (('concave mirror', 'ray diagram concave', 'concave mirror image', 'focal point mirror'), 'concave_mirror_ray_diagram.png'),
        (('convex lens', 'ray diagram lens', 'convex lens image', 'focal point lens'), 'convex_lens_ray_diagram.png'),
        (('glass prism', 'dispersion of light', 'dispersion prism', 'spectrum', 'vibgyor', 'refraction through prism'), 'dispersion_glass_prism.png'),
        (('glass slab', 'refraction glass slab', 'lateral displacement', 'refraction through glass slab'), 'refraction_glass_slab.png'),
        (('electric motor', 'dc motor', 'split rings', 'commutator', 'armature'), 'electric_motor.png'),
        (('magnetic field solenoid', 'solenoid', 'magnetic field of solenoid'), 'magnetic_field_solenoid.png'),
        (('bar magnet', 'magnetic field lines', 'magnetic field bar magnet'), 'magnetic_field_bar_magnet.png'),
        (('electromagnetic induction', 'induced current', 'galvanometer coil', 'faraday law'), 'electromagnetic_induction.png'),
        (('domestic circuit', 'domestic electric circuit', 'earth wire', 'live wire', 'neutral wire'), 'domestic_electric_circuit.png'),
        (('simple electric circuit', 'battery bulb switch', 'switch circuit'), 'class6_simple_electric_circuit.png'),
        (('electromagnet', 'electromagnet circuit', 'iron nail copper wire'), 'class7_electromagnet_circuit.png'),
        (('ammeter voltmeter conversion', 'galvanometer conversion', 'shunt resistor'), 'galvanometer_conversion_ammeter_voltmeter.png'),
        (('transformer', 'step up transformer', 'step down transformer', 'primary coil secondary coil'), 'class12_transformer_step_up_step_down.png'),
        (('electric dipole', 'dipole field lines', 'dipole electric field'), 'class12_electric_dipole_field.png'),
        (('carnot engine', 'carnot cycle', 'p-v indicator diagram carnot'), 'class11_carnot_engine_cycle.png'),
        (('projectile motion', 'trajectory projectile', 'range height projectile'), 'class11_projectile_motion_trajectory.png'),
        (('velocity time graph', 'distance time graph', 'v-t graph', 's-t graph', 'motion graph'), 'distance_time_velocity_time_graphs.png'),
        (('pn junction', 'diode characteristics', 'forward bias reverse bias', 'p-n junction'), 'pn_junction_diode_characteristics.png'),
        (('logic gates', 'truth table', 'and gate', 'or gate', 'not gate', 'nand gate', 'nor gate'), 'logic_gates_symbols_truth_tables.png'),
        (('young double slit', 'double slit experiment', 'interference pattern', 'fringe width'), 'youngs_double_slit_experiment.png'),
        (('thermometer', 'clinical thermometer', 'laboratory thermometer'), 'class7_clinical_laboratory_thermometer.png'),
        (('sound wave', 'wavelength amplitude', 'sound wave properties', 'crest trough'), 'class8_sound_wave_properties.png'),

        # Chemistry
        (('galvanic cell', 'daniell cell', 'salt bridge', 'electrochemical cell zinc copper'), 'galvanic_cell_daniell_cell.png'),
        (('electrolysis of water', 'water electrolysis', 'hydrogen oxygen gas collection'), 'electrolysis_of_water.png'),
        (('sublimation', 'sublimation ammonium chloride', 'china dish ammonium chloride'), 'sublimation_ammonium_chloride.png'),
        (('fractional distillation', 'fractionating column', 'distillation flask'), 'fractional_distillation.png'),
        (('bohr model', 'bohr atomic model', 'k l m n shells', 'energy levels of atom'), 'bohr_atomic_model.png'),
        (('rutherford gold foil', 'gold foil experiment', 'alpha particle scattering'), 'rutherford_gold_foil_experiment.png'),
        (('carbon allotropes', 'diamond graphite fullerene', 'allotropes of carbon'), 'carbon_allotropes.png'),
        (('chlor alkali', 'chlor alkali process', 'brine electrolysis'), 'chlor_alkali_process.png'),
        (('acid metal reaction', 'reaction of acid with metal', 'zinc granules sulfuric acid'), 'acid_metal_reaction_hydrogen.png'),
        (('blast furnace', 'extraction of iron', 'blast furnace metallurgy'), 'wiki_blast_furnace_metallurgy.png'),
        (('electroplating', 'electroplating copper', 'copper sulfate electrolysis'), 'class8_electroplating_copper.png'),

        # Mathematics
        (('3d shapes', 'solid shapes', 'cube cuboid cylinder cone sphere', 'mensuration solids'), 'math_3d_shapes_solids.png'),
        (('circle geometry', 'tangent circle', 'secant chord', 'circle terms', 'radius diameter chord'), 'math_circle_terms_geometry.png'),
        (('trigonometry', 'right angled triangle', 'pythagoras triangle', 'sin cos tan triangle', 'hypotenuse opposite adjacent'), 'math_trigonometry_right_triangle.png'),
        (('conic sections', 'parabola ellipse hyperbola', 'conic geometry'), 'math_conic_sections_geometry.png'),
        (('coordinate geometry', 'cartesian coordinate', 'cartesian plane', 'x-axis y-axis quadrants'), 'math_coordinate_geometry_cartesian.png'),
        (('venn diagram', 'venn sets', 'union intersection sets'), 'math_venn_diagram_sets.png'),
        (('number line', 'integers on number line', 'positive negative numbers line'), 'math_number_line_integers.png'),
        (('protractor angles', 'acute obtuse right angle', 'measuring angles'), 'class5_angles_protractor.png'),
        (('fractions visual', 'fraction circle', 'fraction parts of whole'), 'class3_4_fractions_visual.png'),
        (('shapes geometry basic', 'basic 2d shapes', 'square rectangle circle triangle'), 'class1_2_shapes_geometry.png'),

        # Geography / General / Computer Science
        (('layers of earth', 'crust mantle outer core inner core'), 'class5_layers_of_earth.png'),
        (('atmosphere layers', 'troposphere stratosphere mesosphere thermosphere'), 'geo_atmosphere_layers.png'),
        (('rock cycle', 'igneous sedimentary metamorphic'), 'geo_rock_cycle_geology.png'),
        (('latitudes longitudes', 'earth grid', 'equator prime meridian'), 'geo_earth_grid_latitudes_longitudes.png'),
        (('computer block diagram', 'cpu block diagram', 'input output cpu alu memory'), 'cs_computer_block_diagram.png'),
        (('flowchart symbols', 'flowchart standard symbols', 'decision box process box'), 'cs_flowchart_standard_symbols.png'),
        (('network topologies', 'star bus ring mesh topology'), 'cs_network_topologies.png'),
    ]

    # 1. Try curated semantic mapping
    for keywords_tuple, filename in SEMANTIC_DIAGRAM_MAP:
        for kw in keywords_tuple:
            kw_terms = [t for t in kw.split() if t]
            if all(t in q_lower for t in kw_terms):
                target_path = os.path.join(ncert_dir, filename)
                if os.path.exists(target_path):
                    return target_path

    # 2. Direct filename word-stem overlap
    try:
        available_files = [f for f in os.listdir(ncert_dir) if f.lower().endswith(('.png', '.jpg'))]
        best_f = None
        max_score = 0
        for f in available_files:
            stem = os.path.splitext(f)[0].lower()
            stem_tokens = set(re.findall(r'[a-zA-Z0-9]+', stem))
            # Exclude generic prefix noise and generic terms
            for noise in ('bio', 'math', 'class', 'geo', 'cs', 'class1', 'class3', 'class5', 'class6', 'class7', 'class8', 'class11', 'class12', 'structure', 'diagram', 'basic', 'general'):
                stem_tokens.discard(noise)

            score = 0
            for qw in q_words:
                if qw in stem_tokens:
                    score += 3
                elif any(qw in st or st in qw for st in stem_tokens if len(st) >= 4):
                    score += 1
            if score > max_score and score >= 2:
                max_score = score
                best_f = f

        if best_f:
            target_path = os.path.join(ncert_dir, best_f)
            if os.path.exists(target_path):
                return target_path
    except Exception as e:
        logger.debug(f"Direct NCERT diagram match error: {e}")

    return None


# ── DETECT QUESTION IMAGE REQUIREMENT ─────────────────────────────────────────
def detect_question_diagram_need(q, subject='', class_=''):
    """
    Intelligently inspect a question dict and determine:
    1. Does it need an image/diagram? (From AI tag OR question phrasing)
    2. What category does it belong to? ('circuit', 'chemistry', 'ncert_diagram')
    3. What are the best search keywords?
    """
    if not isinstance(q, dict):
        return False, 'none', []

    needs_img = bool(q.get('needs_image'))
    category = str(q.get('image_category') or '').strip().lower()
    kws = q.get('image_keywords') or []
    if isinstance(kws, str):
        kws = [kws]
    elif not isinstance(kws, list):
        kws = list(kws) if isinstance(kws, (tuple, set)) else []

    q_text = str(q.get('question') or '')
    q_text_lower = q_text.lower()
    sub_texts = ' '.join([str(sq if isinstance(sq, str) else sq.get('question', '')).lower() for sq in q.get('sub_questions', [])])
    opt_texts = ' '.join([str(o).lower() for o in q.get('options', [])])
    combined_text = f"{q_text_lower} {sub_texts} {opt_texts}"

    # Questions where student is asked to DRAW or write without an accompanying figure
    NEGATIVE_DRAW_PHRASES = [
        'draw a neat labelled diagram', 'draw a labelled diagram', 'draw a diagram',
        'draw the diagram', 'draw the circuit', 'draw the ray diagram', 'sketch a graph',
        'plot a graph', 'diagram is not required', 'no diagram required', 'without drawing diagram'
    ]
    is_draw_task = any(nd in combined_text for nd in NEGATIVE_DRAW_PHRASES)

    # Visual phrase indicators that unambiguously refer to an accompanying figure/diagram
    VISUAL_PHRASES = [
        'given diagram', 'given figure', 'given circuit', 'given setup', 'given apparatus',
        'shown in the diagram', 'shown in the figure', 'shown in the circuit', 'shown below',
        'refer to the given', 'refer to the figure', 'refer to the diagram', 'refer to the circuit',
        'observe the diagram', 'observe the given', 'observe the figure', 'observe the setup',
        'in the following diagram', 'in the following figure', 'in the following circuit',
        'identify the parts labelled', 'identify parts labelled', 'identify the part marked',
        'parts labelled as a, b', 'labelled a, b, c', 'marked as a, b', 'label the parts',
        'in the given ray diagram', 'ray diagram shown', 'circuit diagram below',
        'in the circuit shown', 'reading of the ammeter', 'reading of the voltmeter',
        'equivalent resistance between a and b', 'equivalent resistance between',
        'cross-section of', 'cross section of', 'schematic diagram of',
        'structure of the human', 'structure of nephron', 'structure of neuron'
    ]

    # If the student is asked to draw a diagram on their answer paper and no 'given figure' is referenced, do not attach an image
    has_explicit_given_figure = any(vp in combined_text for vp in [
        'given diagram', 'given figure', 'given circuit', 'given setup', 'shown in the diagram',
        'shown in the figure', 'refer to the given', 'refer to the figure', 'observe the diagram',
        'observe the given', 'parts labelled as a, b', 'labelled a, b, c', 'in the circuit shown'
    ])
    if is_draw_task and not has_explicit_given_figure:
        needs_img = False

    if not needs_img:
        if any(vp in combined_text for vp in VISUAL_PHRASES):
            needs_img = True
        elif q.get('circuit_type') or q.get('compound_name') or q.get('smiles') or (kws and len(kws) > 0):
            needs_img = True

    if not needs_img:
        return False, 'none', []

    # Infer or normalize category
    if category in ('none', '', 'null', 'auto', 'unknown'):
        # 1. Direct explicit parameter overrides
        if q.get('circuit_type'):
            category = 'circuit'
        elif q.get('compound_name') or q.get('smiles'):
            category = 'chemistry'
        else:
            # 2. Heuristic word indicators
            circuit_words = ['circuit', 'resistor', 'resistors', 'resistance', 'ammeter', 'voltmeter',
                             'battery', 'wheatstone', 'potentiometer', 'series and parallel', 'current flowing in']
            is_circuit = any(cw in combined_text for cw in circuit_words)

            chem_words = ['chemical structure', 'structural formula', 'molecular structure', 'iupac name of the compound',
                          'smiles', 'benzene ring', 'functional group', 'lewis structure', 'chemical formula',
                          'ethanol', 'benzene', 'methane', 'ethane', 'methanol', 'glucose', 'phenol', 'acetone']
            is_chem = any(cw in combined_text for cw in chem_words)

            if is_circuit and ('physics' in str(subject).lower() or 'science' in str(subject).lower() or any(cw in combined_text for cw in circuit_words[:6])):
                category = 'circuit'
            elif is_chem and ('chemistry' in str(subject).lower() or 'science' in str(subject).lower() or any(cw in combined_text for cw in chem_words[:6])):
                category = 'chemistry'
            else:
                category = 'ncert_diagram'

    # Compile keywords
    collected_kws = [str(k).strip() for k in kws if str(k).strip()]
    if q.get('image_prompt'):
        collected_kws.append(str(q['image_prompt']).strip())

    # Extract salient entity keywords if empty or sparse
    if len(collected_kws) < 2:
        concept_patterns = [
            (r'\b(human\s+heart|cardiac|heart)\b', 'human heart'),
            (r'\b(human\s+eye|cornea|retina|eye defect|myopia|hypermetropia)\b', 'human eye'),
            (r'\b(human\s+brain|cerebrum|cerebellum)\b', 'human brain'),
            (r'\b(nephron|bowman\'s\s+capsule|glomerulus|kidney)\b', 'nephron structure'),
            (r'\b(neuron|nerve\s+cell|axon|dendrite|synapse)\b', 'neuron structure'),
            (r'\b(reflex\s+arc|reflex\s+action)\b', 'reflex arc'),
            (r'\b(stomata|guard\s+cells)\b', 'stomata'),
            (r'\b(leaf|chloroplast|cross[\s-]section of leaf)\b', 'cross section leaf'),
            (r'\b(flower|carpel|stamen|pistil|reproductive parts)\b', 'flower reproductive parts'),
            (r'\b(digestive\s+system|alimentary\s+canal|stomach|villi)\b', 'human digestive system'),
            (r'\b(respiratory\s+system|lungs|alveoli)\b', 'human respiratory system'),
            (r'\b(excretory\s+system)\b', 'human excretory system'),
            (r'\b(plant\s+cell|animal\s+cell)\b', 'plant vs animal cell'),
            (r'\b(dna|double\s+helix)\b', 'dna double helix'),
            (r'\b(concave\s+mirror|ray\s+diagram)\b', 'concave mirror ray diagram'),
            (r'\b(convex\s+lens|lens\s+ray\s+diagram)\b', 'convex lens ray diagram'),
            (r'\b(glass\s+prism|dispersion|spectrum|vibgyor)\b', 'dispersion glass prism'),
            (r'\b(glass\s+slab|refraction|lateral\s+displacement)\b', 'refraction glass slab'),
            (r'\b(electric\s+motor|dc\s+motor|armature)\b', 'electric motor'),
            (r'\b(solenoid|magnetic\s+field\s+lines)\b', 'magnetic field solenoid'),
            (r'\b(bar\s+magnet)\b', 'magnetic field bar magnet'),
            (r'\b(electromagnetic\s+induction|induced\s+current)\b', 'electromagnetic induction'),
            (r'\b(daniell\s+cell|galvanic\s+cell|electrochemical\s+cell)\b', 'galvanic cell daniell cell'),
            (r'\b(electrolysis\s+of\s+water)\b', 'electrolysis of water'),
            (r'\b(sublimation|ammonium\s+chloride)\b', 'sublimation ammonium chloride'),
            (r'\b(fractional\s+distillation)\b', 'fractional distillation'),
            (r'\b(bohr\s+model|bohr\s+atomic)\b', 'bohr atomic model'),
            (r'\b(rutherford|gold\s+foil)\b', 'rutherford gold foil experiment'),
            (r'\b(carbon\s+allotropes|diamond|graphite|fullerene)\b', 'carbon allotropes'),
            (r'\b(chlor\s+alkali|brine)\b', 'chlor alkali process'),
            (r'\b(acid\s+metal|zinc\s+granules)\b', 'acid metal reaction hydrogen'),
            (r'\b(blast\s+furnace)\b', 'blast furnace metallurgy'),
            (r'\b(transformer|step\s+up|step\s+down)\b', 'transformer step up step down'),
            (r'\b(electric\s+dipole)\b', 'electric dipole field'),
            (r'\b(carnot\s+engine|carnot\s+cycle)\b', 'carnot engine cycle'),
            (r'\b(projectile\s+motion|trajectory)\b', 'projectile motion trajectory'),
            (r'\b(velocity[\s-]time\s+graph|distance[\s-]time\s+graph|motion\s+graph)\b', 'distance time velocity time graphs'),
            (r'\b(diode|pn\s+junction)\b', 'pn junction diode characteristics'),
            (r'\b(logic\s+gates|truth\s+table)\b', 'logic gates truth tables'),
            (r'\b(young[\'s]*\s+double\s+slit)\b', 'youngs double slit experiment'),
            (r'\b(3d\s+shapes|cube|cuboid|cylinder|cone|sphere)\b', '3d shapes solids'),
            (r'\b(circle|tangent|secant|chord|radius)\b', 'circle terms geometry'),
            (r'\b(trigonometry|right\s+angled\s+triangle|hypotenuse)\b', 'trigonometry right triangle'),
            (r'\b(cartesian|coordinate\s+geometry)\b', 'coordinate geometry cartesian'),
            (r'\b(number\s+line|integers)\b', 'number line integers'),
            (r'\b(venn\s+diagram|sets)\b', 'venn diagram sets'),
            (r'\b(water\s+cycle)\b', 'water cycle'),
            (r'\b(food\s+chain)\b', 'food chain'),
            (r'\b(computer\s+block\s+diagram|cpu\s+block)\b', 'computer block diagram'),
            (r'\b(flowchart|flowchart\s+symbols)\b', 'flowchart standard symbols'),
            (r'\b(network\s+topolog)\b', 'network topologies')
        ]
        for pat, ent in concept_patterns:
            if re.search(pat, combined_text, re.IGNORECASE):
                if ent not in collected_kws:
                    collected_kws.append(ent)

    if not collected_kws:
        stop_filter = {'question', 'given', 'below', 'following', 'figure', 'diagram', 'state', 'write', 'explain', 'which', 'what', 'where', 'structure', 'identify', 'label', 'marked', 'draw'}
        collected_kws = [w for w in re.findall(r'[a-zA-Z]{4,}', q_text_lower) if w not in stop_filter][:4]

    return True, category, collected_kws


# ── PROCESS QUESTION IMAGES PIPELINE ──────────────────────────────────────────
def process_question_images(paper_data, output_dir=None):
    """
    Process image requirements for all questions in paper_data.
    Supports:
      - 'circuit': Generates circuit diagram via schemdraw.
      - 'chemistry': Generates 2D molecular structure diagram via RDKit.
      - 'ncert_diagram' & 'wikimedia': Fallback chain (Local NCERT Bank -> Direct NCERT Match -> Wikimedia Commons API -> Placeholder).
      
    Attaches image_path, image_filename, image_base64, or image_placeholder to each question dict.
    """
    if not isinstance(paper_data, dict) or 'sections' not in paper_data:
        return paper_data

    script_dir = os.path.dirname(os.path.abspath(__file__))
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    else:
        output_dir = os.path.join(script_dir, 'static', 'images', 'generated')
        os.makedirs(output_dir, exist_ok=True)

    img_counter = 1

    for sec in paper_data.get('sections', []):
        sec_label = str(sec.get('section_label', 'Sec')).replace(' ', '_')
        for q in sec.get('questions', []):
            # 0. Offline 2D Diagram Engine (when question carries a `diagram` spec)
            diag_spec = q.get('diagram') or q.get('diagram_json')
            if diag_spec:
                try:
                    from diagrams import render_diagram
                    d_res = render_diagram(diag_spec, context_info=f"{sec_label} Q{q.get('number', '')}")
                    if d_res.ok and d_res.path and os.path.exists(d_res.path) and os.path.getsize(d_res.path) > 0:
                        abs_d = str(os.path.abspath(d_res.path))
                        q['needs_image'] = True
                        q['image_path'] = abs_d
                        q['image_filename'] = os.path.basename(abs_d)
                        with open(abs_d, 'rb') as df:
                            q['image_base64'] = f"data:image/png;base64,{base64.b64encode(df.read()).decode()}"
                    else:
                        paper_data['_diagram_failures'] = int(paper_data.get('_diagram_failures') or 0) + 1
                except Exception as e:
                    logger.error(f"Offline diagram processing failed for Q{q.get('number', '')}: {e}")
                    paper_data['_diagram_failures'] = int(paper_data.get('_diagram_failures') or 0) + 1
                continue

            # Check if this question already has a valid image_path (reused directly from Question Bank)
            existing_img = q.get('image_path')
            if existing_img:
                abs_existing = existing_img if os.path.isabs(existing_img) else os.path.join(script_dir, existing_img)
                if os.path.exists(abs_existing) and os.path.getsize(abs_existing) > 0:
                    q['needs_image'] = True
                    q['image_path'] = abs_existing
                    q['image_filename'] = os.path.basename(abs_existing)
                    if not q.get('image_base64'):
                        try:
                            ext = os.path.splitext(abs_existing)[1].lower().replace('.', '')
                            mime = f"image/{ext}" if ext != 'jpg' else 'image/jpeg'
                            with open(abs_existing, 'rb') as ef:
                                q['image_base64'] = f"data:{mime};base64,{base64.b64encode(ef.read()).decode()}"
                        except Exception:
                            pass
                    continue

            needs_img, category, keywords = detect_question_diagram_need(q)

            if not needs_img or category in ('none', '', 'null'):
                continue

            q_num = q.get('number', img_counter)
            img_counter += 1
            q['needs_image'] = True
            q['image_category'] = category

            # 1. ELECTRICAL CIRCUIT (Schemdraw)
            if category == 'circuit':
                c_type = q.get('circuit_type')
                q_text_lower = str(q.get('question', '')).lower()
                if not c_type:
                    if 'parallel' in q_text_lower:
                        c_type = 'parallel_resistors'
                    elif 'wheatstone' in q_text_lower:
                        c_type = 'wheatstone_bridge'
                    elif 'potentiometer' in q_text_lower:
                        c_type = 'potentiometer'
                    else:
                        c_type = 'series_resistors'
                
                params = q.get('params') or {}
                # Auto-extract resistors and voltage from question text to guarantee accuracy
                q_text_val = str(q.get('question') or '')
                if not params.get('resistors'):
                    r_matches = re.findall(r'(\d+(?:\.\d+)?)\s*(?:Ω|ohm|ohms)', q_text_val, re.IGNORECASE)
                    if r_matches:
                        params['resistors'] = [f"{r}Ω" for r in r_matches[:4]]
                if not params.get('voltage') and not params.get('v'):
                    v_match = re.search(r'(\d+(?:\.\d+)?)\s*(?:V|volt|volts)', q_text_val, re.IGNORECASE)
                    if v_match:
                        params['voltage'] = f"{v_match.group(1)}V"

                out_filename = f"circuit_{sec_label}_q{q_num}.png"
                out_path = os.path.join(output_dir, out_filename)

                try:
                    generate_circuit(c_type, params, out_path)
                    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                        abs_cp = os.path.abspath(out_path)
                        q['image_path'] = abs_cp
                        q['image_filename'] = out_filename
                        with open(abs_cp, 'rb') as f:
                            q['image_base64'] = f"data:image/png;base64,{base64.b64encode(f.read()).decode()}"
                    else:
                        q['image_placeholder'] = f"Circuit diagram for {str(c_type).replace('_', ' ').title()}"
                except Exception as e:
                    logger.error(f"Error generating circuit for Q{q_num}: {e}")
                    q['image_placeholder'] = f"Circuit diagram for {str(c_type).replace('_', ' ').title()}"

            # 2. CHEMISTRY MOLECULE STRUCTURE (RDKit)
            elif category == 'chemistry':
                chem_identifier = (
                    q.get('compound_name') or
                    q.get('smiles') or
                    q.get('params', {}).get('smiles') or
                    q.get('params', {}).get('compound_name') or
                    q.get('image_prompt')
                )
                if not chem_identifier and keywords:
                    chem_identifier = keywords[0]

                out_filename = f"chem_{sec_label}_q{q_num}.png"
                out_path = os.path.join(output_dir, out_filename)

                res_mol = generate_molecule_structure(str(chem_identifier), out_path)
                if res_mol and os.path.exists(res_mol) and os.path.getsize(res_mol) > 0:
                    abs_mol = os.path.abspath(res_mol)
                    q['image_path'] = abs_mol
                    q['image_filename'] = os.path.basename(res_mol)
                    try:
                        with open(abs_mol, 'rb') as f:
                            q['image_base64'] = f"data:image/png;base64,{base64.b64encode(f.read()).decode()}"
                    except Exception as e:
                        logger.warning(f"Could not encode molecular image base64: {e}")
                else:
                    chem_label = str(chem_identifier or q.get('question', '')[:50])
                    q['image_placeholder'] = f"Chemical Structure: {chem_label}"

            # 3. NCERT DIAGRAM / WIKIMEDIA (Curated local bank + Direct match + Wikimedia API)
            elif category in ('ncert_diagram', 'wikimedia'):
                kws = keywords or q.get('image_keywords') or [q.get('image_prompt', '')] or [q.get('question', '')[:60]]
                out_filename = f"diag_{sec_label}_q{q_num}.png"
                out_path = os.path.join(output_dir, out_filename)

                res_img = None
                # Step 1: Search local NCERT bank index
                res_img = find_from_bank(kws)

                # Step 2: Direct match against pre-installed NCERT curriculum diagrams
                if not res_img or not os.path.exists(res_img):
                    res_img = find_ncert_diagram_direct(kws)

                # Step 3: Fetch & cache from Wikimedia Commons API (for niche or unseen diagrams)
                if not res_img or not os.path.exists(res_img):
                    res_img = fetch_from_wikimedia(kws, output_path=out_path, min_width=600)

                # Attach image or fallback placeholder
                if res_img and os.path.exists(res_img) and os.path.getsize(res_img) > 0:
                    abs_res = os.path.abspath(res_img)
                    q['image_path'] = abs_res
                    q['image_filename'] = os.path.basename(res_img)
                    try:
                        ext = os.path.splitext(abs_res)[1].lower().replace('.', '')
                        mime = f"image/{ext}" if ext != 'jpg' else 'image/jpeg'
                        with open(abs_res, 'rb') as f:
                            q['image_base64'] = f"data:{mime};base64,{base64.b64encode(f.read()).decode()}"
                    except Exception as e:
                        logger.warning(f"Could not encode diagram base64: {e}")
                else:
                    kw_desc = ', '.join([str(k) for k in kws[:3]]) if isinstance(kws, list) else str(kws)
                    q['image_placeholder'] = f"Diagram: {kw_desc or ('Question ' + str(q_num))}"

    return paper_data


# ── SUPERSCRIPT & SUBSCRIPT MAPPINGS ──────────────────────────────────────────
_DOCX_SUP_MAP = {
    '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹',
    '+': '⁺', '-': '⁻', '=': '⁼', '(': '⁽', ')': '⁾', 'n': 'ⁿ', 'i': 'ⁱ', 'x': 'ˣ', 'y': 'ʸ', 't': 'ᵗ',
    'm': 'ᵐ', 'k': 'ᵏ', 'a': 'ᵃ', 'b': 'ᵇ', 'c': 'ᶜ', 'd': 'ᵈ', 'e': 'ᵉ', 'o': 'ᵒ'
}
_DOCX_SUB_MAP = {
    '0': '₀', '1': '₁', '2': '₂', '3': '₃', '4': '₄', '5': '₅', '6': '₆', '7': '₇', '8': '₈', '9': '₉',
    '+': '₊', '-': '₋', '=': '₌', '(': '₍', ')': '₎', 'a': 'ₐ', 'e': 'ₑ', 'o': 'ₒ', 'x': 'ₓ', 'i': 'ᵢ',
    'j': 'ⱼ', 'k': 'ₖ', 'n': 'ₙ', 'm': 'ₘ', 'p': 'ₚ', 's': 'ₛ', 't': 'ₜ', 'r': 'ᵣ', 'u': 'ᵤ', 'v': 'ᵥ'
}

def _parse_nested_braces(s, start_idx):
    """Safely extracts balanced curly brace content from start_idx."""
    if start_idx >= len(s) or s[start_idx] != '{':
        return None, start_idx
    depth = 0
    content = []
    i = start_idx
    while i < len(s):
        ch = s[i]
        if ch == '{':
            depth += 1
            if depth > 1:
                content.append(ch)
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return ''.join(content), i + 1
            else:
                content.append(ch)
        else:
            content.append(ch)
        i += 1
    return ''.join(content), i

def _convert_latex_fractions_docx(text):
    """Recursively converts \\frac{num}{den} to clean readable fraction strings."""
    out = []
    i = 0
    while i < len(text):
        if text[i:i+5] == r'\frac':
            j = i + 5
            while j < len(text) and text[j].isspace():
                j += 1
            if j < len(text) and text[j] == '{':
                num, next_j = _parse_nested_braces(text, j)
                while next_j < len(text) and text[next_j].isspace():
                    next_j += 1
                if next_j < len(text) and text[next_j] == '{':
                    den, end_j = _parse_nested_braces(text, next_j)
                    c_num = _convert_latex_fractions_docx(num).strip()
                    c_den = _convert_latex_fractions_docx(den).strip()
                    simple_fractions = {
                        ('1', '2'): '½', ('1', '4'): '¼', ('3', '4'): '¾',
                        ('1', '3'): '⅓', ('2', '3'): '⅔', ('1', '5'): '⅕',
                        ('1', '8'): '⅛', ('3', '8'): '⅜', ('5', '8'): '⅝', ('7', '8'): '⅞'
                    }
                    if (c_num, c_den) in simple_fractions:
                        out.append(simple_fractions[(c_num, c_den)])
                    else:
                        # Wrap compound numerators/denominators with parentheses
                        has_op_num = any(op in c_num[1:] for op in ['+', '-', '±', '∓', '*', '/']) and not (c_num.startswith('(') and c_num.endswith(')'))
                        has_op_den = any(op in c_den[1:] for op in ['+', '-', '±', '∓', '*', '/']) and not (c_den.startswith('(') and c_den.endswith(')'))
                        fmt_num = f"({c_num})" if has_op_num else c_num
                        fmt_den = f"({c_den})" if has_op_den else c_den
                        out.append(f"({fmt_num} / {fmt_den})")
                    i = end_j
                    continue
        out.append(text[i])
        i += 1
    return ''.join(out)

def _convert_latex_roots_docx(text):
    """Recursively converts \\sqrt{...} and \\sqrt[n]{...} to Unicode root strings."""
    out = []
    i = 0
    while i < len(text):
        if text[i:i+5] == r'\sqrt':
            j = i + 5
            deg = ''
            if j < len(text) and text[j] == '[':
                end_br = text.find(']', j)
                if end_br != -1:
                    deg = text[j+1:end_br].strip()
                    j = end_br + 1
            while j < len(text) and text[j].isspace():
                j += 1
            if j < len(text) and text[j] == '{':
                rad, end_j = _parse_nested_braces(text, j)
                c_rad = _convert_latex_roots_docx(rad).strip()
                if deg == '3':
                    out.append(f"∛({c_rad})")
                elif deg:
                    deg_sup = ''.join(_DOCX_SUP_MAP.get(c, c) for c in deg)
                    out.append(f"{deg_sup}√({c_rad})")
                else:
                    out.append(f"√({c_rad})")
                i = end_j
                continue
        out.append(text[i])
        i += 1
    return ''.join(out)

def _clean_latex_matrices_docx(text):
    """Converts LaTeX matrix environments to clean bracketed row-column strings."""
    def _fmt_mat(m):
        env = m.group(1)
        body = m.group(2).strip()
        rows = re.split(r'\\\\|(?<!\\)\\\s*(?=[-0-9a-zA-Z\.\+\(])|\n', body)
        rows = [r.strip() for r in rows if r.strip()]
        row_strs = []
        for r in rows:
            cells = [c.strip() for c in r.split('&') if c.strip()]
            row_strs.append('  '.join(cells))
        left_br = '(' if env == 'pmatrix' else ('[' if env == 'bmatrix' else '|')
        right_br = ')' if env == 'pmatrix' else (']' if env == 'bmatrix' else '|')
        return f"{left_br} " + " ; ".join(row_strs) + f" {right_br}"
    return re.sub(r'\\begin\{(pmatrix|bmatrix|vmatrix|matrix)\}([\s\S]*?)\\end\{\1\}', _fmt_mat, text)

def _format_all_math_and_chemistry_docx(text):
    """
    Transforms LaTeX math expressions and mhchem \\ce{...} equations into
    human-readable Word typography with Unicode symbols, superscripts, and subscripts.
    """
    if not text:
        return ""
    s = str(text)

    # 1. Chemical equations inside \ce{...}
    def _conv_ce(m):
        eq = m.group(1)
        eq = re.sub(r'->\[(.*?)\]', r' ⎯⎯(\1)⎯⎯→ ', eq)
        eq = re.sub(r'<[-=]>|\\rightleftharpoons', ' ⇌ ', eq)
        eq = re.sub(r'->|\\rightarrow', ' → ', eq)
        eq = re.sub(r'<-|\\leftarrow', ' ← ', eq)
        eq = re.sub(r'(?<=\s)\^(?=\s|$)', '↑', eq)
        eq = re.sub(r'(?<=\s)v(?=\s|$)', '↓', eq)
        # Electrons e- or 2e-
        eq = re.sub(r'(\d+)?\s*e\s*[-–]', lambda me: (me.group(1) or '') + 'e⁻', eq)
        # Ion charges: e.g. Fe^{2+}, SO4^{2-}, Na+, Cl-
        def _sc(mc):
            b, c = mc.group(1), mc.group(2)
            return b + ''.join(_DOCX_SUP_MAP.get(ch, ch) for ch in c)
        eq = re.sub(r'([A-Za-z)\]])\^\{?([0-9]*[+\-])\}?', _sc, eq)
        # Element count subscripts e.g. H2SO4 -> H₂SO₄, Ca(OH)2 -> Ca(OH)₂
        def _sn(mn):
            elem, num = mn.group(1), mn.group(2)
            return elem + ''.join(_DOCX_SUB_MAP.get(ch, ch) for ch in num)
        eq = re.sub(r'([A-Za-z)\]])(\d+)', _sn, eq)
        return eq

    s = re.sub(r'\\ce\{((?:[^{}]|\{[^{}]*\})+)\}', _conv_ce, s)

    # 2. Fractions & Roots (recursive)
    s = _convert_latex_roots_docx(s)
    s = _convert_latex_fractions_docx(s)

    # 3. Matrices
    s = _clean_latex_matrices_docx(s)

    # 4. Limits and Integrals
    def _conv_lim(m):
        inner = m.group(1).replace(r'\to', '→').replace(r'\rightarrow', '→').strip()
        return f"lim({inner})"
    s = re.sub(r'\\lim_\{([^}]+)\}', _conv_lim, s)

    def _conv_int(m):
        low, up = m.group(1), m.group(2)
        low_sub = ''.join(_DOCX_SUB_MAP.get(c, c) for c in low)
        up_sup = ''.join(_DOCX_SUP_MAP.get(c, c) for c in up)
        return f"∫{low_sub}{up_sup} "
    s = re.sub(r'\\int_\{?([0-9a-zA-Z]+)\}?\^\{?([0-9a-zA-Z]+)\}?', _conv_int, s)

    # 5. Degree symbols: 60^\circ, 90^{\circ}, 45\degree -> 60°, 90°, 45°
    s = re.sub(r'\\circ|\\degree|\^\{?\\circ\}?', '°', s)

    # 6. Mathematical functions (remove backslashes)
    fn_map = {
        r'\\sin': 'sin', r'\\cos': 'cos', r'\\tan': 'tan',
        r'\\cot': 'cot', r'\\sec': 'sec', r'\\csc': 'cosec', r'\\cosec': 'cosec',
        r'\\arcsin': 'arcsin', r'\\arccos': 'arccos', r'\\arctan': 'arctan',
        r'\\sinh': 'sinh', r'\\cosh': 'cosh', r'\\tanh': 'tanh',
        r'\\log': 'log', r'\\ln': 'ln', r'\\det': 'det', r'\\dim': 'dim',
        r'\\exp': 'exp', r'\\max': 'max', r'\\min': 'min'
    }
    for k, v in fn_map.items():
        s = re.sub(k + r'(?![a-zA-Z])', v, s)

    # 7. Brackets & Delimiters
    s = re.sub(r'\\left\(', '(', s)
    s = re.sub(r'\\right\)', ')', s)
    s = re.sub(r'\\left\[', '[', s)
    s = re.sub(r'\\right\]', ']', s)
    s = re.sub(r'\\left\{|\\\{', '{', s)
    s = re.sub(r'\\right\}|\\\}', '}', s)
    s = re.sub(r'\\left\||\\right\|', '|', s)

    # 8. Vectors & Accents
    s = re.sub(r'\\hat\{([a-zA-Z0-9])\}', r'\1̂', s)
    s = re.sub(r'\\hat\s+([a-zA-Z0-9])', r'\1̂', s)
    s = re.sub(r'\\vec\{([a-zA-Z0-9]+)\}', r'\1⃗', s)
    s = re.sub(r'\\vec\s+([a-zA-Z0-9])', r'\1⃗', s)
    s = re.sub(r'\\overline\{([a-zA-Z0-9]+)\}', r'\1̅', s)
    s = re.sub(r'\\bar\{([a-zA-Z0-9]+)\}', r'\1̄', s)
    s = re.sub(r'\\mathbf\{([^{}]+)\}', r'\1', s)
    s = re.sub(r'\\text\{([^{}]+)\}', r'\1', s)

    # 9. Spacing & Operators
    s = re.sub(r'\\[,;:\s]|\\quad|\\qquad', ' ', s)
    s = re.sub(r'\\!', '', s)
    s = re.sub(r'\\times', '×', s)
    s = re.sub(r'\\div', '÷', s)
    s = re.sub(r'\\cdot', '·', s)
    s = re.sub(r'\\pm', '±', s)
    s = re.sub(r'\\mp', '∓', s)
    s = re.sub(r'\\leq?|<=', '≤', s)
    s = re.sub(r'\\geq?|>=', '≥', s)
    s = re.sub(r'\\neq|!=', '≠', s)
    s = re.sub(r'\\approx', '≈', s)
    s = re.sub(r'\\equiv', '≡', s)
    s = re.sub(r'\\propto', '∝', s)
    s = re.sub(r'\\infty', '∞', s)
    s = re.sub(r'\\to|\\rightarrow', '→', s)
    s = re.sub(r'\\leftarrow', '←', s)
    s = re.sub(r'\\leftrightarrow', '↔', s)
    s = re.sub(r'\\Rightarrow', '⇒', s)
    s = re.sub(r'\\triangle', '△', s)
    s = re.sub(r'\\angle', '∠', s)
    s = re.sub(r'\\perp', '⊥', s)
    s = re.sub(r'\\parallel', '∥', s)
    s = re.sub(r'\\cong', '≅', s)
    s = re.sub(r'\\sim\b', '∼', s)
    s = re.sub(r'\\int', '∫', s)
    s = re.sub(r'\\sum', '∑', s)
    s = re.sub(r'\\prod', '∏', s)
    s = re.sub(r'\\partial', '∂', s)
    s = re.sub(r'\\in\b', '∈', s)
    s = re.sub(r'\\notin\b', '∉', s)
    s = re.sub(r'\\subset\b', '⊂', s)
    s = re.sub(r'\\subseteq\b', '⊆', s)
    s = re.sub(r'\\cup\b', '∪', s)
    s = re.sub(r'\\cap\b', '∩', s)
    s = re.sub(r'\\emptyset\b', '∅', s)

    # 10. Greek Letters
    greek = [
        (r'\\Omega', 'Ω'), (r'\\Delta', 'Δ'), (r'\\Theta', 'Θ'), (r'\\Lambda', 'Λ'),
        (r'\\Phi', 'Φ'), (r'\\Psi', 'Ψ'), (r'\\Sigma', 'Σ'), (r'\\Pi', 'Π'),
        (r'\\alpha', 'α'), (r'\\beta', 'β'), (r'\\gamma', 'γ'), (r'\\delta', 'δ'),
        (r'\\varepsilon_0|\\epsilon_0', 'ε₀'), (r'\\varepsilon|\\epsilon', 'ε'),
        (r'\\theta', 'θ'), (r'\\lambda', 'λ'), (r'\\mu_0', 'μ₀'), (r'\\mu', 'μ'),
        (r'\\nu', 'ν'), (r'\\xi', 'ξ'), (r'\\pi', 'π'), (r'\\rho', 'ρ'),
        (r'\\sigma', 'σ'), (r'\\tau', 'τ'), (r'\\phi', 'φ'), (r'\\chi', 'χ'),
        (r'\\psi', 'ψ'), (r'\\omega', 'ω'), (r'\\eta', 'η'), (r'\\zeta', 'ζ')
    ]
    for pat, rep in greek:
        s = re.sub(pat, rep, s)

    # 11. Superscripts & Subscripts
    def _sup(m):
        base, val = m.group(1), m.group(2)
        sup_chars = ''.join(_DOCX_SUP_MAP.get(c, c) for c in val)
        return f"{base}{sup_chars}"
    s = re.sub(r'([a-zA-Z0-9\)\]\.\'\"°\u0370-\u03ff\u1f00-\u1fff])\^\{([^}]+)\}', _sup, s)
    s = re.sub(r'([a-zA-Z0-9\)\]\.\'\"°\u0370-\u03ff\u1f00-\u1fff])\^([0-9+\-a-zA-Z])', _sup, s)

    def _sub(m):
        base, val = m.group(1), m.group(2)
        sub_chars = ''.join(_DOCX_SUB_MAP.get(c, c) for c in val)
        return f"{base}{sub_chars}"
    s = re.sub(r'([a-zA-Z0-9\)\]\.\'\"°\u0370-\u03ff\u1f00-\u1fff])_\{([^}]+)\}', _sub, s)
    s = re.sub(r'([a-zA-Z0-9\)\]\.\'\"°\u0370-\u03ff\u1f00-\u1fff])_([0-9a-zA-Z])', _sub, s)

    # 12. Clean any remaining LaTeX delimiters
    s = re.sub(r'\\\(|\\\)|\\\[|\\\]|\$\$|\$', '', s)

    # 13. Clean extra spaces
    s = re.sub(r'[ \t]{2,}', ' ', s)
    return s.strip()

def _add_formatted_runs_docx(paragraph, text, base_font_size=10):
    """
    Renders text containing inline code `...`, markdown **bold**, and LaTeX / Chemistry expressions
    into Word Paragraph runs using proper fonts, Greek/Unicode symbols, and styles.
    """
    if not text:
        return

    # First, protect inline code blocks: `code`
    inline_codes = []
    def _stash_code(m):
        inline_codes.append(m.group(1))
        return f"«INLINECODE{len(inline_codes)-1}»"

    text_protected = re.sub(r'`([^`\n]+)`', _stash_code, str(text))

    # Convert math and chemistry on non-code text
    text_converted = _format_all_math_and_chemistry_docx(text_protected)

    # Split by bold tokens: **bold text**
    bold_parts = re.split(r'(\*\*[^*]+\*\*)', text_converted)
    for b_part in bold_parts:
        if not b_part:
            continue
        is_bold = False
        cur_text = b_part
        if cur_text.startswith('**') and cur_text.endswith('**') and len(cur_text) >= 4:
            is_bold = True
            cur_text = cur_text[2:-2]

        # Check for stashed inline codes inside this part
        code_sub_parts = re.split(r'(«INLINECODE\d+»)', cur_text)
        for csp in code_sub_parts:
            if not csp:
                continue
            m_code = re.match(r'«INLINECODE(\d+)»', csp)
            if m_code:
                code_idx = int(m_code.group(1))
                code_val = inline_codes[code_idx] if code_idx < len(inline_codes) else csp
                r = paragraph.add_run(code_val)
                r.font.name = 'Consolas'
                r.font.size = Pt(base_font_size - 0.5)
                r.font.color.rgb = RGBColor(30, 27, 75)
            else:
                r = paragraph.add_run(csp)
                r.font.size = Pt(base_font_size)
                if is_bold:
                    r.bold = True


# ── BUILD NATIVE DOCX QUESTION PAPER ──────────────────────────────────────────
def _render_question_text_docx(doc, text_content, q_prefix=None, marks_badge=None, base_indent_mm=0):
    """
    Renders question/subquestion text into Word docx with strict preservation
    of whitespace and monospace font for Computer Programming code (Python, Java, C++, SQL, HTML),
    native Word tables for Accountancy/Commerce/Economics, and clean Unicode formatting
    for Math, Physics, and Chemistry equations.
    Returns the last Paragraph added (or None) so callers can link subsequent elements.
    """
    if not text_content:
        return None

    text_str = str(text_content).strip()
    last_para = None

    # Step 1: Split into code blocks (```...```) and non-code segments
    code_block_pattern = re.compile(r'```(?:[a-zA-Z0-9_+-]+)?\s*\n?(.*?)\n?```', re.DOTALL)
    parts = []
    last_end = 0
    for match in code_block_pattern.finditer(text_str):
        s_idx, e_idx = match.span()
        if s_idx > last_end:
            parts.append(('text', text_str[last_end:s_idx]))
        parts.append(('code', match.group(1)))
        last_end = e_idx
    if last_end < len(text_str):
        parts.append(('text', text_str[last_end:]))
    if not parts:
        parts = [('text', text_str)]

    is_first_para = True
    table_pattern = re.compile(r'(\|.+?\|\s*\n\|[-| :]+\|\s*\n(?:\|.*?\|\s*(?:\n|$))+)')

    for p_type, content in parts:
        if p_type == 'code':
            # Code block - preserve exact whitespace, indent, and Consolas monospace font
            code_lines = content.split('\n')
            for c_line in code_lines:
                p_code = doc.add_paragraph()
                last_para = p_code
                p_code.paragraph_format.left_indent = Mm(base_indent_mm + 8)
                p_code.paragraph_format.space_before = Pt(0)
                p_code.paragraph_format.space_after = Pt(0)
                p_code.paragraph_format.line_spacing = 1.0

                r_c = p_code.add_run(c_line if c_line else " ")
                r_c.font.name = 'Consolas'
                r_c.font.size = Pt(9.5)
                r_c.font.color.rgb = RGBColor(15, 23, 42)
            continue

        # Step 2: In text blocks, check for markdown tables (Accountancy / Economics / Science)
        tbl_matches = list(table_pattern.finditer(content))
        if not tbl_matches:
            # Plain text lines
            lines = content.split('\n')
            for line in lines:
                line_str = line.rstrip()
                if not line_str and not is_first_para:
                    continue

                p = doc.add_paragraph()
                last_para = p
                if base_indent_mm > 0:
                    p.paragraph_format.left_indent = Mm(base_indent_mm)
                p.paragraph_format.space_before = Pt(4 if is_first_para else 1)
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.line_spacing = 1.15

                if is_first_para and q_prefix:
                    r_pfx = p.add_run(q_prefix)
                    r_pfx.bold = True
                    r_pfx.font.size = Pt(10)
                    is_first_para = False

                _add_formatted_runs_docx(p, line_str, base_font_size=10)
        else:
            # Segment content by tables
            sub_segments = []
            t_last_end = 0
            for tm in tbl_matches:
                t_s, t_e = tm.span()
                if t_s > t_last_end:
                    sub_segments.append(('plain', content[t_last_end:t_s]))
                sub_segments.append(('table', tm.group(0)))
                t_last_end = t_e
            if t_last_end < len(content):
                sub_segments.append(('plain', content[t_last_end:]))

            for seg_type, seg_content in sub_segments:
                if seg_type == 'plain':
                    lines = seg_content.split('\n')
                    for line in lines:
                        line_str = line.rstrip()
                        if not line_str and not is_first_para:
                            continue
                        p = doc.add_paragraph()
                        last_para = p
                        if base_indent_mm > 0:
                            p.paragraph_format.left_indent = Mm(base_indent_mm)
                        p.paragraph_format.space_before = Pt(4 if is_first_para else 1)
                        p.paragraph_format.space_after = Pt(2)
                        p.paragraph_format.line_spacing = 1.15

                        if is_first_para and q_prefix:
                            r_pfx = p.add_run(q_prefix)
                            r_pfx.bold = True
                            r_pfx.font.size = Pt(10)
                            is_first_para = False

                        _add_formatted_runs_docx(p, line_str, base_font_size=10)
                else:
                    # Render native Word table
                    tbl_lines = [tl.strip() for tl in seg_content.strip().split('\n') if tl.strip()]
                    if len(tbl_lines) >= 2:
                        raw_headers = [c.strip() for c in tbl_lines[0].split('|')[1:-1]]
                        raw_rows = [[c.strip() for c in rl.split('|')[1:-1]] for rl in tbl_lines[2:]]
                        
                        tbl = doc.add_table(rows=len(raw_rows) + 1, cols=len(raw_headers))
                        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                        tbl.style = 'Table Grid'
                        
                        # Headers
                        for c_idx, h_text in enumerate(raw_headers):
                            cell = tbl.cell(0, c_idx)
                            cell_p = cell.paragraphs[0]
                            cell_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            cell_p.paragraph_format.space_before = Pt(2)
                            cell_p.paragraph_format.space_after = Pt(2)
                            r_h = cell_p.add_run(h_text)
                            r_h.bold = True
                            r_h.font.size = Pt(9.5)
                        
                        # Data rows
                        for r_idx, r_data in enumerate(raw_rows):
                            for c_idx, cell_text in enumerate(r_data):
                                if c_idx < len(raw_headers):
                                    cell = tbl.cell(r_idx + 1, c_idx)
                                    cell_p = cell.paragraphs[0]
                                    cell_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                                    cell_p.paragraph_format.space_before = Pt(2)
                                    cell_p.paragraph_format.space_after = Pt(2)
                                    _add_formatted_runs_docx(cell_p, cell_text, base_font_size=9)
                        
                        # Space after table
                        p_space = doc.add_paragraph()
                        last_para = p_space
                        p_space.paragraph_format.space_before = Pt(0)
                        p_space.paragraph_format.space_after = Pt(4)

    if marks_badge:
        p_badge = doc.add_paragraph()
        last_para = p_badge
        if base_indent_mm > 0:
            p_badge.paragraph_format.left_indent = Mm(base_indent_mm)
        p_badge.paragraph_format.space_before = Pt(0)
        p_badge.paragraph_format.space_after = Pt(2)
        r_mb = p_badge.add_run(marks_badge)
        r_mb.bold = True
        r_mb.font.size = Pt(8.5)
        r_mb.font.color.rgb = RGBColor(100, 116, 139)

    return last_para


def create_paper_docx(paper_data, meta, output_docx_path):
    """
    Build a professionally formatted official DOCX question paper using python-docx.
    Includes: Logo, Institute Name, Address, Academic Session, Class, Subject,
    Topic (conditionally omitted if full/whole syllabus), MM, Time, and exact code formatting.
    """
    doc = docx.Document()

    # A4 Page Setup
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(14)
        section.bottom_margin = Mm(14)
        section.left_margin = Mm(16)
        section.right_margin = Mm(16)

    meta_info = meta or {}
    school_name = meta_info.get('school_name') or 'RRB Group of Schools'
    school_address = meta_info.get('school_address') or ''
    academic_session = meta_info.get('academic_session') or ''
    exam_type = meta_info.get('exam_type') or 'Unit Test'
    paper_type = meta_info.get('paper_type') or 'Descriptive Paper'
    is_graded = meta_info.get('is_graded') if 'is_graded' in meta_info else (paper_type in ('Descriptive Paper', 'DPP'))
    class_ = meta_info.get('class') or 'General'
    subject = meta_info.get('subject') or 'Subject'
    topic = meta_info.get('topic') or meta_info.get('topics') or meta_info.get('chapter') or ''
    is_full_syllabus = meta_info.get('full_syllabus') in (True, 'yes', 'true', '1')
    duration = meta_info.get('duration') or '3 Hours'
    max_marks = meta_info.get('max_marks') or '100'
    teacher_name = meta_info.get('teacher_name') or 'Faculty'

    # A4 Page Setup and Running Header for multi-page papers (100-200 questions)
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(14)
        section.bottom_margin = Mm(14)
        section.left_margin = Mm(16)
        section.right_margin = Mm(16)
        section.different_first_page_header_footer = True

        # Running header for pages 2+
        hdr = section.header
        if hdr.paragraphs:
            p_hdr = hdr.paragraphs[0]
            p_hdr.text = ""
            p_hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            r_h = p_hdr.add_run(f"{school_name}  |  {paper_type.upper()} — Class {class_} {subject.upper()}")
            r_h.font.size = Pt(8.5)
            r_h.font.color.rgb = RGBColor(140, 140, 140)

        # Running footer
        ftr = section.footer
        if ftr.paragraphs:
            p_ftr = ftr.paragraphs[0]
            p_ftr.text = ""
            p_ftr.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r_f = p_ftr.add_run(f"{paper_type}  ·  RRB CBT School System")
            r_f.font.size = Pt(8)
            r_f.font.color.rgb = RGBColor(150, 150, 150)

    # 1. Logo (Optional)
    logo_file = meta_info.get('logo_path')
    if logo_file:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        cand_paths = [
            logo_file,
            os.path.join(script_dir, logo_file),
            os.path.join(script_dir, 'static', logo_file),
            os.path.join(script_dir, 'static', 'logo.png')
        ]
        for cp in cand_paths:
            if cp and os.path.exists(cp) and os.path.getsize(cp) > 0:
                try:
                    p_logo = doc.add_paragraph()
                    p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_logo.paragraph_format.space_after = Pt(2)
                    doc.add_picture(cp, height=Inches(0.85))
                    break
                except Exception:
                    pass

    # 2. Institute Name
    p_school = doc.add_paragraph()
    p_school.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_school = p_school.add_run(school_name.upper())
    r_school.bold = True
    r_school.font.size = Pt(16)
    r_school.font.color.rgb = RGBColor(30, 27, 75)

    # 3. Address
    if school_address:
        p_addr = doc.add_paragraph()
        p_addr.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_addr = p_addr.add_run(school_address)
        r_addr.font.size = Pt(9.5)
        r_addr.font.color.rgb = RGBColor(100, 116, 139)

    # 4. Paper Type / Exam Type & Academic Session
    p_exam = doc.add_paragraph()
    p_exam.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if paper_type and paper_type.lower() != exam_type.lower():
        exam_line = f"{paper_type.upper()} — {exam_type.upper()}"
    else:
        exam_line = f"{(paper_type or exam_type).upper()}"
    if academic_session:
        exam_line += f" (Academic Session: {academic_session})"
    r_exam = p_exam.add_run(exam_line)
    r_exam.bold = True
    r_exam.font.size = Pt(11)

    # 5. Class & Subject
    p_cls = doc.add_paragraph()
    p_cls.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_cls = p_cls.add_run(f"CLASS: {class_}  |  SUBJECT: {subject.upper()}")
    r_cls.bold = True
    r_cls.font.size = Pt(11)
    r_cls.font.color.rgb = RGBColor(30, 27, 75)

    # 6. Topic (Only included if NOT whole/full syllabus)
    norm_topic = str(topic).strip().lower()
    if not is_full_syllabus and topic and norm_topic not in ('full syllabus', 'complete syllabus', 'all chapters', 'whole syllabus', 'none', ''):
        p_top = doc.add_paragraph()
        p_top.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_top = p_top.add_run(f"TOPIC / CHAPTER: {topic}")
        r_top.bold = True
        r_top.font.size = Pt(10)
        r_top.font.color.rgb = RGBColor(71, 85, 105)

    # 7. Meta Table (Time Allowed, Maximum Marks / MM)
    tbl = doc.add_table(rows=2, cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl.columns[0].width = Mm(88)
    tbl.columns[1].width = Mm(88)

    cell_00 = tbl.cell(0, 0)
    p_00 = cell_00.paragraphs[0]
    r_00 = p_00.add_run(f"Time Allowed: {duration}")
    r_00.bold = True
    r_00.font.size = Pt(9.5)

    cell_01 = tbl.cell(0, 1)
    p_01 = cell_01.paragraphs[0]
    p_01.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if is_graded and max_marks:
        r_01 = p_01.add_run(f"Maximum Marks (MM): {max_marks}")
        r_01.bold = True
        r_01.font.size = Pt(9.5)
    else:
        p_01.add_run("").font.size = Pt(9.5)

    cell_10 = tbl.cell(1, 0)
    p_10 = cell_10.paragraphs[0]
    p_10.add_run(f"Teacher: {teacher_name}").font.size = Pt(9)

    cell_11 = tbl.cell(1, 1)
    p_11 = cell_11.paragraphs[0]
    p_11.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    import datetime
    p_11.add_run(f"Date: {datetime.datetime.now().strftime('%d/%m/%Y')}").font.size = Pt(9)

    # Divider Line
    p_div = doc.add_paragraph()
    p_div.paragraph_format.space_before = Pt(4)
    p_div.paragraph_format.space_after = Pt(8)
    r_div = p_div.add_run("―" * 60)
    r_div.font.color.rgb = RGBColor(200, 200, 200)

    # Sections and Questions
    failed_diagrams = 0
    if isinstance(paper_data, dict) and 'sections' in paper_data:
        for sec in paper_data.get('sections', []):
            label = sec.get('section_label', 'Section')
            title = sec.get('section_title', '')
            instruction = sec.get('instruction', '')
            marks_per_q = sec.get('marks_per_question', 1)

            # Section Banner (keep_with_next prevents orphaned header at page bottom)
            p_sec = doc.add_paragraph()
            p_sec.paragraph_format.space_before = Pt(12)
            p_sec.paragraph_format.space_after = Pt(2)
            p_sec.paragraph_format.keep_with_next = True
            r_sec = p_sec.add_run(f"{label}: {title}")
            r_sec.bold = True
            r_sec.font.size = Pt(11)
            r_sec.font.color.rgb = RGBColor(30, 27, 75)

            if instruction:
                p_inst = doc.add_paragraph()
                p_inst.paragraph_format.space_after = Pt(6)
                p_inst.paragraph_format.keep_with_next = True
                r_inst = p_inst.add_run(f"Note: {instruction}")
                r_inst.italic = True
                r_inst.font.size = Pt(9)
                r_inst.font.color.rgb = RGBColor(100, 116, 139)

            # Questions
            for q in sec.get('questions', []):
                q_num = q.get('number', '')
                q_text = q.get('question', '')

                marks_badge_val = f"[{marks_per_q}M]" if is_graded else None
                last_q_para = _render_question_text_docx(
                    doc=doc,
                    text_content=q_text,
                    q_prefix=f"Q{q_num}. ",
                    marks_badge=marks_badge_val,
                    base_indent_mm=0
                )

                # Offline 2D Diagram (`diagram` field) vs existing Image / Placeholder pipeline
                diag_spec = q.get('diagram') or q.get('diagram_json')
                if diag_spec:
                    from docx_diagrams import add_diagram_below
                    if not add_diagram_below(doc, last_q_para, diag_spec, context_info=f"Q{q_num}"):
                        failed_diagrams += 1
                else:
                    # Question Image or Placeholder (unchanged legacy behaviour)
                    img_path = q.get('image_path')
                    placeholder = q.get('image_placeholder')

                    if img_path and os.path.exists(img_path) and os.path.getsize(img_path) > 0:
                        try:
                            p_img = doc.add_paragraph()
                            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            p_img.paragraph_format.space_before = Pt(4)
                            p_img.paragraph_format.space_after = Pt(6)
                            doc.add_picture(img_path, width=Inches(3.2))
                        except Exception as e:
                            logger.error(f"Error inserting picture in docx: {e}")
                            insert_placeholder(doc, f"Diagram for Q{q_num}")
                    elif placeholder:
                        insert_placeholder(doc, placeholder)
                    elif q.get('needs_image'):
                        insert_placeholder(doc, f"Diagram for Q{q_num}")

                # Options (for MCQ)
                opts = q.get('options', [])
                if opts:
                    for opt in opts:
                        _render_question_text_docx(
                            doc=doc,
                            text_content=opt,
                            base_indent_mm=8
                        )

                # Sub-questions
                sub_qs = q.get('sub_questions', [])
                if sub_qs:
                    for i, sq in enumerate(sub_qs):
                        sq_text = sq if isinstance(sq, str) else sq.get('question', '')
                        _render_question_text_docx(
                            doc=doc,
                            text_content=sq_text,
                            q_prefix=f"({chr(97+i)}) ",
                            base_indent_mm=8
                        )

    # Footer

    p_end = doc.add_paragraph()
    p_end.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_end.paragraph_format.space_before = Pt(24)
    r_end = p_end.add_run("*** End of Question Paper ***\nGenerated by RRB CBT  ·  Developed by Gaurav Shukla & Team")
    r_end.italic = True
    r_end.font.size = Pt(8.5)
    r_end.font.color.rgb = RGBColor(140, 140, 140)


    out_dir = os.path.dirname(output_docx_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    if isinstance(meta, dict):
        meta['_failed_diagrams'] = failed_diagrams
    if isinstance(paper_data, dict):
        paper_data['_diagram_failures'] = max(int(paper_data.get('_diagram_failures') or 0), failed_diagrams)

    doc.save(output_docx_path)
    return output_docx_path

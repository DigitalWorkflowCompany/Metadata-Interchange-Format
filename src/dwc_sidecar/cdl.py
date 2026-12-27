"""ASC CDL + AMF-embedded CDL extraction.

Returns a unified dict:
  { "id": str|None, "description": str|None,
    "slope":  (r,g,b), "offset": (r,g,b), "power": (r,g,b),
    "saturation": float }

extract_cdl_from_amf() returns a list of such dicts (an AMF can carry multiple
lookTransforms, each with its own SOP/Sat and an 'applied' flag).
"""
import math
from pathlib import Path
# defusedxml (if installed) hardens against entity-expansion / external-entity
# attacks in attacker-supplied CDL/AMF files. Stdlib ElementTree on CPython
# ≥3.8 already refuses entity expansion — this is defence-in-depth.
try:
    from defusedxml import ElementTree as ET  # type: ignore[import-not-found]
except ImportError:
    import xml.etree.ElementTree as ET


# ASC_SOP and ASC_SAT are the v1.01 schema's alternative names. SATNode is not in the
# schema, but some tools write it.
SOP_NAMES = ("SOPNode", "ASC_SOP")
SAT_NAMES = ("SatNode", "SATNode", "ASC_SAT")


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _triple(text: str):
    parts = text.split()
    if len(parts) != 3:
        raise ValueError(f"expected 3 floats, got: {text!r}")
    return tuple(float(p) for p in parts)


def _find(elem, local_name: str):
    for e in elem.iter():
        if _strip_ns(e.tag) == local_name:
            return e
    return None


def _find_any(elem, *names):
    """First descendant whose local name matches any of `names`."""
    for e in elem.iter():
        if _strip_ns(e.tag) in names:
            return e
    return None


def _extract_sop_sat(node) -> dict:
    """SOP and saturation, checked against the ASC CDL v1.01 rules.

    An absent node means identity for that part, but not both. A node that is
    present must be complete. Raises ValueError for anything else.
    """
    sop = _find_any(node, *SOP_NAMES)
    sat = _find_any(node, *SAT_NAMES)
    if sop is None and sat is None:
        raise ValueError("no SOPNode or SatNode found")
    def _t(leaf): return leaf.text if leaf is not None and leaf.text else ""
    slope, offset, power, saturation = (1.0,) * 3, (0.0,) * 3, (1.0,) * 3, 1.0
    if sop is not None:
        slope  = _triple(_t(_find_any(sop, "Slope",  "slope")))
        offset = _triple(_t(_find_any(sop, "Offset", "offset")))
        power  = _triple(_t(_find_any(sop, "Power",  "power")))
    if sat is not None:
        text = _t(_find_any(sat, "Saturation", "saturation")).strip()
        if not text:
            raise ValueError("saturation node has no Saturation value")
        saturation = float(text)
    if not all(map(math.isfinite, (*slope, *offset, *power, saturation))):
        raise ValueError("CDL values must be finite")
    if min(slope) < 0 or min(power) <= 0 or saturation < 0:
        raise ValueError("CDL out of range: slope and saturation must be >= 0, power > 0")
    return {"slope": slope, "offset": offset, "power": power,
            "saturation": saturation}


def parse_cdls(path: Path) -> list[dict]:
    """Every correction in an ASC CDL/CCC/CC file, in document order.

    Raises ValueError if there are none, or if any of them is invalid.
    """
    corrections = [e for e in ET.parse(path).getroot().iter()
                   if _strip_ns(e.tag) == "ColorCorrection"]
    if not corrections:
        raise ValueError("no ColorCorrection found")
    out = []
    for cc in corrections:
        desc_el = _find(cc, "Description")
        out.append({
            "id":          cc.attrib.get("id"),
            "description": (desc_el.text.strip() if (desc_el is not None and desc_el.text) else None),
            **_extract_sop_sat(cc),
        })
    return out


def parse_cdl(path: Path) -> dict:
    """The correction in a file that holds exactly one.

    Raises ValueError for a collection of several, rather than guessing which
    one the caller means. Use parse_cdls() for those.
    """
    corrections = parse_cdls(path)
    if len(corrections) != 1:
        raise ValueError(f"expected one ColorCorrection, found {len(corrections)}")
    return corrections[0]


def extract_cdl_from_amf(path: Path) -> list[dict]:
    """Return every <lookTransform> in an AMF that carries a CDL (SOP, saturation or
    both), with its 'applied' flag and description. Raises ValueError if one of them is invalid."""
    root = ET.parse(path).getroot()
    out = []
    for e in root.iter():
        if _strip_ns(e.tag) != "lookTransform":
            continue
        if _find_any(e, *SOP_NAMES, *SAT_NAMES) is None:
            continue
        applied_attr = e.attrib.get("applied", "true").lower()
        desc_el = _find(e, "description")
        out.append({
            "applied":     applied_attr == "true",
            "description": (desc_el.text.strip() if (desc_el is not None and desc_el.text) else None),
            "id":          None,
            **_extract_sop_sat(e),
        })
    return out


def serialize_cdl(cdl: dict) -> str:
    """Serialise back to canonical ASC CDL XML (for round-trip tests)."""
    def fmt(t): return f"{t[0]:.6f} {t[1]:.6f} {t[2]:.6f}"
    id_attr  = f' id="{cdl["id"]}"' if cdl.get("id") else ""
    desc_el  = f"            <Description>{cdl['description']}</Description>\n" if cdl.get("description") else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ColorDecisionList xmlns="urn:ASC:CDL:v1.2">\n'
        '    <ColorDecision>\n'
        f'        <ColorCorrection{id_attr}>\n'
        f"{desc_el}"
        '            <SOPNode>\n'
        f'                <Slope>{fmt(cdl["slope"])}</Slope>\n'
        f'                <Offset>{fmt(cdl["offset"])}</Offset>\n'
        f'                <Power>{fmt(cdl["power"])}</Power>\n'
        '            </SOPNode>\n'
        '            <SatNode>\n'
        f'                <Saturation>{cdl["saturation"]:.6f}</Saturation>\n'
        '            </SatNode>\n'
        '        </ColorCorrection>\n'
        '    </ColorDecision>\n'
        '</ColorDecisionList>\n'
    )


def cdl_values_equal(a: dict, b: dict, tol: float = 1e-5) -> bool:
    """SOP+Sat value equality within a small float tolerance."""
    def close(x, y): return all(abs(i - j) <= tol for i, j in zip(x, y))
    return (close(a["slope"], b["slope"]) and
            close(a["offset"], b["offset"]) and
            close(a["power"], b["power"]) and
            abs(a["saturation"] - b["saturation"]) <= tol)

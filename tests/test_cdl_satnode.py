"""The ASC CDL v1.01 schema spells the element SatNode; some tools write SATNode."""
import pytest

from dwc_sidecar.cdl import parse_cdl, serialize_cdl

CDL = {"id": "A001C001", "description": None, "slope": (1.1, 0.95, 1.02),
       "offset": (0.01, -0.02, 0.005), "power": (0.9, 1.05, 1.0), "saturation": 0.8}


def test_writes_schema_spelling():
    xml = serialize_cdl(CDL)
    assert "<SatNode>" in xml and "</SatNode>" in xml
    assert "SATNode" not in xml


@pytest.mark.parametrize("spelling", ["SatNode", "SATNode"])
def test_reads_both_spellings(spelling, tmp_path):
    path = tmp_path / "a.cdl"
    path.write_text(serialize_cdl(CDL).replace("SatNode", spelling))
    assert parse_cdl(path)["saturation"] == pytest.approx(0.8)

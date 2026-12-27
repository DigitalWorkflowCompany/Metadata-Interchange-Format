"""What the CDL reader accepts: the ASC CDL v1.01 rules, one correction or many."""
import pytest

from dwc_sidecar.cdl import extract_cdl_from_amf, parse_cdl, parse_cdls

SOP = "<SOPNode><Slope>1.1 0.95 1.02</Slope><Offset>0.01 -0.02 0.005</Offset><Power>0.9 1.05 1.0</Power></SOPNode>"
SAT = "<SatNode><Saturation>0.8</Saturation></SatNode>"

INVALID = [
    pytest.param("", id="neither node"),
    pytest.param(SOP.replace("<Power>0.9 1.05 1.0</Power>", ""), id="power missing"),
    pytest.param(SOP.replace("1.1 0.95 1.02", "1.1 0.95"), id="two numbers"),
    pytest.param(SOP.replace("1.1", "-1.1"), id="negative slope"),
    pytest.param(SOP.replace("0.9 ", "0 "), id="zero power"),
    pytest.param(SOP.replace("0.01", "inf"), id="infinite offset"),
    pytest.param(SOP + SAT.replace("0.8", "-0.8"), id="negative saturation"),
    pytest.param(SOP + SAT.replace("0.8", "nan"), id="NaN saturation"),
    pytest.param(SOP + SAT.replace("0.8", ""), id="empty saturation"),
    pytest.param(SOP + "<SatNode/>", id="saturation missing"),
]


@pytest.fixture
def write(tmp_path):
    def _write(xml):
        path = tmp_path / "a.xml"
        path.write_text(xml)
        return path
    return _write


def cc(body, cid="a"):
    return f'<ColorCorrection id="{cid}">{body}</ColorCorrection>'


def test_absent_sop_is_identity(write):
    c = parse_cdl(write(cc(SAT)))
    assert (c["slope"], c["offset"], c["power"]) == ((1, 1, 1), (0, 0, 0), (1, 1, 1))
    assert c["saturation"] == 0.8


def test_absent_saturation_is_identity(write):
    c = parse_cdl(write(cc(SOP)))
    assert c["slope"] == (1.1, 0.95, 1.02) and c["saturation"] == 1.0


def test_offset_may_be_negative_and_slope_and_saturation_zero(write):
    c = parse_cdl(write(cc(SOP.replace("1.1", "0") + SAT.replace("0.8", "0"))))
    assert c["slope"][0] == 0 and c["offset"][1] == -0.02 and c["saturation"] == 0


@pytest.mark.parametrize("body", INVALID)
def test_invalid_correction_is_rejected(body, write):
    with pytest.raises(ValueError):
        parse_cdl(write(cc(body)))


def test_every_correction_in_a_collection_is_read(write):
    path = write(f'<ColorCorrectionCollection>{cc(SOP + SAT)}{cc(SAT, "b")}</ColorCorrectionCollection>')
    assert [(c["id"], c["slope"][0]) for c in parse_cdls(path)] == [("a", 1.1), ("b", 1.0)]
    with pytest.raises(ValueError, match="found 2"):
        parse_cdl(path)   # must not pick one silently


def test_schema_alternative_names_are_read(write):
    c = parse_cdl(write(cc((SOP + SAT).replace("SOPNode", "ASC_SOP").replace("SatNode", "ASC_SAT"))))
    assert c["slope"] == (1.1, 0.95, 1.02) and c["saturation"] == 0.8


def test_no_correction_is_rejected(write):
    with pytest.raises(ValueError, match="no ColorCorrection"):
        parse_cdls(write("<ColorDecisionList/>"))


def test_invalid_amf_look_is_reported_not_dropped(write):
    good = f"<lookTransform>{SOP}{SAT}</lookTransform>"
    assert len(extract_cdl_from_amf(write(f"<amf>{good}<lookTransform/></amf>"))) == 1
    with pytest.raises(ValueError):
        extract_cdl_from_amf(write(f"<amf>{good}{good.replace('1.1', '-1.1')}</amf>"))


@pytest.mark.parametrize("sat", [SAT, SAT.replace("SatNode", "SATNode"), SAT.replace("SatNode", "ASC_SAT")])
def test_amf_look_with_only_saturation_is_read(write, sat):
    looks = extract_cdl_from_amf(write(f"<amf><lookTransform applied='false'>{sat}</lookTransform></amf>"))
    assert [(c["slope"], c["saturation"], c["applied"]) for c in looks] == [((1, 1, 1), 0.8, False)]

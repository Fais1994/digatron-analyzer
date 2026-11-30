import numpy as np
import pytest

from digatron_analyzer.analysis import Settings, analyse
from digatron_analyzer.loader import load_files
from digatron_analyzer.report import export_excel

from make_sample import make


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    return make(str(d), cycles=3, split=2, overlap=50, hot_cycle=2)


@pytest.fixture(scope="module")
def result(sample):
    return analyse(load_files(sample))


def test_merge_sorts_and_dedups(sample, result):
    df = result.data.df
    assert df["timestamp"].is_monotonic_increasing
    assert df["timestamp"].is_unique
    assert any("duplicated" in w for w in result.data.warnings)
    assert set(df["source"]) == {"synthetic_part1.xlsx", "synthetic_part2.xlsx"}
    assert result.data.metadata["CellID"] == "SYNTH_CELL_1"


def test_steps_and_cycles(result):
    seg = result.segments
    assert len(seg) == 12  # 3 cycles x 4 steps
    assert list(seg["category"][:4]) == ["Rest", "Charge", "Rest", "Discharge"]
    assert list(result.cycles["Cycle"]) == [0, 1, 2]
    # CV charge ends on current cut-off, CC discharge on the voltage limit
    assert seg.loc[1, "end_reason"] == "Current cut-off (CV taper)"
    assert seg.loc[3, "end_reason"] == "Voltage limit"


def test_capacity_matches_instrument(result):
    seg = result.segments
    dis = seg[seg["category"] == "Discharge"]
    # re-integrated capacity within one sample (2 A * 1 s) of the instrument counter
    assert np.allclose(dis["ah"].abs(), dis["ah_instr"].abs(), atol=2 * 1.0 / 3600 + 1e-6)
    # capacity fade of 1 %/cycle is visible in retention
    ret = result.cycles["Capacity retention (%)"].to_numpy()
    assert ret[0] == pytest.approx(100)
    assert ret[1] < ret[0] and ret[2] < ret[1]


def test_coulombic_efficiency(result):
    ce = result.cycles["Coulombic eff. (%)"].dropna()
    assert ((ce > 80) & (ce < 105)).all()


def test_dcir(result):
    lab = "R @1s (mΩ)"
    d = result.dcir[result.dcir["Mode"] == "Discharge"]
    assert len(d) == 3
    assert d[lab].to_numpy() == pytest.approx(30.0, rel=0.1)  # synthetic R = 30 mΩ


def test_flags(result):
    f = result.flags
    assert not f.empty
    assert "Fast temperature rise" in set(f["Type"]) or "High temperature" in set(f["Type"])
    clean = analyse(result.data, Settings(temp_warn_c=200, temp_crit_c=300, dtdt_max_c_per_min=100))
    assert clean.flags[clean.flags["Severity"] != "Info"].empty


def test_report(result, tmp_path):
    out = tmp_path / "r.xlsx"
    export_excel(result, str(out), include_data=True)
    import pandas as pd
    sheets = pd.read_excel(out, sheet_name=None)
    assert {"Summary", "Steps", "Cycles", "DCIR", "Flags", "Metadata", "Data1"} <= set(sheets)

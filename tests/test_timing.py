import os
import time

from checks import timing as T
from tests.conftest import ROOT, run_check

CASES = ROOT / "regress" / "cases"


def ids(v, sev=None):
    return sorted(x["id"] for x in v if sev is None or x["severity"] == sev)


def vivado_row(wns, tns, whs, ths, extra=""):
    return f"""{extra}
| Design Timing Summary
| ---------------------

    WNS(ns)      TNS(ns)  TNS Failing Endpoints  TNS Total Endpoints      WHS(ns)      THS(ns)  THS Failing Endpoints  THS Total Endpoints
    -------      -------  ---------------------  -------------------      -------      -------  ---------------------  -------------------
    {wns}      {tns}                      0                  100      {whs}      {ths}                      0                  100
"""


def test_parse_vivado_fixture():
    d = T.parse_vivado((CASES / "timing-near-miss" / "timing_summary.rpt").read_text())
    assert d["wns"] == -0.012 and d["tns"] == -0.02 and d["whs"] == 0.071 and d["marker"] == "not met"
    assert d["checks"]["no_clock"] == 0 and len(d["checks"]) == 12


def test_vivado_pass_margin_and_fail(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("0.500", "0.000", "0.020", "0.000"))
    v = T.check([r])
    assert ids(v, "error") == [] and ids(v, "warning") == ["timing.hold-margin"]
    r.write_text(vivado_row("-0.200", "-3.100", "-0.050", "-0.400"))
    assert ids(T.check([r]), "error") == ["timing.hold", "timing.setup"]


def test_thresholds_from_config(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("0.100", "0.000", "0.300", "0.000"))
    assert "timing.setup" in ids(T.check([r], {"wns_min_ns": 0.2}))
    assert ids(T.check([r], {"margin_ns": 0.0})) == []


def test_tns_threshold_only_when_wns_passes(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("0.100", "-0.500", "0.300", "0.000"))
    assert "timing.tns" in ids(T.check([r], {"margin_ns": 0.0}))


def test_check_timing_counts(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("1.0", "0.0", "1.0", "0.0", "1. checking no_clock (2)\n4. checking "
                            "unconstrained_internal_endpoints (5)\n5. checking no_input_delay (3)\n9. checking loops (1)"))
    v = T.check([r])
    assert {"timing.no-clock", "timing.unconstrained-endpoints", "timing.loops"} <= set(ids(v, "error"))
    assert "timing.io-delay-missing" in ids(v, "warning")
    assert "timing.io-delay-missing" in ids(T.check([r], {"io_delay_severity": "error"}), "error")


def test_no_constraints_and_na_values(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("NA", "NA", "NA", "NA", "There are no user specified timing constraints."))
    v = T.check([r])
    assert {"timing.no-constraints", "timing.report-unparsed"} <= set(ids(v))


def test_missing_empty_and_unknown_reports(tmp_path):
    assert ids(T.check([])) == ["timing.report-missing"]
    assert ids(T.check([tmp_path / "none.rpt"])) == ["timing.report-missing"]
    e = tmp_path / "empty.rpt"
    e.write_text("")
    assert ids(T.check([e])) == ["timing.report-unparsed"]


def test_stale_report_and_missing_stamp(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("1.0", "0.0", "1.0", "0.0"))
    old = time.time() - 100
    os.utime(r, (old, old))
    s = tmp_path / "run_start.stamp"
    s.write_text("")
    assert ids(T.check([r], newer_than=s)) == ["timing.report-stale"]
    assert "timing.stamp-missing" in ids(T.check([r], newer_than=tmp_path / "nostamp"))


def test_marker_mismatch(tmp_path):
    r = tmp_path / "t.rpt"
    r.write_text(vivado_row("1.0", "0.0", "1.0", "0.0", "Timing constraints are not met."))
    assert ids(T.check([r])) == ["timing.marker-mismatch"]


def test_libero_reports():
    d = CASES / "hold-violation"
    mx, mn = d / "top_max_timing_violations.rpt", d / "top_min_timing_violations.rpt"
    assert T.parse_libero(mn.read_text())["slacks"] == [-0.105, -0.084]
    v = T.check([mx, mn])
    assert ids(v) == ["timing.hold"] and "-0.105" in v[0]["message"]
    assert ids(T.check([mx])) == ["timing.hold-unchecked"]
    assert ids(T.check([mx], {"require_hold": False})) == []


def test_libero_without_marker_is_unparsed(tmp_path):
    r = tmp_path / "max.rpt"
    r.write_text("Timing Violation Report Max Delay Analysis\nSmartTime Version 2023.2\n")
    assert "timing.report-unparsed" in ids(T.check([r]))


def test_cli_config_validation(tmp_path):
    cfg = tmp_path / "t.toml"
    cfg.write_text("[timing]\nwns_minimum = 0\n")
    code, out = run_check("timing.py", "--report", CASES / "timing-pass" / "timing_summary.rpt", "--config", cfg)
    assert code == 2 and "unknown [timing] key" in out
    code, out = run_check("timing.py", "--report", CASES / "timing-pass" / "timing_summary.rpt")
    assert code == 0 and "PASS timing" in out

import pytest

from checks import logscan as L
from checks.common import CheckError
from tests.conftest import ROOT, run_check


def ids(v, sev=None):
    return sorted(x["id"] for x in v if sev is None or x["severity"] == sev)


def log(tmp_path, text, name="run.log"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_generic_rules(tmp_path):
    p = log(tmp_path, "WARNING: [Synth 8-327] inferring latch for variable 'q'\n"
            "CRITICAL WARNING: [Synth 8-3352] multi-driven net x with 1st driver pin y\n"
            "%Warning-LATCH: rtl/a.sv:3: Latch inferred for signal 'b'\n"
            "%Warning-BLKANDNBLK: rtl/a.sv:9: Unsupported: Blocked and non-blocking assignments to same variable\n"
            "%Warning-WIDTH: rtl/a.sv:5: Operator ASSIGN expects 8 bits\n"
            "ERROR: [Synth 8-4445] could not open $readmem data file 'coef.mem'\n"
            "There are 0 register/latch pins with no clock.\n")
    v = L.scan([p], ["generic", "oem/amd_vivado"])
    assert ids(v, "error") == ["log.blocking-nonblocking-mix", "log.latch-inferred", "log.latch-inferred",
                               "log.memory-init-missing", "log.multi-driven"]
    assert ids(v, "warning") == ["log.width-mismatch"]
    assert all(x["location"]["rule_source"].startswith("rules/") for x in v)


def test_vivado_oem_rules_and_fallback(tmp_path):
    p = log(tmp_path, "There are 3 register/latch pins with no clock driven by root clock pin: clk_div_reg/Q\n"
            "CRITICAL WARNING: [Timing 38-313] There are no user specified timing constraints.\n"
            "CRITICAL WARNING: [DRC UCIO-1] Unconstrained Logical Port: 2 out of 9 logical ports\n"
            "CRITICAL WARNING: [Vivado 12-1411] something new\n"
            "ERROR: [Common 17-69] Command failed\n")
    v = L.scan([p], ["generic", "oem/amd_vivado"])
    assert ids(v, "error") == ["log.vivado-error", "log.vivado-no-clock", "log.vivado-no-constraints",
                               "log.vivado-unconstrained-io"]
    assert ids(v, "warning") == ["log.vivado-critical-warning"]


def test_libero_rules(tmp_path):
    p = log(tmp_path, "@W: Found inferred clock top|clk_div with period 10.00ns.\n@E: CG389 something failed\n"
            "@W: CL118 Latch generated from always block for signal q\n")
    v = L.scan([p], ["generic", "oem/microchip_libero"])
    assert ids(v) == ["log.latch-inferred", "log.libero-error", "log.libero-inferred-clock"]


def test_waivers(tmp_path):
    p = log(tmp_path, "%Warning-WIDTH: a.sv:5: truncation of rd_count\n%Warning-LATCH: a.sv:9: Latch inferred\n")
    w = log(tmp_path, '[[waive]]\nrule = "log.width-mismatch"\nmatch = "rd_count"\nreason = "reviewed"\n'
            '[[waive]]\nrule = "log.latch-inferred"\nmatch = "Latch"\nreason = "nope"\n'
            '[[waive]]\nrule = "log.width-mismatch"\nmatch = "x"\n', "w.toml")
    v = L.scan([p], ["generic"], w)
    assert ids(v, "info") == ["log.width-mismatch"]
    assert ids(v, "error") == ["log.bad-waiver", "log.latch-inferred"]
    assert "NOT waivable" in next(x for x in v if x["id"] == "log.latch-inferred")["message"]


def test_project_table_overrides_generic(tmp_path):
    p = log(tmp_path, "%Warning-WIDTH: a.sv:5\n")
    t = log(tmp_path, '[[rule]]\nid = "log.width-mismatch"\nseverity = "error"\npattern = "%Warning-WIDTH"\n',
            "proj_rules.toml")
    assert ids(L.scan([p], ["generic", str(t)]), "error") == ["log.width-mismatch"]


def test_positive_evidence(tmp_path):
    assert ids(L.scan([tmp_path / "none.log"], ["generic"])) == ["log.missing"]
    assert ids(L.scan([log(tmp_path, "  \n")], ["generic"])) == ["log.empty"]
    p = log(tmp_path, "INFO: started\n")
    assert ids(L.scan([p], ["generic"], require=["synth_design completed successfully"])) == \
        ["log.completion-marker-missing"]


def test_cap_per_rule(tmp_path):
    p = log(tmp_path, "%Warning-WIDTH: x\n" * 30)
    v = L.scan([p], ["generic"], max_per_rule=5)
    assert len(v) == 6 and "25 more" in v[-1]["message"]


def test_bad_rules_and_tiers(tmp_path):
    with pytest.raises(CheckError):
        L.load_rules(["oem/no_such_tool"])
    bad = log(tmp_path, '[[rule]]\nid = "x"\npattern = "("\n', "bad.toml")
    with pytest.raises(CheckError):
        L.load_rules([str(bad)])
    bad2 = log(tmp_path, '[[rule]]\nid = "x"\npattern = "a"\ncolour = "red"\n', "bad2.toml")
    with pytest.raises(CheckError):
        L.load_rules([str(bad2)])


def test_every_shipped_rules_table_loads():
    for t in ("generic", "oem/amd_vivado", "oem/microchip_libero"):
        rules = L.load_rules([t])
        assert rules and all(r.get("source") for r in rules)
        for r in rules:
            src = r["source"].split(" ")[0]
            assert (ROOT / src).exists(), f"{r['id']}: source {src} does not exist"


def test_cli(tmp_path):
    p = log(tmp_path, "%Warning-LATCH: a.sv:9: Latch inferred\n")
    code, out = run_check("logscan.py", "--log", p, "--tier", "generic", "--stage", "lint")
    assert code == 1 and "log.latch-inferred" in out

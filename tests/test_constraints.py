import json
from pathlib import Path

import pytest

from checks import constraints as C
from checks.common import CheckError
from tests.conftest import run_check

CLK = "create_clock -period 5 [get_ports sys_clk]\nset_property -dict {PACKAGE_PIN F12 IOSTANDARD LVCMOS33} [get_ports sys_clk]\n"


def ids(viols, sev=None):
    return sorted(v["id"] for v in viols if sev is None or v["severity"] == sev)


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def ports(tmp_path, text="sys_clk in clock\nled out\n"):
    return write(tmp_path, "ports.txt", text)


def test_tcl_words_and_statements():
    assert C.tcl_words('set_property -dict {PACKAGE_PIN A1 IOSTANDARD LVCMOS18} [get_ports {d[0]}]') == \
        ["set_property", "-dict", "PACKAGE_PIN A1 IOSTANDARD LVCMOS18", "[get_ports {d[0]}]"]
    st = list(C.statements("# c\nset_property PACKAGE_PIN A1 \\\n  [get_ports x] ;# tail\n\n"))
    assert st == [(2, "set_property PACKAGE_PIN A1    [get_ports x]")]
    assert C.get_ports_patterns("[get_ports {a b[1]}]") == ["a", "b[1]"]
    assert C.get_ports_patterns("[get_pins x]") is None


def test_clean_xdc_passes(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property PACKAGE_PIN AC13 [get_ports led]\n"
              "set_property IOSTANDARD LVCMOS18 [get_ports led]\n")
    assert ids(C.check([x], ku_banks, ports(tmp_path)), "error") == []


def test_bank_vcco_mismatch_and_bank_type(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property -dict {PACKAGE_PIN AC13 IOSTANDARD LVCMOS33} [get_ports led]\n")
    v = C.check([x], ku_banks, ports(tmp_path))
    assert "constraints.iostandard-vcco-mismatch" in ids(v)
    assert "constraints.iostandard-bank-type" in ids(v)
    mm = next(x for x in v if x["id"] == "constraints.iostandard-vcco-mismatch")
    assert mm["location"]["line"] == 3 and mm["location"]["pin"] == "AC13"
    assert mm["fix"][0]["params"]["value"] == "LVCMOS18" and mm["fix"][0]["mechanical"] is False


def test_duplicate_pin_and_multiple_pins(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property -dict {PACKAGE_PIN G12 IOSTANDARD LVCMOS33} [get_ports led]\n"
              "set_property -dict {PACKAGE_PIN G12 IOSTANDARD LVCMOS33} [get_ports led2]\n"
              "set_property PACKAGE_PIN F12 [get_ports led2]\n")
    v = C.check([x], ku_banks, ports(tmp_path, "sys_clk in clock\nled out\nled2 out\n"))
    assert ids(v, "error").count("constraints.duplicate-pin") == 2      # G12 and F12 each shared
    assert "constraints.port-multiple-pins" in ids(v)


def test_repeated_identical_assignment_has_mechanical_fix(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property PACKAGE_PIN AC13 [get_ports led]\n"
              "set_property IOSTANDARD LVCMOS18 [get_ports led]\nset_property PACKAGE_PIN AC13 [get_ports led]\n")
    v = C.check([x], ku_banks, ports(tmp_path))
    d = next(x for x in v if x["id"] == "constraints.duplicate-assignment")
    assert d["severity"] == "warning"
    f = d["fix"][0]
    assert f["action"] == "remove-line" and f["mechanical"] is True and f["confidence"] >= 0.7
    assert f["params"]["line"] == "5" and f["params"]["expect"] == "PACKAGE_PIN"
    assert f["touches"] == [f["params"]["file"]]


def test_differential_rules(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK +
              "set_property -dict {PACKAGE_PIN AC13 IOSTANDARD LVDS} [get_ports a_p]\n"
              "set_property -dict {PACKAGE_PIN AB12 IOSTANDARD LVDS} [get_ports b_p]\n")
    v = C.check([x], ku_banks, ports(tmp_path, "sys_clk in clock\na_p in\nb_p in\n"))
    assert {"constraints.diff-on-single-ended", "constraints.diff-on-n-pin"} <= set(ids(v))


def test_pair_conflict(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK +
              "set_property -dict {PACKAGE_PIN AA12 IOSTANDARD LVDS} [get_ports d_p]\n"
              "set_property -dict {PACKAGE_PIN AB12 IOSTANDARD LVCMOS18} [get_ports gpio]\n")
    v = C.check([x], ku_banks, ports(tmp_path, "sys_clk in clock\nd_p in\ngpio out\n"))
    assert ids(v, "error") == ["constraints.pair-conflict"]


def test_unconstrained_ports_and_missing_iostandard_fix(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property PACKAGE_PIN AC13 [get_ports {led[0]}]\n")
    v = C.check([x], ku_banks, ports(tmp_path, "sys_clk in clock\nled[1:0] out\n"))
    assert [i for i in ids(v) if i == "constraints.port-unplaced"] == ["constraints.port-unplaced"]
    nostd = [x for x in v if x["id"] == "constraints.port-no-iostandard"]
    assert {n["location"]["ref"] for n in nostd} == {"led[0]", "led[1]"}
    placed = next(n for n in nostd if n["location"]["ref"] == "led[0]")
    assert placed["fix"][0]["action"] == "append-line" and placed["fix"][0]["mechanical"] is True
    assert placed["fix"][0]["params"]["text"] == "set_property IOSTANDARD LVCMOS18 [get_ports {led[0]}]"


def test_wildcard_iostandard_expands_against_port_list(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property PACKAGE_PIN AC13 [get_ports {led[0]}]\n"
              "set_property PACKAGE_PIN AA12 [get_ports {led[1]}]\nset_property IOSTANDARD LVCMOS18 [get_ports led[*]]\n")
    v = C.check([x], ku_banks, ports(tmp_path, "sys_clk in clock\nled[1:0] out\n"))
    assert ids(v, "error") == []


def test_empty_constraints_fail(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", "# nothing yet\n")
    v = C.check([x], ku_banks, ports(tmp_path))
    assert {"constraints.empty", "constraints.port-unplaced", "constraints.clock-undeclared"} <= set(ids(v))
    assert "constraints.empty" in ids(C.check([], None, None))


def test_missing_file_and_unknown_pin_and_unknown_standard(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property -dict {PACKAGE_PIN ZZ99 IOSTANDARD LVCMOS18} [get_ports led]\n"
              "set_property -dict {PACKAGE_PIN AC13 IOSTANDARD FANCY_IO} [get_ports led2]\n")
    v = C.check([x, tmp_path / "gone.xdc"], ku_banks, None)
    assert "constraints.file-missing" in ids(v, "error")
    assert {"constraints.pin-unknown", "constraints.iostandard-unknown"} <= set(ids(v, "warning"))


def test_bank_vcco_out_of_range(tmp_path):
    b = write(tmp_path, "b.toml", 'family = "amd/kintex_ultrascale"\n[[bank]]\nid = "64"\ntype = "HP"\nvcco = 3.3\n'
              '[[pin]]\npin = "A1"\nbank = "64"\n')
    x = write(tmp_path, "top.xdc", "set_property -dict {PACKAGE_PIN A1 IOSTANDARD LVCMOS33} [get_ports led]\n")
    assert "constraints.bank-vcco-out-of-range" in ids(C.check([x], b, None))


def test_pdc_with_csv_bank_table_and_sdc_clock(tmp_path):
    b = write(tmp_path, "pins.csv", "pin,bank,vcco,bank_type,pair,polarity\nT4,0,1.8,HSIO,,\nB10,7,3.3,GPIO,,\n")
    pdc = write(tmp_path, "io.pdc", "set_io -port_name {TX} -pin_name T4 -io_std LVCMOS18 -fixed true\n"
                "set_io {CLK} -pinname B10 -iostd LVCMOS33\n")
    sdc = write(tmp_path, "t.sdc", "create_clock -name {CLK} -period 20 [get_ports {CLK}]\n")
    p = ports(tmp_path, "CLK in clock\nTX out\n")
    assert ids(C.check([pdc, sdc], b, p, "microchip/polarfire_mpfs250t"), "error") == []
    pdc.write_text("set_io -port_name {TX} -pin_name T4 -io_std LVCMOS33\nset_io {CLK} -pinname B10 -iostd LVCMOS33\n")
    v = C.check([pdc, sdc], b, p, "microchip/polarfire_mpfs250t")
    assert {"constraints.iostandard-vcco-mismatch", "constraints.iostandard-bank-type"} <= set(ids(v))
    assert "constraints.port-no-iostandard" not in ids(v)


def test_bad_inputs_raise(tmp_path):
    with pytest.raises(CheckError):
        C.load_ports(tmp_path / "none.txt")
    b = write(tmp_path, "b.toml", '[[pin]]\npin = "A1"\nbank = "1"\npolarity = "X"\n')
    with pytest.raises(CheckError):
        C.load_banks(b)
    b2 = write(tmp_path, "b2.toml", 'family = "nope/none"\n')
    x = write(tmp_path, "top.xdc", "set_property PACKAGE_PIN A1 [get_ports x]\n")
    with pytest.raises(CheckError):
        C.check([x], b2, None)


def test_cli_exit_codes_and_json(tmp_path, ku_banks):
    x = write(tmp_path, "top.xdc", CLK + "set_property -dict {PACKAGE_PIN AC13 IOSTANDARD LVCMOS33} [get_ports led]\n")
    out = tmp_path / "v.json"
    code, text = run_check("constraints.py", "--constraints", tmp_path, "--banks", ku_banks, "--ports",
                           ports(tmp_path), "--violations", out)
    assert code == 1 and "FAIL constraints" in text
    data = json.loads(out.read_text())
    assert all(v["schema"] == "harness.violation/1" and v["stage"] == "bind" for v in data)
    code, text = run_check("constraints.py", "--constraints", x, "--banks", tmp_path / "missing.toml")
    assert code == 2 and "bank table not found" in text

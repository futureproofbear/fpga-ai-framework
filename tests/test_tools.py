import json
import os
import sys
import time

from checks import artifact as A
from tests.conftest import run_check


def test_artifact(tmp_path):
    rpt, bit = tmp_path / "t.rpt", tmp_path / "top.bit"
    rpt.write_text("x")
    assert [v["id"] for v in A.check([bit], [rpt])] == ["artifact.missing"]
    bit.write_bytes(b"")
    assert "artifact.empty" in [v["id"] for v in A.check([bit], [rpt])]
    bit.write_bytes(b"\x00" * 16)
    old = time.time() - 100
    os.utime(bit, (old, old))
    assert [v["id"] for v in A.check([bit], [rpt])] == ["artifact.stale"]
    os.utime(bit, None)
    assert A.check([bit], [rpt]) == []
    assert [v["id"] for v in A.check([bit], [tmp_path / "none"])] == ["artifact.reference-missing"]


def test_fixers(tmp_path):
    f = tmp_path / "top.xdc"
    f.write_text("set_property PACKAGE_PIN A1 [get_ports x]\nset_property PACKAGE_PIN A1 [get_ports x]")
    code, _ = run_check("fixers.py", "append-line", "--file", f, "--text", "set_property IOSTANDARD LVCMOS18 [get_ports x]")
    assert code == 0 and f.read_text().endswith("[get_ports x]\nset_property IOSTANDARD LVCMOS18 [get_ports x]\n")
    run_check("fixers.py", "append-line", "--file", f, "--text", "set_property IOSTANDARD LVCMOS18 [get_ports x]")
    assert f.read_text().count("IOSTANDARD") == 1
    code, _ = run_check("fixers.py", "remove-line", "--file", f, "--line", "3", "--expect", "PACKAGE_PIN")
    assert code == 1                                   # line 3 is the IOSTANDARD line: refuse
    code, _ = run_check("fixers.py", "remove-line", "--file", f, "--line", "2", "--expect", "PACKAGE_PIN")
    assert code == 0 and f.read_text().count("PACKAGE_PIN") == 1


def test_tool_gate_absent_and_present(tmp_path):
    out = tmp_path / "v.json"
    code, text = run_check("tool_gate.py", "--tool", "no-such-vendor-tool-xyz", "--allow-absent", "--violations",
                           out, "--", "no-such-vendor-tool-xyz", "-mode", "batch")
    assert code == 0 and json.loads(out.read_text())[0]["severity"] == "info"
    code, text = run_check("tool_gate.py", "--tool", "no-such-vendor-tool-xyz", "--", "no-such-vendor-tool-xyz")
    assert code == 1 and "tool.absent" in text
    log = tmp_path / "py.log"
    code, text = run_check("tool_gate.py", "--tool", sys.executable, "--log", log, "--", sys.executable, "-c",
                           "print('hello from tool')")
    assert code == 0 and "hello from tool" in log.read_text()
    code, text = run_check("tool_gate.py", "--tool", sys.executable, "--", sys.executable, "-c", "raise SystemExit(3)")
    assert code == 1 and "tool.failed" in text

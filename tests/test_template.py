"""templates/stages.toml is a valid harness graph, and its bind stage + fixers work end to end."""
import json
import shutil

from harness.cli import main as harness
from tests.conftest import ROOT

T = ROOT / "templates"


def make_app(tmp_path, xdc):
    app = tmp_path / "app"
    (app / "board").mkdir(parents=True)
    (app / "constraints").mkdir()
    shutil.copy(T / "stages.toml", app / "stages.toml")
    for f in ("banks.toml", "pins.csv", "timing.toml", "waivers.toml"):
        shutil.copy(T / f, app / "board" / f)
    (app / "board" / "ports.txt").write_text("sys_clk in clock\nled out\n")
    (app / "constraints" / "top.xdc").write_text(xdc)
    (app / ".framework" / "checks").mkdir(parents=True)          # fixer run lines use .framework/ (see template)
    shutil.copy(ROOT / "checks" / "fixers.py", app / ".framework" / "checks" / "fixers.py")
    return app


def args(app, *a):
    return [*a, "--design", str(app), "--var", f"fw={ROOT.as_posix()}", "--var", "oem=amd_vivado"]


def test_template_validates(tmp_path, capsys):
    app = make_app(tmp_path, "")
    assert harness(args(app, "validate")) == 0
    out = capsys.readouterr().out
    assert [line.split(":")[0] for line in out.splitlines()] == ["bind", "lint", "synth", "impl", "timing",
                                                                   "bitstream", "release"]


def test_bind_repair_to_green(tmp_path):
    xdc = ("create_clock -period 5 [get_ports sys_clk]\n"
           "set_property -dict {PACKAGE_PIN F12 IOSTANDARD LVCMOS33} [get_ports sys_clk]\n"
           "set_property PACKAGE_PIN AA12 [get_ports led]\n"
           "set_property PACKAGE_PIN AA12 [get_ports led]\n")
    app = make_app(tmp_path, xdc)
    assert harness(args(app, "run", "bind")) == 1
    viols = json.loads((app / ".harness" / "violations" / "bind.constraints.json").read_text())
    assert {"constraints.port-no-iostandard", "constraints.duplicate-assignment"} <= {v["id"] for v in viols}
    assert harness(args(app, "repair", "bind")) == 0
    text = (app / "constraints" / "top.xdc").read_text()
    assert text.count("PACKAGE_PIN AA12") == 1
    assert "set_property IOSTANDARD LVCMOS18 [get_ports {led}]" in text
    assert not (app / ".harness" / "blocker.md").exists()


def test_judgement_call_is_not_repaired(tmp_path):
    xdc = ("create_clock -period 5 [get_ports sys_clk]\n"
           "set_property -dict {PACKAGE_PIN F12 IOSTANDARD LVCMOS33} [get_ports sys_clk]\n"
           "set_property -dict {PACKAGE_PIN AA12 IOSTANDARD LVCMOS33} [get_ports led]\n")
    app = make_app(tmp_path, xdc)
    assert harness(args(app, "repair", "bind")) == 1
    blocker = (app / ".harness" / "blocker.md").read_text()
    assert "constraints.iostandard-vcco-mismatch" in blocker and "no applicable fix" in blocker
    assert (app / "constraints" / "top.xdc").read_text() == xdc


def test_quick_run_without_tools_needs_real_evidence(tmp_path, capsys):
    xdc = ("create_clock -period 5 [get_ports sys_clk]\n"
           "set_property -dict {PACKAGE_PIN F12 IOSTANDARD LVCMOS33} [get_ports sys_clk]\n"
           "set_property -dict {PACKAGE_PIN AA12 IOSTANDARD LVCMOS18} [get_ports led]\n")
    app = make_app(tmp_path, xdc)
    assert harness(args(app, "run", "--next", "--resume")) == 0          # bind passes
    assert harness(args(app, "run", "--next", "--resume", "--quick")) == 1   # lint: tool skipped, no log
    capsys.readouterr()
    assert harness(args(app, "brief")) == 0
    brief = capsys.readouterr().out
    assert "log.missing" in brief and "bind" in brief

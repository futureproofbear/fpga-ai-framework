#!/usr/bin/env python3
"""Vendor-tool gate wrapper: run Vivado, Libero, Verilator ... when installed; skip cleanly when not.

Used by the heavy gates of ``templates/stages.toml``. harness runs the whole gate through ``harness.tools.run_tool``
(logged to ``.harness/ops.jsonl``, transient licence/network failures retried), so this wrapper only checks that
the tool exists, tees the tool output to ``--log`` and turns the outcome into violations.

    python -I checks/tool_gate.py --tool vivado --log build/synth.log --allow-absent -- \
        vivado -mode batch -source scripts/synth.tcl

Tool absent: with ``--allow-absent`` the gate passes with an info ``tool.absent`` violation (the evidence gates of
the same stage, such as checks/logscan.py on the log, still need real logs, for example from a build machine);
without it the gate fails with ``tool.absent``. ``harness run --quick`` skips heavy gates entirely.
Tool failed: ``tool.failed`` with the output tail.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks.common import CheckError, finish, main_wrapper, rel, violation  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tool", required=True, help="executable that must be on PATH")
    ap.add_argument("--log", help="write the tool's combined output here")
    ap.add_argument("--allow-absent", action="store_true")
    ap.add_argument("--stage", default="tool")
    ap.add_argument("--violations")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    o = ap.parse_args(argv)
    cmd = o.cmd[1:] if o.cmd[:1] == ["--"] else o.cmd
    if not cmd:
        raise CheckError("no command after --")
    crit = f"{o.tool} run completes"
    exe = shutil.which(o.tool)
    if not exe:
        sev = "info" if o.allow_absent else "error"
        v = violation("tool.absent", f"{o.tool} is not on PATH here; gate skipped" + (
            "" if o.allow_absent else " (run with --allow-absent to skip, or use harness run --quick)"),
            stage=o.stage, criterion=crit, severity=sev)
        return finish([v], o.violations, f"{o.tool} (absent)")
    exe_cmd = [exe] + cmd[1:] if Path(cmd[0]).name.lower().startswith(o.tool.lower()) else cmd
    p = subprocess.run(exe_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if o.log:
        Path(o.log).parent.mkdir(parents=True, exist_ok=True)
        Path(o.log).write_text(out, encoding="utf-8")
    sys.stdout.write(out[-4000:])
    viols = []
    if p.returncode != 0:
        tail = " | ".join(out.strip().splitlines()[-3:])
        viols.append(violation("tool.failed", f"{o.tool} exited {p.returncode}: {tail}", stage=o.stage,
                               criterion=crit, location={"file": rel(o.log)} if o.log else {}))
    return finish(viols, o.violations, o.tool)


if __name__ == "__main__":
    sys.exit(main_wrapper(main))

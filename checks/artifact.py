#!/usr/bin/env python3
"""Artifact gate: a build output exists, is not empty and is at least as new as its evidence.

``rules/generic/timing-closure-basics.md``: a bitstream is graded by the timing report of the SAME run, so the
bitstream must not be older than the report (a stale bitstream next to a fresh report is a previous run's).

    python -I checks/artifact.py --file build/top.bit --newer-than build/timing_summary.rpt --violations out.json

Ids: artifact.missing, artifact.empty, artifact.stale, artifact.reference-missing.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks.common import finish, main_wrapper, rel, violation  # noqa: E402

CRIT = "The build output exists and belongs to this run"


def check(files, newer_than=(), min_bytes=1, stage="artifact") -> list:
    V = []
    refs = []
    for r in map(Path, newer_than):
        if not r.is_file():
            V.append(violation("artifact.reference-missing", f"reference {rel(r)} does not exist", stage=stage,
                               criterion=CRIT, location={"file": rel(r)}))
        else:
            refs.append(r)
    for f in map(Path, files):
        loc = {"file": rel(f)}
        if not f.is_file():
            V.append(violation("artifact.missing", f"{rel(f)} does not exist", stage=stage, criterion=CRIT,
                               location=loc))
            continue
        if f.stat().st_size < min_bytes:
            V.append(violation("artifact.empty", f"{rel(f)} is {f.stat().st_size} bytes", stage=stage,
                               criterion=CRIT, location=loc))
        for r in refs:
            if f.stat().st_mtime < r.stat().st_mtime:
                V.append(violation("artifact.stale", f"{rel(f)} is older than {rel(r)}: not produced by the run "
                                   "that report grades", stage=stage, criterion=CRIT, location=loc))
    return V


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--file", action="append", default=[], required=True)
    ap.add_argument("--newer-than", action="append", default=[])
    ap.add_argument("--min-bytes", type=int, default=1)
    ap.add_argument("--stage", default="artifact")
    ap.add_argument("--violations")
    o = ap.parse_args(argv)
    return finish(check(o.file, o.newer_than, o.min_bytes, o.stage), o.violations, f"artifacts ({len(o.file)})")


if __name__ == "__main__":
    sys.exit(main_wrapper(main))

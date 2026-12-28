#!/usr/bin/env python3
"""Timing-report gate: Vivado ``report_timing_summary`` and Libero SmartTime max/min delay reports.

Implements the gate of ``rules/generic/timing-closure-basics.md`` and ``rules/oem/amd_vivado/timing_constraints.md``:
setup AND hold, positive evidence only (a missing, stale, empty or unparsable report fails; it never reads as
clean), and unconstrained paths counted as failures. Thresholds come from a TOML config in the application repo
(``templates/timing.toml``), never from code.

    python -I checks/timing.py --report build/timing_summary.rpt --config board/timing.toml \
        [--newer-than build/run_start.stamp] --violations out.json
    python -I checks/timing.py --report build/top_max_timing_violations.rpt --report build/top_min_timing_violations.rpt

Violation ids (stage ``timing``): timing.report-missing, timing.report-stale, timing.stamp-missing,
timing.report-unparsed, timing.setup, timing.hold, timing.tns, timing.ths, timing.setup-margin (warning),
timing.hold-margin (warning), timing.setup-unchecked, timing.hold-unchecked, timing.no-constraints,
timing.no-clock, timing.unconstrained-endpoints, timing.io-delay-missing (warning), timing.loops,
timing.marker-mismatch (warning).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks.common import finish, load_toml, main_wrapper, rel, violation  # noqa: E402

STAGE = "timing"
DEFAULTS = {"wns_min_ns": 0.0, "whs_min_ns": 0.0, "tns_min_ns": 0.0, "ths_min_ns": 0.0, "margin_ns": 0.05,
            "max_no_clock": 0, "max_unconstrained_endpoints": 0, "require_hold": True, "io_delay_severity": "warning"}
CRIT = {"evidence": "A fresh, parsable timing report exists for this run",
        "setup": "Setup timing met (WNS/TNS)", "hold": "Hold timing met (WHS/THS)",
        "cover": "Every path is constrained (no unclocked or unconstrained endpoints)"}
NUM = r"(-?\d+(?:\.\d+)?|NA|inf|-inf)"


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_vivado(text: str) -> dict:
    """Design Timing Summary row plus check_timing counts and the met/not-met marker."""
    out = {"format": "vivado", "checks": {}}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "WNS(ns)" in line and "WHS(ns)" in line:
            heads = re.split(r"\s{2,}", line.strip())
            for row in lines[i + 1:i + 6]:
                if row.strip() and not set(row.strip()) <= set("- "):
                    vals = row.split()
                    if len(vals) >= len(heads):
                        d = dict(zip(heads, vals))
                        out.update(wns=_f(d.get("WNS(ns)")), tns=_f(d.get("TNS(ns)")), whs=_f(d.get("WHS(ns)")),
                                   ths=_f(d.get("THS(ns)")), setup_endpoints=_f(d.get("TNS Total Endpoints")),
                                   hold_endpoints=_f(d.get("THS Total Endpoints")), row=True)
                    break
            break
    for m in re.finditer(r"^\s*\d+\.\s+checking\s+(\w+)\s+\((\d+)\)", text, re.M):
        out["checks"][m.group(1)] = int(m.group(2))
    if re.search(r"All user specified timing constraints are met", text):
        out["marker"] = "met"
    elif re.search(r"Timing constraints are not met", text):
        out["marker"] = "not met"
    out["no_constraints"] = bool(re.search(r"There are no user specified timing constraints", text))
    return out


def parse_libero(text: str) -> dict:
    """One SmartTime report: Max Delay (setup) or Min Delay (hold) analysis; slacks of the listed paths."""
    kind = "max" if re.search(r"Max(imum)? Delay", text, re.I) else "min" if re.search(r"Min(imum)? Delay",
                                                                                         text, re.I) else None
    slacks = [float(m.group(1)) for m in re.finditer(r"^\s*Slack \(ns\):\s*(-?\d+(?:\.\d+)?)", text, re.M)]
    clean = bool(re.search(r"\bNo Path\b|no violations found", text, re.I))
    return {"format": "libero", "kind": kind, "slacks": slacks, "clean_marker": clean}


def detect(text: str) -> str:
    if "Design Timing Summary" in text or "WNS(ns)" in text:
        return "vivado"
    if "SmartTime" in text or "Slack (ns):" in text or re.search(r"(Max|Min) Delay Analysis", text):
        return "libero"
    return "unknown"


def check(reports, cfg=None, newer_than=None, fmt="auto") -> list:
    c = {**DEFAULTS, **(cfg or {})}
    V = []

    def add(id, msg, crit, sev="error", loc=None):
        V.append(violation(id, msg, stage=STAGE, criterion=CRIT[crit], severity=sev, location=loc,
                           reverify=["timing"]))

    def where(d):
        return {"file": ", ".join(d.get("files", []))} if d.get("files") else None

    stamp = None
    if newer_than:
        p = Path(newer_than)
        if not p.is_file():
            add("timing.stamp-missing", f"run-start stamp {rel(p)} does not exist, so report freshness cannot be "
                "proven (the build script must write it at its start)", "evidence", loc={"file": rel(p)})
        else:
            stamp = p.stat().st_mtime
    if not reports:
        add("timing.report-missing", "no timing report given: a missing report is a failure, not a pass", "evidence")
    setup = {"wns": None, "tns": None, "checked": False, "files": []}
    hold = {"whs": None, "ths": None, "checked": False, "files": []}
    for r in map(Path, reports):
        loc = {"file": rel(r)}
        if not r.is_file():
            add("timing.report-missing", f"timing report {rel(r)} does not exist (did the run die early?)",
                "evidence", loc=loc)
            continue
        if stamp is not None and r.stat().st_mtime < stamp:
            add("timing.report-stale", f"{rel(r)} is older than the run-start stamp: it is a previous run's report",
                "evidence", loc=loc)
            continue
        text = r.read_text(encoding="utf-8", errors="replace")
        kind = detect(text) if fmt == "auto" else fmt
        if kind == "vivado":
            d = parse_vivado(text)
            if d["no_constraints"]:
                add("timing.no-constraints", "the report says there are no user specified timing constraints: "
                    "nothing was timed", "cover", loc=loc)
            if not d.get("row") or d.get("wns") is None:
                add("timing.report-unparsed", f"{rel(r)}: no Design Timing Summary row with numeric WNS",
                    "evidence", loc=loc)
            else:
                setup.update(wns=d["wns"], tns=d["tns"], checked=True, files=[rel(r)])
                if d.get("whs") is not None:
                    hold.update(whs=d["whs"], ths=d["ths"], checked=True, files=[rel(r)])
                met = (d["wns"] >= 0) and (d.get("whs") is None or d["whs"] >= 0)
                if d.get("marker") and (d["marker"] == "met") != met:
                    add("timing.marker-mismatch", f"report marker says '{d['marker']}' but WNS={d['wns']} "
                        f"WHS={d.get('whs')}", "evidence", "warning", loc)
            ch = d["checks"]
            if ch.get("no_clock", 0) > c["max_no_clock"]:
                add("timing.no-clock", f"check_timing no_clock = {ch['no_clock']}: register/latch pins with no "
                    "clock are not timed at all (declare the clock)", "cover", loc=loc)
            if ch.get("unconstrained_internal_endpoints", 0) > c["max_unconstrained_endpoints"]:
                add("timing.unconstrained-endpoints", f"check_timing unconstrained_internal_endpoints = "
                    f"{ch['unconstrained_internal_endpoints']}: ungraded paths", "cover", loc=loc)
            if ch.get("loops", 0) or ch.get("latch_loops", 0):
                add("timing.loops", f"check_timing loops = {ch.get('loops', 0)}, latch_loops = "
                    f"{ch.get('latch_loops', 0)}", "cover", loc=loc)
            io = ch.get("no_input_delay", 0) + ch.get("no_output_delay", 0)
            if io:
                add("timing.io-delay-missing", f"{io} I/O port(s) without set_input_delay/set_output_delay: graded "
                    "against an assumption, not the board", "cover", c["io_delay_severity"], loc)
        elif kind == "libero":
            d = parse_libero(text)
            if d["kind"] is None:
                add("timing.report-unparsed", f"{rel(r)}: neither a Max Delay nor a Min Delay analysis report",
                    "evidence", loc=loc)
                continue
            if not d["slacks"] and not d["clean_marker"]:
                add("timing.report-unparsed", f"{rel(r)}: no 'Slack (ns):' rows and no explicit 'No Path' marker; "
                    "the absence of a bad line is not evidence", "evidence", loc=loc)
                continue
            worst = min(d["slacks"]) if d["slacks"] else None
            tot = sum(s for s in d["slacks"] if s < 0)
            tgt = setup if d["kind"] == "max" else hold
            k1, k2 = ("wns", "tns") if d["kind"] == "max" else ("whs", "ths")
            if worst is not None and (tgt[k1] is None or worst < tgt[k1]):
                tgt[k1] = worst
            tgt[k2] = (tgt[k2] or 0.0) + tot
            tgt["checked"] = True
            tgt["files"].append(rel(r))
        else:
            add("timing.report-unparsed", f"{rel(r)}: not a recognised Vivado or Libero timing report", "evidence",
                loc=loc)
    for name, d, (k1, k2), lim1, lim2 in (("setup", setup, ("wns", "tns"), "wns_min_ns", "tns_min_ns"),
                                          ("hold", hold, ("whs", "ths"), "whs_min_ns", "ths_min_ns")):
        if not d["checked"]:
            if name == "setup" or c["require_hold"]:
                if not any(v["id"] in ("timing.report-missing", "timing.report-stale", "timing.report-unparsed")
                           for v in V):
                    add(f"timing.{name}-unchecked", f"no {name} result in the given report(s): check BOTH setup "
                        "and hold", name)
            continue
        w, t = d[k1], d[k2]
        if w is not None and w < c[lim1]:
            add(f"timing.{name}", f"{k1.upper()} = {w:.3f} ns < {c[lim1]:.3f} ns: {name} timing NOT met",
                name, loc=where(d))
        elif w is not None and w < c[lim1] + c["margin_ns"]:
            add(f"timing.{name}-margin", f"{k1.upper()} = {w:.3f} ns is within {c['margin_ns']} ns of the limit",
                name, "warning", where(d))
        if t is not None and t < c[lim2] and not (w is not None and w < c[lim1]):
            add(f"timing.{k2}", f"{k2.upper()} = {t:.3f} ns < {c[lim2]:.3f} ns", name, loc=where(d))
    return V


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--report", action="append", default=[], help="timing report (repeatable)")
    ap.add_argument("--format", choices=["auto", "vivado", "libero"], default="auto")
    ap.add_argument("--config", help="TOML with a [timing] table of thresholds (templates/timing.toml)")
    ap.add_argument("--newer-than", help="run-start stamp file: every report must be at least this new")
    ap.add_argument("--violations")
    o = ap.parse_args(argv)
    cfg = load_toml(o.config, "timing config").get("timing", {}) if o.config else {}
    unknown = set(cfg) - set(DEFAULTS)
    if unknown:
        from checks.common import CheckError
        raise CheckError(f"{o.config}: unknown [timing] key(s) {', '.join(sorted(unknown))}")
    viols = check(o.report, cfg, o.newer_than, o.format)
    return finish(viols, o.violations, f"timing ({len(o.report)} report(s))")


if __name__ == "__main__":
    sys.exit(main_wrapper(main))

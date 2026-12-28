#!/usr/bin/env python3
"""Tool-log scanner: classify warnings and critical warnings by tiered rules tables.

The rules live with the prose they enforce: ``rules/generic/log_rules.toml`` (latches, multiple drivers,
combinational loops, missing memory-init files, Verilator lint), ``rules/oem/amd_vivado/log_rules.toml`` and
``rules/oem/microchip_libero/log_rules.toml`` (toolchain message shapes), plus any project table in the
application repo. Narrower tables are consulted first (project, then target, oem, generic: the ``--tier``
options are given broadest first); within a table, file order. A rule with ``fallback = true`` applies only to a
line no other rule matched.

    python -I checks/logscan.py --log build/synth.log --tier generic --tier oem/amd_vivado \
        [--tier board/log_rules.toml] [--waivers board/waivers.toml] \
        [--require "synth_design completed successfully"] --violations out.json

Waivers (application repo): ``[[waive]] rule = "<id>"  match = "<regex>"  reason = "<why>"``. A waived line becomes
an info violation; a rule with ``waivable = false`` (latches, multiple drivers) cannot be waived.
Other ids: log.missing, log.empty, log.completion-marker-missing, log.bad-waiver.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks.common import CheckError, finish, load_toml, main_wrapper, rel, tier_file, violation  # noqa: E402

RULE_KEYS = {"id", "severity", "pattern", "criterion", "source", "advice", "waivable", "fallback", "ignore_case"}


def load_rules(tiers) -> list:
    """Rules from each tier, narrowest (last given) first."""
    rules = []
    for spec in reversed(list(tiers)):
        path = tier_file(spec, "log_rules.toml")
        cfg = load_toml(path, "log rules")
        for i, r in enumerate(cfg.get("rule", []), 1):
            bad = set(r) - RULE_KEYS
            if bad or not r.get("id") or not r.get("pattern"):
                raise CheckError(f"{path} [[rule]] #{i}: needs id and pattern; unknown keys {sorted(bad)}")
            if r.get("severity", "error") not in ("error", "warning", "info"):
                raise CheckError(f"{path} [[rule]] {r['id']}: severity must be error, warning or info")
            try:
                rx = re.compile(r["pattern"], re.I if r.get("ignore_case", True) else 0)
            except re.error as e:
                raise CheckError(f"{path} [[rule]] {r['id']}: bad pattern: {e}") from None
            rules.append({**r, "rx": rx, "path": path})
    seen, out = set(), []
    for r in rules:            # the narrowest table wins for a repeated id
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out


def load_waivers(path) -> tuple:
    if not path:
        return [], []
    cfg = load_toml(path, "waivers")
    ws, bad = [], []
    for i, w in enumerate(cfg.get("waive", []), 1):
        if not w.get("rule") or not w.get("reason") or not w.get("match"):
            bad.append(f"[[waive]] #{i} needs rule, match and reason")
            continue
        try:
            ws.append({**w, "rx": re.compile(w["match"], re.I)})
        except re.error as e:
            bad.append(f"[[waive]] #{i}: bad match regex: {e}")
    return ws, bad


def scan(logs, tiers, waivers=None, require=(), max_per_rule=25) -> list:
    rules = load_rules(tiers)
    ws, bad = load_waivers(waivers)
    V = []
    for b in bad:
        V.append(violation("log.bad-waiver", b, stage="log", criterion="Waivers state a rule, a match and a reason",
                           location={"file": rel(waivers)}))
    primary = [r for r in rules if not r.get("fallback")]
    fallback = [r for r in rules if r.get("fallback")]
    for log in map(Path, logs):
        lf = rel(log)
        if not log.is_file():
            V.append(violation("log.missing", f"log {lf} does not exist (did the tool run?)", stage="log",
                               criterion="The tool log exists and is complete", location={"file": lf}))
            continue
        text = log.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            V.append(violation("log.empty", f"log {lf} is empty", stage="log",
                               criterion="The tool log exists and is complete", location={"file": lf}))
            continue
        for marker in require:
            if not re.search(marker, text):
                V.append(violation("log.completion-marker-missing", f"{lf} lacks the completion marker {marker!r}: "
                                   "the run did not finish (or the wrong log was scanned)", stage="log",
                                   criterion="The tool log exists and is complete", location={"file": lf}))
        counts = {}
        for no, line in enumerate(text.splitlines(), 1):
            r = next((r for r in primary if r["rx"].search(line)), None) or \
                next((r for r in fallback if r["rx"].search(line)), None)
            if not r:
                continue
            counts[r["id"]] = counts.get(r["id"], 0) + 1
            if counts[r["id"]] > max_per_rule:
                continue
            sev, msg = r.get("severity", "error"), line.strip()[:300]
            w = next((w for w in ws if w["rule"] == r["id"] and w["rx"].search(line)), None)
            if w and r.get("waivable", True):
                sev, msg = "info", f"waived ({w['reason']}): {msg}"
            elif w:
                msg = f"NOT waivable ({r.get('source', '')}): {msg}"
            if r.get("advice") and sev != "info":
                msg += f" -- {r['advice']}"
            V.append(violation(r["id"], msg, stage="log", criterion=r.get("criterion", r["id"]), severity=sev,
                               location={"file": lf, "line": no, "rule_source": r.get("source", "")}))
        for rid, n in counts.items():
            if n > max_per_rule:
                r = next(x for x in rules if x["id"] == rid)
                V.append(violation(rid, f"{n - max_per_rule} more line(s) of this kind not listed", stage="log",
                                   criterion=r.get("criterion", rid), severity=r.get("severity", "error"),
                                   location={"file": lf}))
    return V


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--log", action="append", default=[], required=True, help="tool log (repeatable)")
    ap.add_argument("--tier", action="append", default=[],
                    help="generic | oem/<vendor_tool> | target/<vendor>/<family> | path/to/log_rules.toml")
    ap.add_argument("--waivers", help="waivers TOML in the application repo")
    ap.add_argument("--require", action="append", default=[], help="regex that must appear (completion marker)")
    ap.add_argument("--stage", default="", help="stage name written into the violations (default: log)")
    ap.add_argument("--violations")
    o = ap.parse_args(argv)
    viols = scan(o.log, o.tier or ["generic"], o.waivers, o.require)
    if o.stage:
        for v in viols:
            v["stage"] = o.stage
    return finish(viols, o.violations, f"log scan ({len(o.log)} log(s))")


if __name__ == "__main__":
    sys.exit(main_wrapper(main))

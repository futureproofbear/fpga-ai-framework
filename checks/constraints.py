#!/usr/bin/env python3
"""I/O constraints checker: Xilinx XDC, Microchip PDC (``set_io``) and SDC clocks against a bank table.

Implements ``rules/generic/io-constraints.md`` (and the "constraints are the contract" section of
``rules/generic/timing-closure-basics.md``). Chip-family facts come from tier data, not from this file:
``rules/generic/io_standards.toml`` (standard -> VCCO, differential) and
``rules/target/<vendor>/<family>/io_banks.toml`` (bank types, family-only standards), selected by the bank table's
``family``. The bank table (TOML or CSV) belongs to the application repo; see ``templates/banks.toml``.

    python -I checks/constraints.py --constraints constraints/ --banks board/banks.toml --ports board/ports.txt \
        --violations out.json

Violation ids (stage ``bind``): constraints.empty, constraints.file-missing, constraints.duplicate-pin,
constraints.port-multiple-pins, constraints.duplicate-assignment (warning, mechanical fix remove-line),
constraints.iostandard-conflict, constraints.port-unplaced, constraints.port-no-iostandard (mechanical fix
append-line when the bank declares default_iostandard), constraints.unknown-port (warning),
constraints.pin-unknown (warning), constraints.bank-vcco-out-of-range, constraints.iostandard-unknown (warning),
constraints.iostandard-vcco-mismatch, constraints.iostandard-bank-type, constraints.diff-on-single-ended,
constraints.diff-on-n-pin, constraints.pair-conflict, constraints.clock-undeclared, constraints.no-clocks (warning).
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checks.common import CheckError, finish, load_toml, main_wrapper, rel, tier_file, violation  # noqa: E402

STAGE = "bind"
CRIT = {
    "pin": "Each top-level port has exactly one package pin and each pin one port",
    "std": "Each port's I/O standard is compatible with its bank",
    "diff": "Differential standards sit on the P pin of a differential pair",
    "cover": "Every top-level port is placed and has an I/O standard",
    "clock": "Every clock input is declared with create_clock",
}
EXTS = (".xdc", ".pdc", ".sdc")


# ---------------------------------------------------------------- Tcl-ish parsing

def tcl_words(s: str) -> list:
    """Split one Tcl command into words. Braces group (and are stripped); brackets group (and are kept)."""
    words, i, n = [], 0, len(s)
    while i < n:
        while i < n and s[i] in " \t":
            i += 1
        if i >= n:
            break
        if s[i] == "{":
            depth, j = 1, i + 1
            while j < n and depth:
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            words.append(s[i + 1:j - 1])
            i = j
        elif s[i] == '"':
            j = s.find('"', i + 1)
            j = n if j < 0 else j
            words.append(s[i + 1:j])
            i = j + 1
        else:
            j, depth = i, 0
            while j < n and (depth or s[j] not in " \t"):
                if s[j] == "[":
                    depth += 1
                elif s[j] == "]":
                    depth -= 1
                j += 1
            words.append(s[i:j])
            i = j
    return words


def statements(text: str):
    """(line number, command text): comments dropped, backslash continuations joined."""
    buf, start = "", 0
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not buf:
            start = no
            if line.lstrip().startswith("#"):
                continue
        line = re.sub(r";\s*#.*$", "", line)
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        if buf.strip():
            yield start, buf.strip()
        buf = ""
    if buf.strip():
        yield start, buf.strip()


def get_ports_patterns(word: str):
    """``[get_ports {a b[0]}]`` -> ['a', 'b[0]']; None when the word is not a get_ports call."""
    w = word.strip()
    if not (w.startswith("[") and w.endswith("]")):
        return None
    inner = tcl_words(w[1:-1])
    if not inner or inner[0] not in ("get_ports", "get_port"):
        return None
    pats, skip = [], False
    for x in inner[1:]:
        if skip:
            skip = False
            continue
        if x.startswith("-"):
            skip = x in ("-filter", "-of_objects", "-regexp_filter")
            continue
        pats += x.split()
    return pats


@dataclass
class Assign:
    kind: str           # pin | std | clock
    port: str           # a port name or a get_ports pattern
    value: str
    file: str
    line: int
    single: bool        # the statement does only this (safe to delete as a whole)
    fmt: str            # xdc | pdc | sdc


def parse_file(path: Path) -> list:
    text = path.read_text(encoding="utf-8", errors="replace")
    fmt = path.suffix.lower().lstrip(".") or "xdc"
    out, f = [], rel(path)
    for no, cmd in statements(text):
        w = tcl_words(cmd)
        if not w:
            continue
        if w[0] == "set_property" and len(w) >= 3:
            if w[1] == "-dict" and len(w) >= 4:
                kv, target = tcl_words(w[2]), w[3]
                props = dict(zip(kv[0::2], kv[1::2]))
            elif len(w) >= 4:
                props, target = {w[1]: w[2]}, w[3]
            else:
                continue
            pats = get_ports_patterns(target)
            if pats is None:
                continue
            props = {k.upper(): v for k, v in props.items()}
            single = len(props) == 1 and len(pats) == 1
            for p in pats:
                if "PACKAGE_PIN" in props:
                    out.append(Assign("pin", p, props["PACKAGE_PIN"].upper(), f, no, single, fmt))
                if "IOSTANDARD" in props:
                    out.append(Assign("std", p, props["IOSTANDARD"].upper(), f, no, single, fmt))
        elif w[0] == "set_io":
            opts, pos, i = {}, [], 1
            while i < len(w):
                if w[i].startswith("-") and i + 1 < len(w):
                    opts[w[i].lower()] = w[i + 1]
                    i += 2
                else:
                    pos.append(w[i])
                    i += 1
            port = opts.get("-port_name") or (pos[0] if pos else None)
            if not port:
                continue
            pin = opts.get("-pin_name") or opts.get("-pinname")
            std = opts.get("-io_std") or opts.get("-iostd")
            if pin:
                out.append(Assign("pin", port, pin.upper(), f, no, False, "pdc"))
            if std:
                out.append(Assign("std", port, std.upper(), f, no, False, "pdc"))
        elif w[0] == "create_clock":
            for x in w[1:]:
                pats = get_ports_patterns(x)
                for p in pats or ():
                    out.append(Assign("clock", p, "", f, no, False, fmt))
    return out


def pattern_regex(pat: str):
    return re.compile("^" + re.escape(pat).replace(r"\*", ".*").replace(r"\?", ".") + "$")


def is_wild(pat: str) -> bool:
    return "*" in pat or "?" in pat


# ---------------------------------------------------------------- inputs

def load_ports(path: Path) -> dict:
    """Port list: one port per line, ``name [in|out|inout] [clock]``; ``bus[7:0]`` expands. Returns name -> attrs."""
    if not path.is_file():
        raise CheckError(f"port list not found: {path}")
    ports = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.replace(",", " ").split()
        name, attrs = parts[0], {a.lower() for a in parts[1:]}
        m = re.fullmatch(r"(.+)\[(\d+):(\d+)\]", name)
        names = [name]
        if m:
            hi, lo = int(m.group(2)), int(m.group(3))
            step = -1 if hi >= lo else 1
            names = [f"{m.group(1)}[{i}]" for i in range(hi, lo + step, step)]
        for nm in names:
            ports[nm] = {"clock": "clock" in attrs,
                         "dir": next((a for a in attrs if a in ("in", "out", "inout")), "")}
    return ports


def _pin_row(r: dict, where: str) -> tuple:
    pin = str(r.get("pin", "")).strip().upper()
    if not pin or not str(r.get("bank", "")).strip():
        raise CheckError(f"{where}: every pin row needs pin and bank")
    pol = str(r.get("polarity", "") or "").strip().upper()
    if pol not in ("", "P", "N"):
        raise CheckError(f"{where}: polarity must be P, N or empty, got {pol!r}")
    return pin, {"bank": str(r["bank"]).strip(), "pair": str(r.get("pair", "") or "").strip(), "polarity": pol}


def load_banks(path: Path, family_override=None) -> dict:
    """Bank table -> {"family", "banks": {id: {...}}, "pins": {pin: {...}}, "standards": overrides}."""
    if not path.is_file():
        raise CheckError(f"bank table not found: {path}")
    banks, pins, standards, family = {}, {}, {}, family_override
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as fh:
            for i, r in enumerate(csv.DictReader(fh), 2):
                pin, info = _pin_row(r, f"{path}:{i}")
                pins[pin] = info
                b = banks.setdefault(info["bank"], {"type": "", "vcco": None})
                if r.get("bank_type"):
                    b["type"] = r["bank_type"].strip()
                if r.get("vcco"):
                    b["vcco"] = float(r["vcco"])
    else:
        cfg = load_toml(path, "bank table")
        family = family_override or cfg.get("family")
        for b in cfg.get("bank", []):
            if "id" not in b:
                raise CheckError(f"{path}: every [[bank]] needs id")
            banks[str(b["id"])] = {"type": str(b.get("type", "")), "vcco": b.get("vcco"),
                                   "default_iostandard": str(b.get("default_iostandard", "")).upper()}
        for i, r in enumerate(cfg.get("pin", []), 1):
            pin, info = _pin_row(r, f"{path} [[pin]] #{i}")
            pins[pin] = info
        if cfg.get("pins_csv"):
            pc = path.parent / cfg["pins_csv"]
            if not pc.is_file():
                raise CheckError(f"{path}: pins_csv {cfg['pins_csv']} not found")
            with pc.open(newline="", encoding="utf-8") as fh:
                for i, r in enumerate(csv.DictReader(fh), 2):
                    pin, info = _pin_row(r, f"{pc}:{i}")
                    pins[pin] = info
        standards = {k.upper(): v for k, v in cfg.get("iostandard", {}).items()}
    for pin, info in pins.items():
        if info["bank"] not in banks:
            banks[info["bank"]] = {"type": "", "vcco": None}
    return {"family": family, "banks": banks, "pins": pins, "standards": standards}


def load_standards(family, overrides) -> tuple:
    """Merge generic, family and application standard tables; return (standards, bank_types, family source)."""
    gen = load_toml(tier_file("generic", "io_standards.toml"))
    stds = {k.upper(): dict(v) for k, v in gen.get("standard", {}).items()}
    bank_types, src = {}, ""
    if family:
        fam = load_toml(tier_file(f"target/{family}", "io_banks.toml"))
        bank_types = fam.get("bank_type", {})
        src = f"rules/target/{family}/io_banks.toml"
        for k, v in fam.get("standard", {}).items():
            stds.setdefault(k.upper(), {}).update(v)
    for k, v in overrides.items():
        stds.setdefault(k, {}).update(v)
    return stds, bank_types, src


# ---------------------------------------------------------------- the check

def check(files, banks_path=None, ports_path=None, family=None) -> list:
    V = []

    def add(id, msg, crit, sev="error", loc=None, fix=None):
        V.append(violation(id, msg, stage=STAGE, criterion=CRIT[crit], severity=sev, location=loc, fix=fix))

    assigns = []
    for f in files:
        if not f.is_file():
            add("constraints.file-missing", f"constraints file {rel(f)} does not exist", "cover",
                loc={"file": rel(f)})
            continue
        assigns += parse_file(f)
    ports = load_ports(ports_path) if ports_path else None
    if not [a for a in assigns if a.kind in ("pin", "std")]:
        add("constraints.empty", f"no PACKAGE_PIN/IOSTANDARD/set_io assignment found in {len(files)} constraints "
            "file(s): an unconstrained design is an ungraded design (positive evidence required)", "cover",
            loc={"file": rel(files[0]) if files else ""})

    literal = {a.port for a in assigns if a.kind == "pin" and not is_wild(a.port)}
    universe = set(ports) if ports is not None else literal

    def expand(a):
        if not is_wild(a.port):
            return [a.port]
        rx = pattern_regex(a.port)
        return sorted(p for p in universe if rx.match(p))

    pins, stds, clocks = {}, {}, set()
    for a in assigns:
        for p in expand(a):
            if a.kind == "pin":
                pins.setdefault(p, []).append(a)
            elif a.kind == "std":
                stds.setdefault(p, []).append(a)
            else:
                clocks.add(p)

    def loc(a, port):
        return {"file": a.file, "line": a.line, "ref": port}

    # one pin per port, one port per pin
    by_pin = {}
    for p, lst in pins.items():
        distinct = sorted({a.value for a in lst})
        if len(distinct) > 1:
            add("constraints.port-multiple-pins", f"port {p} is assigned to pins {', '.join(distinct)}", "pin",
                loc=loc(lst[-1], p))
        seen = {}
        for a in lst:
            if a.value in seen:
                first = seen[a.value]
                fix = []
                if a.single:
                    fix = [{"action": "remove-line", "params": {"file": a.file, "line": str(a.line),
                                                                "expect": "PACKAGE_PIN"},
                            "confidence": 0.95, "touches": [a.file], "mechanical": True}]
                add("constraints.duplicate-assignment", f"port {p} is assigned to {a.value} again (first at "
                    f"{first.file}:{first.line})", "pin", "warning", loc(a, p), fix)
            else:
                seen[a.value] = a
                by_pin.setdefault(a.value, []).append((p, a))
    for pin, lst in sorted(by_pin.items()):
        names = sorted({p for p, _ in lst})
        if len(names) > 1:
            add("constraints.duplicate-pin", f"pin {pin} is assigned to {len(names)} ports: {', '.join(names)}",
                "pin", loc={**loc(lst[-1][1], lst[-1][0]), "pin": pin})
    for p, lst in stds.items():
        distinct = sorted({a.value for a in lst})
        if len(distinct) > 1:
            add("constraints.iostandard-conflict", f"port {p} has I/O standards {', '.join(distinct)}", "std",
                loc=loc(lst[-1], p))

    table = load_banks(banks_path, family) if banks_path else None
    std_db, bank_types, fam_src = load_standards(table["family"] if table else family,
                                                 table["standards"] if table else {})

    # coverage against the port list
    if ports is not None:
        for p in sorted(ports):
            if p not in pins:
                add("constraints.port-unplaced", f"top-level port {p} has no package pin", "cover",
                    loc={"ref": p})
        for p in sorted((set(pins) | set(stds)) - set(ports)):
            a = (pins.get(p) or stds.get(p))[0]
            add("constraints.unknown-port", f"constraint names port {p}, which is not in the port list", "cover",
                "warning", loc(a, p))
    for p in sorted(set(pins) | set(ports or ())):
        if p in stds:
            continue
        a = pins[p][0] if p in pins else None
        fix = []
        if a and table:
            info = table["pins"].get(a.value)
            dflt = table["banks"].get(info["bank"], {}).get("default_iostandard") if info else ""
            if dflt and a.fmt == "xdc":
                fix = [{"action": "append-line",
                        "params": {"file": a.file, "text": f"set_property IOSTANDARD {dflt} [get_ports {{{p}}}]"},
                        "confidence": 0.9, "touches": [a.file], "mechanical": True}]
        add("constraints.port-no-iostandard", f"port {p} has no I/O standard (tool default applies, or the "
            "bitstream step refuses it)", "cover", loc=loc(a, p) if a else {"ref": p}, fix=fix)

    # banks, standards, differential pairs
    if table:
        for bid, b in sorted(table["banks"].items()):
            bt = bank_types.get(b.get("type", ""))
            if bt and b.get("vcco") is not None and not (bt.get("vcco_min", 0) - 1e-6 <= float(b["vcco"])
                                                         <= bt.get("vcco_max", 99) + 1e-6):
                add("constraints.bank-vcco-out-of-range", f"bank {bid} ({b['type']}) VCCO {b['vcco']} V is outside "
                    f"{bt.get('vcco_min')}..{bt.get('vcco_max')} V for this bank type ({fam_src})", "std",
                    loc={"file": rel(banks_path), "ref": f"bank {bid}"})
        pair_std = {}
        for p, lst in pins.items():
            a = lst[0]
            info = table["pins"].get(a.value)
            if not info:
                add("constraints.pin-unknown", f"pin {a.value} (port {p}) is not in the bank table; its bank "
                    "cannot be checked", "std", "warning", loc(a, p))
                continue
            if p in stds:
                pair_std[(info["bank"], info["pair"], info["polarity"])] = (p, stds[p][0].value)
        for p, lst in sorted(pins.items()):
            a = lst[0]
            info = table["pins"].get(a.value)
            if not info or p not in stds:
                continue
            sa = stds[p][0]
            name = sa.value
            b = table["banks"].get(info["bank"], {})
            d = std_db.get(name)
            if d is None:
                add("constraints.iostandard-unknown", f"I/O standard {name} (port {p}) is not in the tier data; "
                    "add it to rules/generic/io_standards.toml or the family file once verified", "std", "warning",
                    loc(sa, p))
                continue
            vcco, allowed = b.get("vcco"), d.get("vcco")
            if vcco is not None and allowed and not any(abs(float(vcco) - float(x)) < 0.01 for x in allowed):
                cands = sorted(k for k, s in std_db.items()
                               if bool(s.get("differential")) == bool(d.get("differential"))
                               and any(abs(float(vcco) - float(x)) < 0.01 for x in s.get("vcco", []))
                               and (not s.get("bank_types") or b.get("type") in s["bank_types"])
                               and re.sub(r"\d+$", "", k) == re.sub(r"\d+$", "", name))
                fix = [{"action": "set-iostandard", "params": {"port": p, "value": c}, "confidence": 0.4,
                        "touches": [sa.file], "mechanical": False} for c in cands[:1]]
                add("constraints.iostandard-vcco-mismatch", f"port {p}: {name} needs VCCO "
                    f"{'/'.join(map(str, allowed))} V but pin {a.value} is in bank {info['bank']} at {vcco} V"
                    + (f" (same-family standard at this VCCO: {cands[0]}; check the board's signal levels)"
                       if cands else ""), "std", loc={**loc(sa, p), "pin": a.value}, fix=fix)
            if d.get("bank_types") and b.get("type") and b["type"] not in d["bank_types"]:
                add("constraints.iostandard-bank-type", f"port {p}: {name} is allowed only in "
                    f"{'/'.join(d['bank_types'])} banks; bank {info['bank']} is {b['type']} ({fam_src})", "std",
                    loc={**loc(sa, p), "pin": a.value})
            if d.get("differential"):
                if not info["polarity"]:
                    add("constraints.diff-on-single-ended", f"port {p}: differential standard {name} on pin "
                        f"{a.value}, which is not a P/N pair pin", "diff", loc={**loc(sa, p), "pin": a.value})
                elif info["polarity"] == "N":
                    add("constraints.diff-on-n-pin", f"port {p}: differential standard {name} placed on the N pin "
                        f"{a.value}; constrain the P pin of pair {info['pair']}", "diff",
                        loc={**loc(sa, p), "pin": a.value})
            elif info["polarity"] == "N" and info["pair"]:
                other = pair_std.get((info["bank"], info["pair"], "P"))
                if other and std_db.get(other[1], {}).get("differential"):
                    add("constraints.pair-conflict", f"port {p} uses pin {a.value}, the N side of pair "
                        f"{info['pair']} already driven differentially by {other[0]} ({other[1]})", "diff",
                        loc={**loc(sa, p), "pin": a.value})

    # clocks
    if ports is not None:
        for p in sorted(x for x, at in ports.items() if at["clock"]):
            if p not in clocks:
                add("constraints.clock-undeclared", f"clock input {p} has no create_clock: an undeclared clock is "
                    "not timed at all", "clock", loc={"ref": p})
    if assigns and not clocks and not (ports and any(at["clock"] for at in ports.values())):
        add("constraints.no-clocks", "no create_clock in any constraints file; every clock must be declared",
            "clock", "warning")
    return V


def collect(paths) -> list:
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.suffix.lower() in EXTS)
        else:
            out.append(p)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--constraints", nargs="*", default=[], help="XDC/PDC/SDC files or folders")
    ap.add_argument("--banks", help="bank table (TOML or CSV) of the board")
    ap.add_argument("--ports", help="top-level port list")
    ap.add_argument("--family", help="override the bank table's family, e.g. amd/kintex_ultrascale")
    ap.add_argument("--violations", help="write harness violations JSON here")
    o = ap.parse_args(argv)
    files = collect(o.constraints)
    viols = check(files, Path(o.banks) if o.banks else None, Path(o.ports) if o.ports else None, o.family)
    return finish(viols, o.violations, f"constraints ({len(files)} file(s))")


if __name__ == "__main__":
    sys.exit(main_wrapper(main))

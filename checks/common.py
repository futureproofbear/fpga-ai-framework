"""Shared helpers for the framework checkers: violations, output, tier data files.

Every checker writes a list of ``harness.violation/1`` objects (see ``harness/README.md``) to ``--violations``,
prints one line per violation plus a PASS/FAIL line, and exits 0 (no error), 1 (an error violation) or 2 (usage or
framework-data error). Chip-family and toolchain facts are never coded here: they are read from TOML files kept in
the tier folders under ``rules/`` (generic, oem/<vendor>_<toolchain>, target/<vendor>/<family>).
"""
from __future__ import annotations

import json
import os
import sys
import tomllib
from pathlib import Path

FW_ROOT = Path(__file__).resolve().parent.parent
if str(FW_ROOT) not in sys.path:
    sys.path.insert(0, str(FW_ROOT))

from harness.violation import make_violation, validate_violation  # noqa: E402


class CheckError(Exception):
    """Usage or framework-data problem: exit 2."""


def violation(id, message, *, stage, criterion, severity="error", location=None, fix=None, reverify=None) -> dict:
    v = make_violation(id, message, stage=stage, criterion=criterion, severity=severity, location=location,
                       fix=fix, reverify=reverify)
    errs = validate_violation(v)
    if errs:  # pragma: no cover - a checker bug, not a design problem
        raise AssertionError(f"invalid violation {id}: {errs}")
    return v


def rel(path) -> str:
    """Path as written for a violation location or a fix's touches: relative to cwd when possible, posix."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(Path.cwd().resolve())
        except ValueError:
            pass
    return p.as_posix()


def load_toml(path, what="data file") -> dict:
    p = Path(path)
    try:
        return tomllib.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CheckError(f"{what} not found: {p}") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise CheckError(f"{what} {p}: {e}") from None


def tier_file(spec: str, filename: str) -> Path:
    """Resolve a tier spec to a data file.

    ``generic`` -> rules/generic/<filename>; ``oem/amd_vivado`` -> rules/oem/amd_vivado/<filename>;
    ``target/amd/kintex_ultrascale`` -> rules/target/amd/kintex_ultrascale/<filename>; a path to an existing
    ``.toml`` file (e.g. a project-local table in the application repo) is used as it is.
    """
    p = Path(spec)
    if p.suffix == ".toml":
        if not p.is_file():
            raise CheckError(f"data file not found: {spec}")
        return p
    f = FW_ROOT / "rules" / spec / filename
    if not f.is_file():
        raise CheckError(f"no {filename} for tier {spec!r} (looked for {f})")
    return f


def finish(viols, out, label) -> int:
    """Print, write the violations file, return the exit code."""
    for v in viols:
        loc = v.get("location", {})
        where = loc.get("file", "")
        if loc.get("line"):
            where += f":{loc['line']}"
        print(f"{v['severity']:7s} {v['id']}: {v['message']}" + (f" ({where})" if where else ""))
    errors = sum(v["severity"] == "error" for v in viols)
    warnings = sum(v["severity"] == "warning" for v in viols)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(out) + ".tmp")
        tmp.write_text(json.dumps(viols, indent=1), encoding="utf-8")
        os.replace(tmp, out)
    print(f"{'FAIL' if errors else 'PASS'} {label}: {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


def main_wrapper(fn, argv=None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        return fn(argv)
    except CheckError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

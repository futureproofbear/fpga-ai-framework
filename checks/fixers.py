#!/usr/bin/env python3
"""Mechanical fixers for ``harness repair`` (registered as ``[[fixer]]`` in templates/stages.toml).

Each fixer changes exactly one file (the fix's ``touches``) and refuses when the file does not look as the
violation said, so a stale fix cannot damage a constraints file.

    python -I checks/fixers.py append-line --file constraints/top.xdc --text "set_property IOSTANDARD ..."
    python -I checks/fixers.py remove-line --file constraints/top.xdc --line 12 --expect PACKAGE_PIN
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def append_line(path: Path, text: str) -> int:
    if not path.is_file():
        print(f"append-line: {path} does not exist", file=sys.stderr)
        return 1
    body = path.read_text(encoding="utf-8")
    if any(line.strip() == text.strip() for line in body.splitlines()):
        print(f"append-line: already present in {path}")
        return 0
    nl = "\r\n" if "\r\n" in body else "\n"
    if body and not body.endswith(("\n", "\r")):
        body += nl
    path.write_text(body + text + nl, encoding="utf-8", newline="")
    print(f"append-line: added to {path}: {text}")
    return 0


def remove_line(path: Path, line: int, expect: str) -> int:
    if not path.is_file():
        print(f"remove-line: {path} does not exist", file=sys.stderr)
        return 1
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    if not 1 <= line <= len(lines) or expect not in lines[line - 1]:
        print(f"remove-line: {path}:{line} does not contain {expect!r}; refusing", file=sys.stderr)
        return 1
    removed = lines.pop(line - 1)
    path.write_text("".join(lines), encoding="utf-8", newline="")
    print(f"remove-line: removed {path}:{line}: {removed.strip()}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("append-line")
    a.add_argument("--file", required=True)
    a.add_argument("--text", required=True)
    r = sub.add_parser("remove-line")
    r.add_argument("--file", required=True)
    r.add_argument("--line", type=int, required=True)
    r.add_argument("--expect", required=True)
    o = ap.parse_args(argv)
    if o.cmd == "append-line":
        return append_line(Path(o.file), o.text)
    return remove_line(Path(o.file), o.line, o.expect)


if __name__ == "__main__":
    sys.exit(main())

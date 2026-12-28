import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def run_check(script, *args, cwd=None):
    """Run a checker as the gates do (python -I) and return (exit code, stdout+stderr)."""
    p = subprocess.run([sys.executable, "-I", str(ROOT / "checks" / script), *map(str, args)], cwd=cwd,
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


@pytest.fixture
def ku_banks(tmp_path):
    p = tmp_path / "banks.toml"
    p.write_text('''
family = "amd/kintex_ultrascale"
[[bank]]
id = "64"
type = "HP"
vcco = 1.8
default_iostandard = "LVCMOS18"
[[bank]]
id = "84"
type = "HR"
vcco = 3.3
[[pin]]
pin = "AA12"
bank = "64"
pair = "L1"
polarity = "P"
[[pin]]
pin = "AB12"
bank = "64"
pair = "L1"
polarity = "N"
[[pin]]
pin = "AC13"
bank = "64"
[[pin]]
pin = "F12"
bank = "84"
[[pin]]
pin = "G12"
bank = "84"
''', encoding="utf-8")
    return p

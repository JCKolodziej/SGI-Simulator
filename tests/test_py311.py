import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.mark.skipif(shutil.which("python3.11") is None, reason="python3.11 not installed")
def test_sources_parse_on_python_311():
    files = [str(p) for p in SRC.rglob("*.py")]
    code = "import ast,sys\nfor f in sys.argv[1:]: ast.parse(open(f).read(), f)"
    res = subprocess.run(["python3.11", "-c", code, *files], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

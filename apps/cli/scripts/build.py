"""Build dist/42space.pyz: a single-file, stdlib-only zipapp (~100 KB)."""

from __future__ import annotations

import shutil
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MAIN = '''import sys
if sys.version_info < (3, 11):
    sys.stderr.write("42space needs Python >= 3.11 (found %s); set SPACE42_PYTHON\\n" % sys.version.split()[0])
    sys.exit(127)
from space42.cli import main
sys.exit(main())
'''


def build() -> Path:
    output = ROOT / "dist" / "42space.pyz"
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as staging:
        shutil.copytree(
            ROOT / "src" / "space42",
            Path(staging) / "space42",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        (Path(staging) / "__main__.py").write_text(MAIN)
        zipapp.create_archive(staging, output, compressed=True)
    return output


if __name__ == "__main__":
    path = build()
    print(f"built {path} ({path.stat().st_size // 1024} KB)")

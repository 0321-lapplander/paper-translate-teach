#!/usr/bin/env python3
"""Verify Python, PyMuPDF, and XeLaTeX availability across Windows, macOS, and Linux."""

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from compile_and_clean import resolve_xelatex  # noqa: E402


def main() -> int:
    missing: List[str] = []

    py_ok = sys.version_info >= (3, 9)
    if not py_ok:
        missing.append("Python >= 3.9")

    pymupdf_info: Dict[str, Any] = {"installed": False, "version": None}
    try:
        import pymupdf  # type: ignore

        pymupdf_info = {"installed": True, "version": getattr(pymupdf, "__version__", "unknown")}
    except Exception:
        missing.append("pymupdf (pip install pymupdf)")

    xelatex_path = resolve_xelatex()
    if not xelatex_path:
        missing.append("xelatex (TeX Live / MiKTeX / MacTeX)")

    report = {
        "ok": len(missing) == 0,
        "platform": sys.platform,
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
            "meets_min_version": py_ok,
        },
        "pymupdf": pymupdf_info,
        "xelatex": {
            "found": xelatex_path is not None,
            "path": xelatex_path,
        },
        "missing_dependencies": missing,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

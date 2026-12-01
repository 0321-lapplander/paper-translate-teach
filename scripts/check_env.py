#!/usr/bin/env python3
"""Verify Python, PyMuPDF, XeLaTeX, required LaTeX packages, and minimal template compilation."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from compile_and_clean import analyze_log, resolve_xelatex  # noqa: E402

REQUIRED_TEX_FILES: List[str] = [
    "ctexart.cls",
    "tcolorbox.sty",
    "xurl.sty",
    "tabularx.sty",
    "booktabs.sty",
    "multirow.sty",
    "colortbl.sty",
    "xcolor.sty",
    "fancyhdr.sty",
    "titlesec.sty",
    "hyperref.sty",
    "enumitem.sty",
    "placeins.sty",
    "setspace.sty",
    "geometry.sty",
    "amsmath.sty",
    "amssymb.sty",
    "graphicx.sty",
    "float.sty",
    "caption.sty",
]

SMOKE_TEST_TEX = r"""\documentclass[UTF8, a4paper, zihao=5]{ctexart}
\usepackage{geometry}
\usepackage{setspace}
\usepackage{amsmath, amssymb}
\usepackage{graphicx}
\usepackage{booktabs}
\usepackage{multirow}
\usepackage{tabularx}
\usepackage{colortbl}
\usepackage[table]{xcolor}
\usepackage{float}
\usepackage{placeins}
\usepackage{caption}
\usepackage{enumitem}
\usepackage{fancyhdr}
\usepackage{titlesec}
\usepackage{tcolorbox}
\tcbuselibrary{skins, breakable}
\usepackage{xurl}
\usepackage[colorlinks=true]{hyperref}

\IfFontExistsTF{Times New Roman}{%
  \setmainfont{Times New Roman}%
}{%
  \IfFontExistsTF{TeX Gyre Termes}{%
    \setmainfont{TeX Gyre Termes}%
  }{}%
}

\begin{document}
\section{环境自检（Environment Smoke Test）}
中文排版与英文混排测试：Paper Translate \& Teach，数学公式 $E = mc^2$，链接 \url{https://example.org/a/b/c}。

\begin{tcolorbox}[enhanced, breakable, title={测试提示框}]
表格与宏包加载测试。
\end{tcolorbox}

\begin{tabular}{ll}
\toprule
项目 & 状态 \\
\midrule
XeLaTeX & OK \\
\bottomrule
\end{tabular}
\end{document}
"""


def detect_tex_distribution(xelatex_path: Optional[str]) -> str:
    """Detect the installed TeX distribution ('miktex', 'texlive', 'mactex', or 'unknown')."""
    if not xelatex_path:
        return "unknown"

    lower_path = xelatex_path.lower()
    if "miktex" in lower_path:
        return "miktex"
    if sys.platform == "darwin" and ("/library/tex" in lower_path or "mactex" in lower_path):
        return "mactex"
    if "texlive" in lower_path:
        return "texlive"

    try:
        proc = subprocess.run(
            [xelatex_path, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        out_lower = (proc.stdout or "").lower()
        if "miktex" in out_lower:
            return "miktex"
        if "tex live" in out_lower or "texlive" in out_lower:
            return "mactex" if sys.platform == "darwin" else "texlive"
    except Exception:
        pass

    return "unknown"


def resolve_kpsewhich(xelatex_path: Optional[str]) -> Optional[str]:
    """Locate kpsewhich next to xelatex or on PATH."""
    if xelatex_path:
        xe_path = Path(xelatex_path)
        for name in ("kpsewhich.exe", "kpsewhich"):
            cand = xe_path.parent / name
            if cand.is_file():
                return str(cand)
    return shutil.which("kpsewhich")


def check_latex_packages(
    xelatex_path: Optional[str],
    required_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Check required LaTeX class and style files using kpsewhich."""
    req = list(required_files) if required_files is not None else list(REQUIRED_TEX_FILES)
    kpse_bin = resolve_kpsewhich(xelatex_path)
    if not kpse_bin:
        return {
            "kpsewhich": None,
            "checked": req,
            "found": [],
            "missing": [],
            "error": "kpsewhich not found; package pre-check skipped.",
        }

    try:
        proc = subprocess.run(
            [kpse_bin, *req],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except Exception as exc:
        return {
            "kpsewhich": kpse_bin,
            "checked": req,
            "found": [],
            "missing": list(req),
            "error": f"Failed to execute kpsewhich: {exc}",
        }

    found_names = set()
    for line in (proc.stdout or "").splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        base = Path(cleaned).name
        found_names.add(base.lower() if os.name == "nt" else base)

    found: List[str] = []
    missing: List[str] = []
    for fname in req:
        key = fname.lower() if os.name == "nt" else fname
        if key in found_names:
            found.append(fname)
        else:
            missing.append(fname)

    return {
        "kpsewhich": kpse_bin,
        "checked": req,
        "found": found,
        "missing": missing,
        "error": None,
    }


def run_minimal_compile_check(xelatex_path: str, timeout: int = 60) -> Dict[str, Any]:
    """Compile a minimal ctexart + tcolorbox smoke document in a temporary directory."""
    with tempfile.TemporaryDirectory(prefix="ptt_env_check_") as tmpdir:
        work_dir = Path(tmpdir)
        tex_file = work_dir / "smoke_test.tex"
        pdf_file = work_dir / "smoke_test.pdf"
        log_file = work_dir / "smoke_test.log"
        tex_file.write_text(SMOKE_TEST_TEX, encoding="utf-8")

        try:
            proc = subprocess.run(
                [xelatex_path, "-interaction=nonstopmode", tex_file.name],
                cwd=str(work_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {
                "ran": True,
                "ok": False,
                "exit_code": None,
                "pdf_bytes": 0,
                "findings": {"fatal": [f"Smoke compile timed out after {timeout}s"], "missing_char": []},
                "error": f"XeLaTeX minimal compile timed out after {timeout}s",
            }
        except Exception as exc:
            return {
                "ran": True,
                "ok": False,
                "exit_code": None,
                "pdf_bytes": 0,
                "findings": {"fatal": [str(exc)], "missing_char": []},
                "error": f"Failed to run XeLaTeX minimal compile: {exc}",
            }

        findings = analyze_log(log_file)
        pdf_bytes = pdf_file.stat().st_size if pdf_file.is_file() else 0
        has_blocking = bool(findings.get("fatal") or findings.get("missing_char"))
        ok = (proc.returncode == 0) and (pdf_bytes > 0) and not has_blocking
        error_msg = None
        if not ok:
            first_fatal = (findings.get("fatal") or findings.get("missing_char") or [None])[0]
            error_msg = first_fatal or f"Smoke compile failed (exit_code={proc.returncode}, pdf_bytes={pdf_bytes})"

        return {
            "ran": True,
            "ok": ok,
            "exit_code": proc.returncode,
            "pdf_bytes": pdf_bytes,
            "findings": findings,
            "error": error_msg,
        }


def build_remediation_hints(
    distro: str,
    platform_name: str,
    missing_deps: List[str],
    missing_packages: List[str],
    compile_check: Dict[str, Any],
) -> List[str]:
    """Generate actionable remediation hints for MiKTeX, TeX Live, MacTeX, and CJK fonts."""
    hints: List[str] = []

    if any("pymupdf" in d.lower() for d in missing_deps):
        hints.append("Install PyMuPDF: pip install -r requirements.txt")

    if any("xelatex" in d.lower() for d in missing_deps):
        if platform_name.startswith("win"):
            hints.append("Windows: Install MiKTeX (https://miktex.org/) or TeX Live (https://tug.org/texlive/), then ensure xelatex is on PATH or set XELATEX_PATH.")
        elif platform_name == "darwin":
            hints.append("macOS: Install MacTeX (https://tug.org/mactex/) or run 'brew install --cask mactex-no-gui'.")
        else:
            hints.append("Linux (Debian/Ubuntu): sudo apt update && sudo apt install -y texlive-xetex texlive-lang-chinese texlive-latex-extra fonts-noto-cjk")

    if missing_packages:
        pkg_names = " ".join(sorted({Path(p).stem for p in missing_packages}))
        if distro == "miktex":
            hints.append(
                f"MiKTeX missing packages ({', '.join(missing_packages)}): Open MiKTeX Console -> Settings -> enable 'Install missing packages on-the-fly', or run: miktex packages install {pkg_names}"
            )
        elif distro in ("texlive", "mactex"):
            hints.append(
                f"TeX Live/MacTeX missing packages ({', '.join(missing_packages)}): Run 'tlmgr install {pkg_names}' (or install 'texlive-lang-chinese texlive-latex-extra' via OS package manager)."
            )
        else:
            hints.append(f"Missing LaTeX packages/classes: {', '.join(missing_packages)}")

    if compile_check.get("ran") and not compile_check.get("ok"):
        findings = compile_check.get("findings") or {}
        if findings.get("missing_char") or "font" in str(compile_check.get("error", "")).lower():
            if platform_name.startswith("linux"):
                hints.append("CJK/font issue detected: Install Chinese fonts (e.g. 'sudo apt install -y fonts-noto-cjk fonts-arphic-ukai fonts-arphic-uming') and run 'fc-cache -fv'.")
            elif distro == "miktex":
                hints.append("MiKTeX compile/font issue: Check MiKTeX Console updates & CJK/ctex packages, and ensure system CJK fonts (SimSun/Microsoft YaHei/Fandol) are available.")
            else:
                hints.append("XeLaTeX smoke compile failed due to missing fonts or CJK configuration; check ctex fontset/system CJK fonts.")
        elif distro == "miktex":
            hints.append("MiKTeX smoke compile failed: Open MiKTeX Console -> Updates -> Update now, and enable automatic package installation.")
        else:
            hints.append("XeLaTeX smoke compile failed: Inspect compile_check.findings for missing .sty/.cls files or CJK font errors.")

    return hints


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Python, PyMuPDF, XeLaTeX, packages, and minimal template compilation.")
    parser.add_argument("--xelatex", default="auto", help="Path to xelatex executable or 'auto'.")
    parser.add_argument("--skip-compile-check", action="store_true", help="Skip the minimal template XeLaTeX smoke compile.")
    parser.add_argument("--timeout", type=int, default=60, help="Timeout in seconds for smoke compile (default: 60).")
    args = parser.parse_args()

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

    xelatex_path = resolve_xelatex(None if args.xelatex == "auto" else args.xelatex)
    if not xelatex_path:
        missing.append("xelatex (TeX Live / MiKTeX / MacTeX)")

    distro = detect_tex_distribution(xelatex_path)
    if xelatex_path:
        latex_packages = check_latex_packages(xelatex_path)
    else:
        latex_packages = {
            "kpsewhich": None,
            "checked": list(REQUIRED_TEX_FILES),
            "found": [],
            "missing": [],
            "error": "Skipped because xelatex was not found.",
        }

    missing_packages = list(latex_packages.get("missing") or [])
    if missing_packages:
        missing.append(f"LaTeX packages: {', '.join(missing_packages)}")

    if not xelatex_path or args.skip_compile_check:
        compile_check: Dict[str, Any] = {
            "ran": False,
            "ok": None,
            "exit_code": None,
            "pdf_bytes": 0,
            "findings": {},
            "error": "Skipped by --skip-compile-check" if args.skip_compile_check else "Skipped because xelatex was not found.",
        }
    else:
        compile_check = run_minimal_compile_check(xelatex_path, timeout=args.timeout)
        if not compile_check.get("ok"):
            missing.append("XeLaTeX minimal template compile failed")

    hints = build_remediation_hints(distro, sys.platform, missing, missing_packages, compile_check)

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
        "tex_distribution": distro,
        "latex_packages": latex_packages,
        "compile_check": compile_check,
        "missing_dependencies": missing,
        "remediation_hints": hints,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

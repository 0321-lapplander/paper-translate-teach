#!/usr/bin/env python3
"""Compile a XeLaTeX document multiple passes, place PDF cleanly, check logs, and clean temp files."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "resources" / "config.json"
TEMP_EXTS = (".aux", ".log", ".out", ".toc", ".fls", ".fdb_latexmk", ".synctex.gz")


def load_skill_config() -> Dict[str, object]:
    """Read config.json safely."""
    if CONFIG_PATH.is_file():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _candidate_xelatex_paths() -> List[Path]:
    """Return common OS-specific installation paths for xelatex."""
    candidates: List[Path] = []
    if sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA", "")
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "MiKTeX" / "miktex" / "bin" / "x64" / "xelatex.exe")
        candidates.append(Path(program_files) / "MiKTeX" / "miktex" / "bin" / "x64" / "xelatex.exe")
        for drive in ("C:", "D:", "E:"):
            candidates.extend(sorted(Path(f"{drive}\\texlive").glob("*\\bin\\windows\\xelatex.exe"), reverse=True))
    elif sys.platform == "darwin":
        candidates.append(Path("/Library/TeX/texbin/xelatex"))
        candidates.extend(sorted(Path("/usr/local/texlive").glob("*/bin/*/xelatex"), reverse=True))
    else:
        candidates.append(Path("/usr/bin/xelatex"))
        candidates.append(Path("/usr/local/bin/xelatex"))
        candidates.extend(sorted(Path("/usr/local/texlive").glob("*/bin/*/xelatex"), reverse=True))
    return candidates


def resolve_xelatex(cli_arg: Optional[str] = None) -> Optional[str]:
    """Resolve the xelatex executable via CLI arg, env var, config.json, PATH, or standard install dirs."""
    if cli_arg and cli_arg.lower() != "auto":
        if Path(cli_arg).is_file() or shutil.which(cli_arg):
            return cli_arg

    env_path = os.environ.get("XELATEX_PATH", "").strip()
    if env_path and (Path(env_path).is_file() or shutil.which(env_path)):
        return env_path

    cfg = load_skill_config()
    cfg_val = str(cfg.get("tools", {}).get("xelatex", "")).strip() if isinstance(cfg.get("tools"), dict) else ""
    if cfg_val and cfg_val.lower() != "auto" and (Path(cfg_val).is_file() or shutil.which(cfg_val)):
        return cfg_val

    found = shutil.which("xelatex")
    if found:
        return found

    for cand in _candidate_xelatex_paths():
        if cand.is_file():
            return str(cand)

    return None


def analyze_log(log_path: Path) -> Dict[str, List[str]]:
    """Inspect XeLaTeX .log for fatal errors, undefined refs, missing glyphs, and large overfull boxes."""
    findings: Dict[str, List[str]] = {
        "fatal": [],
        "missing_char": [],
        "undefined": [],
        "warnings": [],
        "large_overfull": [],
    }
    if not log_path.is_file():
        findings["fatal"].append(f"Missing log file: {log_path}")
        return findings

    text = log_path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        if line.startswith("!"):
            findings["fatal"].append(line)
        elif "Missing character:" in line:
            findings["missing_char"].append(line)
        elif "Undefined" in line or "There were undefined references" in line:
            findings["undefined"].append(line)
        elif "Overfull \\hbox" in line:
            m = re.search(r"\(([0-9.]+)pt too wide\)", line)
            if m and float(m.group(1)) > 15.0:
                findings["large_overfull"].append(line)
        elif (
            "Warning:" in line
            and "Unused global option" not in line
            and "infwarerr" not in line
            and "You have requested release" not in line
        ):
            findings["warnings"].append(line)

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile .tex with XeLaTeX and clean build artifacts.")
    parser.add_argument("--tex", required=True, help="Path to .tex file.")
    parser.add_argument("--xelatex", default="auto", help="Path to xelatex executable or 'auto'.")
    parser.add_argument("--passes", type=int, default=2, help="Number of xelatex passes (default: 2).")
    parser.add_argument(
        "--pdf-dir",
        default=None,
        help="Optional output directory for compiled PDF (useful when PDFs live in a category subfolder).",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Keep compiled PDF in the same directory as .tex even when .tex is inside latex/.",
    )
    parser.add_argument("--keep-temp", action="store_true", help="Keep .aux/.log/.out/.toc after compilation.")
    args = parser.parse_args()

    xelatex_bin = resolve_xelatex(args.xelatex)
    if not xelatex_bin:
        print(
            json.dumps(
                {
                    "success": False,
                    "error": "xelatex executable not found on PATH or standard install locations.",
                    "hint": "Install TeX Live (Windows/Linux), MiKTeX (Windows), or MacTeX (macOS), or set XELATEX_PATH.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    tex_path = Path(args.tex).resolve()
    if not tex_path.is_file():
        print(json.dumps({"success": False, "error": f".tex file not found: {tex_path}"}, ensure_ascii=False))
        return 2

    cfg = load_skill_config()
    latex_cfg = cfg.get("latex", {}) if isinstance(cfg.get("latex"), dict) else {}
    latex_subfolder = str(latex_cfg.get("subfolder", "latex"))

    work_dir = tex_path.parent
    stem = tex_path.stem
    built_pdf = work_dir / f"{stem}.pdf"
    log_path = work_dir / f"{stem}.log"

    last_code = 0
    for idx in range(1, args.passes + 1):
        proc = subprocess.run(
            [xelatex_bin, "-interaction=nonstopmode", tex_path.name],
            cwd=str(work_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        last_code = proc.returncode
        if last_code != 0 and idx == args.passes:
            break

    findings = analyze_log(log_path)
    has_blocking = bool(findings["fatal"] or findings["missing_char"] or findings["undefined"])
    built_ok = built_pdf.is_file() and built_pdf.stat().st_size > 0
    success = (last_code == 0) and not has_blocking and built_ok

    final_pdf = built_pdf
    if success:
        if args.pdf_dir:
            final_pdf = Path(args.pdf_dir).resolve() / f"{stem}.pdf"
        elif not args.in_place and work_dir.name == latex_subfolder:
            final_pdf = work_dir.parent / f"{stem}.pdf"

        if final_pdf.resolve() != built_pdf.resolve():
            final_pdf.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(built_pdf), str(final_pdf))

    pdf_ok = final_pdf.is_file() and final_pdf.stat().st_size > 0
    cleaned: List[str] = []
    if success and not args.keep_temp:
        for ext in TEMP_EXTS:
            tf = work_dir / f"{stem}{ext}"
            if tf.is_file():
                tf.unlink()
                cleaned.append(tf.name)

    report = {
        "success": success,
        "exit_code": last_code,
        "xelatex": xelatex_bin,
        "tex": str(tex_path),
        "pdf": str(final_pdf) if pdf_ok else None,
        "pdf_bytes": final_pdf.stat().st_size if pdf_ok else 0,
        "findings": findings,
        "cleaned_temp_files": cleaned,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())

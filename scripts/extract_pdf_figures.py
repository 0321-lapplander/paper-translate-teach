#!/usr/bin/env python3
"""Render validated figure crop boxes from a PDF into a paper-specific figures directory."""

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pymupdf as fitz

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "resources" / "config.json"

DEFAULT_DPI = 300
MIN_DPI = 72
MAX_DPI = 600
MAX_OUTPUT_PIXELS = 40_000_000
COORD_EPSILON = 0.5
FORBIDDEN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def load_dpi_settings(config_path: Path = CONFIG_PATH) -> Tuple[int, int, int]:
    """Load default, min, and max figure DPI from resources/config.json with safe fallbacks."""
    default_dpi, min_dpi, max_dpi = DEFAULT_DPI, MIN_DPI, MAX_DPI
    if config_path.is_file():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            fig_cfg = cfg.get("figures", {}) if isinstance(cfg, dict) else {}
            if isinstance(fig_cfg, dict):
                cand_min = fig_cfg.get("min_dpi", min_dpi)
                cand_max = fig_cfg.get("max_dpi", max_dpi)
                cand_def = fig_cfg.get("dpi", default_dpi)
                if (
                    isinstance(cand_min, int)
                    and not isinstance(cand_min, bool)
                    and isinstance(cand_max, int)
                    and not isinstance(cand_max, bool)
                    and 36 <= cand_min <= cand_max <= 1200
                ):
                    min_dpi, max_dpi = cand_min, cand_max
                if (
                    isinstance(cand_def, int)
                    and not isinstance(cand_def, bool)
                    and min_dpi <= cand_def <= max_dpi
                ):
                    default_dpi = cand_def
        except Exception:
            pass
    return default_dpi, min_dpi, max_dpi


def validate_dpi(dpi: Any, min_dpi: int = MIN_DPI, max_dpi: int = MAX_DPI) -> int:
    """Validate render DPI is an integer within [min_dpi, max_dpi]."""
    if not isinstance(dpi, int) or isinstance(dpi, bool):
        raise ValueError(f"DPI must be an integer, got {dpi!r}")
    if dpi < min_dpi or dpi > max_dpi:
        raise ValueError(f"DPI {dpi} out of allowed range [{min_dpi}, {max_dpi}]")
    return dpi


def validate_filename(filename: Any) -> str:
    """Validate output filename is a safe pure .png basename with no traversal or reserved names."""
    if not isinstance(filename, str):
        raise ValueError(f"Filename must be a string, got {filename!r}")
    if not filename or filename != filename.strip():
        raise ValueError(f"Filename must be non-empty without leading/trailing whitespace: {filename!r}")
    if "/" in filename or "\\" in filename:
        raise ValueError(f"Filename must be a pure basename without path separators: {filename!r}")
    if filename in {".", ".."} or Path(filename).name != filename:
        raise ValueError(f"Invalid basename filename: {filename!r}")
    if FORBIDDEN_CHARS_RE.search(filename):
        raise ValueError(f"Filename contains forbidden or control characters: {filename!r}")
    if not filename.lower().endswith(".png"):
        raise ValueError(f"Filename must end with .png: {filename!r}")
    stem = Path(filename).stem
    if not stem or filename.lower() == ".png":
        raise ValueError(f"Filename must have a non-empty stem before .png: {filename!r}")
    if stem.upper() in WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Filename uses a reserved Windows device name: {filename!r}")
    return filename


def validate_rect(rect: Any, page_rect: fitz.Rect, filename: str) -> fitz.Rect:
    """Validate crop rect is finite, non-empty, ordered, and within page bounds."""
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        raise ValueError(f"Rect for {filename} must be a 4-element [x0, y0, x1, y1] array, got {rect!r}")

    coords: List[float] = []
    for val in rect:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ValueError(f"Rect coordinates for {filename} must be numbers, got {rect!r}")
        fval = float(val)
        if not math.isfinite(fval):
            raise ValueError(f"Rect coordinates for {filename} must be finite, got {rect!r}")
        coords.append(fval)

    x0, y0, x1, y1 = coords
    if x0 >= x1 or y0 >= y1:
        raise ValueError(f"Rect for {filename} must satisfy x0 < x1 and y0 < y1, got {rect!r}")
    if (x1 - x0) < 1.0 or (y1 - y0) < 1.0:
        raise ValueError(f"Rect for {filename} is too small (width and height must be >= 1 pt): {rect!r}")

    if (
        x0 < page_rect.x0 - COORD_EPSILON
        or y0 < page_rect.y0 - COORD_EPSILON
        or x1 > page_rect.x1 + COORD_EPSILON
        or y1 > page_rect.y1 + COORD_EPSILON
    ):
        raise ValueError(
            f"Rect {rect!r} for {filename} exceeds page bounds "
            f"[{page_rect.x0:.2f}, {page_rect.y0:.2f}, {page_rect.x1:.2f}, {page_rect.y1:.2f}]"
        )

    clamped = fitz.Rect(
        max(float(page_rect.x0), x0),
        max(float(page_rect.y0), y0),
        min(float(page_rect.x1), x1),
        min(float(page_rect.y1), y1),
    )
    if clamped.is_empty or clamped.width < 1.0 or clamped.height < 1.0:
        raise ValueError(f"Clamped rect for {filename} is empty: {clamped}")
    return clamped


def validate_specs(
    specs: Any,
    doc: fitz.Document,
    dpi: int,
    min_dpi: int = MIN_DPI,
    max_dpi: int = MAX_DPI,
) -> List[Dict[str, Any]]:
    """Validate all crop spec entries against document pages, filenames, and memory budget."""
    validated_dpi = validate_dpi(dpi, min_dpi=min_dpi, max_dpi=max_dpi)
    if not isinstance(specs, list) or not specs:
        raise ValueError("Crop spec JSON must be a non-empty array of {page, filename, rect} objects")

    seen_names = set()
    validated: List[Dict[str, Any]] = []
    total_pages = len(doc)

    for idx, item in enumerate(specs):
        if not isinstance(item, dict):
            raise ValueError(f"Spec entry #{idx} must be a JSON object, got {type(item).__name__}")
        for required_key in ("page", "filename", "rect"):
            if required_key not in item:
                raise ValueError(f"Spec entry #{idx} is missing required field '{required_key}'")

        raw_page = item["page"]
        if not isinstance(raw_page, int) or isinstance(raw_page, bool):
            raise ValueError(f"Spec entry #{idx} 'page' must be an integer, got {raw_page!r}")
        if raw_page < 1 or raw_page > total_pages:
            raise ValueError(f"Invalid 1-based page {raw_page} in entry #{idx} (total pages: {total_pages})")

        fname = validate_filename(item["filename"])
        key_lower = fname.lower()
        if key_lower in seen_names:
            raise ValueError(f"Duplicate output filename in spec (case-insensitive): {fname!r}")
        seen_names.add(key_lower)

        page = doc[raw_page - 1]
        clip = validate_rect(item["rect"], page.rect, fname)

        est_w = (clip.width / 72.0) * validated_dpi
        est_h = (clip.height / 72.0) * validated_dpi
        est_pixels = est_w * est_h
        if est_pixels > MAX_OUTPUT_PIXELS:
            raise ValueError(
                f"Estimated pixel count for {fname} ({int(est_pixels):,} px) exceeds limit "
                f"({MAX_OUTPUT_PIXELS:,} px); reduce DPI or crop region"
            )

        validated.append({"page": raw_page, "filename": fname, "clip": clip})

    return validated


def main() -> int:
    default_dpi, min_dpi, max_dpi = load_dpi_settings()
    parser = argparse.ArgumentParser(description="Extract cropped PDF figures at high DPI with strict spec checks.")
    parser.add_argument("--pdf", required=True, help="Source PDF path.")
    parser.add_argument("--out-dir", required=True, help="Destination directory for extracted PNGs.")
    parser.add_argument(
        "--spec",
        required=True,
        help="Path to JSON array of {page: int, filename: str, rect: [x0, y0, x1, y1]}.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=default_dpi,
        help=f"Render DPI ({min_dpi}..{max_dpi}, default: {default_dpi}).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting existing PNG files in --out-dir.",
    )
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    out_dir = Path(args.out_dir)
    spec_path = Path(args.spec)

    if not pdf_path.is_file():
        print(f"ERROR: PDF not found: {pdf_path}", file=sys.stderr)
        return 1
    if not spec_path.is_file():
        print(f"ERROR: Spec JSON not found: {spec_path}", file=sys.stderr)
        return 1

    try:
        dpi = validate_dpi(args.dpi, min_dpi=min_dpi, max_dpi=max_dpi)
        with open(spec_path, "r", encoding="utf-8-sig") as f:
            specs = json.load(f)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: Invalid input/spec: {exc}", file=sys.stderr)
        return 1

    doc = fitz.open(str(pdf_path))
    results: List[Dict[str, Any]] = []

    try:
        validated_items = validate_specs(specs, doc, dpi, min_dpi=min_dpi, max_dpi=max_dpi)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_dir_resolved = out_dir.resolve()

        planned_paths: List[Path] = []
        for item in validated_items:
            fname = str(item["filename"])
            out_path = (out_dir_resolved / fname).resolve()
            if out_path.parent != out_dir_resolved:
                raise ValueError(f"Output path escapes --out-dir for filename {fname!r}")
            if out_path.exists() and not args.overwrite:
                raise ValueError(
                    f"Output file already exists: {out_path}. Pass --overwrite to replace existing files."
                )
            planned_paths.append(out_path)

        for item, out_path in zip(validated_items, planned_paths):
            page_num = int(item["page"])
            fname = str(item["filename"])
            clip = item["clip"]
            page = doc[page_num - 1]
            pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
            pix.save(str(out_path))
            size_bytes = out_path.stat().st_size
            if size_bytes == 0:
                raise RuntimeError(f"Empty output generated for {out_path}")
            results.append(
                {
                    "filename": fname,
                    "page": page_num,
                    "width": pix.width,
                    "height": pix.height,
                    "bytes": size_bytes,
                    "path": str(out_path),
                }
            )
    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        doc.close()

    print(json.dumps({"extracted_count": len(results), "dpi": dpi, "files": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

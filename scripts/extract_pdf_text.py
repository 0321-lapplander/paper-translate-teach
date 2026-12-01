#!/usr/bin/env python3
"""Extract page-by-page UTF-8 text (or render a page PNG) from a PDF for CLI-only agents."""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pymupdf as fitz

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from extract_pdf_figures import load_dpi_settings, validate_dpi  # noqa: E402


def parse_pages(pages_str: Optional[str], total_pages: int) -> List[int]:
    """Parse 1-based comma-separated page indices and ranges, e.g. '1,3-5'."""
    if not pages_str:
        return list(range(1, total_pages + 1))
    result: List[int] = []
    for part in pages_str.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            result.extend(range(int(a), int(b) + 1))
        elif part:
            result.append(int(part))
    return [p for p in result if 1 <= p <= total_pages]


def main() -> int:
    _, min_dpi, max_dpi = load_dpi_settings()
    parser = argparse.ArgumentParser(description="Extract UTF-8 text or render a preview PNG from a PDF.")
    parser.add_argument("--pdf", required=True, help="Path to source PDF file.")
    parser.add_argument("--pages", default=None, help="1-based page list or ranges, e.g. 1-5.")
    parser.add_argument("--out", default=None, help="Optional output .txt file path (defaults to stdout).")
    parser.add_argument("--render-page", type=int, default=None, help="Optional 1-based page number to render as PNG.")
    parser.add_argument("--render-out", default=None, help="Destination PNG path when --render-page is set.")
    parser.add_argument("--dpi", type=int, default=150, help=f"Render DPI for --render-page ({min_dpi}..{max_dpi}, default: 150).")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.is_file():
        print(f"ERROR: PDF not found: {pdf_path}", file=sys.stderr)
        return 1

    if args.render_page is not None:
        try:
            validate_dpi(args.dpi, min_dpi=min_dpi, max_dpi=max_dpi)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    doc = fitz.open(str(pdf_path))
    try:
        total = len(doc)
        if args.render_page is not None:
            if args.render_page < 1 or args.render_page > total:
                print(f"ERROR: --render-page {args.render_page} out of range (1..{total})", file=sys.stderr)
                return 1
            out_png = Path(args.render_out) if args.render_out else pdf_path.with_suffix(f".page{args.render_page}.png")
            out_png.parent.mkdir(parents=True, exist_ok=True)
            pix = doc[args.render_page - 1].get_pixmap(dpi=args.dpi, alpha=False)
            pix.save(str(out_png))
            print(f"Rendered page {args.render_page}/{total} to {out_png} ({pix.width}x{pix.height})")
            if not args.pages and not args.out:
                return 0

        pages = parse_pages(args.pages, total)
        chunks: List[str] = []
        for pno in pages:
            text = doc[pno - 1].get_text("text")
            chunks.append(f"=== PAGE {pno} / {total} ===\n{text.strip()}\n")
        output = "\n".join(chunks)
    finally:
        doc.close()

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        print(f"Extracted {len(pages)} page(s) to {out_path}")
    else:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

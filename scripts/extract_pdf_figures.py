#!/usr/bin/env python3
"""Render figure crop boxes from a PDF at 300 DPI into a paper-specific figures directory."""

import argparse
import json
import sys
from pathlib import Path

import pymupdf as fitz

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract cropped PDF figures at high DPI.")
    parser.add_argument("--pdf", required=True, help="Source PDF path.")
    parser.add_argument("--out-dir", required=True, help="Destination directory for extracted PNGs.")
    parser.add_argument(
        "--spec",
        required=True,
        help="Path to JSON array of {page: int, filename: str, rect: [x0, y0, x1, y1]}.",
    )
    parser.add_argument("--dpi", type=int, default=300, help="Render DPI (default: 300).")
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

    with open(spec_path, "r", encoding="utf-8-sig") as f:
        specs = json.load(f)

    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    results = []

    try:
        for item in specs:
            page_num = int(item["page"])
            fname = item["filename"]
            rect = item["rect"]
            if page_num < 1 or page_num > len(doc):
                raise ValueError(f"Invalid 1-based page {page_num} for {fname} (total pages: {len(doc)})")
            page = doc[page_num - 1]
            clip = fitz.Rect(*rect)
            pix = page.get_pixmap(dpi=args.dpi, clip=clip, alpha=False)
            out_path = out_dir / fname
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
    finally:
        doc.close()

    print(json.dumps({"extracted_count": len(results), "files": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

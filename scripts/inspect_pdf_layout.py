#!/usr/bin/env python3
"""Inspect image, drawing, and text bounding boxes in a PDF, and optionally suggest figure crop specs."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pymupdf as fitz

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CAPTION_RE = re.compile(r"^(Figure|Fig\.?)\s*([0-9]+[a-z]?)\s*[:.]\s*(.*)$", re.I)
TABLE_RE = re.compile(r"^(Table|Tab\.?)\s*([0-9]+[a-z]?)\s*[:.]", re.I)


def parse_pages(pages_str: Optional[str], total_pages: int) -> List[int]:
    """Parse 1-based comma-separated page indices."""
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


def _rects_overlap_x(r: Tuple[float, float, float, float], band_x0: float, band_x1: float) -> bool:
    return r[2] >= band_x0 + 5.0 and r[0] <= band_x1 - 5.0


def suggest_page_rects(page: fitz.Page, pno: int) -> List[Dict[str, Any]]:
    """Heuristically propose figure crop boxes above each Figure/Fig. caption on a page."""
    page_w = float(page.rect.width)
    page_h = float(page.rect.height)
    imgs = page.get_image_info(xrefs=True)
    raw_drawings = page.get_drawings()
    blocks = [b for b in page.get_text("blocks") if b[6] == 0]

    draw_rects: List[Tuple[float, float, float, float]] = []
    for d in raw_drawings:
        r = d["rect"]
        w, h = r.width, r.height
        if w <= 1.5 and h <= 1.5:
            continue
        # Skip page-wide borders/headers/footers
        if w > page_w * 0.92 and h > page_h * 0.92:
            continue
        if r.y1 < 20.0 or r.y0 > page_h - 20.0:
            continue
        draw_rects.append((float(r.x0), float(r.y0), float(r.x1), float(r.y1)))

    img_rects: List[Tuple[float, float, float, float]] = [
        (float(im["bbox"][0]), float(im["bbox"][1]), float(im["bbox"][2]), float(im["bbox"][3]))
        for im in imgs
    ]

    captions: List[Tuple[Tuple[float, float, float, float], str, str, str]] = []
    for b in blocks:
        txt = " ".join(b[4].split())
        m = CAPTION_RE.match(txt)
        if m:
            captions.append(((float(b[0]), float(b[1]), float(b[2]), float(b[3])), m.group(1), m.group(2), txt))

    captions.sort(key=lambda item: (item[0][1], item[0][0]))
    suggestions: List[Dict[str, Any]] = []

    for cap_bbox, cap_kw, cap_num, cap_txt in captions:
        cx0, cy0, cx1, _ = cap_bbox
        cap_w = cx1 - cx0
        if cap_w > page_w * 0.52:
            band_x0, band_x1 = 0.0, page_w
        elif (cx0 + cx1) * 0.5 < page_w * 0.5:
            band_x0, band_x1 = 0.0, page_w * 0.52
        else:
            band_x0, band_x1 = page_w * 0.48, page_w

        # Determine vertical ceiling from preceding prose/caption blocks in same band
        y_ceil = 24.0
        for b in blocks:
            bx0, by0, bx1, by1 = float(b[0]), float(b[1]), float(b[2]), float(b[3])
            if by1 > cy0 - 4.0:
                continue
            if not _rects_overlap_x((bx0, by0, bx1, by1), band_x0, band_x1):
                continue
            b_txt = " ".join(b[4].split())
            if by0 < 35.0 and len(b_txt) < 80:
                continue
            is_prev_cap = bool(CAPTION_RE.match(b_txt) or TABLE_RE.match(b_txt))
            overlaps_img = any(
                not (bx1 < ir[0] or bx0 > ir[2] or by1 < ir[1] or by0 > ir[3]) for ir in img_rects
            )
            is_dense_prose = (len(b_txt) >= 90 and (bx1 - bx0) > 140.0 and not overlaps_img)
            if is_prev_cap or is_dense_prose:
                y_ceil = max(y_ceil, by1 + 2.0)

        matched_rects: List[Tuple[float, float, float, float]] = []
        for r in img_rects + draw_rects:
            if not _rects_overlap_x(r, band_x0, band_x1):
                continue
            if r[3] <= y_ceil or r[1] >= cy0 - 1.0:
                continue
            matched_rects.append((r[0], r[1], r[2], min(r[3], cy0 - 2.0)))

        if not matched_rects:
            continue

        ux0 = max(0.0, min(r[0] for r in matched_rects) - 2.0)
        uy0 = max(0.0, min(r[1] for r in matched_rects) - 2.0)
        ux1 = min(page_w, max(r[2] for r in matched_rects) + 2.0)
        uy1 = min(cy0 - 2.0, max(r[3] for r in matched_rects) + 1.0)

        # Include short diagram labels that sit immediately inside/around the visual box
        for b in blocks:
            bx0, by0, bx1, by1 = float(b[0]), float(b[1]), float(b[2]), float(b[3])
            if by1 >= cy0 - 2.0 or by0 < max(y_ceil, uy0 - 18.0):
                continue
            if not _rects_overlap_x((bx0, by0, bx1, by1), max(band_x0, ux0 - 20.0), min(band_x1, ux1 + 20.0)):
                continue
            b_txt = " ".join(b[4].split())
            if len(b_txt) < 80 and not CAPTION_RE.match(b_txt) and not TABLE_RE.match(b_txt):
                ux0 = min(ux0, max(0.0, bx0 - 2.0))
                uy0 = min(uy0, max(y_ceil, by0 - 2.0))
                ux1 = max(ux1, min(page_w, bx1 + 2.0))
                uy1 = max(uy1, min(cy0 - 2.0, by1 + 1.0))

        if (ux1 - ux0) < 30.0 or (uy1 - uy0) < 20.0:
            continue

        label_clean = f"fig{cap_num.zfill(2) if cap_num.isdigit() else cap_num}_suggested.png"
        suggestions.append(
            {
                "page": pno,
                "figure_label": f"{cap_kw} {cap_num}",
                "filename": label_clean,
                "rect": [round(ux0, 1), round(uy0, 1), round(ux1, 1), round(uy1, 1)],
                "caption_preview": cap_txt[:100],
            }
        )

    return suggestions


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect PDF page layouts for figure extraction.")
    parser.add_argument("--pdf", required=True, help="Path to PDF file.")
    parser.add_argument("--pages", default=None, help="1-based page list or ranges, e.g. 2,3,5-7.")
    parser.add_argument("--all-pages", action="store_true", help="Print all pages even without images/captions.")
    parser.add_argument(
        "--suggest-rects",
        action="store_true",
        help="Suggest figure crop rectangles above each Figure/Fig. caption as JSON.",
    )
    parser.add_argument("--json", action="store_true", help="Output only suggested rects JSON (implies --suggest-rects).")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.is_file():
        print(f"ERROR: PDF not found: {pdf_path}", file=sys.stderr)
        return 1

    doc = fitz.open(str(pdf_path))
    pages = parse_pages(args.pages, len(doc))
    all_suggestions: List[Dict[str, Any]] = []

    for pno in pages:
        page = doc[pno - 1]
        imgs = page.get_image_info(xrefs=True)
        drawings = page.get_drawings()
        blocks = [b for b in page.get_text("blocks") if b[6] == 0]
        has_fig_caption = any(
            "figure" in b[4].lower() or "fig." in b[4].lower() or "table" in b[4].lower() for b in blocks
        )
        if not args.all_pages and not args.pages and not imgs and len(drawings) < 3 and not has_fig_caption:
            continue

        if args.suggest_rects or args.json:
            all_suggestions.extend(suggest_page_rects(page, pno))

        if args.json:
            continue

        print(f"\n================ PAGE {pno} (rect={tuple(round(v, 1) for v in page.rect)}) ================")
        print(f"Images ({len(imgs)}):")
        for idx, im in enumerate(imgs):
            bbox = tuple(round(v, 2) for v in im["bbox"])
            print(f"  img[{idx}] bbox={bbox} px={im['width']}x{im['height']}")

        print(f"Drawings count: {len(drawings)}")
        if drawings:
            xs0 = [d["rect"].x0 for d in drawings]
            ys0 = [d["rect"].y0 for d in drawings]
            xs1 = [d["rect"].x1 for d in drawings]
            ys1 = [d["rect"].y1 for d in drawings]
            print(f"  drawings overall bbox=({min(xs0):.1f}, {min(ys0):.1f}, {max(xs1):.1f}, {max(ys1):.1f})")

        print(f"Text blocks ({len(blocks)}):")
        for b in blocks:
            txt = " ".join(b[4].split())[:110]
            print(f"  [{b[0]:.1f}, {b[1]:.1f}, {b[2]:.1f}, {b[3]:.1f}] {txt}")

    doc.close()

    if args.json:
        print(json.dumps(all_suggestions, ensure_ascii=False, indent=2))
    elif args.suggest_rects:
        print("\n================ SUGGESTED FIGURE CROP SPECS (VERIFY VISUALLY) ================")
        print(json.dumps(all_suggestions, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

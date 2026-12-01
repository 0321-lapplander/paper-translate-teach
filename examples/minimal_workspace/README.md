# Minimal Example Workspace

This directory contains a minimal synthetic paper PDF fixture (`paper/2601.00001v1.pdf`) for verifying the `paper-translate-teach` scripts without touching real literature folders.

> Tip: Copy `examples/minimal_workspace/` to a temporary directory before running mutating commands (`--mode apply`, `--execute`, etc.) so the example fixture stays clean.

## Quick Verification Commands

1. Environment check:
   ```bash
   python ../../scripts/check_env.py
   ```
2. Incremental inspection:
   ```bash
   python ../../scripts/scan_and_rename_papers.py --workspace . --mode inspect
   ```
3. Suggest figure crop rectangles:
   ```bash
   python ../../scripts/inspect_pdf_layout.py --pdf paper/2601.00001v1.pdf --suggest-rects --json
   ```
4. Extract validated figure PNG (run in a copied temp workspace):
   ```bash
   python ../../scripts/extract_pdf_figures.py --pdf paper/2601.00001v1.pdf --out-dir figures/test_figures --spec sample_crop_spec.json --dpi 300
   ```

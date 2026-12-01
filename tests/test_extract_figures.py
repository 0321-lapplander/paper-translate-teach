import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import extract_pdf_figures as epf  # noqa: E402


class TestExtractFiguresValidation(unittest.TestCase):
    def _create_sample_pdf(self, path: Path) -> None:
        doc = fitz.open()
        p = doc.new_page(width=400, height=400)
        shape = p.new_shape()
        shape.draw_rect(fitz.Rect(50, 50, 250, 200))
        shape.finish(color=(0, 0, 1), fill=(0.9, 0.9, 1.0))
        shape.commit()
        doc.save(str(path))
        doc.close()

    def test_validate_filename_rejects_traversal_and_reserved(self) -> None:
        self.assertEqual(epf.validate_filename("fig01_overview.png"), "fig01_overview.png")
        bad_names = [
            "../evil.png",
            "sub/fig01.png",
            "sub\\fig01.png",
            "C:\\fig01.png",
            "fig01.jpg",
            "fig01.PNG.exe",
            ".png",
            "",
            " fig01.png",
            "CON.png",
            "nul.png",
            "fig?.png",
        ]
        for bad in bad_names:
            with self.subTest(filename=bad):
                with self.assertRaises(ValueError):
                    epf.validate_filename(bad)

    def test_validate_rect_bounds_and_dpi(self) -> None:
        page_rect = fitz.Rect(0, 0, 400, 400)
        valid = epf.validate_rect([10, 20, 200, 150], page_rect, "fig01.png")
        self.assertEqual(valid, fitz.Rect(10, 20, 200, 150))

        # Slight epsilon within 0.5pt gets clamped cleanly
        clamped = epf.validate_rect([-0.2, 0, 400.3, 200], page_rect, "fig01.png")
        self.assertEqual(clamped, fitz.Rect(0, 0, 400, 200))

        bad_rects = [
            [-5, 0, 100, 100],
            [0, 0, 405, 100],
            [200, 100, 100, 200],
            [10, 10, 10.5, 50],
            [0, 0, float("nan"), 100],
            [0, 0, 100],
            [True, 0, 100, 100],
        ]
        for r in bad_rects:
            with self.subTest(rect=r):
                with self.assertRaises(ValueError):
                    epf.validate_rect(r, page_rect, "fig01.png")

        with self.assertRaises(ValueError):
            epf.validate_dpi(30)
        with self.assertRaises(ValueError):
            epf.validate_dpi(1200)
        self.assertEqual(epf.validate_dpi(300), 300)

        # Custom config-driven DPI bounds
        with self.assertRaises(ValueError):
            epf.validate_dpi(100, min_dpi=150, max_dpi=400)
        self.assertEqual(epf.validate_dpi(150, min_dpi=150, max_dpi=400), 150)

        default_dpi, min_dpi, max_dpi = epf.load_dpi_settings()
        self.assertEqual((default_dpi, min_dpi, max_dpi), (300, 72, 600))

    def test_validate_specs_duplicates_and_pixel_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "sample.pdf"
            self._create_sample_pdf(pdf_path)
            doc = fitz.open(str(pdf_path))
            try:
                with self.assertRaises(ValueError):
                    epf.validate_specs(
                        [
                            {"page": 1, "filename": "Fig1.png", "rect": [10, 10, 100, 100]},
                            {"page": 1, "filename": "fig1.png", "rect": [20, 20, 120, 120]},
                        ],
                        doc,
                        dpi=300,
                    )
                with self.assertRaises(ValueError):
                    epf.validate_specs(
                        [{"page": 2, "filename": "fig1.png", "rect": [10, 10, 100, 100]}],
                        doc,
                        dpi=300,
                    )
                # Large page with huge DPI exceeding 40M px
                big_doc = fitz.open()
                big_doc.new_page(width=2000, height=2000)
                try:
                    with self.assertRaises(ValueError):
                        epf.validate_specs(
                            [{"page": 1, "filename": "huge.png", "rect": [0, 0, 2000, 2000]}],
                            big_doc,
                            dpi=600,
                        )
                finally:
                    big_doc.close()
            finally:
                doc.close()

    def test_cli_extract_and_overwrite_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            pdf_path = tmp / "sample.pdf"
            self._create_sample_pdf(pdf_path)
            out_dir = tmp / "figures" / "sample_figures"
            spec_path = tmp / "spec.json"
            spec_path.write_text(
                json.dumps([{"page": 1, "filename": "fig01.png", "rect": [45, 45, 255, 205]}]),
                encoding="utf-8",
            )

            script = SCRIPTS_DIR / "extract_pdf_figures.py"
            res1 = subprocess.run(
                [sys.executable, str(script), "--pdf", str(pdf_path), "--out-dir", str(out_dir), "--spec", str(spec_path), "--dpi", "150"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            out_png = out_dir / "fig01.png"
            self.assertTrue(out_png.is_file())
            self.assertGreater(out_png.stat().st_size, 0)

            # Second run without --overwrite must fail cleanly
            res2 = subprocess.run(
                [sys.executable, str(script), "--pdf", str(pdf_path), "--out-dir", str(out_dir), "--spec", str(spec_path), "--dpi", "150"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertNotEqual(res2.returncode, 0)
            self.assertIn("--overwrite", res2.stderr)

            # With --overwrite it succeeds
            res3 = subprocess.run(
                [sys.executable, str(script), "--pdf", str(pdf_path), "--out-dir", str(out_dir), "--spec", str(spec_path), "--dpi", "150", "--overwrite"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res3.returncode, 0, res3.stderr)

            # extract_pdf_text.py --render-page validates DPI bounds as well
            text_script = SCRIPTS_DIR / "extract_pdf_text.py"
            bad_render = subprocess.run(
                [sys.executable, str(text_script), "--pdf", str(pdf_path), "--render-page", "1", "--dpi", "1200"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertNotEqual(bad_render.returncode, 0)
            self.assertIn("out of allowed range", bad_render.stderr)


if __name__ == "__main__":
    unittest.main()

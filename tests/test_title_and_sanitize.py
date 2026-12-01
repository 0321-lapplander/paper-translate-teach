import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import scan_and_rename_papers as srp  # noqa: E402


class TestTitleAndSanitize(unittest.TestCase):
    def test_normalize_all_caps_title_preserves_acronyms_and_hyphens(self) -> None:
        raw = "MRNA DELIVERY FOR 3D MRI AND AI VIA LLMS"
        got = srp.normalize_all_caps_title(raw)
        self.assertEqual(got, "mRNA Delivery for 3D MRI and AI via LLMs")

        raw_custom = "CRYO-EM AND CRISPR IN BIO-LABS"
        got_custom = srp.normalize_all_caps_title(
            raw_custom, extra_acronyms={"CRYO": "Cryo", "EM": "EM", "CRISPR": "CRISPR"}
        )
        self.assertEqual(got_custom, "Cryo-EM and CRISPR in Bio-Labs")

    def test_is_boilerplate_line_and_cryptic_stem(self) -> None:
        self.assertTrue(srp.is_boilerplate_line("arXiv:2601.00001v1 [cs.DL]"))
        self.assertTrue(srp.is_boilerplate_line("Published as a conference paper at ICLR 2026"))
        self.assertTrue(srp.is_boilerplate_line("12"))
        self.assertFalse(srp.is_boilerplate_line("Attention Is All You Need"))

        self.assertTrue(srp.looks_cryptic_stem("2601.00001v1"))
        self.assertTrue(srp.looks_cryptic_stem("10.1000_example_2026"))
        self.assertTrue(srp.looks_cryptic_stem("paper_12"))
        self.assertFalse(srp.looks_cryptic_stem("Attention Is All You Need"))

    def test_sanitize_title_to_stem_and_category(self) -> None:
        raw = 'Vision/Language: A "New" Benchmark? <2026> #1 & 100% *Fast*'
        stem = srp.sanitize_title_to_stem(raw, max_len=120, replace_colon_with=" - ")
        self.assertNotIn(":", stem)
        self.assertNotIn("/", stem)
        self.assertNotIn("#", stem)
        self.assertNotIn("%", stem)
        self.assertNotIn("&", stem)
        self.assertNotIn("?", stem)
        self.assertEqual(stem, "Vision Language - A New Benchmark 2026 1 100 Fast")

        long_stem = srp.sanitize_title_to_stem("Word " * 40, max_len=45)
        self.assertLessEqual(len(long_stem), 45)
        self.assertEqual(srp.sanitize_title_to_stem("///???"), "untitled_paper")
        self.assertEqual(srp.sanitize_category_name("  vision/3d:test*  "), "vision_3d_test")

    def test_extract_candidate_title_page1_font_and_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            # 1. Font hierarchy + arXiv boilerplate line
            pdf1 = tmp / "2601.12345v1.pdf"
            doc = fitz.open()
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 45), "arXiv:2601.12345v1 [q-bio.BM]", fontsize=9)
            page.insert_text((72, 100), "LEARNING MOLECULAR PATHWAYS FROM", fontsize=18)
            page.insert_text((72, 124), "CLINICAL TIME SERIES", fontsize=18)
            page.insert_text((72, 165), "Jane Doe, John Smith", fontsize=11)
            doc.save(str(pdf1))
            doc.close()

            title, src = srp.extract_candidate_title(pdf1)
            self.assertEqual(src, "page1_font")
            self.assertEqual(title, "Learning Molecular Pathways from Clinical Time Series")

            # 2. Metadata fallback when page 1 has no usable text
            pdf2 = tmp / "scan_only.pdf"
            doc2 = fitz.open()
            doc2.new_page(width=595, height=842)
            doc2.set_metadata({"title": "METADATA ONLY PAPER TITLE"})
            doc2.save(str(pdf2))
            doc2.close()

            title2, src2 = srp.extract_candidate_title(pdf2)
            self.assertEqual(src2, "metadata")
            self.assertEqual(title2, "Metadata Only Paper Title")

            # 3. Corrupt file falls back to stem
            bad_pdf = tmp / "broken_file.pdf"
            bad_pdf.write_bytes(b"not a pdf")
            title3, src3 = srp.extract_candidate_title(bad_pdf)
            self.assertEqual(src3, "fallback_stem")
            self.assertEqual(title3, "broken_file")


if __name__ == "__main__":
    unittest.main()

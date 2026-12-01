import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
EXAMPLE_WS = REPO_ROOT / "examples" / "minimal_workspace"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_env  # noqa: E402
import compile_and_clean  # noqa: E402


class TestCheckEnvAndE2E(unittest.TestCase):
    def test_analyze_log_flags_errors_and_overfull(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "sample.log"
            log_path.write_text(
                "\n".join(
                    [
                        "! Undefined control sequence.",
                        "Missing character: There is no ① in font!",
                        "LaTeX Warning: There were undefined references.",
                        "Overfull \\hbox (22.5pt too wide) in paragraph at lines 10--11",
                        "Overfull \\hbox (3.0pt too wide) in paragraph at lines 12--13",
                    ]
                ),
                encoding="utf-8",
            )
            findings = compile_and_clean.analyze_log(log_path)
            self.assertEqual(len(findings["fatal"]), 1)
            self.assertEqual(len(findings["missing_char"]), 1)
            self.assertEqual(len(findings["undefined"]), 1)
            self.assertEqual(len(findings["large_overfull"]), 1)

    def test_build_remediation_hints_for_distros(self) -> None:
        miktex_hints = check_env.build_remediation_hints(
            "miktex", "win32", [], ["tcolorbox.sty"], {"ran": True, "ok": False, "error": "missing font"}
        )
        self.assertTrue(any("MiKTeX" in h for h in miktex_hints))

        texlive_hints = check_env.build_remediation_hints(
            "texlive", "linux", ["xelatex"], ["ctexart.cls"], {"ran": False, "ok": None}
        )
        self.assertTrue(any("tlmgr install" in h for h in texlive_hints))
        self.assertTrue(any("texlive-lang-chinese" in h for h in texlive_hints))

    def test_check_env_cli(self) -> None:
        script = SCRIPTS_DIR / "check_env.py"
        has_xelatex = compile_and_clean.resolve_xelatex() is not None
        cmd = [sys.executable, str(script)]
        if not has_xelatex:
            cmd.append("--skip-compile-check")
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        report = json.loads(res.stdout)
        self.assertIn("tex_distribution", report)
        self.assertIn("latex_packages", report)
        self.assertIn("compile_check", report)
        if has_xelatex:
            self.assertEqual(res.returncode, 0, res.stdout)
            self.assertTrue(report["ok"])
            self.assertTrue(report["compile_check"]["ok"])

    def test_minimal_pdf_fixture_end_to_end(self) -> None:
        fixture_pdf = EXAMPLE_WS / "paper" / "2601.00001v1.pdf"
        self.assertTrue(fixture_pdf.is_file(), f"Missing fixture PDF: {fixture_pdf}")

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            (ws / "paper").mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(fixture_pdf), str(ws / "paper" / "2601.00001v1.pdf"))

            scanner = str(SCRIPTS_DIR / "scan_and_rename_papers.py")
            text_script = str(SCRIPTS_DIR / "extract_pdf_text.py")
            layout_script = str(SCRIPTS_DIR / "inspect_pdf_layout.py")
            fig_script = str(SCRIPTS_DIR / "extract_pdf_figures.py")
            compile_script = str(SCRIPTS_DIR / "compile_and_clean.py")

            # 1. Inspect
            r_inspect = subprocess.run(
                [sys.executable, scanner, "--workspace", str(ws), "--mode", "inspect"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_inspect.returncode, 0, r_inspect.stderr)
            inspect_data = json.loads(r_inspect.stdout)
            self.assertEqual(inspect_data["pending_count"], 1)
            self.assertTrue(inspect_data["pending"][0]["cryptic_filename"])
            stem = inspect_data["pending"][0]["candidate_stem"]
            self.assertEqual(stem, "A Minimal Benchmark for Multi-Stage Document Analysis")

            # 2. Apply rename
            r_apply = subprocess.run(
                [sys.executable, scanner, "--workspace", str(ws), "--mode", "apply", "--auto-rename"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_apply.returncode, 0, r_apply.stderr)
            renamed_pdf = ws / "paper" / f"{stem}.pdf"
            self.assertTrue(renamed_pdf.is_file())

            # 3. Extract text
            r_text = subprocess.run(
                [sys.executable, text_script, "--pdf", str(renamed_pdf), "--pages", "1-2"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_text.returncode, 0, r_text.stderr)
            self.assertIn("Analysis Engine", r_text.stdout)

            # 4. Suggest layout rects
            r_layout = subprocess.run(
                [sys.executable, layout_script, "--pdf", str(renamed_pdf), "--suggest-rects", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_layout.returncode, 0, r_layout.stderr)
            suggestions = json.loads(r_layout.stdout)
            self.assertEqual(len(suggestions), 1)
            spec_file = ws / "crop_spec.json"
            spec_file.write_text(
                json.dumps(
                    [
                        {
                            "page": suggestions[0]["page"],
                            "filename": "fig01_overview.png",
                            "rect": suggestions[0]["rect"],
                        }
                    ]
                ),
                encoding="utf-8",
            )

            # 5. Extract figure PNG
            fig_dir = ws / "figures" / f"{stem}_figures"
            r_fig = subprocess.run(
                [sys.executable, fig_script, "--pdf", str(renamed_pdf), "--out-dir", str(fig_dir), "--spec", str(spec_file), "--dpi", "150"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_fig.returncode, 0, r_fig.stderr)
            self.assertTrue((fig_dir / "fig01_overview.png").is_file())

            # 6. Produce & compile translate/teach LaTeX (real XeLaTeX when installed)
            for area, heading in (("translate", "中文全译文测试"), ("teach", "深度精读讲义测试")):
                tex_path = ws / area / "latex" / f"{stem}.tex"
                tex_path.write_text(
                    "\n".join(
                        [
                            r"\documentclass[UTF8, a4paper, zihao=5]{ctexart}",
                            r"\usepackage{graphicx}",
                            rf"\graphicspath{{{{../../figures/{stem}_figures/}}}}",
                            r"\begin{document}",
                            rf"\section{{{heading}}}",
                            r"端到端流程测试：",
                            r"\includegraphics[width=0.6\linewidth]{fig01_overview.png}",
                            r"\end{document}",
                        ]
                    ),
                    encoding="utf-8",
                )
                if compile_and_clean.resolve_xelatex():
                    r_comp = subprocess.run(
                        [sys.executable, compile_script, "--tex", str(tex_path), "--passes", "1"],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                    )
                    self.assertEqual(r_comp.returncode, 0, r_comp.stdout + r_comp.stderr)
                    comp_data = json.loads(r_comp.stdout)
                    self.assertTrue(comp_data["success"])
                else:
                    out_pdf = ws / area / f"{stem}.pdf"
                    d = fitz.open()
                    d.new_page()
                    d.save(str(out_pdf))
                    d.close()

            self.assertTrue((ws / "translate" / f"{stem}.pdf").is_file())
            self.assertTrue((ws / "teach" / f"{stem}.pdf").is_file())

            # 7. mark-done -> inspect confirms completed
            r_done = subprocess.run(
                [sys.executable, scanner, "--workspace", str(ws), "--mode", "mark-done", "--stem", stem],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r_done.returncode, 0, r_done.stderr)

            r_final = subprocess.run(
                [sys.executable, scanner, "--workspace", str(ws), "--mode", "inspect"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            final_data = json.loads(r_final.stdout)
            self.assertEqual(final_data["completed_count"], 1)
            self.assertEqual(final_data["pending_count"], 0)


if __name__ == "__main__":
    unittest.main()

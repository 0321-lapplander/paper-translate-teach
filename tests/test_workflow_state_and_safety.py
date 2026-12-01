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

import scan_and_rename_papers as srp  # noqa: E402


def _make_pdf(path: Path, title: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 100), title, fontsize=18)
    doc.save(str(path))
    doc.close()


class TestWorkflowStateAndSafety(unittest.TestCase):
    def _run_scanner(self, *args: str) -> subprocess.CompletedProcess:
        script = SCRIPTS_DIR / "scan_and_rename_papers.py"
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_state_machine_sha256_manifest_and_clearable_figures(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            pdf_path = ws / "paper" / "2601.00001v1.pdf"
            _make_pdf(pdf_path, "Minimal State Machine Test Paper")

            # 1. Inspect -> new
            res = self._run_scanner("--workspace", str(ws), "--mode", "inspect")
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(data["pending_count"], 1)
            self.assertEqual(data["pending"][0]["status"], "new")

            # 2. Apply auto-rename
            res = self._run_scanner("--workspace", str(ws), "--mode", "apply", "--auto-rename")
            self.assertEqual(res.returncode, 0, res.stderr)
            stem = "Minimal State Machine Test Paper"
            self.assertTrue((ws / "paper" / f"{stem}.pdf").is_file())

            # 3. Create figures + translate only -> partial
            fig_dir = ws / "figures" / f"{stem}_figures"
            fig_dir.mkdir(parents=True, exist_ok=True)
            (fig_dir / "fig01.png").write_bytes(b"pngdata")
            (ws / "translate" / "latex" / f"{stem}.tex").write_text(
                f"\\graphicspath{{{{../../figures/{stem}_figures/}}}}", encoding="utf-8"
            )
            (ws / "translate" / f"{stem}.pdf").write_bytes(b"%PDF-1.4\ntrans")

            res = self._run_scanner("--workspace", str(ws), "--mode", "inspect")
            partial = json.loads(res.stdout)
            self.assertEqual(partial["pending"][0]["status"], "partial")
            self.assertTrue(partial["pending"][0]["stages"]["translate"])
            self.assertFalse(partial["pending"][0]["stages"]["teach"])

            # 4. Complete teach -> mark-done creates manifest + done
            (ws / "teach" / "latex" / f"{stem}.tex").write_text(
                f"\\graphicspath{{{{../../figures/{stem}_figures/}}}}", encoding="utf-8"
            )
            (ws / "teach" / f"{stem}.pdf").write_bytes(b"%PDF-1.4\nteach")

            res = self._run_scanner(
                "--workspace", str(ws), "--mode", "mark-done", "--stem", stem, "--agent", "unit-test", "--model", "mock"
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            md = json.loads(res.stdout)
            self.assertTrue(md["entry"]["human_review_required"])
            self.assertIn("skill_version", md["entry"])
            manifest_path = Path(md["manifest_file"])
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["generation_mode"], "agent_assisted_requires_human_review")
            self.assertEqual(manifest["source_pdf"]["sha256"], md["entry"]["sha256"])
            self.assertTrue(manifest["artifacts"]["translate_pdf"]["exists"])

            # 5. Deleting figures cache keeps status == done
            (fig_dir / "fig01.png").unlink()
            fig_dir.rmdir()
            res = self._run_scanner("--workspace", str(ws), "--mode", "inspect")
            after_clear = json.loads(res.stdout)
            self.assertEqual(after_clear["completed_count"], 1)
            self.assertEqual(after_clear["pending_count"], 0)
            self.assertFalse(after_clear["completed"][0]["figures_cached"])

    def test_tidy_latex_dry_run_conflict_execute_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "paper").mkdir(parents=True, exist_ok=True)
            (ws / "figures" / "Alpha_figures").mkdir(parents=True, exist_ok=True)
            (ws / "translate" / "latex").mkdir(parents=True, exist_ok=True)
            (ws / "teach" / "latex").mkdir(parents=True, exist_ok=True)

            loose_tex = ws / "translate" / "Alpha.tex"
            loose_tex.write_text("\\graphicspath{{./figures/Alpha_figures/}}\n", encoding="utf-8")

            # Default tidy-latex is dry-run
            dry = self._run_scanner("--workspace", str(ws), "--mode", "tidy-latex")
            self.assertEqual(dry.returncode, 0, dry.stderr)
            dry_json = json.loads(dry.stdout)
            self.assertTrue(dry_json["dry_run"])
            self.assertTrue(loose_tex.is_file())

            # Introduce conflict in translate/latex/Alpha.tex -> aborts
            archived_tex = ws / "translate" / "latex" / "Alpha.tex"
            archived_tex.write_text("existing", encoding="utf-8")
            conflict_res = self._run_scanner("--workspace", str(ws), "--mode", "tidy-latex", "--execute")
            self.assertEqual(conflict_res.returncode, 2)
            self.assertFalse(json.loads(conflict_res.stdout)["ok"])
            self.assertTrue(loose_tex.is_file())

            # Remove conflict -> execute succeeds and rewrites graphicspath
            archived_tex.unlink()
            exec_res = self._run_scanner("--workspace", str(ws), "--mode", "tidy-latex", "--execute")
            self.assertEqual(exec_res.returncode, 0, exec_res.stderr)
            exec_json = json.loads(exec_res.stdout)
            self.assertTrue(exec_json["ok"])
            self.assertFalse(loose_tex.exists())
            self.assertTrue(archived_tex.is_file())
            self.assertIn("../../figures/Alpha_figures/", archived_tex.read_text(encoding="utf-8"))

            # Rollback dry-run then execute restores original location & graphicspath
            log_path = exec_json["operation_log"]
            rb_dry = self._run_scanner("--workspace", str(ws), "--mode", "rollback", "--log", log_path)
            self.assertEqual(rb_dry.returncode, 0, rb_dry.stderr)
            self.assertTrue(archived_tex.is_file())

            rb_exec = self._run_scanner("--workspace", str(ws), "--mode", "rollback", "--log", log_path, "--execute")
            self.assertEqual(rb_exec.returncode, 0, rb_exec.stderr)
            self.assertTrue(loose_tex.is_file())
            self.assertFalse(archived_tex.exists())
            self.assertIn("./figures/Alpha_figures/", loose_tex.read_text(encoding="utf-8"))

    def test_categorize_and_reset_stage_backup_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            stem = "Cat Paper"
            _make_pdf(ws / "paper" / f"{stem}.pdf", stem)
            (ws / "figures" / f"{stem}_figures").mkdir(parents=True, exist_ok=True)
            (ws / "figures" / f"{stem}_figures" / "fig01.png").write_bytes(b"img")
            (ws / "translate" / "latex").mkdir(parents=True, exist_ok=True)
            (ws / "teach" / "latex").mkdir(parents=True, exist_ok=True)
            (ws / "translate" / "latex" / f"{stem}.tex").write_text("\\graphicspath{{../../figures/Cat Paper_figures/}}", encoding="utf-8")
            (ws / "translate" / f"{stem}.pdf").write_bytes(b"%PDF-t")
            (ws / "teach" / "latex" / f"{stem}.tex").write_text("\\graphicspath{{../../figures/Cat Paper_figures/}}", encoding="utf-8")
            (ws / "teach" / f"{stem}.pdf").write_bytes(b"%PDF-g")
            self._run_scanner("--workspace", str(ws), "--mode", "mark-done", "--stem", stem)

            cat_map = ws / "cats.json"
            cat_map.write_text(json.dumps({stem: "vision"}), encoding="utf-8")

            # Default categorize is dry-run
            dry = self._run_scanner("--workspace", str(ws), "--mode", "categorize", "--category-map", str(cat_map))
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertTrue(json.loads(dry.stdout)["dry_run"])
            self.assertTrue((ws / "paper" / f"{stem}.pdf").is_file())

            # Execute categorize
            ex = self._run_scanner("--workspace", str(ws), "--mode", "categorize", "--category-map", str(cat_map), "--execute")
            self.assertEqual(ex.returncode, 0, ex.stderr)
            ex_json = json.loads(ex.stdout)
            self.assertTrue((ws / "paper" / "vision" / f"{stem}.pdf").is_file())
            self.assertTrue((ws / "translate" / "vision" / f"{stem}.pdf").is_file())
            self.assertTrue((ws / "teach" / "vision" / f"{stem}.pdf").is_file())
            self.assertTrue((ws / "translate" / "latex" / f"{stem}.tex").is_file())

            # reset-stage --delete-files defaults to dry-run
            rs_dry = self._run_scanner("--workspace", str(ws), "--mode", "reset-stage", "--stem", stem, "--stage", "teach", "--delete-files")
            self.assertEqual(rs_dry.returncode, 0, rs_dry.stderr)
            self.assertTrue((ws / "teach" / "vision" / f"{stem}.pdf").is_file())

            # Execute reset-stage --delete-files -> moves to backup & resets status
            rs_ex = self._run_scanner(
                "--workspace", str(ws), "--mode", "reset-stage", "--stem", stem, "--stage", "teach", "--delete-files", "--execute"
            )
            self.assertEqual(rs_ex.returncode, 0, rs_ex.stderr)
            rs_json = json.loads(rs_ex.stdout)
            self.assertFalse((ws / "teach" / "vision" / f"{stem}.pdf").exists())

            # Rollback reset-stage restores teach PDF & tex & registry
            rb_rs = self._run_scanner(
                "--workspace", str(ws), "--mode", "rollback", "--log", rs_json["operation_log"], "--execute"
            )
            self.assertEqual(rb_rs.returncode, 0, rb_rs.stderr)
            self.assertTrue((ws / "teach" / "vision" / f"{stem}.pdf").is_file())

            # Rollback categorize restores top-level files
            rb_cat = self._run_scanner(
                "--workspace", str(ws), "--mode", "rollback", "--log", ex_json["operation_log"], "--execute"
            )
            self.assertEqual(rb_cat.returncode, 0, rb_cat.stderr)
            self.assertTrue((ws / "paper" / f"{stem}.pdf").is_file())
            self.assertTrue((ws / "translate" / f"{stem}.pdf").is_file())

    def test_concurrent_mark_done_preserves_all_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            stems = ["Concurrent Paper A", "Concurrent Paper B", "Concurrent Paper C"]
            for s in stems:
                _make_pdf(ws / "paper" / f"{s}.pdf", s)
                (ws / "translate" / "latex").mkdir(parents=True, exist_ok=True)
                (ws / "teach" / "latex").mkdir(parents=True, exist_ok=True)
                (ws / "translate" / "latex" / f"{s}.tex").write_text("x", encoding="utf-8")
                (ws / "translate" / f"{s}.pdf").write_bytes(b"%PDF")
                (ws / "teach" / "latex" / f"{s}.tex").write_text("x", encoding="utf-8")
                (ws / "teach" / f"{s}.pdf").write_bytes(b"%PDF")

            script = str(SCRIPTS_DIR / "scan_and_rename_papers.py")
            procs = [
                subprocess.Popen(
                    [sys.executable, script, "--workspace", str(ws), "--mode", "mark-done", "--stem", s],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                )
                for s in stems
            ]
            results = [p.communicate(timeout=30) + (p.returncode,) for p in procs]
            for out, err, rc in results:
                self.assertEqual(rc, 0, err or out)

            reg = srp.load_registry(ws / ".agents" / "paper_registry.json")
            for s in stems:
                self.assertIn(s, reg["papers"])
                self.assertEqual(reg["papers"][s]["status"], "done")

    def test_apply_rename_writes_operation_log_and_supports_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            orig_pdf = ws / "paper" / "2601.99999v1.pdf"
            _make_pdf(orig_pdf, "Rollback Rename Target Paper")

            res = self._run_scanner("--workspace", str(ws), "--mode", "apply", "--auto-rename")
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            log_path = payload.get("operation_log")
            self.assertTrue(log_path and Path(log_path).is_file())

            renamed_pdf = ws / "paper" / "Rollback Rename Target Paper.pdf"
            self.assertTrue(renamed_pdf.is_file())
            self.assertFalse(orig_pdf.exists())

            rb = self._run_scanner("--workspace", str(ws), "--mode", "rollback", "--log", log_path, "--execute")
            self.assertEqual(rb.returncode, 0, rb.stderr)
            self.assertTrue(orig_pdf.is_file())
            self.assertFalse(renamed_pdf.exists())
            self.assertFalse((ws / ".agents" / "paper_registry.json").exists())


if __name__ == "__main__":
    unittest.main()

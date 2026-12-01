#!/usr/bin/env python3
"""Scan a literature workspace incrementally, manage candidate titles, latex/ archival, stage resets, categorization, backups, and rollback."""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import pymupdf as fitz

if os.name == "nt":
    import msvcrt
else:
    import fcntl

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "resources" / "config.json"

BOILERPLATE_PATTERNS = [
    re.compile(r"^(arXiv:|preprint|published\s+as|accepted\s+at|proceedings\s+of)", re.I),
    re.compile(r"^(under\s+review|submitted\s+to|iclr|icml|neurips|cvpr|iccv|eccv)\b", re.I),
    re.compile(r"^(page\s*\d+|\d+)$", re.I),
]

ACRONYM_MAP = {
    "AI": "AI",
    "DNA": "DNA",
    "RNA": "RNA",
    "MRNA": "mRNA",
    "CT": "CT",
    "MRI": "MRI",
    "COVID": "COVID",
    "HIV": "HIV",
    "GDP": "GDP",
    "NLP": "NLP",
    "LLM": "LLM",
    "LLMS": "LLMs",
    "2D": "2D",
    "3D": "3D",
    "4D": "4D",
    "USA": "USA",
    "UK": "UK",
    "EU": "EU",
    "UN": "UN",
    "WHO": "WHO",
    "IEEE": "IEEE",
    "ACM": "ACM",
    "PDF": "PDF",
    "HTTP": "HTTP",
    "API": "API",
    "SQL": "SQL",
    "CPU": "CPU",
    "GPU": "GPU",
    "PH": "pH",
    "UV": "UV",
    "IR": "IR",
}

MINOR_WORDS = {
    "a", "an", "the", "for", "of", "in", "on", "to", "with", "and",
    "or", "but", "by", "at", "from", "as", "into", "via",
}


class WorkspaceLock:
    """Cross-platform advisory file lock to protect registry and file mutations across processes."""

    def __init__(self, target_path: Path, timeout: float = 30.0, poll_interval: float = 0.05) -> None:
        self.lock_path = target_path.with_name(f"{target_path.name}.lock")
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._fd: Optional[int] = None

    def __enter__(self) -> "WorkspaceLock":
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o666)

        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    os.lseek(self._fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as exc:
                if time.monotonic() >= deadline:
                    os.close(self._fd)
                    self._fd = None
                    raise TimeoutError(f"Timed out waiting for workspace lock: {self.lock_path}") from exc
                time.sleep(self.poll_interval)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._fd is None:
            return
        try:
            if os.name == "nt":
                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None


def load_config() -> Dict[str, Any]:
    """Load skill configuration from resources/config.json with safe defaults."""
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    dirs = cfg.setdefault("directories", {})
    dirs.setdefault("paper", "paper")
    dirs.setdefault("figures", "figures")
    dirs.setdefault("translate", "translate")
    dirs.setdefault("teach", "teach")
    latex_cfg = cfg.setdefault("latex", {})
    latex_cfg.setdefault("subfolder", "latex")
    latex_cfg.setdefault("keep_flat", True)
    cfg.setdefault("registry_file", ".agents/paper_registry.json")
    cfg.setdefault("manifests_dir", ".agents/manifests")
    cfg.setdefault("operation_logs_dir", ".agents/operation_logs")
    cfg.setdefault("backups_dir", ".agents/backups")
    rename_cfg = cfg.setdefault("rename", {})
    rename_cfg.setdefault("max_filename_length", 120)
    rename_cfg.setdefault("replace_colon_with", " - ")
    rename_cfg.setdefault("preserve_acronyms", {})
    fig_cfg = cfg.setdefault("figures", {})
    fig_cfg.setdefault("subfolder_suffix", "_figures")
    fig_cfg.setdefault("cache_optional_when_done", True)
    cat_cfg = cfg.setdefault("categorize", {})
    cat_cfg.setdefault("max_categories", 8)
    cat_cfg.setdefault("keep_figures_flat", True)
    return cfg


def get_skill_version() -> str:
    """Read Skill version from SKILL.md frontmatter."""
    skill_md = SKILL_DIR / "SKILL.md"
    if not skill_md.is_file():
        return "unknown"
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'(?m)^\s*version:\s*"?([^"\r\n]+)"?\s*$', text)
    return m.group(1).strip() if m else "unknown"


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json_atomic(target_path: Path, data: Any) -> None:
    """Persist a JSON file atomically via temporary file + fsync + os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target_path.parent),
            prefix=f".{target_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            json.dump(data, tf, ensure_ascii=False, indent=2)
            tf.flush()
            os.fsync(tf.fileno())
            tmp_path = Path(tf.name)
        os.replace(str(tmp_path), str(target_path))
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def load_registry(registry_path: Path) -> Dict[str, Any]:
    """Load or initialize the paper registry JSON."""
    if registry_path.exists():
        with open(registry_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and "papers" in data:
                return data
    return {"version": 1, "papers": {}}


def save_registry(registry_path: Path, registry: Dict[str, Any]) -> None:
    """Persist the paper registry JSON atomically."""
    write_json_atomic(registry_path, registry)


def is_boilerplate_line(text: str) -> bool:
    """Check whether a line looks like arXiv/conference boilerplate rather than a paper title."""
    stripped = text.strip()
    if len(stripped) < 3:
        return True
    return any(p.match(stripped) for p in BOILERPLATE_PATTERNS)


def normalize_all_caps_title(title: str, extra_acronyms: Optional[Dict[str, str]] = None) -> str:
    """Convert predominantly ALL-CAPS titles to clean Title Case while preserving configured acronyms."""
    letters = [ch for ch in title if ch.isalpha()]
    if len(letters) < 10:
        return title
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
    if upper_ratio < 0.85:
        return title

    acronym_table = dict(ACRONYM_MAP)
    if isinstance(extra_acronyms, dict):
        for k, v in extra_acronyms.items():
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                acronym_table[k.strip().upper()] = v.strip()

    tokens = title.split()
    out: List[str] = []
    force_cap = True
    for idx, tok in enumerate(tokens):
        m = re.match(r"^([^A-Za-z0-9]*)(.*?)([^A-Za-z0-9]*)$", tok)
        if not m:
            out.append(tok)
            continue
        lead, core, trail = m.group(1), m.group(2), m.group(3)
        if not core:
            out.append(tok)
            continue

        upper_core = core.upper()
        if upper_core in acronym_table:
            converted = acronym_table[upper_core]
        elif "-" in core:
            parts = core.split("-")
            conv_parts: List[str] = []
            for p_idx, part in enumerate(parts):
                up = part.upper()
                if up in acronym_table:
                    conv_parts.append(acronym_table[up])
                elif p_idx > 0 and part.lower() in MINOR_WORDS and not force_cap:
                    conv_parts.append(part.lower())
                else:
                    conv_parts.append(part[:1].upper() + part[1:].lower() if part else part)
            converted = "-".join(conv_parts)
        else:
            low = core.lower()
            is_last = idx == len(tokens) - 1
            if not force_cap and not is_last and low in MINOR_WORDS:
                converted = low
            else:
                converted = core[:1].upper() + core[1:].lower()

        out.append(f"{lead}{converted}{trail}")
        force_cap = trail.endswith((":", "：", "-", "–", "—"))
    return " ".join(out)


def reconstruct_line_text(spans: List[Dict[str, Any]]) -> str:
    """Join line spans in left-to-right order, inserting spaces when horizontal gaps exist."""
    valid_spans = [s for s in spans if s.get("text", "").strip()]
    if not valid_spans:
        return ""
    valid_spans.sort(key=lambda s: s.get("bbox", (0, 0, 0, 0))[0])

    parts = [valid_spans[0]["text"].strip()]
    prev = valid_spans[0]
    for cur in valid_spans[1:]:
        cur_text = cur["text"].strip()
        prev_bbox = prev.get("bbox", (0, 0, 0, 0))
        cur_bbox = cur.get("bbox", (0, 0, 0, 0))
        gap = cur_bbox[0] - prev_bbox[2]
        min_size = min(prev.get("size", 10.0), cur.get("size", 10.0))
        has_raw_space = prev["text"].endswith(" ") or cur["text"].startswith(" ")
        if gap > min_size * 0.12 or has_raw_space:
            parts.append(" " + cur_text)
        else:
            parts.append(cur_text)
        prev = cur
    return " ".join("".join(parts).split())


def extract_candidate_title(
    pdf_path: Path,
    extra_acronyms: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """Heuristically extract a candidate paper title from page 1 font hierarchy or PDF metadata.

    Note: Two-column layouts, large conference/journal logos on page 1, scanned PDFs, or
    non-English papers can cause misidentification; candidates must be verified before renaming.
    """
    try:
        doc = fitz.open(str(pdf_path))
    except Exception:
        return pdf_path.stem, "fallback_stem"

    try:
        if len(doc) == 0:
            return pdf_path.stem, "fallback_stem"

        page = doc[0]
        page_h = page.rect.height
        text_dict = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
        candidates: List[Dict[str, Any]] = []

        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                dx, dy = line.get("dir", (1.0, 0.0))
                if abs(dx) < 0.8 or abs(dy) > 0.25:
                    continue
                bbox = line.get("bbox", (0, 0, 0, 0))
                y0, y1 = bbox[1], bbox[3]
                if y0 < 20 or y1 > page_h * 0.55:
                    continue

                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                line_text = reconstruct_line_text(spans)
                if is_boilerplate_line(line_text):
                    continue

                max_span_size = max(s.get("size", 0.0) for s in spans)
                candidates.append(
                    {
                        "text": line_text,
                        "size": max_span_size,
                        "y0": y0,
                        "y1": y1,
                    }
                )

        if candidates:
            max_font = max(c["size"] for c in candidates)
            title_lines = [c for c in candidates if c["size"] >= max_font * 0.88]
            title_lines.sort(key=lambda c: c["y0"])
            if title_lines:
                grouped = [title_lines[0]]
                for item in title_lines[1:]:
                    gap = item["y0"] - grouped[-1]["y1"]
                    if gap <= max_font * 1.8:
                        grouped.append(item)
                    else:
                        break
                title = " ".join(g["text"] for g in grouped).strip()
                title = re.sub(r"\s*[:：]\s*", ": ", title)
                title = normalize_all_caps_title(" ".join(title.split()), extra_acronyms=extra_acronyms)
                if len(title) >= 6:
                    return title, "page1_font"

        meta_title = (doc.metadata or {}).get("title", "").strip()
        if meta_title and meta_title.lower() not in {"untitled", "none"} and not is_boilerplate_line(meta_title):
            meta_clean = re.sub(r"\s*[:：]\s*", ": ", " ".join(meta_title.split()))
            return normalize_all_caps_title(meta_clean, extra_acronyms=extra_acronyms), "metadata"
    finally:
        doc.close()

    return pdf_path.stem, "fallback_stem"


def sanitize_title_to_stem(title: str, max_len: int = 120, replace_colon_with: str = " - ") -> str:
    """Convert a paper title into a Windows-, POSIX-, and LaTeX-safe filename stem."""
    s = title.replace("–", "-").replace("—", "-")
    s = re.sub(r"\s*[:：]\s*", replace_colon_with, s)
    s = s.replace("/", " ").replace("\\", " ")
    s = re.sub(r'[<>"|?*#%&$~^{}\[\]]+', "", s)
    s = re.sub(r"[\x00-\x1f\x7f]+", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    if len(s) > max_len:
        cut = s[:max_len]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.strip(" ._-")
    return s or "untitled_paper"


def sanitize_category_name(name: str) -> str:
    """Sanitize a user-confirmed category subfolder name safely for Windows and POSIX."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name.strip()).strip(" ._")


def looks_cryptic_stem(stem: str) -> bool:
    """Heuristic check whether a PDF stem looks like an uninformative download ID."""
    if re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", stem, re.I):
        return True
    if re.match(r"^[0-9a-f]{8,}$", stem, re.I):
        return True
    if re.match(r"^(paper|document|download|fulltext|main|article|manuscript|s\d+)[_-]?\d*", stem, re.I):
        return True
    if re.search(r"\d{4,}", stem) and " " not in stem:
        return True
    return False


def ensure_workspace_dirs(workspace: Path, cfg: Dict[str, Any]) -> Dict[str, Path]:
    """Ensure top-level dirs and translate/latex, teach/latex directories exist without duplication."""
    dirs = {}
    for key, rel in cfg["directories"].items():
        p = workspace / rel
        p.mkdir(parents=True, exist_ok=True)
        dirs[key] = p
    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    (dirs["translate"] / latex_sub).mkdir(parents=True, exist_ok=True)
    (dirs["teach"] / latex_sub).mkdir(parents=True, exist_ok=True)
    return dirs


def find_output_pair(
    base_dir: Path,
    output_stem: str,
    preferred_category: str = "",
    latex_subfolder: str = "latex",
) -> Tuple[Path, Path]:
    """Locate .tex (preferring <base>/latex/) and .pdf (preferring <base>/[<category>/]) for output_stem."""
    tex_candidates: List[Path] = [base_dir / latex_subfolder / f"{output_stem}.tex"]
    if preferred_category:
        tex_candidates.append(base_dir / latex_subfolder / preferred_category / f"{output_stem}.tex")
        tex_candidates.append(base_dir / preferred_category / f"{output_stem}.tex")
    tex_candidates.append(base_dir / f"{output_stem}.tex")

    tex_path: Optional[Path] = None
    for cand in tex_candidates:
        if cand.is_file():
            tex_path = cand
            break
    if tex_path is None:
        tex_matches = sorted(base_dir.rglob(f"{output_stem}.tex"))
        if tex_matches:
            tex_path = tex_matches[0]
    if tex_path is None:
        tex_path = base_dir / latex_subfolder / f"{output_stem}.tex"

    pdf_candidates: List[Path] = []
    if preferred_category:
        pdf_candidates.append(base_dir / preferred_category / f"{output_stem}.pdf")
    pdf_candidates.append(base_dir / f"{output_stem}.pdf")

    pdf_path: Optional[Path] = None
    for cand in pdf_candidates:
        if cand.is_file():
            pdf_path = cand
            break
    if pdf_path is None:
        latex_root = (base_dir / latex_subfolder).resolve()
        pdf_matches = sorted(
            [m for m in base_dir.rglob(f"{output_stem}.pdf") if latex_root not in m.resolve().parents]
        )
        if pdf_matches:
            pdf_path = pdf_matches[0]
    if pdf_path is None:
        default_pdf_dir = (base_dir / preferred_category) if preferred_category else base_dir
        pdf_path = default_pdf_dir / f"{output_stem}.pdf"

    return tex_path, pdf_path


def check_disk_stages(
    output_stem: str,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    reg_entry: Optional[Dict[str, Any]],
    category: str = "",
) -> Tuple[Dict[str, bool], Dict[str, Path], bool]:
    """Verify per-stage output files exist on disk (supporting latex/ archival, categories, and clearable figures)."""
    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    fig_dir = dirs["figures"] / f"{output_stem}{cfg['figures']['subfolder_suffix']}"
    figures_cached = fig_dir.is_dir() and any(
        f.is_file() and f.suffix.lower() in {".png", ".jpg", ".jpeg", ".pdf"} for f in fig_dir.iterdir()
    )

    trans_tex, trans_pdf = find_output_pair(dirs["translate"], output_stem, category, latex_sub)
    has_translate = trans_tex.is_file() and trans_pdf.is_file() and trans_pdf.stat().st_size > 0

    teach_tex, teach_pdf = find_output_pair(dirs["teach"], output_stem, category, latex_sub)
    has_teach = teach_tex.is_file() and teach_pdf.is_file() and teach_pdf.stat().st_size > 0

    has_figures = figures_cached
    if reg_entry and reg_entry.get("figures_expected") == 0 and fig_dir.is_dir():
        has_figures = True

    cache_optional = cfg.get("figures", {}).get("cache_optional_when_done", True)
    force_reextract = bool(reg_entry and reg_entry.get("force_reextract_figures"))
    if cache_optional and has_translate and has_teach and not force_reextract:
        has_figures = True

    stages = {
        "extract_figures": has_figures,
        "translate": has_translate,
        "teach": has_teach,
    }
    if reg_entry:
        for st in reg_entry.get("reset_stages", []):
            if st in stages:
                stages[st] = False

    paths = {
        "figures_dir": fig_dir,
        "translate_tex": trans_tex,
        "translate_pdf": trans_pdf,
        "teach_tex": teach_tex,
        "teach_pdf": teach_pdf,
    }
    return stages, paths, figures_cached


def build_registry_hash_index(registry: Dict[str, Any]) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """Map SHA-256 hashes in registry to (output_stem, entry), preferring entries marked done."""
    index: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for reg_stem, entry in registry.get("papers", {}).items():
        h = entry.get("sha256")
        if not h:
            continue
        if h not in index or entry.get("status") == "done":
            index[h] = (reg_stem, entry)
    return index


def get_pdf_category(pdf_path: Path, paper_dir: Path) -> str:
    """Return relative category subfolder POSIX path under paper/, or '' if at top level."""
    rel_parent = pdf_path.parent.relative_to(paper_dir)
    if str(rel_parent) in {"", "."}:
        return ""
    return rel_parent.as_posix()


def compute_paper_status(
    pdf_path: Path,
    sha256: str,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    registry: Dict[str, Any],
    hash_index: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Compute completion status for a paper based on disk artifacts and registry (stem or SHA-256)."""
    stem = pdf_path.stem
    category = get_pdf_category(pdf_path, dirs["paper"])
    reg_papers = registry.get("papers", {})
    if hash_index is None:
        hash_index = build_registry_hash_index(registry)

    output_stem = stem
    matched_by = "stem"
    reg_entry = reg_papers.get(stem)
    effective_cat = category or (reg_entry.get("category", "") if reg_entry else "")
    stages_done, paths, figures_cached = check_disk_stages(output_stem, dirs, cfg, reg_entry, effective_cat)

    if not any(stages_done.values()) and sha256 in hash_index:
        reg_stem, hash_entry = hash_index[sha256]
        hash_cat = category or hash_entry.get("category", "")
        hash_stages, hash_paths, hash_fig_cached = check_disk_stages(reg_stem, dirs, cfg, hash_entry, hash_cat)
        if any(hash_stages.values()):
            output_stem = reg_stem
            matched_by = "sha256"
            reg_entry = hash_entry
            stages_done = hash_stages
            paths = hash_paths
            figures_cached = hash_fig_cached

    if all(stages_done.values()):
        status = "done"
    elif any(stages_done.values()):
        status = "partial"
    else:
        status = "new"

    return {
        "filename": pdf_path.name,
        "relative_path": pdf_path.relative_to(dirs["paper"]).as_posix(),
        "category": category,
        "pdf_path": str(pdf_path),
        "stem": stem,
        "output_stem": output_stem,
        "matched_by": matched_by,
        "sha256": sha256,
        "status": status,
        "stages": stages_done,
        "figures_cached": figures_cached,
        "figures_dir": str(paths["figures_dir"]),
        "translate_tex": str(paths["translate_tex"]),
        "translate_pdf": str(paths["translate_pdf"]),
        "teach_tex": str(paths["teach_tex"]),
        "teach_pdf": str(paths["teach_pdf"]),
        "registered": reg_entry is not None,
    }


def resolve_collision(target_dir: Path, desired_stem: str, current_path: Path) -> Path:
    """Resolve filename collisions inside target_dir when renaming or moving."""
    target = target_dir / f"{desired_stem}.pdf"
    if not target.exists():
        return target
    if target.resolve() == current_path.resolve():
        return target
    idx = 2
    while True:
        candidate = target_dir / f"{desired_stem}_{idx}.pdf"
        if not candidate.exists():
            return candidate
        idx += 1


def safe_rename_pdf(src: Path, dst: Path) -> Path:
    """Safely rename a PDF on Windows and POSIX, including case-only renames."""
    if src.name == dst.name and src.parent == dst.parent:
        return src
    if src.parent == dst.parent and src.name.lower() == dst.name.lower():
        tmp = src.with_name(f"__tmp_{uuid.uuid4().hex[:8]}.pdf")
        src.rename(tmp)
        tmp.rename(dst)
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    return dst


def scan_workspace(workspace: Path, cfg: Dict[str, Any], force_rename_completed: bool = False) -> Dict[str, Any]:
    """Inspect all PDFs recursively inside workspace/paper/ and check completion state incrementally."""
    dirs = ensure_workspace_dirs(workspace, cfg)
    paper_dir = dirs["paper"]
    reg_path = workspace / cfg["registry_file"]
    registry = load_registry(reg_path)
    hash_index = build_registry_hash_index(registry)

    pdfs = sorted(
        [p for p in paper_dir.rglob("*.pdf") if p.is_file()],
        key=lambda p: p.relative_to(paper_dir).as_posix().lower(),
    )
    root_level_pdfs = sorted(
        [p.name for p in workspace.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"],
        key=str.lower,
    )

    hash_map: Dict[str, List[str]] = {}
    items: List[Dict[str, Any]] = []
    completed_by_hash = {
        entry.get("sha256"): reg_stem
        for reg_stem, entry in registry.get("papers", {}).items()
        if entry.get("sha256") and entry.get("status") == "done"
    }
    categories_set = set()

    for pdf_path in pdfs:
        sha = compute_sha256(pdf_path)
        rel_name = pdf_path.relative_to(paper_dir).as_posix()
        hash_map.setdefault(sha, []).append(rel_name)
        info = compute_paper_status(pdf_path, sha, dirs, cfg, registry, hash_index=hash_index)
        if info["category"]:
            categories_set.add(info["category"])

        if info["status"] == "new" and sha in completed_by_hash:
            info["duplicate_of_completed"] = completed_by_hash[sha]

        if info["status"] == "new" or force_rename_completed:
            raw_title, title_src = extract_candidate_title(
                pdf_path, extra_acronyms=cfg["rename"].get("preserve_acronyms")
            )
            cand_stem = sanitize_title_to_stem(
                raw_title,
                max_len=cfg["rename"]["max_filename_length"],
                replace_colon_with=cfg["rename"]["replace_colon_with"],
            )
            info["extracted_title"] = raw_title
            info["title_source"] = title_src
            info["candidate_stem"] = cand_stem
            info["cryptic_filename"] = looks_cryptic_stem(info["stem"])
            info["needs_rename"] = info["stem"] != cand_stem
        else:
            reg_entry = registry.get("papers", {}).get(info["output_stem"], {})
            info["extracted_title"] = reg_entry.get("title", info["output_stem"])
            info["candidate_stem"] = info["output_stem"]
            info["cryptic_filename"] = False
            info["needs_rename"] = False

        items.append(info)

    duplicates = {h: names for h, names in hash_map.items() if len(names) > 1}
    pending = [it for it in items if it["status"] != "done"]
    completed = [it for it in items if it["status"] == "done"]

    return {
        "workspace": str(workspace),
        "paper_dir": str(paper_dir),
        "total_pdfs": len(items),
        "completed_count": len(completed),
        "pending_count": len(pending),
        "categories": sorted(categories_set),
        "completed": completed,
        "pending": pending,
        "duplicates_by_hash": duplicates,
        "root_level_pdfs": root_level_pdfs,
    }


def find_paper_pdf(paper_dir: Path, pdf_name: str, category: str = "") -> Optional[Path]:
    """Locate a paper PDF inside paper/ by category, top-level, or recursive filename match."""
    if category:
        p = paper_dir / category / pdf_name
        if p.is_file():
            return p
    p = paper_dir / pdf_name
    if p.is_file():
        return p
    matches = sorted(paper_dir.rglob(pdf_name))
    for m in matches:
        if m.is_file():
            return m
    return None


def _norm_path_key(path: Path) -> str:
    resolved = str(path.resolve())
    return resolved.lower() if os.name == "nt" else resolved


def _make_unique_target(target_path: Path, claimed_keys: Set[str]) -> Path:
    """Return a non-conflicting sibling Path avoiding disk collisions and claimed batch targets."""
    if not target_path.exists() and _norm_path_key(target_path) not in claimed_keys:
        return target_path
    idx = 2
    while True:
        cand = target_path.with_name(f"{target_path.stem}_{idx}{target_path.suffix}")
        if not cand.exists() and _norm_path_key(cand) not in claimed_keys:
            return cand
        idx += 1


def _plan_move(
    src: Path,
    dst_dir: Path,
    item_type: str,
    claimed_keys: Set[str],
    on_conflict: str,
) -> Tuple[Optional[Dict[str, str]], Optional[Dict[str, str]]]:
    """Plan moving src into dst_dir, detecting existing-file and intra-batch conflicts."""
    if not src.is_file():
        return None, None
    desired = dst_dir / src.name
    src_key = _norm_path_key(src)
    desired_key = _norm_path_key(desired)
    if src_key == desired_key:
        claimed_keys.add(desired_key)
        return None, None

    conflict_reason = None
    if desired_key in claimed_keys:
        conflict_reason = "duplicate_target_in_batch"
    elif desired.exists():
        conflict_reason = "destination_already_exists"

    if conflict_reason:
        if on_conflict == "abort":
            return None, {
                "type": item_type,
                "from": str(src),
                "to": str(desired),
                "reason": conflict_reason,
            }
        chosen = _make_unique_target(desired, claimed_keys)
        claimed_keys.add(_norm_path_key(chosen))
        return {"type": item_type, "from": str(src), "to": str(chosen)}, None

    claimed_keys.add(desired_key)
    return {"type": item_type, "from": str(src), "to": str(desired)}, None


def init_operation_log(
    workspace: Path,
    cfg: Dict[str, Any],
    mode: str,
    reg_path: Path,
    create_files: bool,
) -> Tuple[str, Path, Path, Dict[str, Any]]:
    """Initialize operation backup directory and rollback log structure."""
    op_id = f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{mode}_{uuid.uuid4().hex[:6]}"
    backup_dir = workspace / cfg["backups_dir"] / op_id
    log_path = workspace / cfg["operation_logs_dir"] / f"{op_id}.json"

    reg_backup_str: Optional[str] = None
    if create_files:
        backup_dir.mkdir(parents=True, exist_ok=True)
        if reg_path.is_file():
            reg_backup = backup_dir / "paper_registry.json"
            shutil.copy2(str(reg_path), str(reg_backup))
            reg_backup_str = str(reg_backup)

    log_data: Dict[str, Any] = {
        "schema_version": 1,
        "operation_id": op_id,
        "mode": mode,
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "workspace": str(workspace),
        "registry_path": str(reg_path),
        "registry_existed": reg_path.is_file(),
        "registry_backup": reg_backup_str,
        "moves": [],
        "rewritten_files": [],
        "deleted_backups": [],
    }
    return op_id, backup_dir, log_path, log_data


def _compute_rewritten_graphicspath_text(tex_path: Path, figures_root: Path) -> Optional[str]:
    """Compute updated .tex contents if \\graphicspath needs depth adjustment; return None if unchanged."""
    if not tex_path.is_file():
        return None
    text = tex_path.read_text(encoding="utf-8")
    rel_figures = os.path.relpath(str(figures_root), str(tex_path.parent)).replace("\\", "/")
    pattern = re.compile(r"\\graphicspath\{\{(?:(?:\.\./)+|\./)?figures/([^}]+/)\}\}")
    updated_text, count = pattern.subn(
        lambda m: f"\\graphicspath{{{{{rel_figures}/{m.group(1)}}}}}",
        text,
    )
    if count > 0 and updated_text != text:
        return updated_text
    return None


def rewrite_tex_graphicspath(
    tex_path: Path,
    figures_root: Path,
    backup_dir: Optional[Path] = None,
    rewritten_log: Optional[List[Dict[str, str]]] = None,
) -> bool:
    """Update any \\graphicspath{{...figures/<subfolder>/}} inside tex_path to match its actual depth."""
    updated_text = _compute_rewritten_graphicspath_text(tex_path, figures_root)
    if updated_text is None:
        return False

    backup_str: Optional[str] = None
    if backup_dir is not None:
        rw_dir = backup_dir / "rewritten"
        rw_dir.mkdir(parents=True, exist_ok=True)
        idx = len(rewritten_log) if rewritten_log is not None else 0
        backup_file = rw_dir / f"{idx}_{tex_path.name}"
        shutil.copy2(str(tex_path), str(backup_file))
        backup_str = str(backup_file)

    tex_path.write_text(updated_text, encoding="utf-8")
    if rewritten_log is not None:
        entry: Dict[str, str] = {"path": str(tex_path)}
        if backup_str:
            entry["backup"] = backup_str
        rewritten_log.append(entry)
    return True


def build_generation_manifest(
    workspace: Path,
    pdf_path: Path,
    sha: str,
    stem: str,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    stages_done: Dict[str, bool],
    skill_version: str,
    agent: Optional[str] = None,
    model: Optional[str] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a provenance manifest capturing source PDF hash, Skill version, and artifact checksums."""
    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    category = get_pdf_category(pdf_path, dirs["paper"])
    fig_dir = dirs["figures"] / f"{stem}{cfg['figures']['subfolder_suffix']}"
    t_tex, t_pdf = find_output_pair(dirs["translate"], stem, category, latex_sub)
    te_tex, te_pdf = find_output_pair(dirs["teach"], stem, category, latex_sub)

    def _artifact_info(p: Path) -> Dict[str, Any]:
        rel = p.relative_to(workspace).as_posix() if workspace in p.resolve().parents or p.resolve() == workspace else str(p)
        if p.is_file():
            return {
                "path": rel,
                "exists": True,
                "bytes": p.stat().st_size,
                "sha256": compute_sha256(p),
            }
        return {"path": rel, "exists": False, "bytes": 0, "sha256": None}

    fig_files = (
        sorted(f.name for f in fig_dir.iterdir() if f.is_file())
        if fig_dir.is_dir()
        else []
    )
    fig_rel = fig_dir.relative_to(workspace).as_posix()

    return {
        "schema_version": 1,
        "skill_version": skill_version,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "generation_mode": "agent_assisted_requires_human_review",
        "human_review_required": True,
        "generator": {
            "agent": agent,
            "model": model,
            "notes": notes,
        },
        "source_pdf": {
            "filename": pdf_path.name,
            "relative_path": pdf_path.relative_to(dirs["paper"]).as_posix(),
            "sha256": sha,
            "bytes": pdf_path.stat().st_size,
        },
        "stages": dict(stages_done),
        "artifacts": {
            "translate_tex": _artifact_info(t_tex),
            "translate_pdf": _artifact_info(t_pdf),
            "teach_tex": _artifact_info(te_tex),
            "teach_pdf": _artifact_info(te_pdf),
            "figures": {
                "dir": fig_rel,
                "cached": len(fig_files) > 0,
                "count": len(fig_files),
                "files": fig_files,
            },
        },
    }


def handle_tidy_latex(
    workspace: Path,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    reg_path: Path,
    effective_dry_run: bool,
    on_conflict: str,
) -> int:
    """Move all .tex files under translate/ and teach/ into dedicated latex/ subfolders and fix \\graphicspath."""
    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    planned_moves: List[Dict[str, str]] = []
    conflicts: List[Dict[str, str]] = []
    all_target_tex: List[Path] = []
    claimed_keys: Set[str] = set()

    for area in ("translate", "teach"):
        base_dir = dirs[area]
        archive_dir = base_dir / latex_sub
        tex_files = sorted([p for p in base_dir.rglob("*.tex") if p.is_file()], key=lambda p: p.as_posix().lower())
        for src_tex in tex_files:
            if src_tex.parent.resolve() == archive_dir.resolve():
                claimed_keys.add(_norm_path_key(src_tex))
                all_target_tex.append(src_tex)
                continue
            move_entry, conflict = _plan_move(src_tex, archive_dir, area, claimed_keys, on_conflict)
            if conflict:
                conflicts.append(conflict)
            elif move_entry:
                planned_moves.append(move_entry)
                all_target_tex.append(Path(move_entry["to"]))

    if conflicts:
        print(
            json.dumps(
                {
                    "ok": False,
                    "dry_run": effective_dry_run,
                    "on_conflict": on_conflict,
                    "latex_subfolder": latex_sub,
                    "conflicts": conflicts,
                    "error": "File conflict(s) detected; aborted without modifying files.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    if effective_dry_run:
        planned_rewrites = [
            str(p) for p in all_target_tex if _compute_rewritten_graphicspath_text(p, dirs["figures"]) is not None
        ]
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "hint": "Preview only. Re-run with --execute to move files and write operation logs.",
                    "latex_subfolder": latex_sub,
                    "moved_count": len(planned_moves),
                    "planned_rewrite_count": len(planned_rewrites),
                    "moves": planned_moves,
                    "planned_rewrites": planned_rewrites,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    _, backup_dir, log_path, log_data = init_operation_log(workspace, cfg, "tidy-latex", reg_path, create_files=True)
    rewritten: List[str] = []

    for mv in planned_moves:
        src = Path(mv["from"])
        dst = Path(mv["to"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        log_data["moves"].append(mv)

    for target_tex in all_target_tex:
        if rewrite_tex_graphicspath(target_tex, dirs["figures"], backup_dir=backup_dir, rewritten_log=log_data["rewritten_files"]):
            rewritten.append(str(target_tex))

    write_json_atomic(log_path, log_data)

    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": False,
                "latex_subfolder": latex_sub,
                "moved_count": len(planned_moves),
                "rewritten_count": len(rewritten),
                "moves": planned_moves,
                "rewritten_tex_files": rewritten,
                "operation_log": str(log_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def handle_reset_stage(
    args: argparse.Namespace,
    workspace: Path,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    reg_path: Path,
    registry: Dict[str, Any],
    effective_dry_run: bool,
) -> int:
    """Reset one or all stages for a given paper stem so it can be regenerated incrementally."""
    if not args.stem or not args.stage:
        print(json.dumps({"ok": False, "error": "--stem and --stage are required for --mode reset-stage"}, ensure_ascii=False))
        return 2

    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    existing_entry = registry.get("papers", {}).get(args.stem, {})
    target_stages = ["extract_figures", "translate", "teach"] if args.stage == "all" else [args.stage]
    category = existing_entry.get("category", "")

    targets_to_delete: List[Path] = []
    if args.delete_files:
        if "extract_figures" in target_stages:
            fig_dir = dirs["figures"] / f"{args.stem}{cfg['figures']['subfolder_suffix']}"
            if fig_dir.is_dir():
                targets_to_delete.append(fig_dir)
        if "translate" in target_stages:
            t_tex, t_pdf = find_output_pair(dirs["translate"], args.stem, category, latex_sub)
            for fp in (t_tex, t_pdf):
                if fp.is_file():
                    targets_to_delete.append(fp)
        if "teach" in target_stages:
            te_tex, te_pdf = find_output_pair(dirs["teach"], args.stem, category, latex_sub)
            for fp in (te_tex, te_pdf):
                if fp.is_file():
                    targets_to_delete.append(fp)

    if effective_dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "hint": "Preview only. Re-run with --execute to delete/backup files and update registry.",
                    "reset_stem": args.stem,
                    "reset_stages": target_stages,
                    "delete_files": bool(args.delete_files),
                    "planned_deletions": [str(p) for p in targets_to_delete],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    op_log_str: Optional[str] = None
    deleted: List[str] = []
    if args.delete_files:
        _, backup_dir, log_path, log_data = init_operation_log(workspace, cfg, "reset-stage", reg_path, create_files=True)
        del_backup_root = backup_dir / "deleted"
        del_backup_root.mkdir(parents=True, exist_ok=True)
        for idx, target in enumerate(targets_to_delete):
            is_dir = target.is_dir()
            backup_dst = del_backup_root / f"{idx}_{target.name}"
            shutil.move(str(target), str(backup_dst))
            log_data["deleted_backups"].append(
                {
                    "original": str(target),
                    "backup": str(backup_dst),
                    "is_dir": is_dir,
                }
            )
            deleted.append(str(target))
        write_json_atomic(log_path, log_data)
        op_log_str = str(log_path)

    reg_entry = registry.setdefault("papers", {}).setdefault(args.stem, {})
    existing_reset = set(reg_entry.get("reset_stages", []))
    existing_reset.update(target_stages)
    reg_entry["reset_stages"] = sorted(existing_reset)
    if "extract_figures" in target_stages:
        reg_entry["force_reextract_figures"] = True

    stages = dict(reg_entry.get("stages", {"extract_figures": False, "translate": False, "teach": False}))
    for st in target_stages:
        stages[st] = False
    reg_entry["stages"] = stages
    reg_entry["status"] = "partial" if any(stages.values()) else "new"
    reg_entry["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    save_registry(reg_path, registry)

    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": False,
                "reset_stem": args.stem,
                "reset_stages": target_stages,
                "deleted_files": deleted,
                "operation_log": op_log_str,
                "entry": reg_entry,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def handle_categorize(
    args: argparse.Namespace,
    workspace: Path,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    reg_path: Path,
    registry: Dict[str, Any],
    effective_dry_run: bool,
    on_conflict: str,
) -> int:
    """Organize paper/, translate/, and teach/ PDFs by category while keeping latex/ and figures/ flat."""
    if not args.category_map:
        print(json.dumps({"ok": False, "error": "--category-map JSON file is required for --mode categorize"}, ensure_ascii=False))
        return 2

    with open(args.category_map, "r", encoding="utf-8-sig") as f:
        raw_map: Dict[str, str] = json.load(f)

    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    max_cats = args.max_categories if args.max_categories is not None else cfg["categorize"]["max_categories"]
    summary = scan_workspace(workspace, cfg, force_rename_completed=False)
    all_items = summary["completed"] + summary["pending"]

    matched_moves: List[Tuple[Dict[str, Any], str]] = []
    for item in all_items:
        target_cat_raw = None
        for key in (item["output_stem"], item["stem"], item["filename"], item["relative_path"]):
            if key in raw_map:
                target_cat_raw = raw_map[key]
                break
        if target_cat_raw is None:
            continue
        target_cat = sanitize_category_name(target_cat_raw) if target_cat_raw.strip() else ""
        if target_cat.lower() == latex_sub.lower():
            print(
                json.dumps(
                    {"ok": False, "error": f"Category name '{target_cat}' conflicts with reserved LaTeX folder '{latex_sub}'."},
                    ensure_ascii=False,
                )
            )
            return 2
        matched_moves.append((item, target_cat))

    final_categories = set()
    moved_stems = {it["output_stem"]: cat for it, cat in matched_moves}
    for item in all_items:
        cat = moved_stems.get(item["output_stem"], item["category"])
        if cat:
            final_categories.add(cat)

    if len(final_categories) > max_cats:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"Category count ({len(final_categories)}) exceeds max allowed ({max_cats}). Merge categories first.",
                    "categories": sorted(final_categories),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    planned_moves: List[Dict[str, str]] = []
    conflicts: List[Dict[str, str]] = []
    claimed_keys: Set[str] = set()
    tex_targets: List[Path] = []
    trans_latex_dir = dirs["translate"] / latex_sub
    teach_latex_dir = dirs["teach"] / latex_sub

    for item, target_cat in matched_moves:
        old_pdf = Path(item["pdf_path"])
        target_paper_dir = (dirs["paper"] / target_cat) if target_cat else dirs["paper"]
        target_trans_dir = (dirs["translate"] / target_cat) if target_cat else dirs["translate"]
        target_teach_dir = (dirs["teach"] / target_cat) if target_cat else dirs["teach"]

        mv_paper, conf_paper = _plan_move(old_pdf, target_paper_dir, "paper", claimed_keys, on_conflict)
        if conf_paper:
            conflicts.append(conf_paper)
        elif mv_paper:
            planned_moves.append(mv_paper)

        t_tex, t_pdf = find_output_pair(dirs["translate"], item["output_stem"], item["category"], latex_sub)
        mv_t_pdf, conf_t_pdf = _plan_move(t_pdf, target_trans_dir, "translate_pdf", claimed_keys, on_conflict)
        if conf_t_pdf:
            conflicts.append(conf_t_pdf)
        elif mv_t_pdf:
            planned_moves.append(mv_t_pdf)

        mv_t_tex, conf_t_tex = _plan_move(t_tex, trans_latex_dir, "translate_tex", claimed_keys, on_conflict)
        if conf_t_tex:
            conflicts.append(conf_t_tex)
        elif mv_t_tex:
            planned_moves.append(mv_t_tex)
            tex_targets.append(Path(mv_t_tex["to"]))
        elif t_tex.is_file():
            tex_targets.append(t_tex)

        te_tex, te_pdf = find_output_pair(dirs["teach"], item["output_stem"], item["category"], latex_sub)
        mv_te_pdf, conf_te_pdf = _plan_move(te_pdf, target_teach_dir, "teach_pdf", claimed_keys, on_conflict)
        if conf_te_pdf:
            conflicts.append(conf_te_pdf)
        elif mv_te_pdf:
            planned_moves.append(mv_te_pdf)

        mv_te_tex, conf_te_tex = _plan_move(te_tex, teach_latex_dir, "teach_tex", claimed_keys, on_conflict)
        if conf_te_tex:
            conflicts.append(conf_te_tex)
        elif mv_te_tex:
            planned_moves.append(mv_te_tex)
            tex_targets.append(Path(mv_te_tex["to"]))
        elif te_tex.is_file():
            tex_targets.append(te_tex)

    if conflicts:
        print(
            json.dumps(
                {
                    "ok": False,
                    "dry_run": effective_dry_run,
                    "on_conflict": on_conflict,
                    "conflicts": conflicts,
                    "error": "File conflict(s) detected; aborted without modifying files.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    if effective_dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "hint": "Preview only. Re-run with --execute to move files and update registry.",
                    "categories_used": sorted(final_categories),
                    "category_count": len(final_categories),
                    "max_categories": max_cats,
                    "matched_papers": len(matched_moves),
                    "moves": planned_moves,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    _, backup_dir, log_path, log_data = init_operation_log(workspace, cfg, "categorize", reg_path, create_files=True)
    rewritten_tex: List[str] = []

    for mv in planned_moves:
        src = Path(mv["from"])
        dst = Path(mv["to"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        log_data["moves"].append(mv)

    for tex_file in tex_targets:
        if rewrite_tex_graphicspath(tex_file, dirs["figures"], backup_dir=backup_dir, rewritten_log=log_data["rewritten_files"]):
            rewritten_tex.append(str(tex_file))

    for item, target_cat in matched_moves:
        if item["output_stem"] in registry.get("papers", {}):
            registry["papers"][item["output_stem"]]["category"] = target_cat
            registry["papers"][item["output_stem"]]["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")

    save_registry(reg_path, registry)
    write_json_atomic(log_path, log_data)

    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": False,
                "categories_used": sorted(final_categories),
                "category_count": len(final_categories),
                "max_categories": max_cats,
                "matched_papers": len(matched_moves),
                "moves": planned_moves,
                "rewritten_tex_files": rewritten_tex,
                "operation_log": str(log_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def handle_rollback(
    args: argparse.Namespace,
    reg_path: Path,
    effective_dry_run: bool,
) -> int:
    """Restore moved, rewritten, or deleted files and registry state from an operation log."""
    if not args.log:
        print(json.dumps({"ok": False, "error": "--log <operation_log.json> is required for --mode rollback"}, ensure_ascii=False))
        return 2

    log_file = Path(args.log)
    if not log_file.is_file():
        print(json.dumps({"ok": False, "error": f"Operation log not found: {log_file}"}, ensure_ascii=False))
        return 2

    with open(log_file, "r", encoding="utf-8-sig") as f:
        log_data = json.load(f)

    errors: List[str] = []
    planned_actions: List[Dict[str, str]] = []

    for rw in reversed(log_data.get("rewritten_files", [])):
        backup = rw.get("backup")
        target = rw.get("path")
        if not backup or not Path(backup).is_file():
            errors.append(f"Missing rewrite backup: {backup}")
        else:
            planned_actions.append({"action": "restore_rewritten", "from": backup, "to": str(target)})

    for mv in reversed(log_data.get("moves", [])):
        cur_loc = Path(mv["to"])
        orig_loc = Path(mv["from"])
        if not cur_loc.exists():
            errors.append(f"Cannot reverse move; current path missing: {cur_loc}")
        elif orig_loc.exists() and _norm_path_key(orig_loc) != _norm_path_key(cur_loc):
            errors.append(f"Cannot reverse move; original path already occupied: {orig_loc}")
        else:
            planned_actions.append({"action": "reverse_move", "from": str(cur_loc), "to": str(orig_loc)})

    for db in reversed(log_data.get("deleted_backups", [])):
        backup = Path(db["backup"])
        orig = Path(db["original"])
        if not backup.exists():
            errors.append(f"Missing deleted backup: {backup}")
        elif orig.exists():
            errors.append(f"Cannot restore deleted item; target already exists: {orig}")
        else:
            planned_actions.append({"action": "restore_deleted", "from": str(backup), "to": str(orig)})

    reg_backup = log_data.get("registry_backup")
    target_reg = Path(log_data.get("registry_path") or reg_path)
    if reg_backup:
        if not Path(reg_backup).is_file():
            errors.append(f"Missing registry backup: {reg_backup}")
        else:
            planned_actions.append({"action": "restore_registry", "from": str(reg_backup), "to": str(target_reg)})
    elif log_data.get("registry_existed") is False and target_reg.is_file():
        planned_actions.append({"action": "remove_new_registry", "from": str(target_reg), "to": str(target_reg)})

    if errors:
        print(
            json.dumps(
                {
                    "ok": False,
                    "dry_run": effective_dry_run,
                    "errors": errors,
                    "planned_actions": planned_actions,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    if effective_dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "hint": "Preview only. Re-run with --execute to perform rollback.",
                    "operation_id": log_data.get("operation_id"),
                    "planned_actions": planned_actions,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    for act in planned_actions:
        kind = act["action"]
        src = Path(act["from"])
        dst = Path(act["to"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        if kind in {"restore_rewritten", "restore_registry"}:
            shutil.copy2(str(src), str(dst))
        elif kind in {"reverse_move", "restore_deleted"}:
            shutil.move(str(src), str(dst))
        elif kind == "remove_new_registry":
            dst.unlink(missing_ok=True)

    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": False,
                "operation_id": log_data.get("operation_id"),
                "restored_count": len(planned_actions),
                "restored_actions": planned_actions,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Incremental paper scanner, title renamer, latex archiver, and organizer.")
    parser.add_argument("--workspace", default=str(Path.cwd()), help="Path to literature workspace root.")
    parser.add_argument(
        "--mode",
        choices=["inspect", "apply", "mark-done", "reset-stage", "categorize", "tidy-latex", "rollback"],
        default="inspect",
    )
    parser.add_argument("--rename-map", help="JSON file mapping original filename -> desired title/stem.")
    parser.add_argument("--auto-rename", action="store_true", help="Rename new PDFs using candidate extracted titles.")
    parser.add_argument("--force-rename-completed", action="store_true", help="Allow renaming completed PDFs.")
    parser.add_argument("--stem", help="Paper output stem for --mode mark-done or --mode reset-stage.")
    parser.add_argument("--pdf-name", help="Optional PDF filename in paper/ if different from <stem>.pdf.")
    parser.add_argument("--title", help="Paper title for --mode mark-done.")
    parser.add_argument("--figures-expected", type=int, default=None, help="Optional figure count (0 if none).")
    parser.add_argument("--agent", default=None, help="Optional agent identifier recorded in generation manifest.")
    parser.add_argument("--model", default=None, help="Optional model identifier recorded in generation manifest.")
    parser.add_argument("--notes", default=None, help="Optional verification notes recorded in generation manifest.")
    parser.add_argument("--stage", choices=["extract_figures", "translate", "teach", "all"], help="Stage for reset-stage.")
    parser.add_argument("--delete-files", action="store_true", help="Backup & delete files for reset stages (requires --execute).")
    parser.add_argument("--category-map", help="JSON file mapping stem/filename -> category for --mode categorize.")
    parser.add_argument("--max-categories", type=int, default=None, help="Maximum allowed category folders (default 8).")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute file mutations for tidy-latex, categorize, rollback, and reset-stage --delete-files (defaults to dry-run without --execute).",
    )
    parser.add_argument(
        "--on-conflict",
        choices=["abort", "rename"],
        default="abort",
        help="How to handle destination/batch filename collisions in tidy-latex and categorize (default: abort).",
    )
    parser.add_argument("--log", default=None, help="Path to operation log JSON file for --mode rollback.")
    parser.add_argument("--registry", default=None, help="Optional registry file path relative to workspace.")
    args = parser.parse_args()

    cfg = load_config()
    if args.registry:
        cfg["registry_file"] = args.registry

    workspace = Path(args.workspace).resolve()
    dirs = ensure_workspace_dirs(workspace, cfg)
    paper_dir = dirs["paper"]
    reg_path = workspace / cfg["registry_file"]

    if args.mode == "inspect":
        summary = scan_workspace(workspace, cfg, force_rename_completed=args.force_rename_completed)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    with WorkspaceLock(reg_path):
        registry = load_registry(reg_path)

        if args.mode == "tidy-latex":
            effective_dry_run = args.dry_run or (not args.execute)
            return handle_tidy_latex(workspace, dirs, cfg, reg_path, effective_dry_run, args.on_conflict)

        if args.mode == "reset-stage":
            effective_dry_run = args.dry_run or (bool(args.delete_files) and not args.execute)
            return handle_reset_stage(args, workspace, dirs, cfg, reg_path, registry, effective_dry_run)

        if args.mode == "categorize":
            effective_dry_run = args.dry_run or (not args.execute)
            return handle_categorize(args, workspace, dirs, cfg, reg_path, registry, effective_dry_run, args.on_conflict)

        if args.mode == "rollback":
            effective_dry_run = args.dry_run or (not args.execute)
            return handle_rollback(args, reg_path, effective_dry_run)

        if args.mode == "mark-done":
            if not args.stem:
                print(json.dumps({"ok": False, "error": "--stem is required for --mode mark-done"}, ensure_ascii=False))
                return 2
            existing = registry.get("papers", {}).get(args.stem, {})
            pdf_name = args.pdf_name or existing.get("filename") or f"{args.stem}.pdf"
            pdf_path = find_paper_pdf(paper_dir, pdf_name, existing.get("category", ""))
            if pdf_path is None:
                print(json.dumps({"ok": False, "error": f"PDF not found in paper/: {pdf_name}"}, ensure_ascii=False))
                return 2

            sha = compute_sha256(pdf_path)
            category = get_pdf_category(pdf_path, paper_dir)
            cleaned_entry = dict(existing)
            cleaned_entry.pop("reset_stages", None)
            cleaned_entry.pop("force_reextract_figures", None)
            stages_done, _, _ = check_disk_stages(args.stem, dirs, cfg, cleaned_entry, category)
            if args.figures_expected == 0:
                stages_done["extract_figures"] = True
            status = "done" if all(stages_done.values()) else ("partial" if any(stages_done.values()) else "new")
            skill_version = get_skill_version()

            manifest = build_generation_manifest(
                workspace=workspace,
                pdf_path=pdf_path,
                sha=sha,
                stem=args.stem,
                dirs=dirs,
                cfg=cfg,
                stages_done=stages_done,
                skill_version=skill_version,
                agent=args.agent,
                model=args.model,
                notes=args.notes,
            )
            manifest_path = workspace / cfg["manifests_dir"] / f"{args.stem}.json"
            write_json_atomic(manifest_path, manifest)
            manifest_rel = manifest_path.relative_to(workspace).as_posix()

            registry["papers"][args.stem] = {
                "filename": pdf_path.name,
                "original_filename": existing.get("original_filename", pdf_path.name),
                "title": args.title or existing.get("title") or extract_candidate_title(
                    pdf_path, extra_acronyms=cfg["rename"].get("preserve_acronyms")
                )[0],
                "category": category,
                "sha256": sha,
                "source_sha256": sha,
                "skill_version": skill_version,
                "human_review_required": True,
                "manifest_file": manifest_rel,
                "status": status,
                "stages": stages_done,
                "figures_expected": args.figures_expected if args.figures_expected is not None else existing.get("figures_expected"),
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            save_registry(reg_path, registry)
            print(
                json.dumps(
                    {
                        "ok": True,
                        "marked": args.stem,
                        "manifest_file": str(manifest_path),
                        "entry": registry["papers"][args.stem],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        # --mode apply
        summary = scan_workspace(workspace, cfg, force_rename_completed=args.force_rename_completed)
        rename_overrides: Dict[str, str] = {}
        if args.rename_map:
            with open(args.rename_map, "r", encoding="utf-8-sig") as f:
                rename_overrides = json.load(f)

        actions: List[Dict[str, str]] = []
        op_log_path: Optional[Path] = None
        op_log_data: Optional[Dict[str, Any]] = None

        for item in summary["pending"] + (summary["completed"] if args.force_rename_completed else []):
            old_name = item["filename"]
            old_path = Path(item["pdf_path"])
            desired_raw = rename_overrides.get(old_name) or rename_overrides.get(item["relative_path"])
            if desired_raw:
                target_stem = sanitize_title_to_stem(
                    desired_raw,
                    max_len=cfg["rename"]["max_filename_length"],
                    replace_colon_with=cfg["rename"]["replace_colon_with"],
                )
            elif args.auto_rename and item.get("needs_rename"):
                target_stem = item["candidate_stem"]
            else:
                target_stem = item["stem"]

            if target_stem != item["stem"]:
                dst_path = resolve_collision(old_path.parent, target_stem, old_path)
                if args.dry_run:
                    actions.append({"action": "would_rename", "from": old_name, "to": dst_path.name})
                else:
                    if op_log_data is None:
                        _, _, op_log_path, op_log_data = init_operation_log(
                            workspace, cfg, "apply", reg_path, create_files=True
                        )
                    new_path = safe_rename_pdf(old_path, dst_path)
                    new_stem = new_path.stem
                    fig_dir = dirs["figures"] / f"{new_stem}{cfg['figures']['subfolder_suffix']}"
                    fig_dir.mkdir(parents=True, exist_ok=True)
                    op_log_data["moves"].append(
                        {"type": "paper_rename", "from": str(old_path), "to": str(new_path)}
                    )
                    registry["papers"][new_stem] = {
                        "filename": new_path.name,
                        "original_filename": old_name,
                        "title": desired_raw or item.get("extracted_title", new_stem),
                        "category": item["category"],
                        "sha256": item["sha256"],
                        "status": item["status"],
                        "stages": item["stages"],
                        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
                    }
                    actions.append({"action": "renamed", "from": old_name, "to": new_path.name, "figures_dir": str(fig_dir)})
            else:
                fig_dir = dirs["figures"] / f"{item['output_stem']}{cfg['figures']['subfolder_suffix']}"
                if not args.dry_run:
                    fig_dir.mkdir(parents=True, exist_ok=True)
                actions.append({"action": "kept", "filename": old_name, "figures_dir": str(fig_dir)})

        if not args.dry_run:
            save_registry(reg_path, registry)
            if op_log_data is not None and op_log_path is not None and op_log_data["moves"]:
                write_json_atomic(op_log_path, op_log_data)
        updated = scan_workspace(workspace, cfg, force_rename_completed=False)
        updated["dry_run"] = bool(args.dry_run)
        updated["actions_taken"] = actions
        updated["operation_log"] = str(op_log_path) if (not args.dry_run and op_log_path and op_log_data and op_log_data["moves"]) else None
        print(json.dumps(updated, ensure_ascii=False, indent=2))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

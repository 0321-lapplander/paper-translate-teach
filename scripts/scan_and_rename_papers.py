#!/usr/bin/env python3
"""Scan a literature workspace incrementally, manage titles, latex/ archival, stage resets, and categorization."""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pymupdf as fitz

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
    "VIT": "ViT",
    "VITS": "ViTs",
    "LLM": "LLM",
    "LLMS": "LLMs",
    "VLM": "VLM",
    "VLMS": "VLMs",
    "STVG": "STVG",
    "OVOD": "OVOD",
    "DINO": "DINO",
    "SAM": "SAM",
    "SAM2": "SAM2",
    "ROPE": "RoPE",
    "CLIP": "CLIP",
    "DETR": "DETR",
    "TUBEDETR": "TubeDETR",
    "MAE": "MAE",
    "RGB": "RGB",
    "IR": "IR",
    "2D": "2D",
    "3D": "3D",
    "PEFT": "PEFT",
    "SOTA": "SOTA",
    "MINIMA": "MINIMA",
    "TOME": "ToMe",
    "PITOME": "PiToMe",
    "AI": "AI",
    "GPU": "GPU",
    "FPS": "FPS",
    "IOU": "IoU",
    "MIOU": "mIoU",
    "SCANFOCUS": "ScanFocus",
    "CUBISTMERGE": "CubistMerge",
    "THERMO-VL": "Thermo-VL",
    "BRIDGE-STG": "Bridge-STG",
}

MINOR_WORDS = {
    "a", "an", "the", "for", "of", "in", "on", "to", "with", "and",
    "or", "but", "by", "at", "from", "as", "into", "via",
}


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
    rename_cfg = cfg.setdefault("rename", {})
    rename_cfg.setdefault("max_filename_length", 120)
    rename_cfg.setdefault("replace_colon_with", " - ")
    fig_cfg = cfg.setdefault("figures", {})
    fig_cfg.setdefault("subfolder_suffix", "_figures")
    fig_cfg.setdefault("cache_optional_when_done", True)
    cat_cfg = cfg.setdefault("categorize", {})
    cat_cfg.setdefault("max_categories", 8)
    cat_cfg.setdefault("keep_figures_flat", True)
    return cfg


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registry(registry_path: Path) -> Dict[str, Any]:
    """Load or initialize the paper registry JSON."""
    if registry_path.exists():
        with open(registry_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and "papers" in data:
                return data
    return {"version": 1, "papers": {}}


def save_registry(registry_path: Path, registry: Dict[str, Any]) -> None:
    """Persist the paper registry JSON atomically to avoid corruption during concurrent or interrupted runs."""
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(registry_path.parent),
            prefix=".registry_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            json.dump(registry, tf, ensure_ascii=False, indent=2)
            tf.flush()
            os.fsync(tf.fileno())
            tmp_path = Path(tf.name)
        os.replace(str(tmp_path), str(registry_path))
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def is_boilerplate_line(text: str) -> bool:
    """Check whether a line looks like arXiv/conference boilerplate rather than a paper title."""
    stripped = text.strip()
    if len(stripped) < 3:
        return True
    return any(p.match(stripped) for p in BOILERPLATE_PATTERNS)


def normalize_all_caps_title(title: str) -> str:
    """Convert predominantly ALL-CAPS titles (e.g. ICLR style) to clean Title Case while preserving acronyms."""
    letters = [ch for ch in title if ch.isalpha()]
    if len(letters) < 10:
        return title
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
    if upper_ratio < 0.85:
        return title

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
        if upper_core in ACRONYM_MAP:
            converted = ACRONYM_MAP[upper_core]
        elif "-" in core:
            parts = core.split("-")
            conv_parts: List[str] = []
            for p_idx, part in enumerate(parts):
                up = part.upper()
                if up in ACRONYM_MAP:
                    conv_parts.append(ACRONYM_MAP[up])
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


def extract_candidate_title(pdf_path: Path) -> Tuple[str, str]:
    """Extract the most likely paper title from page 1 font hierarchy or PDF metadata."""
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
                title = normalize_all_caps_title(" ".join(title.split()))
                if len(title) >= 6:
                    return title, "page1_font"

        meta_title = (doc.metadata or {}).get("title", "").strip()
        if meta_title and meta_title.lower() not in {"untitled", "none"} and not is_boilerplate_line(meta_title):
            meta_clean = re.sub(r"\s*[:：]\s*", ": ", " ".join(meta_title.split()))
            return normalize_all_caps_title(meta_clean), "metadata"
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
    # 1. Locate .tex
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

    # 2. Locate .pdf (skip latex/ archive unless fallback)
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
            raw_title, title_src = extract_candidate_title(pdf_path)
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


def rewrite_tex_graphicspath(tex_path: Path, figures_root: Path) -> bool:
    """Update any \\graphicspath{{...figures/<subfolder>/}} inside tex_path to match its actual depth."""
    if not tex_path.is_file():
        return False
    text = tex_path.read_text(encoding="utf-8")
    rel_figures = os.path.relpath(str(figures_root), str(tex_path.parent)).replace("\\", "/")
    pattern = re.compile(r"\\graphicspath\{\{(?:(?:\.\./)+|\./)?figures/([^}]+/)\}\}")
    updated_text, count = pattern.subn(
        lambda m: f"\\graphicspath{{{{{rel_figures}/{m.group(1)}}}}}",
        text,
    )
    if count > 0 and updated_text != text:
        tex_path.write_text(updated_text, encoding="utf-8")
        return True
    return False


def move_file_to_dir(src: Path, dst_dir: Path, dry_run: bool) -> Optional[Tuple[Path, Path]]:
    """Move src into dst_dir if src exists and is not already at the destination."""
    if not src.is_file():
        return None
    dst = dst_dir / src.name
    if src.resolve() == dst.resolve():
        return None
    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    return src, dst


def handle_tidy_latex(
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    dry_run: bool = False,
) -> int:
    """Move all .tex files under translate/ and teach/ into dedicated latex/ subfolders and fix \\graphicspath."""
    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    moves: List[Dict[str, str]] = []
    rewritten: List[str] = []

    for area in ("translate", "teach"):
        base_dir = dirs[area]
        archive_dir = base_dir / latex_sub
        if not dry_run:
            archive_dir.mkdir(parents=True, exist_ok=True)

        tex_files = sorted([p for p in base_dir.rglob("*.tex") if p.is_file()], key=lambda p: p.as_posix().lower())
        for src_tex in tex_files:
            dst_tex = archive_dir / src_tex.name
            if src_tex.parent.resolve() != archive_dir.resolve():
                if not dry_run:
                    shutil.move(str(src_tex), str(dst_tex))
                moves.append({"area": area, "from": str(src_tex), "to": str(dst_tex)})
                target_tex = dst_tex
            else:
                target_tex = src_tex

            if not dry_run and rewrite_tex_graphicspath(target_tex, dirs["figures"]):
                rewritten.append(str(target_tex))

    print(
        json.dumps(
            {
                "dry_run": dry_run,
                "latex_subfolder": latex_sub,
                "moved_count": len(moves),
                "rewritten_count": len(rewritten),
                "moves": moves,
                "rewritten_tex_files": rewritten,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def handle_reset_stage(
    args: argparse.Namespace,
    dirs: Dict[str, Path],
    cfg: Dict[str, Any],
    reg_path: Path,
    registry: Dict[str, Any],
) -> int:
    """Reset one or all stages for a given paper stem so it can be regenerated incrementally."""
    if not args.stem or not args.stage:
        print(json.dumps({"error": "--stem and --stage are required for --mode reset-stage"}, ensure_ascii=False))
        return 2

    latex_sub = cfg.get("latex", {}).get("subfolder", "latex")
    reg_entry = registry.setdefault("papers", {}).setdefault(args.stem, {})
    target_stages = ["extract_figures", "translate", "teach"] if args.stage == "all" else [args.stage]

    existing_reset = set(reg_entry.get("reset_stages", []))
    existing_reset.update(target_stages)
    reg_entry["reset_stages"] = sorted(existing_reset)
    if "extract_figures" in target_stages:
        reg_entry["force_reextract_figures"] = True

    deleted: List[str] = []
    category = reg_entry.get("category", "")
    if args.delete_files:
        if "extract_figures" in target_stages:
            fig_dir = dirs["figures"] / f"{args.stem}{cfg['figures']['subfolder_suffix']}"
            if fig_dir.is_dir():
                shutil.rmtree(fig_dir)
                deleted.append(str(fig_dir))
        if "translate" in target_stages:
            t_tex, t_pdf = find_output_pair(dirs["translate"], args.stem, category, latex_sub)
            for fp in (t_tex, t_pdf):
                if fp.is_file():
                    fp.unlink()
                    deleted.append(str(fp))
        if "teach" in target_stages:
            te_tex, te_pdf = find_output_pair(dirs["teach"], args.stem, category, latex_sub)
            for fp in (te_tex, te_pdf):
                if fp.is_file():
                    fp.unlink()
                    deleted.append(str(fp))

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
                "reset_stem": args.stem,
                "reset_stages": target_stages,
                "deleted_files": deleted,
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
) -> int:
    """Explicitly organize paper/, translate/, and teach/ PDFs by category while archiving .tex inside latex/ and keeping figures/ flat."""
    if not args.category_map:
        print(json.dumps({"error": "--category-map JSON file is required for --mode categorize"}, ensure_ascii=False))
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
                    {"error": f"Category name '{target_cat}' conflicts with reserved LaTeX folder '{latex_sub}'."},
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
                    "error": f"Category count ({len(final_categories)}) exceeds max allowed ({max_cats}). Merge categories first.",
                    "categories": sorted(final_categories),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    moves_log: List[Dict[str, str]] = []
    rewritten_tex: List[str] = []

    for item, target_cat in matched_moves:
        old_pdf = Path(item["pdf_path"])
        target_paper_dir = (dirs["paper"] / target_cat) if target_cat else dirs["paper"]
        target_trans_dir = (dirs["translate"] / target_cat) if target_cat else dirs["translate"]
        target_teach_dir = (dirs["teach"] / target_cat) if target_cat else dirs["teach"]
        trans_latex_dir = dirs["translate"] / latex_sub
        teach_latex_dir = dirs["teach"] / latex_sub

        # Move PDF in paper/
        if old_pdf.parent.resolve() != target_paper_dir.resolve():
            dst_pdf = resolve_collision(target_paper_dir, old_pdf.stem, old_pdf)
            if not args.dry_run:
                target_paper_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old_pdf), str(dst_pdf))
            moves_log.append({"type": "paper", "from": str(old_pdf), "to": str(dst_pdf)})

        # Move translate PDF to category dir; ensure .tex stays archived in translate/latex/
        t_tex, t_pdf = find_output_pair(dirs["translate"], item["output_stem"], item["category"], latex_sub)
        res_t_pdf = move_file_to_dir(t_pdf, target_trans_dir, args.dry_run)
        if res_t_pdf:
            moves_log.append({"type": "translate_pdf", "from": str(res_t_pdf[0]), "to": str(res_t_pdf[1])})
        res_t_tex = move_file_to_dir(t_tex, trans_latex_dir, args.dry_run)
        if res_t_tex:
            moves_log.append({"type": "translate_tex", "from": str(res_t_tex[0]), "to": str(res_t_tex[1])})
        final_t_tex = trans_latex_dir / f"{item['output_stem']}.tex"
        if not args.dry_run and rewrite_tex_graphicspath(final_t_tex, dirs["figures"]):
            rewritten_tex.append(str(final_t_tex))

        # Move teach PDF to category dir; ensure .tex stays archived in teach/latex/
        te_tex, te_pdf = find_output_pair(dirs["teach"], item["output_stem"], item["category"], latex_sub)
        res_te_pdf = move_file_to_dir(te_pdf, target_teach_dir, args.dry_run)
        if res_te_pdf:
            moves_log.append({"type": "teach_pdf", "from": str(res_te_pdf[0]), "to": str(res_te_pdf[1])})
        res_te_tex = move_file_to_dir(te_tex, teach_latex_dir, args.dry_run)
        if res_te_tex:
            moves_log.append({"type": "teach_tex", "from": str(res_te_tex[0]), "to": str(res_te_tex[1])})
        final_te_tex = teach_latex_dir / f"{item['output_stem']}.tex"
        if not args.dry_run and rewrite_tex_graphicspath(final_te_tex, dirs["figures"]):
            rewritten_tex.append(str(final_te_tex))

        if not args.dry_run and item["output_stem"] in registry.get("papers", {}):
            registry["papers"][item["output_stem"]]["category"] = target_cat
            registry["papers"][item["output_stem"]]["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")

    if not args.dry_run:
        save_registry(reg_path, registry)

    print(
        json.dumps(
            {
                "dry_run": args.dry_run,
                "categories_used": sorted(final_categories),
                "category_count": len(final_categories),
                "max_categories": max_cats,
                "matched_papers": len(matched_moves),
                "moves": moves_log,
                "rewritten_tex_files": rewritten_tex,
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
        choices=["inspect", "apply", "mark-done", "reset-stage", "categorize", "tidy-latex"],
        default="inspect",
    )
    parser.add_argument("--rename-map", help="JSON file mapping original filename -> desired title/stem.")
    parser.add_argument("--auto-rename", action="store_true", help="Rename new PDFs using extracted titles.")
    parser.add_argument("--force-rename-completed", action="store_true", help="Allow renaming completed PDFs.")
    parser.add_argument("--stem", help="Paper output stem for --mode mark-done or --mode reset-stage.")
    parser.add_argument("--pdf-name", help="Optional PDF filename in paper/ if different from <stem>.pdf.")
    parser.add_argument("--title", help="Paper title for --mode mark-done.")
    parser.add_argument("--figures-expected", type=int, default=None, help="Optional figure count (0 if none).")
    parser.add_argument("--stage", choices=["extract_figures", "translate", "teach", "all"], help="Stage for reset-stage.")
    parser.add_argument("--delete-files", action="store_true", help="Delete files for reset stages when resetting.")
    parser.add_argument("--category-map", help="JSON file mapping stem/filename -> category for --mode categorize.")
    parser.add_argument("--max-categories", type=int, default=None, help="Maximum allowed category folders (default 8).")
    parser.add_argument("--dry-run", action="store_true", help="Preview --mode categorize or --mode tidy-latex.")
    parser.add_argument("--registry", default=None, help="Optional registry file path relative to workspace.")
    args = parser.parse_args()

    cfg = load_config()
    if args.registry:
        cfg["registry_file"] = args.registry

    workspace = Path(args.workspace).resolve()
    dirs = ensure_workspace_dirs(workspace, cfg)
    paper_dir = dirs["paper"]
    reg_path = workspace / cfg["registry_file"]
    registry = load_registry(reg_path)

    if args.mode == "tidy-latex":
        return handle_tidy_latex(dirs, cfg, dry_run=args.dry_run)

    if args.mode == "reset-stage":
        return handle_reset_stage(args, dirs, cfg, reg_path, registry)

    if args.mode == "categorize":
        return handle_categorize(args, workspace, dirs, cfg, reg_path, registry)

    if args.mode == "mark-done":
        if not args.stem:
            print(json.dumps({"error": "--stem is required for --mode mark-done"}, ensure_ascii=False))
            return 2
        existing = registry.get("papers", {}).get(args.stem, {})
        pdf_name = args.pdf_name or existing.get("filename") or f"{args.stem}.pdf"
        pdf_path = find_paper_pdf(paper_dir, pdf_name, existing.get("category", ""))
        if pdf_path is None:
            print(json.dumps({"error": f"PDF not found in paper/: {pdf_name}"}, ensure_ascii=False))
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

        registry["papers"][args.stem] = {
            "filename": pdf_path.name,
            "original_filename": existing.get("original_filename", pdf_path.name),
            "title": args.title or existing.get("title") or extract_candidate_title(pdf_path)[0],
            "category": category,
            "sha256": sha,
            "status": status,
            "stages": stages_done,
            "figures_expected": args.figures_expected if args.figures_expected is not None else existing.get("figures_expected"),
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        save_registry(reg_path, registry)
        print(json.dumps({"marked": args.stem, "entry": registry["papers"][args.stem]}, ensure_ascii=False, indent=2))
        return 0

    summary = scan_workspace(workspace, cfg, force_rename_completed=args.force_rename_completed)

    if args.mode == "inspect":
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    # --mode apply
    rename_overrides: Dict[str, str] = {}
    if args.rename_map:
        with open(args.rename_map, "r", encoding="utf-8-sig") as f:
            rename_overrides = json.load(f)

    actions: List[Dict[str, str]] = []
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
            new_path = safe_rename_pdf(old_path, dst_path)
            new_stem = new_path.stem
            fig_dir = dirs["figures"] / f"{new_stem}{cfg['figures']['subfolder_suffix']}"
            fig_dir.mkdir(parents=True, exist_ok=True)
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
            fig_dir.mkdir(parents=True, exist_ok=True)
            actions.append({"action": "kept", "filename": old_name, "figures_dir": str(fig_dir)})

    save_registry(reg_path, registry)
    updated = scan_workspace(workspace, cfg, force_rename_completed=False)
    updated["actions_taken"] = actions
    print(json.dumps(updated, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

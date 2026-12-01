---
name: paper-translate-teach
description: >-
  Batch and incrementally process academic PDF papers inside a literature workspace:
  automatically extract candidate paper titles to rename cryptic/arXiv/publisher PDFs in paper/,
  extract all figures at 300 DPI into flat cacheable figures/<stem>_figures/ subfolders,
  generate rigorous Chinese scientific LaTeX translations and compiled PDFs in
  translate/ (archiving .tex sources in translate/latex/), create newcomer-friendly
  section-by-section deep-reading guides in teach/ (archiving .tex sources in teach/latex/),
  and support on-demand category organization (<=8 folders) across paper/translate/teach.
  Adapts terminology to each paper's academic discipline and skips completed papers incrementally across
  Windows, macOS, and Linux.
compatibility: >-
  Requires Python 3.9+ with PyMuPDF (pip install pymupdf) and XeLaTeX (TeX Live,
  MiKTeX, or MacTeX) with CJK support. Works in Antigravity, Claude Code, OpenAI
  Codex, and Cursor across Windows, macOS, and Linux.
metadata:
  author: paper-translate-teach
  version: "2.3"
---

# 学术文献批量精读与翻译工作流（Paper Translate & Teach）

本 Skill 用于将文献工作区 `paper/` 目录下的学术 PDF 文献**增量式**转换为：
1. 规范原名命名的原文献（`paper/[<category>/]<stem>.pdf`）
2. 300 DPI 高清隔离配图缓存（`figures/<stem>_figures/`，始终保持一层扁平目录，可定期清理）
3. 严谨学术中文全译本：`translate/latex/<stem>.tex`（源码集中收纳）+ `translate/[<category>/]<stem>.pdf`（成品 PDF）
4. 深度精读逐小节讲义：`teach/latex/<stem>.tex`（源码集中收纳）+ `teach/[<category>/]<stem>.pdf`（成品 PDF）

所有脚本均自动探测 `python` 与 `xelatex`，并在首次运行或缓存目录被清理后**自动补建缺失的 `paper/`、`figures/`、`translate/`、`teach/` 及 `translate/latex/`、`teach/latex/` 目录**。

---

## 核心行为准则

1. **目录规范、源码收纳与可清缓存设计（强可迁移性）**：
   - 工作区标准目录结构为 `paper/`、`figures/`、`translate/`、`teach/`，且在 `translate/latex/` 与 `teach/latex/` 下专门集中收纳全部 `.tex` 源码，让 `translate/` 与 `teach/` 外层只保留干净可读的成品 PDF（或用户确认后的分类子文件夹）。
   - `figures/<stem>_figures/` 始终保持一层扁平结构并作为**可清理的中间图片缓存**：只要 `translate` 与 `teach` 的 `.tex` 与 `.pdf` 均已生成，即使后续清空或删除 `figures/` 文件夹，已完成文献仍保持 `done` 不重复重跑；下次运行或需要重编时会自动重建 `figures/` 缓存目录。
2. **增量对比（支持子目录与 `latex/` 源码区）与断点续传**：
   - 递归扫描 `paper/` 下所有 `.pdf`，同时按文件名主干与 **SHA-256 内容指纹**比对 `.agents/paper_registry.json` 与磁盘产物。
   - **`status == "done"` 直接跳过**；`status == "partial"` 仅补跑缺失阶段；如需单篇单独重做某一阶段，使用 `--mode reset-stage`。
3. **仅对未完成/新增文献提取候选标题并安全重命名**：
   - 启发式提取 `2401.00001v1.pdf`、`doi_10.1000_example.pdf` 等下载文件的**候选论文标题**（自动将全大写标题规范化为 Title Case，并结合 `config.json` 中配置的缩写表保留专有大小写）。
   - 注意双栏排版、首页大会议标识、扫描 PDF 或非英文论文时候选标题可能误判，重命名前必须由 Agent/人工核对第 1 页内容；默认保护已完成文献的文件名与输出关联。
4. **跨学科自适应翻译与教学质量红线（Agent 辅助生成，需人工抽查）**：
   - **内容完整性目标**：严禁以概括替代原文段落；严格遵循 [terminology_guidelines.md](./references/terminology_guidelines.md) 与 [translation_rules.md](./references/translation_rules.md)，**先识别论文所属学科与研究语境，再采用该学科规范学术中文译法**（切忌脱离语境字面硬译）。由于译文与讲义由 Agent 辅助生成，脚本无法自动证明“无删减”，最终交付时须提示用户抽查核对核心公式、表格数值、专有术语与附录细节（`--mode mark-done` 会将源 PDF 哈希、产物哈希与 Skill 版本写入 `.agents/manifests/<stem>.json`）。
   - **深度逐小节精读讲义**：严格对标 [teach_guide_rules.md](./references/teach_guide_rules.md)（封面与目录、30 秒前导与前置概念、摘要与引言逐段拆解、文献脉络对比表、核心方法/研究设计逐小节类比与深挖、实验/实证结果与读图指南、附录深挖、局限性与可拓展研究方向）。
5. **批量并行与并发写保护**：
   - 当 `pending_count >= 3` 时，推荐以**每批 4–5 篇**的节奏调度独立子 Agent 并行处理（防止单会话上下文过载导致长文遗漏）。
   - 子 Agent 只负责处理各自单篇文献的文件（`figures/`、`translate/latex/`、`translate/`、`teach/latex/`、`teach/`），**严禁在子 Agent 中直接修改 `paper_registry.json`**；由主控 Agent 在每篇核验通过后串行调用 `--mode mark-done` 落盘（脚本内置跨平台文件锁 `WorkspaceLock` 与原子写入保护）。

---

## 标准执行步骤

> 下文 `python` 在部分 macOS/Linux 环境可能为 `python3`，`<skill_dir>` 为本 Skill 目录，`<workspace>` 为文献工作区根目录（默认 `.`）。纯命令行 Agent（如部分 CLI 模式下的 Codex）可用 `scripts/extract_pdf_text.py` 提取文本与页面预览图。

### 第零步（首次在新环境运行）：环境自检
```bash
python "<skill_dir>/scripts/check_env.py"
```
确认返回 `"ok": true`（包含 `pymupdf`、`xelatex`、必需 LaTeX 宏包检测及最小模板编译测试通过）。若失败，按返回的 `remediation_hints` 修复后再继续。

### 第一步：增量扫描与状态盘点（自动建目录 + 对比跳过）
```bash
python "<skill_dir>/scripts/scan_and_rename_papers.py" --workspace "<workspace>" --mode inspect
```
查看返回的 JSON：
- 若 `root_level_pdfs` 非空（用户误把 PDF 放在工作区根目录而非 `paper/` 中），提醒用户或确认后移入 `paper/` 再重新扫描。
- `completed`：已全部完成的文献（含 `figures_cached` 标记），**直接跳过**。
- `pending`：待处理或部分完成文献列表（含 `stages`、`category`、`extracted_title`、`candidate_stem`、`duplicate_of_completed`）。
- 若 `duplicate_of_completed` 非空，提醒用户确认是否跳过重复 PDF。

### 第二步：核对原论文标题并重命名 `paper/` 内新增文献
仅针对 `pending` 中 `status == "new"` 且 `needs_rename == true` 的文献：
1. 核对 `extracted_title` 与 `candidate_stem`（必要时查看第 1 页或用 `extract_pdf_text.py --pages 1` 确认）。
2. 如需微调可传 `--rename-map`，否则执行自动重命名（若需先预览可加 `--dry-run`；正式改名会在 `.agents/operation_logs/` 记录日志支持 `--mode rollback`）：
```bash
python "<skill_dir>/scripts/scan_and_rename_papers.py" --workspace "<workspace>" --mode apply --auto-rename
```

### 第三步：逐篇（或分批并行）处理待办文献
对 `pending` 中的每篇文献（位于 `paper/[<category>/]<stem>.pdf`，输出主干 `<output_stem>`）依次执行：

1. **全文通读**：分页/分段通读全篇（正文、表格、公式、脚注、参考文献与全部附录）。纯 CLI Agent 可用 `extract_pdf_text.py --pdf ... --out ...` 分段阅读并在结束后删除临时文本。
2. **提取并视觉核查配图**（若 `stages.extract_figures == false`）：
   - 运行布局分析并获取候选裁剪框建议：
     ```bash
     python "<skill_dir>/scripts/inspect_pdf_layout.py" --pdf "<pdf_path>" --suggest-rects
     ```
   - 参考建议坐标编写裁剪 JSON（`filename` 必须为纯 `.png` 文件名、`rect` 须严格落在页面范围内，**排除英文 `Figure N:` 题注及邻近表格**），运行 300 DPI 裁剪至扁平目录 `figures/<output_stem>_figures/`（重裁已有图片需额外加 `--overwrite`）：
     ```bash
     python "<skill_dir>/scripts/extract_pdf_figures.py" --pdf "<pdf_path>" --out-dir "<workspace>/figures/<output_stem>_figures" --spec "<spec.json>" --dpi 300
     ```
   - **强制视觉检查**：逐张检查输出的 PNG，确认无裁切缺失、无残留英文图题；检查完毕后删除临时 `<spec.json>`。若论文无插图，登记时传 `--figures-expected 0`。
3. **撰写并编译严谨中文全译文**（若 `stages.translate == false`）：
   - 读取 [terminology_guidelines.md](./references/terminology_guidelines.md)、[translation_rules.md](./references/translation_rules.md) 与 [translate_template.tex](./resources/translate_template.tex)。
   - 先识别论文所属学科与研究语境，将源码写入 `<workspace>/translate/latex/<output_stem>.tex`（统一使用 `\graphicspath{{../../figures/<output_stem>_figures/}}`），逐段完整翻译并原生 LaTeX 复现表格。
   - 运行双遍编译脚本（`compile_and_clean.py` 发现 `.tex` 位于 `latex/` 下时，默认将成品 PDF 输出到上一级 `translate/<output_stem>.pdf`；若该文献已归类，传入 `--pdf-dir "<workspace>/translate/<category>"`）：
     ```bash
     python "<skill_dir>/scripts/compile_and_clean.py" --tex "<workspace>/translate/latex/<output_stem>.tex"
     ```
   - 确认 `"success": true` 后抽查生成的 `.pdf`。
4. **撰写并编译深度精读讲义**（若 `stages.teach == false`）：
   - 读取 [teach_guide_rules.md](./references/teach_guide_rules.md) 与 [teach_template.tex](./resources/teach_template.tex)。
   - 将源码写入 `<workspace>/teach/latex/<output_stem>.tex`（统一使用 `\graphicspath{{../../figures/<output_stem>_figures/}}`），嵌入精选核心配图，结合学科特点完成逐小节深度解析、直觉类比、细节深挖与研究拓展，编译并抽查 `.pdf`（若已归类同样传 `--pdf-dir "<workspace>/teach/<category>"`）：
     ```bash
     python "<skill_dir>/scripts/compile_and_clean.py" --tex "<workspace>/teach/latex/<output_stem>.tex"
     ```
5. **落盘登记与生成清单（由主控串行执行）**：
   ```bash
   python "<skill_dir>/scripts/scan_and_rename_papers.py" --workspace "<workspace>" --mode mark-done --stem "<output_stem>" --pdf-name "<stem>.pdf"
   ```
   （会在 `.agents/manifests/<output_stem>.json` 记录源 PDF 哈希、产物哈希、Skill 版本与需人工抽查标记。）

> **提示（单篇局部重跑 / 旧版 LaTeX 收纳 / 安全回滚）**：
> - 若只想重做某篇的 `teach` 或 `translate`，先运行 `scan_and_rename_papers.py --workspace "<workspace>" --mode reset-stage --stem "<output_stem>" --stage teach`（若加 `--delete-files` 会先 dry-run 预览，确认后加 `--execute` 会备份并清理产物）。
> - 若历史工作区中仍有 `.tex` 散落在 `translate/` 或 `teach/` 外层，先运行 `--mode tidy-latex` 预览冲突与移动方案，确认后加 `--execute` 正式归档进 `translate/latex/` 与 `teach/latex/` 并自动修正 `\graphicspath`。
> - 所有 `--execute` 变更及 `--mode apply` 改名均会在 `.agents/operation_logs/` 写入操作日志，可用 `--mode rollback --log "<log.json>" --execute` 恢复。

### 第四步：汇总汇报
向用户报告本次跳过的已完成文献、`paper/` 重命名映射，以及新生成的 `figures/`、`translate/`（PDF + `latex/*.tex`）、`teach/`（PDF + `latex/*.tex`）与 `.agents/manifests/` 路径，并提示人工抽查核心公式、表格数字、专业术语与附录细节。

---

## 可选步骤：按需主题分类整理（仅在用户主动要求时触发！）

- **触发原则**：**绝不自动触发**；仅当用户明确提出“帮我分类整理文献/子文件夹”时执行。
- **分类约束**：坚持**尽可能少分类**原则，总类别数严格控制在 **8 个以内**（不设单类最少篇数硬性限制；不要使用 `latex` 作为分类名称）。
- **执行流程**：
  1. 扫描工作区现有文献标题与摘要，拟定精简的主题类别方案表（类别名称 + 归属文献列表 + 简短理由），**先展示给用户确认，未获确认前不移动任何文件**。
  2. 用户确认后，将映射 `{ "<stem或文件名>": "<类别名>" }` 写入临时 `<cat_map.json>`，先不加 `--execute` 运行以 dry-run 预览冲突与移动计划，确认无冲突后加 `--execute` 正式执行整理：
     ```bash
     python "<skill_dir>/scripts/scan_and_rename_papers.py" --workspace "<workspace>" --mode categorize --category-map "<cat_map.json>"
     python "<skill_dir>/scripts/scan_and_rename_papers.py" --workspace "<workspace>" --mode categorize --category-map "<cat_map.json>" --execute
     ```
  3. 脚本会同步在 `paper/<类别>/`、`translate/<类别>/`、`teach/<类别>/` 创建子文件夹并移动成品 PDF，**所有 `.tex` 源码集中收纳在 `translate/latex/` 与 `teach/latex/` 内不散落、`figures/<stem>_figures/` 保持一层扁平不动**，并自动确保 `.tex` 中 `\graphicspath` 指向 `../../figures/<stem>_figures/`，最后更新 `paper_registry.json` 并删除临时 `<cat_map.json>`。

---

## 拓展与跨平台共享
更多自定义方法（定制术语/缩写、调整模板、增加新阶段或部署到 Claude Code / OpenAI Codex / Antigravity）请参阅 [extension_guide.md](./references/extension_guide.md) 与 [README.md](./README.md)。

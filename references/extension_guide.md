# Skill 可拓展性与跨平台部署指南（Extension Guide）

本 Skill 采用“指令层（`SKILL.md`）+ 规则/术语层（`references/`）+ 模板与配置层（`resources/`）+ 自动化脚本层（`scripts/`）”四层解耦设计，支持在 Windows / macOS / Linux 以及 Antigravity、Claude Code、OpenAI Codex、Cursor 等主流 Agent 平台中开箱即用。

---

## 一、如何追加专业领域术语（零代码修改）
- 通用核心红线在 [terminology_glossary.md](./terminology_glossary.md)，细分方向词表按需拆分在 [domain_glossaries.md](./domain_glossaries.md)。
- 只需编辑 `terminology_glossary.md` 底部的“用户自定义扩展术语区”或在 `domain_glossaries.md` 新增方向小节即可，无需改动任何脚本。

## 二、如何修改译文或精读讲义的排版风格
- 修改中文全译文样式（如字体、页边距、行距、页眉）：直接编辑 [translate_template.tex](../resources/translate_template.tex)。
- 修改研一精读讲义样式（如新增提示框颜色、调整章节结构）：直接编辑 [teach_template.tex](../resources/teach_template.tex) 与 [teach_guide_rules.md](./teach_guide_rules.md)。

## 三、单篇阶段重跑、LaTeX 集中收纳与按需分类整理
- **单篇局部重跑（`--mode reset-stage`）**：当仅需重做某一篇的讲义（如 `teach`）或重译正文时，可运行 `scan_and_rename_papers.py --workspace . --mode reset-stage --stem "<stem>" --stage teach` 精确重置该阶段，无需整篇重来。
- **LaTeX 源码集中收纳（`--mode tidy-latex`）**：所有 `.tex` 源码集中存放在 `translate/latex/` 与 `teach/latex/`，`compile_and_clean.py` 默认将编译出的 `.pdf` 自动输出到上级（或 `--pdf-dir` 指定的分类目录）。运行 `--mode tidy-latex` 可一键归档历史遗留 `.tex` 并自动修正 `\graphicspath`。
- **按需分类整理（`--mode categorize`）**：支持在 `paper/`、`translate/`、`teach/` 同步建立最多 8 个主题子文件夹整理成品 PDF（`translate/latex/`、`teach/latex/` 与 `figures/` 保持各自扁平集中不动）。

## 四、如何新增自动化处理阶段（例如 `slides/` 或 `code_notes/`）
1. 在 [config.json](../resources/config.json) 的 `"directories"` 和 `"stages"` 中添加新阶段名称。
2. 在 `references/` 下新建该阶段的规则说明文件，并在 `resources/` 下放入对应模板。
3. 在 `scripts/scan_and_rename_papers.py` 的 `check_disk_stages()` 中补充新阶段的文件存在性检查逻辑。
4. 在 `SKILL.md` 的单篇文献处理循环中追加该阶段步骤即可；旧文献只需增量补跑新阶段。

## 五、跨平台安装与团队共享（GitHub / Codex / Claude Code / Antigravity）
本 Skill 遵循开放的 Agent Skills 规范，上传至 GitHub 后其他用户只需将 `paper-translate-teach/` 文件夹复制到对应平台的 Skill 目录即可：
- **项目级通用（推荐，Antigravity / Codex / Claude Code 均兼容）**：放入文献工作区 `<workspace>/.agents/skills/paper-translate-teach/`
- **Claude Code**：放入 `~/.claude/skills/paper-translate-teach/` 或 `<workspace>/.claude/skills/paper-translate-teach/`
- **OpenAI Codex**：放入 `~/.codex/skills/paper-translate-teach/` 或 `<workspace>/.agents/skills/paper-translate-teach/`
- **Antigravity**：放入 `<workspace>/.agents/skills/paper-translate-teach/` 或全局共享配置 `~/.gemini/antigravity/skills/`

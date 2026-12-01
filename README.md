# Paper Translate & Teach

[![CI](https://github.com/0321-lapplander/paper-translate-teach/actions/workflows/ci.yml/badge.svg)](https://github.com/0321-lapplander/paper-translate-teach/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

![Paper Translate & Teach 使用指南](resources/skill_workflow_guide.png)

面向各学科科研工作者与研究生的跨平台 Agent Skill：脚本自动完成工作区扫描、候选标题提取与安全重命名、300 DPI 配图裁剪校验、生成清单与登记追踪、以及 XeLaTeX 编译清理；中文全译文与逐小节深度精读讲义由 **Agent 辅助生成（需人工抽查核对）**，支持跨学科自适应术语、增量跳过、防冲突安全整理/回滚与跨平台（Antigravity / Claude Code / OpenAI Codex / Cursor）复用。

> **职责边界与人工抽查说明**：自动化脚本负责目录管理、文件指纹追踪、配图裁剪边界校验与 LaTeX 编译验证；译文与讲义正文由 Agent 根据原文及术语/排版规范辅助撰写，脚本无法自动证明翻译“零删减”。建议在生成后对核心公式、实验表格数值、专业术语及附录细节进行人工抽查；每次 `--mode mark-done` 均会在 `.agents/manifests/<stem>.json` 保存源 PDF SHA-256 哈希、产物校验和与 Skill 版本以便追溯。

## 核心特性

1. **候选标题提取与安全重命名**：自动识别 `paper/` 中如 `2401.00001v1.pdf`、`doi_10.1000_example.pdf` 等下载文件，通过首页字号层级与 PDF 元数据提取**候选论文标题**（含全大写标题转 Title Case，并可透过 `config.json` 配置需要保留大小写的专业缩写）。双栏排版、首页大会议标识、扫描版 PDF 或非英文论文可能出现误判，重命名前需经人工或 Agent 核对确认。
2. **跨学科自适应中文全译文与源码集中收纳（Agent 辅助生成，需人工抽查）**：遵循跨学科自适应术语准则（Agent 先识别论文本身所属学科与语境，再采用该学科通行的规范学术译法，不生搬硬套单一学科词表），由 Agent 辅助撰写覆盖正文、表格、算法/定理框、脚注、参考文献与附录的 LaTeX 译文，内置 `xurl` 长链接自动断行；所有 `.tex` 源码统一收纳在 `translate/latex/`，成品 PDF 输出至 `translate/[<category>/]<stem>.pdf`。
3. **300 DPI 配图裁剪与严格 Spec 校验**：支持自动候选框建议（`--suggest-rects`）+ 300 DPI 裁剪（排除原英文图题与邻近表格），统一存放在一层扁平的 `figures/<stem>_figures/` 中。`extract_pdf_figures.py` 强制校验纯 `.png` 文件名（拒绝路径穿越与保留字）、页内有效裁剪框、DPI 范围（联动 `resources/config.json` 中的 `min_dpi`–`max_dpi`，默认 72–600）与像素内存上限，且默认禁止无 `--overwrite` 覆盖已有文件。当 `translate` 与 `teach` 均已完成时，`figures/` 可随时清理而不影响增量跳过状态。
4. **面向初学者的逐小节深度精读讲义（Agent 辅助生成，需人工抽查）**：结合论文所属学科特点生成结构化精读讲义，源码统一收纳在 `teach/latex/`，成品 PDF 输出至 `teach/[<category>/]<stem>.pdf`，帮助研究生或跨方向读者梳理研究脉络、前置概念、核心推导/实证证据链与局限性。
5. **完整环境自检与模板冒烟编译**：`scripts/check_env.py` 不仅检测 Python 3.9+、PyMuPDF 与 XeLaTeX，还会自动识别 TeX 发行版（MiKTeX / TeX Live / MacTeX）、通过 `kpsewhich` 检查 `ctexart`/`tcolorbox`/`xurl` 等必需宏包，并执行最小模板编译测试，失败时输出针对性的修复命令。
6. **并发文件锁、默认预览、防冲突与回滚保护**：
   - 基于文件名主干与 **SHA-256 文件指纹**比对完成状态，通过跨平台文件锁（`WorkspaceLock`）与原子写入保护 `.agents/paper_registry.json`，避免多进程并发丢更新。
   - `--mode tidy-latex`、`--mode categorize`、`--mode reset-stage --delete-files` 与 `--mode rollback` **默认仅执行 dry-run 预览**，必须显式传入 `--execute` 才改写磁盘；整理与归档前会执行冲突预检（默认 `--on-conflict abort` 中止并报告冲突，防止同名 `.tex`/`.pdf` 静默覆盖），同时自动备份原文件/登记表并生成 `.agents/operation_logs/*.json`（含 `--mode apply` 批量改名日志），支持 `--mode rollback --log <path> --execute` 一键回滚。
7. **多平台通用与自动化测试**：遵循开放 Agent Skills 规范，附带纯 CLI 文本提取辅助脚本、最小 PDF 示例工作区（`examples/minimal_workspace/`）、单元测试与端到端测试（`tests/`）以及 GitHub Actions CI（语法检查 + 跨平台测试）。

## 目录结构

### Skill 目录结构
```text
paper-translate-teach/
├── SKILL.md                       # Skill 主指令（跨平台通用）
├── README.md                      # 项目说明与安装指南
├── requirements.txt               # Python 依赖（PyMuPDF）
├── LICENSE
├── .gitignore
├── .github/
│   └── workflows/
│       └── ci.yml                 # 语法检查、单元测试与 E2E CI
├── examples/
│   └── minimal_workspace/         # 最小 PDF 示例工作区与样例配置
├── tests/                         # 单元测试与端到端流水线测试（unittest）
├── references/
│   ├── terminology_guidelines.md  # 跨学科自适应术语与译法原则
│   ├── translation_rules.md       # 全文翻译与 XeLaTeX 规范
│   ├── teach_guide_rules.md       # 深度精读讲义编写规范
│   └── extension_guide.md         # 阶段扩展、重跑与多平台部署指南
├── resources/
│   ├── config.json                # 自动化配置（全自动路径探测与可调参数）
│   ├── skill_workflow_guide.png   # 工作流使用指南示意图
│   ├── translate_template.tex     # 中文全译文跨系统 XeLaTeX 模板
│   └── teach_template.tex         # 深度精读讲义跨系统 XeLaTeX 模板
└── scripts/
    ├── check_env.py               # Python / PyMuPDF / XeLaTeX / 宏包与最小模板编译自检
    ├── scan_and_rename_papers.py  # 增量扫描、并发锁、改名、重跑、tidy-latex、分类与回滚
    ├── extract_pdf_text.py        # 纯命令行 PDF 文本提取与页面预览渲染
    ├── inspect_pdf_layout.py      # PDF 布局分析与图框坐标自动建议（--suggest-rects）
    ├── extract_pdf_figures.py     # 带严格 Spec 校验的 300 DPI 配图裁剪
    └── compile_and_clean.py       # XeLaTeX 双遍编译（自动归位 PDF 到上级/分类目录并清理临时文件）
```

### 运行后的文献工作区结构
```text
<workspace>/
├── paper/                         # 存放原版外文 PDF（支持按需建 <=8 个分类子文件夹）
├── figures/
│   └── <paper_stem>_figures/      # 扁平 300 DPI 配图缓存目录（可定期清理）
├── translate/
│   ├── latex/                     # 集中收纳全部翻译 .tex 源码
│   └── [<category>/]<stem>.pdf    # 编译好的中文全译文 PDF（干净无杂文件）
├── teach/
│   ├── latex/                     # 集中收纳全部精读讲义 .tex 源码
│   └── [<category>/]<stem>.pdf    # 编译好的深度精读讲义 PDF（干净无杂文件）
└── .agents/
    ├── paper_registry.json        # 增量状态、类别与 SHA-256 登记表（文件锁 + 原子写入）
    ├── manifests/
    │   └── <stem>.json            # 生成清单（源 PDF SHA-256、产物哈希、Skill 版本、人工抽查标记）
    ├── operation_logs/            # 文件改名/移动/归档/删除操作日志（用于 --mode rollback）
    └── backups/                   # 操作前自动留存的备份快照
```

## 前置依赖

1. **Python 3.9+** 与 **PyMuPDF**：
   ```bash
   pip install -r requirements.txt
   ```
2. **XeLaTeX（支持 CJK 中文排版与 `ctex` / `tcolorbox` 等宏包）**：
   - **Windows**：安装 [MiKTeX](https://miktex.org/) 或 [TeX Live](https://tug.org/texlive/)（MiKTeX 建议开启自动安装缺失宏包）
   - **macOS**：安装 [MacTeX](https://tug.org/mactex/)
   - **Linux**：安装 `texlive-xetex`、`texlive-lang-chinese`、`texlive-latex-extra` 与中文字体（例如 `sudo apt install texlive-xetex texlive-lang-chinese texlive-latex-extra fonts-noto-cjk`）
3. 运行完整环境自检（含宏包检查与最小模板编译测试）：
   ```bash
   python scripts/check_env.py
   ```
4. 运行自动化测试验证本地代码：
   ```bash
   python -m unittest discover -s tests -v
   ```

## 安装到各 Agent 平台

将克隆或下载后的整个 `paper-translate-teach/` 仓库文件夹复制到对应平台目录即可：

- **项目工作区通用（Antigravity / Codex / Claude Code 均支持）**：
  `<你的文献文件夹>/.agents/skills/paper-translate-teach/`
- **Claude Code（全局或项目级）**：
  `~/.claude/skills/paper-translate-teach/` 或 `<你的文献文件夹>/.claude/skills/paper-translate-teach/`
- **OpenAI Codex（全局）**：
  `~/.codex/skills/paper-translate-teach/`
- **Antigravity（全局）**：
  `~/.gemini/antigravity/skills/`

## 使用示例

可先参考 [`examples/minimal_workspace/`](./examples/minimal_workspace/) 体验最小示例工作区，或在自己的文献工作区中将 PDF 放入 `paper/` 后直接对 Agent 说：
- **首次或增量处理**：“帮我处理 `paper/` 里新增的文献，先核对标题改名，再辅助生成翻译并生成精读讲义。”
- **按需主题分类整理**：“现在文献有点多了，帮我把 `paper/`、`translate/`、`teach/` 按方向分成尽量少的几个子文件夹整理一下。”
- **单篇局部重做**：“把某篇论文的 `teach` 讲义重新生成一遍。”

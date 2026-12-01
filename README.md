# Paper Translate & Teach

![Paper Translate & Teach 使用指南](resources/skill_workflow_guide.png)

面向视觉识别与人工智能科研工作者的跨平台 Agent Skill：自动将 `paper/` 中的外文学术 PDF 重命名为完整论文原名、以 300 DPI 提取配图至扁平缓存目录、生成严谨学术中文全译文（LaTeX 集中收纳 + PDF）与研一逐小节深度精读讲义（LaTeX 集中收纳 + PDF），并支持增量跳过、按需主题分类整理与跨平台（Antigravity / Claude Code / OpenAI Codex / Cursor）复用。

## 核心特性

1. **自动按论文原名重命名**：自动识别 `paper/` 中如 `2605.03642v1.pdf`、`978-3-032-37356-4_15.pdf` 等下载文件，从首页字号层级/元数据精准提取完整英文原名（含全大写 ICLR 标题智能转 Title Case）并安全重命名。
2. **全文无删减科研中文翻译与源码集中收纳**：遵循计算机视觉与深度学习科学术语表（保留 `token`，规范 `grounding` 等专业译法），原汁原味翻译正文、表格、算法伪代码、脚注、参考文献与附录，内置 `xurl` 长链接自动断行；所有 `.tex` 源码统一收纳在 `translate/latex/`，成品 PDF 输出至 `translate/[<category>/]<stem>.pdf`。
3. **300 DPI 高清配图与可清理扁平缓存**：支持自动候选框建议（`--suggest-rects`）+ 300 DPI 精准裁剪（不含原英文图题与邻近表格），统一存放在一层扁平的 `figures/<stem>_figures/` 中；当 `translate` 与 `teach` 均已完成时，`figures/` 可随时定期清理而不影响增量跳过状态，下次需要时自动补建。
4. **研一逐小节深度精读讲义**：对标顶会精读标杆模板，源码统一收纳在 `teach/latex/`，成品 PDF 输出至 `teach/[<category>/]<stem>.pdf`，新手可轻松看懂文章内容，进阶研究者可快速通览全文结构、数学手推与消融逻辑。
5. **开箱即用与强可迁移性**：首次运行自动创建缺失的 `paper/`、`figures/`、`translate/`、`teach/` 及 `translate/latex/`、`teach/latex/` 目录；跨 Windows / macOS / Linux 自动探测 Python 与 XeLaTeX，无硬编码本机路径。
6. **增量扫描、局部重跑与按需分类**：同时基于文件名主干与 **SHA-256 文件指纹**比对已完成状态（支持递归子文件夹与原子写入登记表），支持 `--mode reset-stage` 单独重做某一阶段、`--mode tidy-latex` 一键归档散落 `.tex`；当文献增多且用户主动要求整理时，可由 Agent 拟定 $\le 8$ 个类别并在确认后同步整理 `paper/`、`translate/`、`teach/` 成品 PDF。
7. **多平台通用**：遵循开放 Agent Skills 规范，附带纯 CLI 文本提取辅助脚本，无缝兼容 **Antigravity**、**Claude Code**、**OpenAI Codex** 与 **Cursor**。

## 目录结构

### Skill 目录结构
```text
paper-translate-teach/
├── SKILL.md                       # Skill 主指令（跨平台通用）
├── README.md                      # 项目说明与安装指南
├── requirements.txt               # Python 依赖（PyMuPDF）
├── .gitignore
├── references/
│   ├── terminology_glossary.md    # 通用核心术语红线与高频词表
│   ├── domain_glossaries.md       # 细分方向专业术语表（按需查阅）
│   ├── translation_rules.md       # 全文翻译与 XeLaTeX 规范
│   ├── teach_guide_rules.md       # 研一精读讲义编写规范
│   └── extension_guide.md         # 阶段扩展、重跑与多平台部署指南
├── resources/
│   ├── config.json                # 自动化配置（全自动路径探测）
│   ├── translate_template.tex     # 中文全译文跨系统 XeLaTeX 模板
│   └── teach_template.tex         # 研一精读讲义跨系统 XeLaTeX 模板
└── scripts/
    ├── check_env.py               # Python / PyMuPDF / XeLaTeX 环境自检
    ├── scan_and_rename_papers.py  # 增量扫描、查重、改名、重跑、tidy-latex 与按需分类
    ├── extract_pdf_text.py        # 纯命令行 PDF 文本提取与页面预览渲染
    ├── inspect_pdf_layout.py      # PDF 布局分析与图框坐标自动建议（--suggest-rects）
    ├── extract_pdf_figures.py     # 300 DPI 精准配图裁剪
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
│   └── [<category>/]<stem>.pdf    # 编译好的研一精读讲义 PDF（干净无杂文件）
└── .agents/
    └── paper_registry.json        # 增量状态、类别与 SHA-256 登记表（原子写入）
```

> 提示：如果您已将工作区的流程图 `skill_workflow_guide.png` 复制到本仓库的 `docs/` 目录，可在 README 中加入 `![使用指南](./docs/skill_workflow_guide.png)` 直观展示使用流程。

## 前置依赖

1. **Python 3.9+** 与 **PyMuPDF**：
   ```bash
   pip install -r requirements.txt
   ```
2. **XeLaTeX（支持 CJK 中文排版）**：
   - **Windows**：安装 [MiKTeX](https://miktex.org/) 或 [TeX Live](https://tug.org/texlive/)
   - **macOS**：安装 [MacTeX](https://tug.org/mactex/)
   - **Linux**：安装 `texlive-xetex` 与 `texlive-lang-chinese`（例如 `sudo apt install texlive-xetex texlive-lang-chinese`）
3. 运行环境自检确认就绪：
   ```bash
   python scripts/check_env.py
   ```

## 安装到各 Agent 平台

将本仓库中的 `paper-translate-teach/` 文件夹复制到对应平台目录即可：

- **项目工作区通用（Antigravity / Codex / Claude Code 均支持）**：
  `<你的文献文件夹>/.agents/skills/paper-translate-teach/`
- **Claude Code（全局或项目级）**：
  `~/.claude/skills/paper-translate-teach/` 或 `<你的文献文件夹>/.claude/skills/paper-translate-teach/`
- **OpenAI Codex（全局）**：
  `~/.codex/skills/paper-translate-teach/`
- **Antigravity（全局）**：
  `~/.gemini/antigravity/skills/`

## 使用示例

在文献工作区中把下载好的 PDF 放入 `paper/`（即便没有预先创建 `figures/`、`translate/`、`teach/` 也没关系），然后直接对 Agent 说：
- **首次或增量处理**：“帮我处理 `paper/` 里新增的文献，先改名再翻译并生成精读讲义。”
- **按需主题分类整理**：“现在文献有点多了，帮我把 `paper/`、`translate/`、`teach/` 按方向分成尽量少的几个子文件夹整理一下。”
- **单篇局部重做**：“把某篇论文的 `teach` 讲义重新生成一遍。”

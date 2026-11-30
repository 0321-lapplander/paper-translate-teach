# 严谨中文全译文规范（`translate/latex/<stem>.tex` & `translate/[<category>/]<stem>.pdf`）

生成每篇文献的中文翻译时，必须严格遵守以下内容、结构、图表与 LaTeX 排版规范（以 `cubistmerge` 译本为标杆）：

## 一、内容完整性要求
1. **逐句逐段完整翻译**：涵盖标题（中文主标题 + 英文原标题副标题）、作者、单位、发表信息（如 arXiv 编号/会议年份）、摘要、正文章节（引言、相关工作、方法、实验、讨论、结论）、所有脚注、算法伪代码框、数据表格、全部参考文献（保留标准英文学术格式置于 `参考文献` 节下）以及全部附录。
2. **严禁缩写或改写总结**：不得将原文某个自然段合并省略，也不得用“本段主要讨论了……”等概括性语言替代原文内容。
3. **视觉识别科学语言与术语一致**：使用地道严谨的中文计算机视觉科研书面语；严格对照 [terminology_glossary.md](./terminology_glossary.md)（并按需查阅 [domain_glossaries.md](./domain_glossaries.md)），确保所有数学公式、变量符号、引用编号（`(Author et al., Year)`）与原文精确对应。

## 二、结构与图文排版规范
1. **输入输出路径映射**：原文献位于 `paper/[<category>/]<stem>.pdf`，LaTeX 源码集中存放在 `translate/latex/<stem>.tex`，编译成品 PDF 输出至 `translate/[<category>/]<stem>.pdf`，`<stem>` 与重命名后的原文献 PDF 文件名主干严格一致。
2. **图片提取与扁平缓存机制**：
   - 使用 `scripts/inspect_pdf_layout.py --suggest-rects` 与 `scripts/extract_pdf_figures.py` 以 **300 DPI** 渲染提取原文全部图片至扁平缓存目录 `figures/<stem>_figures/`。
   - **必须排除原英文图题（`Figure N:`）和邻近表格文字**，并在提取后通过图像查看工具逐张视觉检查确保无裁切、无错位。
   - `figures/` 始终保持一层扁平目录（可视作可定期清理的中间缓存）；由于 `.tex` 集中存放在 `translate/latex/` 下，统一使用 `\graphicspath{{../../figures/<stem>_figures/}}` 在最接近原文段落处用 `[H]` 嵌入图片，并将图表标题完整翻译为中文（`图 N:` / `表 N:`）。
3. **原生 LaTeX 表格与算法框**：
   - 表格禁止直接截图，必须使用 `booktabs` + `multirow` + `colortbl` 用原生 LaTeX 复现，保留原表数字精度、加粗与高亮底色，必要时用 `\resizebox{\textwidth}{!}{...}` 防止超宽。
   - 算法伪代码使用 `tcolorbox` 框排版，并保留输入输出类型与张量变换细节。

## 三、XeLaTeX 跨平台避坑与零报错检查清单
1. 文档类使用跨系统兼容写法 `\documentclass[UTF8, a4paper, zihao=5]{ctexart}`（禁止写死平台专属 `fontset` 或无效全局选项 `10.5pt`），西文字体通过 `\IfFontExistsTF{Times New Roman}{...}{...}` 自动回退，并引入 `\usepackage{xurl}` 让长 URL 在参考文献中自动断行。
2. 使用 `\rowcolor` 彩色表头并跨行合并单元格时，先写底色行再在最后一行用 `\multirow{-2}{*}{...}` 向上合并，避免底色遮挡文字。
3. 正文中出现的 `%`、`&`、`#`、`$`、`_` 必须正确转义（`\%`, `\&`, `\#`, `\$`, `\_`）；可选参数 `[...]` 内若含方括号（如 `$t_m[i]$`），必须用花括号包裹 `{...}`。
4. 禁止混入 Markdown 标记（如 `**加粗**` 或单反引号 `` `code` ``），统一使用 `\textbf{}` 与 `\texttt{}`；引号统一用中文引号 `“...”`；避免使用部分西文字体缺失的 `①②③` 字符（改用 `(1)(2)(3)`）。
5. 必须通过 `scripts/compile_and_clean.py` 双遍编译且确认 `success == true`、退出码为 0、无未定义引用、无缺失字符、无严重 Overfull。

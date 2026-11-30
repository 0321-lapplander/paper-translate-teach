# 细分方向专业术语参考表（Domain Glossaries，按需查阅）

本文件按研究细分方向拆分常用术语译法。处理具体论文时，**仅需查阅与该论文方向匹配的章节**，避免全量加载无关词汇。

---

## 1. 模型压缩与 Token 缩减（Token Merging / Pruning）
| 英文术语 | 规范中文译法 | 备注 |
| :--- | :--- | :--- |
| token reduction / pruning / merging / recovery | token 缩减 / 剪枝 / 合并 / 恢复 | |
| spatial-preserving | 空间保持 | |
| spatial integrity / spatial coherence | 空间完整性 / 空间连贯性 | |
| window attention / shifted windowing | 窗口注意力 / 移位窗口机制 | |
| 2D positional embeddings / RoPE | 二维位置编码 / 旋转位置编码（RoPE） | |
| relative positional bias | 相对位置偏置 | |
| path graph / bipartite matching | 路径图 / 二分图匹配 | |
| scatter-reduce / reduction tree | 散射归约（scatter-reduce）/ 归约树 | |
| max-magnitude-per-dimension | 逐维度最大幅值 | |
| proportional attention scaling | 比例注意力缩放 | |
| token size tracking | token 大小跟踪 | |
| saliency / saliency-driven | 显著性 / 显著性驱动 | |

## 2. 时空视频定位（Spatio-Temporal Video Grounding, STVG）
| 英文术语 | 规范中文译法 | 备注 |
| :--- | :--- | :--- |
| spatio-temporal video grounding (STVG) | 时空视频定位 / 时空视频标定（STVG） | 严禁译为“接地” |
| spatio-temporal tube | 时空管（spatio-temporal tube） | |
| temporal / spatial localization | 时间定位 / 空间定位 | |
| decoupled spatio-temporal alignment | 解耦时空对齐 | |
| coarse-to-fine framework | 由粗到精（coarse-to-fine）框架 | |
| synthetic curriculum | 合成课程学习（synthetic curriculum） | |
| object query / target-aware query | 目标查询（object query）/ 目标感知查询 | |
| vIoU / m\_tIoU / m\_vIoU | vIoU / m\_tIoU / m\_vIoU | 保留标准缩写 |

## 3. 开放词汇检测、多模态 VLM 与图像匹配
| 英文术语 | 规范中文译法 | 备注 |
| :--- | :--- | :--- |
| open-vocabulary object detection (OVOD) | 开放词汇目标检测（OVOD） | |
| self-supervised adaptation | 自监督自适应 | |
| parameter-efficient adaptation / PEFT | 参数高效微调 / 参数高效自适应（PEFT） | |
| vision-language model (VLM) | 视觉-语言模型（VLM） | |
| cross-modal alignment | 跨模态对齐 | |
| modality-invariant image matching | 模态不变图像匹配 | |
| feature matching / keypoint matching | 特征匹配 / 关键点匹配 | |
| neck / detection head | 颈部网络（neck）/ 检测头（head） | |
| logits / confidence score | 对数几率（logits）/ 置信度分数 | |
| mIOU / AP / PQ / mAP / Recall@K | mIOU / AP / PQ / mAP / Recall@K | 保留标准缩写 |

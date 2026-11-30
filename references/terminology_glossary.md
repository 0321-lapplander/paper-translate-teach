# 计算机视觉与深度学习通用术语规范表

在生成 `translate/<stem>.tex` 与 `teach/<stem>.tex` 时，**必须严格遵循**本规范的核心红线与通用基础译法。

## 一、强制红线规则（严禁违背）

1. **`token`**：全文保留原词 `token`（首次在摘要或引言出现时可注 `token（词元）`），**严禁**翻译为“令牌”。
2. **`grounding`**：在视觉定位/多模态语境中翻译为**标定**或**视觉定位 / 目标标定（grounding）**，**严禁**直译为“接地”。
3. **专有名词与指标缩写**：`ViT`、`SAM`、`DINO`、`RoPE`、`Swin`、`mIOU`、`AP`、`PQ`、`GFLOPS`、`LLM`、`VLM` 等保持英文原样；常用缩写首次出现可注中文全称。
4. **科研书面语气**：统一使用严谨、客观的中文计算机视觉/人工智能学术书面语，禁止口语化缩写或省略原文段落。

---

## 二、通用高频基础术语对照表

| 英文术语 | 规范中文译法 |
| :--- | :--- |
| Vision Transformer (ViT) | 视觉 Transformer（ViT） |
| backbone | 骨干网络（backbone） |
| patch / patchify | 图像块（patch）/ 分块 |
| embedding / token embedding | 嵌入 / token 嵌入表征 |
| positional embedding / encoding | 位置编码 |
| self-attention / cross-attention | 自注意力 / 交叉注意力 |
| attention map / feature map | 注意力图 / 特征图 |
| residual connection / skip connection | 残差连接 / 跳跃连接 |
| LayerNorm / MLP / FFN | 层归一化（LayerNorm）/ 多层感知机（MLP）/ 前馈网络（FFN） |
| off-the-shelf | 即插即用（off-the-shelf） |
| training-free | 免训练（training-free） |
| fine-tuning / retraining | 微调 / 重训练 |
| zero-shot / few-shot | 零样本 / 少样本 |
| baseline / state-of-the-art (SOTA) | 基线模型 / 当前最优（SOTA） |
| ablation studies | 消融实验 |
| speedup / latency / throughput | 加速比 / 时延 / 吞吐量 |
| dense prediction | 密集预测 |

---

## 三、细分方向按需查阅与用户扩展区

- 若论文属于 **Token 缩减 / 时空视频定位（STVG）/ 开放词汇检测 / 多模态 VLM / 图像匹配**，请按需查阅 [domain_glossaries.md](./domain_glossaries.md) 中对应小节。
- **用户自定义扩展术语区**（按 `| 英文术语 | 规范中文译法 |` 追加在下方）：
  - 例如：`| diffusion model | 扩散模型 |`

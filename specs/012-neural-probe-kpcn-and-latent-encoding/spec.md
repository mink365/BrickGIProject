# Spec 012：Probe 空间微型神经 KPCN 降噪、17D 方向潜向量编码与零额外光追光泽反射

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `012-neural-probe-kpcn-and-latent-encoding` |
| **状态** | `Implemented & Verified`（AC 6 / 6 全部通过；iPhone 17 Pro Max 39 轮 Medium 锁频 + 248 张真机 PNG + Sponza PBR 实拍全部 `0 Error / 0 Ensure`） |
| **目标平台** | iOS Metal `ES3_1`（Apple A19 Pro / TBDR，单 Pass `≤ 8 UAV`、原生 FP16）/ macOS Editor（`SM6` & `ES3_1`）/ Vulkan Mobile（**0 行引擎源码修改**） |
| **设计原则** | **默认关闭零侵入**（`r.BrickGI.NeuralProbe=0`），零外部 ML 运行时依赖，全权重 463 个 FP16 参数（`926 Bytes`）内嵌 Shader 常量缓存 |
| **依赖前置** | Pack 5 / Spec 011（iPhone 17 Pro Max Medium 锁频：`75% 0.514 ms`、`100% 0.812 ms`、`100%+RTSpec 1.070 ms`） |

---

## 1. 背景与动机（Why）

Pack 5 已将传统标量 Screen Probe（32-Ray）的移动端硬件算力压榨至接近物理极限，但存在四道结构性天花板：

1. **射线数下探即噪点失控**：传统标量降噪在 16-Ray / 8-Ray 下无法兼顾去噪与保边，且朴素缩小线程组会在 Apple AGX 32-wide SIMD 上浪费 50%–75% 通道。
2. **开关灯与动态遮挡时域滞后**：固定阈值时域混合对中幅光变、恒亮色偏切换与方向阴影移动响应迟缓。
3. **方向探针显存爆炸**：`Octa 8×8` 仅 Probe 历史即需 `24.29 MB`，难以进入移动端 `< 20 MB` 甚至 `< 10 MB` 显存预算。
4. **传统独立光追 Specular GI 超出 1 ms 预算**：`H_SPEC` 在 100% 原生分辨率下高达 `1.070 ms`，且 1-Ray 体素反射在动态场景下存在颗粒噪点与 25 cm 体素面锯齿穿帮。

---

## 2. 新增 / 关键 CVar 契约

| CVar | 默认值 | 说明 |
| :--- | :---: | :--- |
| `r.BrickGI.NeuralProbe` | **`0`** | `0` = 保持 Pack 5 标量管线（零回归）；`1` = 启用 Spec 012 4-Pass Fast-Path 神经方向探针管线 |
| `r.BrickGI.ProbeRayCount` | `0` (`32/16/8`) | 神经模式下每探针射线数：`16`（推荐黄金档，2 Probes × 16 Lanes 满载 32-wide SIMD）、`8`（极速省电档，4×8）、`32`（1×32） |
| `r.BrickGI.NeuralKPCN` | **`1`** | `1` = 开启 Model A 神经时域门控 + Model B 双核 Micro-KPCN 空间滤波；`0` = 消融对照（退回传统规则门控/双边） |
| `r.BrickGI.NeuralSpecular` | **`1`** | 配合 `r.BrickGI.SpecularGI=1`：直接由 17D 探针潜向量经 Model C 解码光泽反射，消除全屏 `TraceBrickGISpecularCS` |
| `r.BrickGI.NeuralMirrorMaxRoughness` | **`0.10`** | **Spec 012.5 瓦片压缩混合镜面高光阈值**：仅含 `Roughness ≤ 0.10`（纯镜面/镀铬/水面）的稀疏 8×8 瓦片经 `DispatchIndirect` 执行 16 步二分 ScreenTrace + 无自交 VoxelRT + Model C 防黑洞兜底；其余 `r ∈ (0.10, 0.65]` 走零光追 Model C 神经高光（Sponza Case 4 真机较 `LegacyRT` 快 **`-25.7% ~ -27.7%`**，哑光场景 `+0.004 ms`；设 `0` 为纯神经高光 `-35.8% ~ -39.2%`） |
| `r.BrickGI.SpecularMaxRoughness` | `0.45`（实测验证至 `0.65`） | 光泽反射截断粗糙度；粗糙像素直接跳过 Model C Specular 评估 |
| `r.BrickGI.PoolPreset` | `0` | `1` = 超低显存档，配合 `N16_I` 可将整套 GI（Core + Probe + History）压入 **`9.91 MB`** |

---

## 3. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | iPhone 17 Pro Max 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | 16-Ray 反超 32-Ray 性能 | `N16_I < I (0.514 ms)` 且 `N16_H < H (0.812 ms)` | **PASS**：`N16_I = 0.481 ms (-6.4%)`，`N16_H = 0.754 ms (-7.1%)` |
| **AC-2** | 100% 原生 + 光泽反射压入 1 ms | `N16S_H < 0.90 ms` 且显著快于 `H_SPEC (1.070 ms)` | **PASS**：`N16S_H = 0.827 ms`（较 `H_SPEC` 暴降 **`-22.7% / -0.243 ms`**） |
| **AC-3** | 16-Ray 稳定性不弱于 32-Ray | `Indir MAE ≈ 基线`、`0%` 闪烁、`0%` 死黑、`0` 漏光 | **PASS**：尖峰反而降 **`-8.0% ~ -33.6%`**，`T0→T55` 收敛全面更快，Z2 薄墙 0 漏光 |
| **AC-4** | 超低显存与方向探针压缩 | 探针潜空间 `< 0.6 MB`，总 GI 支持 `< 10 MB` 档 | **PASS**：17D 潜空间 `0.288 / 0.502 MB`（比 `Octa 8×8` 省 **`84×`**），`N16_I_LOWMEM = 9.91 MB` |
| **AC-5** | Micro-KPCN 消融正向收益 | KPCN 增量耗时 `< 0.04 ms` 且画质/收敛正向提升 | **PASS**：实测仅 **`0.017 ms`**，长时漂移 `-11.1%`、单像素尖峰 `-10.1%` |
| **AC-6** | 双后端零错误零 Ensure | `METAL_ES3_1` + `METAL_SM6` 0 编译错误、39 轮真机 0 Ensure | **PASS**：全量 39 轮真机 + Mac 双后端 0 Shader Error、0 RDG Ensure |
| **AC-7** | 混合镜面高光与 `NoSpec` 金属能量守恒 | `NoSpec` 正确乘 `(1-Metallic)`；Sponza Case 4 高光真机显著快于 `LegacyRT` 且零黑洞、哑光场景近零开销 | **PASS**：iPhone 17 Pro Max 48 轮真机验证（0 Ensure）— Sponza Case 4 `PureNeural` 快 **`-35.8% / -39.2%`**、`HybridMirror (r≤0.08)` 快 **`-25.7% / -27.7%`** 且零黑洞零体素三角；哑光 `N16S_H` 仅 **`+0.004 ms`**（`0.842 ms`），`N16_I` 维持 **`0.481 ms`** |

---

## 4. 目录文档索引

- 详细架构与公式设计：[design.md](./design.md)
- 真机 39 轮性能 + 248 图稳定性 + Sponza 高光对比实验报告：[experiment_report.md](./experiment_report.md)
- 实拍对比资产：[assets/](./assets/)

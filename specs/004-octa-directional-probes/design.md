# Design 004: 方向级八面体 Radiance 探针技术架构

## 1. 数据布局

复用 Spec 001 已有的 `ProbeRadianceAtlas`（`ProbeGridSize × 8`，`R11G11B10F`，`640×360 = 0.879 MB`）。此前它只用于调试视图 3；本 Spec 让它成为实际参与着色的数据。

| 纹理 | 尺寸与格式 | 显存 | 用途 |
| :--- | :--- | :--- | :--- |
| `ProbeRadianceAtlas`（已有） | `640×360 R11G11B10F` | `0.879 MB` | 当前帧每条光线的入射 Radiance（每帧清零，仅被追踪的探针写入） |
| `OctaReproj` | 同上 | `0.879 MB` | 上帧方向图重投影到当前探针 |
| `OctaFiltered` | 同上 | `0.879 MB` | 方向级时域累积 + 空间滤波结果，供 `Integrate` 采样 |
| `PrevOcta`（历史） | 同上 | `0.879 MB` | `OctaFiltered` 的逐帧提取 |

方向格索引约定与 `SampleUniformHemisphere` 一致：线程 `x` 对应 `cosθ` 分层（`(x + jitter) / 8`），线程 `y` 对应方位角 `φ`。每个探针的 64 个格子面积（立体角）相等，均为 `2π / 64`。

`r.BrickGI.Octa = 1` 时屏幕缓冲池从 `11.536 MB` 增至 `14.172 MB`；半分辨率下从 `3.625 MB` 增至 `6.262 MB`。

## 2. Pass 拓扑（Octa 模式新增两个 Pass）

```
GenerateScreenProbes → ReprojectScreenProbes → OctaReproject → TraceScreenProbesHDDA
  → OctaFilter → FilterScreenProbes / BuildScreenProbeMipmap（标量，仅作兜底）→ IntegrateScreenProbes → TemporalDenoise → BrickGIComposite
```

| Pass | 线程组 / 线程 | UAV 数 | 职责 |
| :--- | :--- | :--- | :--- |
| `OctaReprojectCS` | 8×8 组 = 一个探针；线程 = 一个方向格 | 1 | 用与标量重投影相同的平面距离 / 法线 / 空间权重，在上一帧 `PrevOcta` 中取同索引方向格做加权平均 |
| `TraceScreenProbesHDDA`（Octa 置换） | 不变 | 5 | 均匀半球采样；每条光线写入方向格；同时按 `(2π/64)·Σ L_i·cosθ_i` 写出标量兜底辐照度 |
| `OctaFilterCS` | 8×8 组 = 一个探针；线程 = 一个方向格 | 1 | 方向级时域累积 + 3×3 探针空间双边滤波 |
| `IntegrateScreenProbesCS`（Octa 置换） | 不变 | 1 | 按像素法线做余弦加权求和 |

`ES3_1` 的 `≤ 8 UAV` 约束满足（所有 Pass `≤ 5 UAV`）。

## 3. 关键算法

### 3.1 方向级时域累积（`OctaFilterCS`）

按探针状态逐方向处理：

| 探针状态 | 含义 | 该方向格的输出 |
| :--- | :--- | :--- |
| `3` | 本帧已追踪且有历史 | `lerp(Hist, min(Raw, max(Hist·2.5 + 0.5, 1.5)), OctaTemporalAlpha)` |
| `1` | 有历史，本帧未追踪（`QuarterRate` 下的 3/4 探针） | `Hist` |
| `0` / `2` | 本帧已追踪，无历史 | `Raw` |

时域权重 `OctaTemporalAlpha = 0.5`。标量路径的探针级累积权重为 `0.14`；八面体的逐方向样本噪声更大，且每帧有 3/4 探针完全依赖历史，因此采用更高的新样本权重以保证收敛。

### 3.2 方向级空间滤波

与标量 `FilterScreenProbesCS` 相同的权重（中心 `1.5`、十字 `0.85`、对角 `0.55`，乘以平面距离权重与法线相似度 `^8`），但对每个方向格独立执行。相邻探针法线不同时，同索引方向格对应的世界方向略有偏差；法线相似度权重使该偏差只在曲面处出现（见实验报告 §4.3）。

### 3.3 余弦加权求和（`IntegrateScreenProbesCS`）

对像素法线 `n`：

1. 在探针空间取 `2×2` 双线性邻域，每个探针的权重为 `W_bilinear · exp2(-平面距离·k) · dot(n, N_probe)^2`。
2. 把 `n` 变换到探针的切线空间 `(T, B, N_probe)`，得到 `n_local`。
3. 把 8×8 方向格合并为 `4×4` 个双线性采样点（每个采样点正好落在该格 `2×2` 纹素的公共角点上，不会跨到相邻探针的图块），采样点方向为常量数组 `kOctaCellDirs[16]`。
4. 每个采样点的权重为 `max(0, d_k·n_local) · smoothstep(-0.13, 0.13, d_k·n_local)`：前者是余弦核本身，后者让跨越像素法线地平线的格平滑过渡。

$$E(n) = \frac{2\pi}{16}\sum_{k=0}^{15} L_k \cdot \max(0, d_k \cdot n) \cdot \mathrm{smoothstep}(-0.13,\,0.13,\,d_k \cdot n)$$

当 `n = N_probe` 时，该式等于 `(2π/64)·Σ L_i·cosθ_i`，即同一组样本的无偏余弦加权估计，因此平面上与标量基线一致。

> [!WARNING]
> 实现过程中的两个错误（均已修正，记录于实验报告 ADR-016）：初版把最内圈采样点放在了相邻探针图块的边界上；更关键的是初版的权重只有 `smoothstep` 而漏乘了余弦本身，导致能量翻倍（暗室亮度 `3.9 → 8.8`，墙面经色调映射约 `+13%`）。权重之和应为 `Σ d_k·n = 8`（`n = N` 时），而不是 `16`。

## 4. 与其他模式的关系

- `Octa = 1` 时强制 `bUseL1SH = false`；两者都是方向性存储，不能同时开启。
- 标量路径在 Octa 模式下仍然运行（`ProbeIrradiance`、`FilterScreenProbes`、`BuildScreenProbeMipmap`），作为无有效探针时的兜底。
- `HalfRes = 1` 时 `Integrate` 在半分辨率执行，`Composite` 的双边上采样不含方向调制（Spec 003 的 1-tap L1 SH 调制不适用于 Octa）。
- 诊断开关 `r.BrickGI.UniformSampling 1` 让标量探针改用均匀采样 + 显式余弦权重，用于隔离「采样方式」与「方向重建」两个因素。

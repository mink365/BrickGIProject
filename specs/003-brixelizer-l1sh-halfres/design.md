# Design 003: L1 SH 方向探针与半分辨率双边上采样技术架构

## 1. L1 SH 方向探针数学设计与内存布局

### 1.1 纹理布局与 ES3_1 UAV 上限检查

将每个 Screen Probe（`ProbeGridSize = ceil(ViewSize / 16)`，`1280×720` 下为 `80×45`）的 RGB 方向辐照度按通道拆分为 3 张 `PF_FloatRGBA` 纹理，每像素存 `float4(L0, L1x, L1y, L1z)`：

| 纹理资源 | 尺寸与格式 | 单张显存 (`1280×720`) | 用途 |
| :--- | :--- | :--- | :--- |
| `ProbeSH_R / G / B`（当前帧） | `80×45 RGBA16F × 3` | `84.4 KB` | 追踪 + 探针级时域累积输出（提取为下帧历史） |
| `ProbeSHReproj_R / G / B` | `80×45 RGBA16F × 3` | `84.4 KB` | 上帧重投影结果（写清零，零 Typed UAV Load） |
| `ProbeSHFiltered_R / G / B` | `80×45 RGBA16F × 3` | `84.4 KB` | 3×3 探针网格空间双边滤波输出（供下游采样） |
| `ProbeSHMip_R / G / B` | `40×23 RGBA16F × 3` | `21.6 KB` | 空洞兜底 Mipmap |

- **UAV 数量严格审计（`PCD3D_ES3_1` 硬上限 `≤ 8 UAVs`）**：
  - `ReprojectScreenProbesCS`：`RWProbeNormalState + RWProbeIrradiance + RWProbeSH_R/G/B` = **5 UAVs**
  - `TraceScreenProbesHDDACS`：`RWProbeRadianceAtlas + RWProbeIrradiance + RWProbeSH_R/G/B` = **5 UAVs**
  - `FilterScreenProbesCS`：`RWProbeIrradianceFiltered + RWProbeSHFiltered_R/G/B` = **4 UAVs**
  - `BuildScreenProbeMipmapCS`：`RWProbeIrradianceMip + RWProbeWorldPosMip + RWProbeNormalMip + RWProbeSHMip_R/G/B` = **6 UAVs**
  - 所有 Compute Pass 均严格 `≤ 6 UAVs`，全平台零 Typed UAV Load。

### 1.2 无偏均匀半球采样 + Geomerics 非线性无振铃重建

为避免余弦重要性采样反权重 `1 / dot(RayDir, N)` 在掠射角产生萤火虫噪点，`L1SH = 1` 模式在 `TraceScreenProbesHDDACS` 中使用 **8×8 分层 R2 均匀半球采样**（$p(\omega) = \frac{1}{2\pi}$）：

- 经过 Ramamoorthi & Hanrahan 余弦卷积（$A_0 = \pi, A_1 = \frac{2\pi}{3}$）预折算后的存储系数：
  $$L_0 = \frac{\pi}{2} \cdot \frac{1}{64} \sum_{i=1}^{64} L_i, \qquad \mathbf{L}_1 = \pi \cdot \frac{1}{64} \sum_{i=1}^{64} (L_i \, \omega_i)$$
- **能量校准验证**：当上半球恒定辐射度 $L(\omega) \equiv 1$ 时，$L_0 = \frac{\pi}{2}$、$\mathbf{L}_1 = \frac{\pi}{2}\mathbf{N}_p$，线性与非线性重建在法线方向均严格等于 $\pi$。
- **Geomerics 能量守恒无振铃重建（每通道 5 条 ALU）**：
  $$r = \min\!\left(\frac{|\mathbf{L}_1|}{2 L_0}, 1\right), \quad q = \frac{1}{2}\!\left(1 + \frac{\mathbf{L}_1 \cdot \mathbf{n}}{\max(|\mathbf{L}_1|, 10^{-5})}\right), \quad E(\mathbf{n}) = L_0 \cdot \left[(1 - r) + 2r(1 + r) q^{1 + 2r}\right]$$
  - 当 $r = 0$（各向同性）：$E(\mathbf{n}) = L_0$；
  - 当 $r = 0.5$（均匀上半球）且 $\mathbf{n} = \mathbf{N}_p$：$E = \frac{\pi}{2}(0.5 + 1.5) = \pi$；
  - 当 $r = 1$（强方向光）且 $\mathbf{n} = -\omega_0$：$E = 0$（**严格非负、零负值振铃**）；
  - 全域球面积分恒等于 $L_0$（**100% 能量守恒**）。

---

## 2. 半分辨率后处理 + 全分辨率联合双边上采样管线

```mermaid
flowchart LR
    P["Screen Probes\n80×45 (L1 SH R/G/B)"] --> INT["IntegrateScreenProbesCS\nHalf-Res 640×360 (-75% px)\n偶像素锚点 + L1 SH Eval"]
    INT --> TD["TemporalDenoiseCS\nHalf-Res 640×360 (-75% px)\n精确半像素中心对齐重投影"]
    TD --> HIST["IndirectHistoryOut\n640×360 RGBA16F\n1.758 MB (原 7.031 MB)"]
    HIST --> COMP["BrickGICompositePS\nFull-Res 1280×720\n2×2 Depth+Normal 双边上采样\n+ 1-tap L1 SH 法线细节调制"]
    P -. "仅法线变化像素 1-tap" .-> COMP
```

### 关键细节设计

1. **偶像素精确锚点（零深度/法线插值污染）**：
   - 半分辨率坐标 `GIPx ∈ [0, GIExtent - 1]` 严格绑定全分辨率偶像素 `LocalFullPx = min(GIPx << 1u, ViewSize - 1u)`，直接从全分辨率 `SceneDepthTex` 与 `GBufferATex` 读精确深度与法线，确保薄墙两侧绝不混合深度。
2. **静止帧零漂移的半像素 UV 对齐**：
   - 重投影全分辨率 `PrevUV` 后，按 `PrevHalfPx = (PrevUV * float2(ViewSize) - 0.5) * 0.5`、`PrevSampleUV = (PrevHalfPx + 0.5) / float2(GIExtent)` 采样 `PrevIndirectHistoryTex`。静止相机下 `PrevFullPx == 2 * GIPx` 精确命中 `(GIPx + 0.5) / GIExtent` 纹素中心，彻底避免半分辨率时域模糊。
3. **2×2 联合双边上采样 + 全分辨率 L1 SH 法线贴图细节保留**：
   - 全分辨率 `LocalPx` 对应连续半分辨率坐标 `HalfCoordF = float2(LocalPx) * 0.5`；
   - 对周围 `2×2` 半分辨率纹素 `H`，计算 `W = W_bilinear * exp2(-DepthRel * 40.0) * pow(saturate(dot(FullN, HalfAnchorN)), 4.0)`，无需额外 `HalfResNormalTex`（直接读 `GBufferATex` 偶像素锚点，L1 缓存高度命中）；
   - 当 `L1SH == 1` 且全分辨率法线与加权平均半分辨率法线偏离（`dot(FullN, AvgHalfN) < 0.995`）时，仅对这些法线细节像素采样最近有效 `ProbeSH` 计算方向调制比 `clamp((E(FullN) + 0.02) / (E(AvgHalfN) + 0.02), 0.45, 1.85)`，平坦墙面零额外访存、曲面与法线贴图保留完整全分辨率方向溢色。

---

## 3. 显存账单变化（`1280×720`）

| 缓冲区 | FullRes Baseline (`L1SH=0, HalfRes=0`) | Brixelizer FullOpt (`L1SH=1, HalfRes=1`) | 差值 |
| :--- | :--- | :--- | :--- |
| `ProbeWorldPos + ProbeNormal + ProbeIrr + ProbeRadAtlas` | `0.989 MB` | `0.989 MB` | `0.000 MB` |
| `ProbeSH_R/G/B`（当前 + 历史 + Filtered + Mip） | `0.000 MB` | `+0.274 MB` | `+0.274 MB` |
| `IndirectDiffuse` (`R11G11B10F`) | `3.516 MB` | `0.879 MB` | **`-2.637 MB (-75%)`** |
| `IndirectHistory` (`RGBA16F`) | `7.031 MB` | `1.758 MB` | **`-5.273 MB (-75%)`** |
| **Screen Probe 屏幕缓冲池总计** | **`11.536 MB`** | **`3.893 MB`**（实测，`BrickGI.DumpStats`） | **`-7.643 MB (-66.2%)`** |

> `HalfRes = 1, L1SH = 0` 时缓冲池为 `3.625 MB`。L1 SH 纹理仅在 `L1SH = 1` 时绑定；`L1SH = 0` 置换下所有 L1 SH 参数传 `nullptr`，避免绑定无生产者的 SRV 触发 RDG 校验（见实验报告 ADR-012）。

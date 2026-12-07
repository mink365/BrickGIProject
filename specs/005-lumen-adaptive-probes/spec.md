# Spec 005：移动端友好型 Lumen Adaptive Screen Probes（`r.BrickGI.AdaptiveProbes`）

- **状态**：`Implemented & Verified`
- **基线版本**：`v0.4.2-octa-lumen-opts`（Spec 004 v2 + Lumen 启发 SH3 预卷积与 `2×2` Stochastic 1-Probe）
- **目标版本**：`v0.5.0-adaptive-probes`
- **目标平台**：UE 5.8.4 `MobileES31`（`PCD3D_ES3_1` / Vulkan / Metal）与 `DesktopSM6`（`PCD3D_SM6`）
- **工程约束**：零引擎源码修改（`F:\DCProject\DCEngine\` 只读）；全部改动限定于 `MobileBrickGI` 插件与测试工程。

---

## 1. 背景与问题陈述

在 Spec 004 `v0.4.2-octa-lumen-opts` 中，我们引入了 Lumen 启发的 `r.BrickGI.OctaSHConv`（`O(N+M)` SH3 树归约预卷积）与 `r.BrickGI.OctaStochastic`（`2×2` IGN 1-probe 1-tap 插值）：
- `IntegrateScreenProbes` 耗时从 `0.038 ms` 降至 `0.017–0.018 ms`（`-52%~-55%`），全分辨率 5-Pass 链逼近标量基线（SM6 仅 `+3.6%`）。
- **但暴露出两类由“固定 `16×16` 均匀探针网格”导致的几何欠采样缺陷**：
  1. **亚探针微表面（`±45°` 褶皱浮雕墙，`6.9 px` 半周期）**：当 `2×2` 均匀探针恰好全部落在同向斜面（与 `16 px` 探针步长发生拍频混叠）时，`O3_BothFull`（`OctaStochastic=1`）的 `2×2` 邻域找不到反向法线探针，出现大面积 `16 px` 斑块/空洞，方向对比度 `P90-P10` 从 `40.94` 跌至 `33.63`（ES31 `34.18`）；即使是标量 `3×3` 基线（`A0_ScalarBase`）也在浮雕中心存在纵向拍频暗带。
  2. **窄几何条带与硬深度边缘（如 Z1 顶部 `8 px` 天花板条带、Z4 柱廊边缘）**：固定均匀探针位于 tile 内部固定偏移 `(6..9, 6..9)`，可能落于相邻背景墙或另一深度平面，导致窄表面只能依赖邻近少数均匀探针甚至回退到 Mipmap。

UE5 Lumen 通过 **Adaptive Screen Probes**（`LumenScreenProbeGather.cpp` / `LumenScreenProbeGather.usf`）在均匀探针下方追加自适应探针槽，但原生 Lumen 依赖 **2D 纹理原子操作**（`TexCreate_AtomicCompatible` + `InterlockedAdd(RWScreenTileAdaptiveProbeHeader[TileCoord], 1)`），在移动端 ES3.1 / Vulkan / Metal 上存在严重的兼容性与多 UAV 限制风险。

---

## 2. 目标与非目标

### 目标（Plan A）
1. **移动端 100% 兼容的 Adaptive Screen Probes 管线**：
   - 在均匀网格 `80×45`（`3,600` 探针）下方预留 **`+25%` 自适应探针槽**（`AdaptiveRows = ceil(45 / 4) = 12`，总图集网格 `80×57`，上限 `MaxAdaptiveProbes = 960`）；每个 `16×16` tile 最多生成 **4 个**自适应探针（采样 `2×2` 象限中心 `(3,3), (11,3), (3,11), (11,11)`）。
   - **100% 1D Buffer 原子操作**（`RWBuffer<uint>`，`0` 个 2D 纹理原子），每个 Compute Pass 严格 **`≤ 6` UAVs**（满足 ES3.1 `≤ 8` UAV 硬上限）。
   - 标记条件同时校验**平面距离 + 法线相似度**（`PlaneW * NormDot^2 < 0.05`），同时覆盖深度跳变边缘与同深度亚探针法线突变表面。
   - 下游 5 个探针级 Pass（`ReprojectScreenProbes`、`OctaReproject`、`TraceScreenProbesHDDA`、`OctaFilter`、`FilterScreenProbes`）切换为 **`DispatchIndirect`**，仅覆盖实际活跃行 `UniformRows + ceil(NumAdaptive / Width)`。
2. **独立 A/B 开关与零退化契约**：
   - 新增 `r.BrickGI.AdaptiveProbes 0|1`（默认 `0`）；关闭时零额外显存、零额外 Pass、零 Shader 分支开销（通过 `BRICKGI_ADAPTIVE_PROBES` 静态宏裁剪）。
3. **双端定量与视觉验收**：
   - 保持 `IntegrateScreenProbes` 1-tap `OctaStochastic` 极速路径（仅在 `CandGeoW < 0.05` 时按需查 tile 自适应列表，平坦墙面零缓冲读取）。
   - 彻底消除 `±45°` 浮雕墙 `16 px` 斑块与拍频暗带，方向对比度恢复并超越 `A0_ScalarBase`；降低 Z1 顶部天花板条带 `16 px` 边界跳变；保持 Z2 `0.5m` 薄墙零漏光与 8 帧时间稳定性。

### 非目标
- 不修改 UE 5.8.4 引擎源码。
- 不实现 Lumen 的 8-candidate Hammersley 多轮迭代放置（移动端 `2×2` 单轮 4 候选 + tile 内寄存器去重即可在 `< 0.015 ms` 内解决问题）。
- 不为自适应探针维护跨帧独立历史追踪索引（复用上一帧均匀探针重投影 + 像素级 `TemporalDenoise` 收敛）。

---

## 3. CVar 契约

| CVar | 默认值 | 说明 |
| :--- | :--- | :--- |
| `r.BrickGI.AdaptiveProbes` | `0` | `0` = 仅均匀探针网格（零额外显存/Pass）；`1` = 启用移动端自适应屏幕探针（`+25%` 图集行 + 3 个 1D Buffer 放置 Pass + 下游 `DispatchIndirect`）。可与 `r.BrickGI.Octa`、`r.BrickGI.OctaStochastic`、`r.BrickGI.HalfRes`、标量基线及 `r.BrickGI.L1SH` 自由正交组合。 |

---

## 4. 验收标准（Acceptance Criteria）

| ID | 指标 | 验收阈值 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | **ES3.1 + SM6 编译与运行稳定性** | 零着色器编译警告/错误、零 RDG Ensure、零 D3D12 报错、单 Pass `≤ 8` UAV | **通过**（双端 `ERR_COUNT: 0`，最大 6 UAVs） |
| **AC-2** | **亚探针 `±45°` 浮雕墙修复** | `A3_StochAdapt` 视觉彻底消除 `A2_StochNoAdapt` 的 `16 px` 斑块，且 `Relief_Final` `P90-P10` 恢复至 `≥ A0_ScalarBase` | **通过**（ES31 `34.18 → 44.96` vs Base `42.54`；SM6 `33.63 → 45.30` vs Base `42.26`） |
| **AC-3** | **窄天花板条带平滑度与平面一致性** | Z1 天花板 `16px-edge |dL|` 较 `A2_StochNoAdapt` 下降；Z1 平坦墙面 `A3 vs A2` `MAE < 1.0` | **通过**（ES31 `16px-edge |dL| -21.0%`、ratio `1.03x → 0.78x`；平面 `MAE = 0.401 / 0.512`） |
| **AC-4** | **性能与显存开销可控** | 3 个自适应放置 Pass 合计 `< 0.020 ms`；`A3` 全量显存增幅 `< 1.5 MB`；`A4_StochAdaptHalf` 显存低于 `A0_ScalarBase` | **通过**（3 Pass 仅 `0.009–0.014 ms`；`A3` 显存 `+1.053 MB`；`A4` 仅 `7.315 MB`，较 `A0` 省 `-36.6%`） |
| **AC-5** | **防漏光与时间稳定性** | Z2 `0.5m` 薄墙暗室均值无漏光回退；8 帧连续 `consec MAE < 0.50` | **通过**（Z2 `[3.28, 6.33, 9.48]`；8 帧 `consec MAE = 0.35–0.45` 单调收敛） |

# Spec 013: Pack 6 纯插件 P0 优化（8-Ray Folded-vMF MIS、FP16 高光合成与 Lazy Mirror、VisFace 异步页回收、7-uint 紧缩体素化与独立天空反射曝光）

- **状态**：`Implemented & Verified`（Mac `METAL_ES3_1` / `METAL_SM6` + iPhone 17 Pro Max 33 轮 Medium 锁频 + 31 张真机稳定性实拍全部 0 Ensure 验收通过）
- **目标引擎**：UE 5.9.0 / UE 5.8.4（纯插件零引擎源码修改）
- **前置基线**：Spec 012（Neural Probe + Micro-KPCN）& Spec 012.5（Hybrid Mirror Specular）

---

## 1. 目标与背景

Spec 012 + 012.5 已将移动端神经屏幕探针（16-Ray）与混合镜面反射推入 `0.481–1.051 ms` 区间，但深度 Profiling 与复杂场景 Sponza 实测暴露出 5 个高性价比纯插件突破口：

1. **P0-1 — 8-Ray 稳态化**：此前 `N8_I (0.426 ms)` 在真机上存在偶发单像素尖峰（`76.59/255`，时间 `σ = 0.524`），限制 8-Ray 进入量产档。引入 **无偏 Folded-Hemisphere vMF + CosineMixed 分层防御性 MIS** 与 **Pass 1 2×2 邻域 L1 方向共享**，在不增加显存与 Pass 的前提下将 8-Ray 尖峰压入 `< 25` 生产安全红线。
2. **P0-2 — 高光合成原生 FP16 + MirrorTrace 惰性 Model C 与半分辨率线性深度**：此前 `BRICKGI_SPECULAR_GI=1` 回退至 FP32 `float4` `BrickGICompositePS`，且 `TraceNeuralMirrorSpecCS` 在主循环内执行 16 次 `4×4` 矩阵乘法与无条件 Model C MLP 推理。通过原生 `bhalf4` 合成快路径、预计算 `StartUVH/DirUVH`、复用 Pass 4 半分辨率线性深度 `IndirectHistoryDepthOut` 与惰性 Model C 求值，将 Sponza Case 4 75% 锐利镜面总耗时压破 **`1.0 ms`**。
3. **P0-3 — VisFace 尾部未用页异步回收**：此前砖块按最坏复杂度静态预分配 `10–28` 页，导致复杂场景 Sponza 在 `586 / 4096` 砖即耗尽 `16384 / 16384` 页（`Pending Queue = 384` 砖缺失）。引入 4 槽 `FRHIGPUBufferReadback` 环形异步回读 `PageCursorBuf`（带 `AllocationGen + ResetGen` 双代际守卫），零 GPU 阻塞回收 60%–75% 空置尾页，以 **0 额外显存** 实现 Sponza `1,120 / 4,096` 砖 **100% 完整覆盖**。
4. **P0-4 — 紧缩 7-uint 硬件体素化累加器 + `TempBrickSolidMask` 空体素跳过**：将 `TempVoxelAccum` 从 `10 → 7 uint/face`（`-30%` 缓冲与清除带宽、非自发光片元原子 `-43%`），将 `BrickVoxelResolveCS` 改为逐体素 `[4,4,4]` 并输出 `64 B/brick` 的 64-bit `TempBrickSolidMask`，使 `Resolve` / `FixHoles` / `VisFaceCompact` 跳过 ~85%–90% 空体素读写。
5. **P0-5 — `r.BrickGI.SpecularSkyScale` 独立镜面天空曝光补偿**：支持美术在室内压暗 `ASkyLight`（如 Sponza `0.08`）时独立提亮镜面/高光分支天空反射，不冲淡室内漫反射 GI。

---

## 2. 新增 CVar 契约

| CVar | 类型 | 默认值 | 说明 |
| :--- | :---: | :---: | :--- |
| `r.BrickGI.NeuralGuidedSampling` | `int32` | `1` | P0-1：1=启用 Folded-vMF + CosineMixed 分层防御性 MIS + 2×2 邻域 L1 共享；0=旧版 CosineMixed 对照 |
| `r.BrickGI.ReclaimVisFacePages` | `int32` | `1` | P0-3：1=启用 4 槽异步 `FRHIGPUBufferReadback` 回收 VisFace 未用尾页；0=关闭对照 |
| `r.BrickGI.SpecularSkyScale` | `float` | `1.0` | P0-5：独立缩放 `TraceNeuralMirrorSpecCS` 与 `TraceBrickGISpecularCS` 天空反射倍率（不影响漫反射） |

---

## 3. 验收标准与实测达成情况

| AC | 指标目标 | 真机 / 双端实测结果 | 结论 |
| :--- | :--- | :--- | :---: |
| **AC-1** | `N8_I` 真机单像素尖峰 `< 25`、时间 `σ < 0.50`、零能量偏置 | iPhone 17 Pro Max 实测：**尖峰 `76.59 → 18.999` (`-75.2%`, 4.03×)**、**时间 `σ 0.524 → 0.443`**、Z1 萤火虫 `0.000%`、Z1 亮度 `193.22` | **PASS** |
| **AC-2** | Sponza Case 4 75% `C4_HybridMirror08_75` 跌破 `1.0 ms` 且 `Composite` 显著下降 | iPhone 17 Pro Max Medium 锁频：**`1.051 → 0.974 ms` (`-7.3%`)**；`C4_PureNeural_75` **`0.909 → 0.831 ms` (`-8.6%`)**；FP16 Composite `-0.014 ~ -0.019 ms` | **PASS** |
| **AC-3** | Sponza 活跃砖覆盖 100%（`Pending Queue = 0`）且页利用率提升 ≥ 3× | iPhone 真机实测：**`586 → 1,120 / 4,096` 砖**、**`Pending: 384 → 0`**、**页占用 `16,384 → ~4,034 / 16,384` (`-75.4%`, 单砖 3.60 页, 7.8× 效率)** | **PASS** |
| **AC-4** | `METAL_ES3_1` / `METAL_SM6` / `METAL_ES3_1_IOS` 全部 0 Ensure、0 Shader 错误 | 33 轮 iPhone Medium 锁频 + 31 张真机截图 + Mac 双端全套：**0 Ensure**，全量 Cook 后 `09b` 体素 100% 实心完整 | **PASS** |
| **AC-5** | `SpecularSkyScale` 独立生效且默认 `1.0` 零开销 | 已接入 `TraceNeuralMirrorSpecCS` 与 `TraceBrickGISpecularCS`，0 额外 Pass | **PASS** |

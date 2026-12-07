# Spec 002: VoxelRT 启发式 HDDA 遍历加速与 256 KB 叶子层位图优化实验

| 元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `002-voxelrt-hdda-optimization` |
| **状态** | `Implemented & Verified`（Round 3 最终方案已通过 ES3_1 + SM6 双端 A/B 验收） |
| **基准版本** | `v0.1.0-verified` (`4dd30a8`) · 承接 [001-mobile-brickgi](../001-mobile-brickgi/spec.md) |
| **参考项目** | [`dubiousconst282/VoxelRT`](https://github.com/dubiousconst282/VoxelRT)（`XBrickMap` / `Tree64` / `Iters/ray` / `Cycles/iter` 基准） |
| **创建日期** | `2026-12-07` |

---

## 1. 背景与实验目标

在 `v0.1.0-verified` 基线中，`MobileBrickGI` 在 `PCD3D_ES3_1` 上已实现 `< 0.4 ms`（RTX 5080, 1280×720）与亚 1-bit 级稳定性。但对照 `dubiousconst282/VoxelRT` 的非相干漫反射光线（Diffuse Bounce）实测分析，当前 HDDA 内核（`BrickGIHDDA.ush`）在移动端 GPU 上仍存在两处显著的 ALU 与纹理带宽瓶颈：

1. **内循环高开销 ALU (`Cycles/iter`)**：`AdvanceHDDACell` 每次步进都执行 `floor(P / CellSize) * CellSize`（含浮点除法）以及 3 组 `RayDir >= 0 ? CellSize : 0` 条件分支。
2. **叶子层高频 3D 纹理采样与 2 MB 显存占用**：`Level 0` 每步进 1 个 `0.5 m` 体素都要发一次 3D 纹理读 `BrickOpacityAtlasTex.Load(...)`（`512×512×8 PF_G8 = 2.000 MB`），在移动 GPU（Adreno/Mali）上对 L1 纹理缓存压力较大。

本实验通过编译期 Shader Permutation（`BRICKGI_VOXELRT_HDDA = 0 | 1`）与运行时 A/B 开关 `r.BrickGI.HDDAOpt`，在同一套测试场景与同一批视口下严格量化以下 3 项优化的真实收益：

- **Opt-1（整数位掩码去分支步进）**：利用所有跳空层级均为 2 的幂（`Shift = 5, 3, 2, 1, 0`），循环外预计算 `StepPos` 与 `bAxisActive`，循环内用 `(VoxelU >> Shift) << Shift` 替代 `floor(P / CellSize) * CellSize`，彻底消除浮点除法与方向条件分支。
- **Opt-2（256 KB 叶子层 64-bit `BrickVoxelBitMask` + 单平铺循环 5 级寄存器跳空）**：将每个 $8^3$ Brick 划分为 $8$ 个 $4\times4\times4$ 子块（每子块 64 个体素 = 1 个 `uint2` 64-bit 位图），总显存仅 **`512×128 R32_UINT = 256 KB`（比 `2.000 MB` `BrickOpacityAtlas` + `32 KB` `BrickBitMask` 净省 `1.781 MB` / `87.7%`）**。光线在单平铺循环内缓存 `(CachedSubWorld, CachedSubMask, CachedAtlasBias)` 于寄存器：先通过 3 指令位掩码 `(HalfMask & (0x00330033u << OctShift)) == 0u` 实现 **零纹理读 `2×2×2`（1m）子八叉树跳空**，再逐体素测试 `1u << HalfBit`，命中后才采样 `BrickMappingAtlas`。
- **Opt-3（`Iters/ray` 可视化与定量遥测 `DebugView 6`）**：在 `FBrickGIHit` 中统计真实遍历步数 `StepCount`，通过 `TraceScreenProbesHDDACS` 复用 `SharedIrradiance.w` 规约每探针 64 条漫反射光线的平均 `Iters/ray`，并新增 `r.BrickGI.DebugView 6` 输出迭代次数热力图与精确均值对比。

---

## 2. 验收与实验对比标准（A/B Controlled Protocol）

| 验收项 | 指标与通过标准 |
| :--- | :--- |
| **AC-1 视觉与物理等价性** | `HDDAOpt = 1` vs `HDDAOpt = 0` 在 Zone 1（Cornell）与 Zone 4（多柱廊）的纯间接光（`DebugView 1`）与最终画面（`DebugView 0`）差异 `MAE < 1.5 / 255`，Zone 2 薄墙零漏光保持不变 |
| **AC-2 显存净收益** | `BrickVoxelBitMask` 仅占 `0.250 MB`，在移除旧 `BrickOpacityAtlas`（`2.000 MB`）与 `BrickBitMask`（`0.031 MB`）后核心纹理池从 `28.094 MB` 降至 `26.312 MB`（净省 `1.781 MB` / 占据显存 `-87.7%`） |
| **AC-3 平均迭代步数（`Iters/ray`）** | 在 `DebugView 6` 下定量记录 Zone 1 与 Zone 4 漫反射光线的平均 `Iters/ray`（对比 Opt 0 与 Opt 1） |
| **AC-4 GPU 性能对比（`ProfileGPU`）** | 分别在**标准稳态负载**与**高光线压力负载**（`FullRate + 64 LightingBricks + 32 RadiosityRays`，放大光线追踪占比以消除桌面 GPU 计时器颗粒度噪声）下实测 `BrickDirectLighting`、`BrickRadiosity` 与 `TraceScreenProbesHDDA` 的逐 Pass 耗时与加速比 |
| **AC-5 全平台兼容性** | `PCD3D_ES3_1`（Mobile Deferred）与 `PCD3D_SM6`（Desktop Deferred）均零警告编译通过，零 typed UAV load |

---

## 3. 关联文档

- [详细架构与位图内存布局设计](./design.md)
- [A/B 对比实验报告与实测数据](./experiment_report.md)（已完成，含 3 轮演进与双端实测数据）
- [上级规格索引](../README.md)

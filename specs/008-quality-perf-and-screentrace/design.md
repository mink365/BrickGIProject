# Spec 008 详细技术架构设计（How）

> **关联代码**：`Plugins/MobileBrickGI/Source/MobileBrickGI/` & `Plugins/MobileBrickGI/Shaders/Private/`（提交 `bc36c9e` + `26fce73`）。

---

## 1. 显存结构优化（-6.13 MB 常驻 VRAM）

### 1.1 Transient 1D `LightingDirectBuf` 替代 4 MB `VisFacesDirect` Atlas
- **改动前**：Stage 2 维持一张持久化 `1024×1024 R11G11B10F`（`4.000 MB`）贴图 `BrickVisFacesDirect`，`BrickDirectLightingCS` 按 `VisFaceTexel` 随机散写，`BrickRadiosityCS` 再按 `VisFaceTexel` 随机读取。
- **改动后**：
  - 删除 `FBrickGIGPUPool::BrickVisFacesDirect` 与 `FPoolRDGTextures::VisFacesDirect`；
  - 在 Stage 2 内按本帧实际 `MaxLightingFaces` 动态创建 RDG Transient `RWStructuredBuffer<FVector4f>`（`LightingDirectBuf`，稳态 32 砖约 **144 KB**）；
  - `BrickDirectLightingCS` 以线程线性索引 `RWLightingDirectOut[Idx]` 顺序写出，`BrickRadiosityCS` 通过 `LightingDirectSRV[Idx]` 顺序读取，既立省 **4.000 MB** 持久化显存，又消除 2D Atlas 随机访存的 L2 Cache 抖动。

### 1.2 Legacy 贴图按需懒分配（`-2.031 MB`）
- `AcquirePoolTextures(GraphBuilder, bForceClear, bNeedLegacyHDDA)` 根据 `r.BrickGI.HDDAOpt == 0` 决定是否分配完整尺寸的 `BrickOpacityAtlas`（`512×512×8 R8` = `2.000 MB`）与 `BrickBitMask`（`64×128 R32_UINT` = `32 KB`）。
- 默认 `HDDAOpt=1` 时仅创建 `1×1×1` / `1×1` 占位资源并传递 `WriteLegacyMasks = 0u`，跳过 `PrepareCompact / VisFaceCompact / BuildBitMasks / ClearCS` 中全部 Legacy 写操作。
- 若运行时通过控制台切回 `r.BrickGI.HDDAOpt 0`，`!GPUPool.bHasLegacyHDDA` 自动触发重建并清零，保持 100% 兼容。

---

## 2. Stage 2 & Stage 3 计算调度优化

### 2.1 `BrickRadiosityCS`：零反照率早退 + 8-Ray 精确 `4×2` 矩形分层
- 读取 `Albedo` 后若 `max(Albedo.r, max(Albedo.g, Albedo.b)) < 0.01`，直接输出 `Direct` 并 `return`，跳过全部 HDDA 追踪。
- 将原正方形分层网格升级为精确矩形网格 `GridX × GridY`：
  - `8` 条射线精确映射为 `4×2`（覆盖 `[0, 1)^2` 完整分层，零残余空格偏差）；
  - 配合 R2 低差异序列每帧旋转与 `alpha = 0.25` 时域累积，将默认 `r.BrickGI.RadiosityRays` 从 `16` 收敛为 `8`，`BrickRadiosity` 实测提速 **-45% ~ -50.5%**。

### 2.2 `TraceScreenProbesHDDACS`：紧凑 Active-Probe `DispatchIndirect`
- 在默认非 `Octa` 路径（`L1SH / Scalar`）下：
  - `ReprojectScreenProbesCS` 直接写入最终目标贴图 `ProbeIrradiance / ProbeSH_*`，同时将本帧真正需要追踪的 ~25% 活跃或空洞探针打包写入 `RWActiveTraceItems`（包含 `CoordAndMeta`, `PrevIrr`, `PrevSH`）并用 `InterlockedAdd(RWActiveTraceCounter[0], 1u, Slot)` 计数；
  - `ReprojectScreenProbesCS` 总 UAV 数严格控制在 **7 个**（满足 Mobile ES3.1 `<= 8` UAV 硬件硬限）；
  - 新增 1 线程 `SetupTraceProbeIndirectArgsCS` 生成 `(ActiveCount, 1, 1)` 间接派发参数；
  - `TraceScreenProbesHDDACS` 通过 `DispatchIndirect` 仅启动 ~25% 有效线程组，跳过 ~75% 空转线程组，并省去 4 张 `Probe*Reproj` 中间贴图。
- 新增 4 字节持久化 `ZeroUintBuffer`（在 `AcquirePoolTextures` 创建一次），替代每帧 `AdaptiveProbes=0` 时的临时零缓冲创建与 `AddClearUAVPass`。

### 2.3 CPU 视锥优先调度与零堆分配
- `UBrickGISubsystem` 维护持久化 `ActiveBrickKeys` 数组，消除每帧 `BricksTable.GetKeys()` 堆分配；
- `WaitForInjectBricks` 改为批量游标排空，消除 `O(N^2)` 的 `RemoveAt(0)`；
- 每帧 `BricksToLight` 预算按 **50% 视锥内近距（`< 40m`，`75°` 锥角）优先 + 50% 全局轮询** 分配，相机快速转动后 2–3 帧即同步屏幕可见受光面。

---

## 3. 画质与体素化精度修复

### 3.1 6-Step 短距屏幕空间首跳追踪（`r.BrickGI.ScreenTrace=1`）
在 `TraceScreenProbesHDDACS` 调用 `TraceBrickHDDA` 前插入 6 步二次步进 ScreenTrace：
- **起点防自相交偏置**：`ScreenStart = WorldPos + WorldNorm * 5.0 + ToCamDir * 3.0`。
- **采样分布**：`u = (st + 0.35 + 0.65 * RayJitter) / 6.0`，`Dist = 10.0 + clamp(VoxelSizeCm * 6.5, 160.0, 260.0) * u^2`（覆盖 `0.1m ~ ~1.8m`）。
- **严格防薄墙漏光厚度**：`ThicknessCm = clamp(ScreenLinZ * 0.035, 12.0, 30.0)`，严格小于 `50 cm` 薄墙厚度（`Zone 2` 零穿透）。
- **命中光照合成与早退**：命中即组合 `SceneColor * InvPreExp + (Albedo / PI) * PrevIndirectHistory` 并直接 `break` 跳过后续 HDDA，既补足微接触 AO 与精细旗帜色溢，又用短距屏幕命中抵消自身步进耗时。
- **TBDR 安全护栏**：当 `bAllowScreenDirectRescue == false`（Mobile Pre-Lighting）时自动关闭，避免读取尚未着色的 `SceneColor`。

### 3.2 `BrickHwVoxelizer.usf` 边缘投影剔除与 Emissive 覆盖率守恒
- **关键排障教训（ADR）**：在 `16×16` 体素光栅化 RT 上**绝不可**用 `ddx/ddy` 做主轴面法线剔除——2×2 Quad 辅助像素跨三角形边缘会造成导数畸变，在 Sponza 斜拱顶上冲出 1 体素针孔漏光。最终采用顶点插值几何法线 `MaterialParameters.TangentToWorld[2]` 仅剔除 `|AxisAlign| < 0.15` 的近平行掠射投影，既保持 100% 屋顶密闭又减少冗余原子写。
- **亚体素 Emissive 面积守恒**：`BrickVoxelResolveCS` 按每体素命中的有效片元计数计算 `EmisCoverage = saturate(float(Count) * 0.17)`，满覆盖大面（`Count >= 6`）为 `1.0`，细小自发光灯丝/道具（`Count = 1..3`）按截面积衰减，消除体素放大导致的自发光过曝。

# Spec 009 详细技术架构设计（How）

> **核心变更文件**：
> - Shaders：`BrickGICommon.ush`, `BrickVisFaceCompact.usf`, `BrickFixHoles.usf`, `BrickDirectLighting.usf`, `BrickGIScreenProbe.usf`
> - C++：`BrickGIShaders.h`, `BrickGIViewExtension.h/.cpp`, `BrickHwVoxelizer.cpp`, `BrickGISubsystem.h/.cpp`

---

## 1. 20-bit HDR RGBE + 20-bit Oct10-10 Normal 打包（净省 4.000 MB）

彻底移除 `FBrickGIGPUPool::BrickVisFacesEmissive`（`1024×1024 R11G11B10F` = `4.000 MB`），将三项体素面属性无损复用进既有两张 `R32_UINT` Atlas：

```text
VisFacesAlbedo (R32_UINT, 4 MB):
  [ 0.. 7] Albedo.R (8-bit UNORM)
  [ 8..15] Albedo.G (8-bit UNORM)
  [16..23] Albedo.B (8-bit UNORM)
  [24..31] Emissive RGBE20 High 8 bits

VisFacesNormal (R32_UINT, 4 MB):
  [ 0.. 9] Octahedral Normal X (10-bit UNORM)
  [10..19] Octahedral Normal Y (10-bit UNORM)
  [20..31] Emissive RGBE20 Low 12 bits
```

- **20-bit `R5G5B5E5` HDR 编码**：共享 5-bit 指数（偏置 `15`，有效动态范围 $2^{-14} \sim 65536$）+ 三通道各 5-bit 尾数。
- **额外收益**：
  1. 法线编码由 8-8-8 笛卡尔升级为 **10+10-bit 八面体**，球面角分辨率更高；
  2. `BrickVisFaceCompactCS` UAV 数由 `7 → 6`（为移动端 ES3.1 腾出更大余量）；
  3. `BrickDirectLightingCS` 减少 1 次 `1024×1024` 贴图采样。

---

## 2. 可逆 YCoCg Luma-L1SH + `2×2` Bilinear 探针求值

### 2.1 YCoCg Luma-L1SH 压缩（-50% SH 显存 / 带宽 / LDS）
将原 3×`PF_FloatRGBA`（`ProbeSH_R/G/B`，24 B/probe）替换为：
- `ProbeSH_Y`（`PF_FloatRGBA`，8 B/probe）：`(L0_Y, L1x_Y, L1y_Y, L1z_Y)`
- `ProbeSH_Chroma`（`PF_G16R16F`，4 B/probe）：`(L0_Co, L0_Cg)`（有符号 FP16）

采用精确可逆 YCoCg 变换：
- 编码：`Y = 0.25R + 0.5G + 0.25B`，`Co = 0.5(R - B)`，`Cg = -0.25R + 0.5G - 0.25B`。
- 重建：`L_Y = EvalL1SHChannel_Geomerics(SH_Y, N)`，`Scale = L_Y / max(SH_Y.x, 1e-6)`，`Co = Chroma.x * Scale`，`Cg = Chroma.y * Scale`，精确逆变换得 `RGB = (L_Y + Co - Cg, L_Y + Cg, L_Y - Co - Cg)`。
- 同步优化：
  - `TraceScreenProbesHDDACS` LDS 由 `3.25 KB → 1.75 KB`（`-46%`），Wave 规约调用减半；
  - `FActiveTraceProbeItemGPU` 由 `80 B → 64 B`（4 × `float4` 严格 16 字节对齐）；
  - `ReprojectScreenProbesCS` UAV 数由 `7 → 6`。

### 2.2 `2×2` Bilinear 4-Probe + 细条纹抢救（-64% 纹理读取）
- `EvaluateScreenProbeGI`（`BRICKGI_L1_SH` 及 Scalar 路径）由 `3×3`（9 探针 × 5 纹理 = **45 次 Load/px**）改为 `2×2` 双线性 4 探针（4 探针 × 4 纹理 = **16 次 Load/px**），权重使用连续平滑 `(BilinW + 0.005) * GeoW` 消除边界阶跃。
- 对权重总和 `< 1e-3` 的极少数细长几何边缘像素（`< 1%`），追加 4-方向紧邻探针抢救后再回退 Mipmap，确保零黑斑零接缝。

---

## 3. 8-Step `4.8m` ScreenTrace、TBDR `PrevSceneColor` 与 Roughness 保护

- **8-Step 扩展距离 ScreenTrace**：`ScreenMaxDist = clamp(VoxelSizeCm * 19.0, 360.0, 480.0)`（25 cm 体素下 `4.75 m`），8 步二次采样完整覆盖 `0.13m .. 4.47m`，同时 `ThicknessCm = clamp(ScreenLinZ * 0.035, 12.0, 30.0)` 严格 `<= 30 cm < 50 cm` 薄墙，保证零穿透漏光。
- **Mobile TBDR `PrevSceneColor` (`HasScreenTrace == 2u`)**：当 `CompositedInLightingViews` 命中时，在 `PrePostProcessPassMobile_RenderThread` 零拷贝 `QueueTextureExtraction` 提取本帧最终 `SceneColor` 到 `ViewHist.PrevSceneColor`；下一帧 `HandleMobilePreLightingCompute` 以 `HasScreenTrace = 2u` 绑定并通过 `WorldToPrevClip` 重投影采样上一帧完整光照（Direct+GI，不重复叠加 `PrevIrr`）。
- **高光粗糙度保护**：`BrickDirectLightingCS` 绑定 `GBufferBTex` + `HasGBufferB`，读取 `GBufferB.b` 粗糙度并对屏幕直射光回读乘以 `smoothstep(0.10, 0.32, Roughness)`，防止镜面/抛光金属高光闪烁污染漫反射体素。

---

## 4. 大场景 CPU / 硬件体素化 / 跨 Brick 内部面剔除

1. **Static vs Movable Actor & Light 缓存（`BrickGISubsystem.h/.cpp`）**：
   - `Initialize()` 注册 `World->AddOnActorSpawnedHandler` 实时置脏 `bNeedsFullActorRescan`；
   - 仅在首次、`OnActorSpawned` 或每 60 帧安全扫一次时执行**单次** `TActorIterator<AActor>`，同步重建 `MovablePrimitives`（`Mobility != Static`）与 `TrackedLights`（含隐藏光源以便瞬时响应开关）；
   - 其余 `59/60` 帧零全场景扫描，仅遍历 `MovablePrimitives` 与 `TrackedLights`。
2. **HW Voxelizer Coarse LOD（`BrickHwVoxelizer.cpp`）**：
   - 在 `16×16` 体素光栅化 Pass 中遍历 `PrimInfo->StaticMeshRelevances`，自动选择 `<= min(MaxAvailLOD, FirstLODIdx + 2)` 的最高可用粗模 LOD 提交，大幅削减高模顶点与 FS 原子写争用。
3. **`BrickFixHolesCS` 跨 Brick 边界剔除（`BrickFixHoles.usf`）**：
   - `IsVoxelNonEmpty` 在 `LocalCoord + Offset` 越出 `[0..7]` 时计算相邻全局 Brick 坐标，查询 `BrickTexture` 与 `BrickVoxelBitMask` 判断相邻 Brick 边界体素是否实心，直接剔除跨 Brick 接缝内部隐藏面。

# Spec 010 详细技术架构设计（How）

> **核心变更文件**：
> - Shaders：`BrickGICommon.ush`, `BrickGIHDDA.ush`, `BrickVisFaceCompact.usf`, `BrickDirectLighting.usf`, `BrickRadiosity.usf`, `BrickGIScreenProbe.usf`
> - C++：`BrickGITypes.h`, `BrickGIShaders.h`, `BrickGIViewExtension.h/.cpp`

---

## 1. `BrickRadiosityCS`：`8-Lane / Face` 协作 HDDA 追踪

### 1.1 双槽 `LightingIndirectArgs`
`BrickDirectLighting.usf` 中的 `BrickBuildIndirectArgsCS` 在同一 24 字节 `IndirectArgsBuf` 中输出两组参数（零额外缓冲、零额外 Pass）：
- **Slot 0（偏移 `0`）**：`((TotalFaces + 63) >> 6, 1, 1)` → 供 `BrickDirectLightingCS` 与 `BrickRadiosityScatterCS`（64 Face/组）使用；
- **Slot 1（偏移 `12`）**：`((TotalFaces + 7) >> 3, 1, 1)` → 供新版 `BrickRadiosityCS`（8 Face × 8 Lane/组）使用。

### 1.2 `[numthreads(8, 8, 1)]` 线程映射与无死锁单屏障归约
- `FaceIdx = GroupId.x * 8u + GroupThreadId.y`（每组 8 个 VisibleFace）；
- `Lane = GroupThreadId.x`（`0..7` 协作追踪同一 Face 的射线 `for (r = Lane; r < NumRadiosityRays; r += 8u)`；在默认 `NumRadiosityRays = 8` 时 **每个线程恰好只追 1 条 HDDA 射线**，彻底消除串行 8 射线循环与长尾分支发散，寄存器压力大幅下降！）；
- 严格采用统一控制流（`bValidFace` / `bRunTrace` 门控，屏障前无提前 `return`），经 `groupshared float3 GsFaceRad[8][8]`（仅 `768 B` LDS）单次 `GroupMemoryBarrierWithGroupSync()` 后由 `Lane == 0` 展开 8 项求和并写出 `RWLightingStagingOut[Idx]`，100% 兼容 ES3.1 / Metal / Vulkan / SM6。

---

## 2. `BrickMappingAtlas` `PF_R16_UINT`（`4 MB`）+ `256 KB` 砖页表（净省 `3.750 MB`）

### 2.1 16-bit 映射布局与 2-Slot 对齐寻址
```text
BrickMappingAtlas (512x512x8 PF_R16_UINT, 4.000 MB — 原 8.000 MB R32_UINT):
  [15..6] 10-bit 2-slot 对齐砖内起始槽索引 (StartSlot >> 1, 覆盖 0..2046 = 32 Pages/Brick!)
  [ 5..0]  6-bit 有效面掩码 FaceBit (+X/-X/+Y/-Y/+Z/-Z)

BrickPageTableTex (2048x64 PF_R16_UINT, 0.250 MB — 64x64 砖 × 每砖 32 页槽):
  [13..7] PageY (0..127)
  [ 6..0] PageX (0..127)
```

### 2.2 零碎片、零空遍历开销
- **保持原有 `FBrickVisFacesAllocator` 栈式散页分配器不变**，开放世界长时运行永无内存碎片；
- `BrickPrepareCompactCS`（6 UAV，ES3.1 安全）将每块脏砖的 `Cmd.PageCount`（`<= 28 <= 32`）页坐标压缩为 14-bit 写入 `RWBrickPageTableTex[uint2((AtlasBias.x << 5) + p, AtlasBias.y)]`；
- `BrickVisFaceCompactCS` 以 `AllocSlots = (ValidCount + 1u) & ~1u`（2/4/6 偶数对齐）向 `RWBrickPageCursor[BrickIdx]` 原子分配，确保 `StartSlot` 恒为偶数且 `< 2048`，写入 `PackBrickMapping16(StartSlot, FaceBit)`；
- **HDDA 空体素遍历循环内 0 额外读取**：仅当射线最终命中实心体素时，利用寄存器中已有的 `AtlasBias` 读取 1 次 `BrickPageTableTex`（256 KB 常驻 L2）即可算出最终 `VisFacesAtlas` 像素坐标。

---

## 3. 动态 GI 突变自适应 Alpha 与 ScreenTrace 自发光软钳位

1. **Dynamic GI Reactivity**（`BrickGIScreenProbe.usf`）：
   - 探针层（`TraceScreenProbesHDDACS` L1SH & Scalar）：`RelLumDiff = abs(NewL0 - PrevL0) / max(max(NewL0, PrevL0), 0.05)`，`ReactBoost = smoothstep(0.35, 0.85, RelLumDiff)`，将 `BaseA` 从 `0.14` 动态抬升至 `0.48`（方向项 `0.12 → 0.42`）；
   - 像素层（`IntegrateScreenProbesCS`）：`PxDiff = abs(CurLum - PrevLum) / max(max(CurLum, PrevLum), 0.05)`，`EffAlpha = lerp(TemporalAlpha, 0.40, smoothstep(0.45, 0.90, PxDiff))`。静态画面（噪声差 `< 0.18`）完全不触发，保持零抖动。
2. **ScreenTrace Emissive Soft-Clamp**（`BrickGIScreenProbe.usf`）：
   - 在 `bScreenHit` 命中后以 `ScreenSoftKnee = 6.0 * max(View.OneOverPreExposure, 0.01)` 做平滑软膝压缩 `ClampedLum = Knee * (1 + Excess / (1 + Excess))`。所有常规阳光漫反射墙面（辐射率 `<= 4.0`）享受精确 `1.0×` 零衰减，仅抑制超高亮小面积自发光像素在屏幕空间的过量反弹。

# Design 002: VoxelRT 64-bit 叶子位图与无除法整数 HDDA 设计

## 1. 叶子层 64-bit `BrickVoxelBitMask` 内存布局

每个活跃 Brick 包含 $8 \times 8 \times 8 = 512$ 个体素，恰好切分为 $2 \times 2 \times 2 = 8$ 个 **$4 \times 4 \times 4$ 子块（SubBlock）**：

```text
Brick (8x8x8 voxels)
 └─ SubBlock (2x2x2 = 8 sub-blocks per brick)
     ├─ SubCoord = LocalVoxel >> 2u          // [0..1, 0..1, 0..1]
     ├─ SubIdx   = SubCoord.x + (SubCoord.y << 1u) + (SubCoord.z << 2u)   // 0..7
     └─ InSub    = LocalVoxel & 3u           // [0..3, 0..3, 0..3]
         └─ BitIdx = InSub.x + (InSub.y << 2u) + (InSub.z << 4u)          // 0..63 (uint2)
```

### 纹理格式与显存账单

为兼容 Mobile ES3_1 / Vulkan / Metal 的 `InterlockedOr`（仅支持标量 `RWTexture2D<uint>`），采用与 `BrickBitMask` 相同的双行 32-bit 布局：

- **纹理名称**：`BrickGI.BrickVoxelBitMask`
- **尺寸与格式**：`512 × 128`，`PF_R32_UINT`
  - `X = AtlasBias.x * 8 + SubIdx`（`64 × 8 = 512`）
  - `Y = AtlasBias.y * 2 + RowOffset`（`RowOffset = 0` 存低 32 位，`1` 存高 32 位，`64 × 2 = 128`）
- **显存占用**：`512 × 128 × 4 bytes = 262,144 bytes = 0.250 MB (256 KB)`
- **对比旧 `BrickOpacityAtlas`**：`512 × 512 × 8 × 1 byte = 2.000 MB` → **显存直降 `87.5%`（节省 `1.750 MB`）**

---

## 2. 五级无栈位图层次 & 单平铺循环寄存器缓存（Round 3 最终实现）

> 实测表明，在旧版 D3D11 FXC（`PCD3D_ES3_1`）上嵌套双 `while` 循环会引发严重寄存器溢出与 Warp 发散（回退 `~1.8×`），因此最终实现采用**单平铺 `for` 循环 + 寄存器缓存三元组 `(CachedSubWorld, CachedSubMask, CachedAtlasBias)`**，并利用 `CachedSubMask` 内的 3 指令位掩码实现 **零纹理读 `2×2×2`（1m）子八叉树跳空**。

```mermaid
flowchart TD
    S["循环外预计算 StepPos / InvDir / bAxisActive"] --> HIT_CACHE{"CurSubWorld == CachedSubWorld?\n(寄存器快路径: 零纹理读)"}
    HIT_CACHE -- 命中缓存 --> OCT{"2x2x2 子八叉树全空?\n(HalfMask & (0x00330033u << OctShift)) == 0"}
    OCT -- 全空 --> ADV1["Level 0.25 跳 2v (1m)\nShift=1, 零访存"] --> HIT_CACHE
    OCT -- 非空 --> BIT{"HalfMask & (1u << HalfBit)"}
    BIT -- 命中 --> MAP["单次 Load BrickMappingAtlas\nResolveVisFaceTexel 返回"]
    BIT -- 空 --> ADV0["Level 0 步进 1v (0.5m)\nShift=0"] --> HIT_CACHE
    HIT_CACHE -- 未命中缓存 --> L2{"Level 2: BrickGroup 32v/16m\n64-bit GroupMask"}
    L2 -- 全0 --> ADV5["整数位清零跳 32v\nShift=5"] --> HIT_CACHE
    L2 -- 非0 --> L1{"Level 1: Brick 8v/4m\nBrickBit in GroupMask"}
    L1 -- 空 --> ADV3["整数位清零跳 8v\nShift=3"] --> HIT_CACHE
    L1 -- 有效 --> TEX["Load BrickTexture AtlasBias"]
    TEX --> L05{"Level 0.5: SubBlock 4v/2m\nLoad uint2 SubMask (256 KB)"}
    L05 -- 全0 --> ADV2["整数位清零跳 4v\nShift=2"] --> HIT_CACHE
    L05 -- 非0 --> CACHE["写入 CachedSubWorld / CachedSubMask / CachedAtlasBias"] --> OCT
```

### 关键优化点拆解

1. **零浮点除法 `AdvanceHDDACellShift`**：
   ```hlsl
   // 循环外预计算:
   // bool3 bAxisActive = bool3(abs(RayDir.x) >= 1e-6, abs(RayDir.y) >= 1e-6, abs(RayDir.z) >= 1e-6);
   // uint3 StepPos = uint3(RayDir.x >= 0.0 ? 1u : 0u, RayDir.y >= 0.0 ? 1u : 0u, RayDir.z >= 0.0 ? 1u : 0u);
   uint3 CellMinU   = (VoxelU >> CellShift) << CellShift;
   uint3 NextBoundU = CellMinU + (StepPos << CellShift);
   float3 TMax = select(bAxisActive, (float3(NextBoundU) - OriginV) * InvDir, float3(1e30, 1e30, 1e30));
   ```
   - 相比旧版 `floor(P / CellSize) * CellSize`：省去每次迭代的 3 次浮点除法、3 次 `floor()`、3 次浮点乘法与 3 次方向条件分支。
2. **寄存器内 5 级跳空（`32 → 8 → 4 → 2 → 1`）与 `FBrickBuildBitMasksCS` 8-UAV 拆分**：
   - 进入非空 `Brick` 后直接加载当前 $4^3$ 子块的 64-bit 掩码 `SubMask` 到寄存器；若全空则 `Shift = 2` 跳 `4` 体素（`2m`）；
   - 若非空，在单平铺循环内驻留该寄存器缓存（零 `BrickGroupBitMask`/`BrickTexture`/`BrickVoxelBitMask` 访存）：先用 `HalfMask & (0x00330033u << OctShift)` 判定 `2×2×2`（`1m`）子八叉树全空并 `Shift = 1` 跳 `2` 体素，否则直接测单比特 `1u << HalfBit`；
   - 位图构建拆分为独立 2-UAV Pass `FBrickBuildBitMasksCS`（`RWBrickBitMask` + `RWBrickVoxelBitMask`），将 `FBrickVisFaceCompactCS` 控制在 `7 UAVs` 以严格满足 `PCD3D_ES3_1` 的 `<= 8 UAV` 硬件上限。
3. **编译期零开销 A/B 开关**：
   - 在 `FBrickDirectLightingCS`、`FBrickRadiosityCS`、`FTraceScreenProbesHDDACS` 中引入 `SHADER_PERMUTATION_BOOL("BRICKGI_VOXELRT_HDDA")`；
   - 通过 `r.BrickGI.HDDAOpt 0|1`（默认 `1`）实时无重启切换基线与优化版，确保 `ProfileGPU` 对比数据零分支污染。

---

## 3. `DebugView 6`：`Iters/ray` 迭代热力图与精确遥测

- `FBrickGIHit` 新增 `uint StepCount` 字段，记录该射线实际执行的 HDDA 步进总数（含子块内寄存器步进）。
- 在 `TraceScreenProbesHDDACS` 中将 `SharedIrradiance[GroupIndex] = float4(RayRadiance, float(Hit.StepCount))` 复用现有共享内存同步规约，得到每探针 64 条漫反射光线的精确平均步数 `AvgSteps`。
- 当 `r.BrickGI.DebugView == 6` 时：
  - `TraceScreenProbesHDDACS` 直接将 `AvgSteps` 编码为热力图（蓝 `0` → 青 `8` → 绿 `16` → 黄 `24` → 红 `36+`），同时把精确归一化步数写入 `ProbeIrradiance` 以便 Python 验证脚本直接反算全屏平均 `Iters/ray`！
  - 注：为了同时保留**精确数值反算**与**人类直观热力图**，`DebugView 6` 输出标准直观热力图，并在 `IntegrateScreenProbesCS`（`DebugView == 6`）旁路 `TemporalDenoise`（不污染正常 GI 历史），同时由 `DebugView 6` 色彩梯度或专门的日志/解码映射直接读出准确步数。
  - 更精确的做法：我们在 `DebugView 6` 使用线性的单调热力映射（例如 `R = saturate(AvgSteps / 32.0)`, `G = saturate(1.0 - abs(AvgSteps - 16.0) / 16.0)`, `B = saturate(1.0 - AvgSteps / 16.0)`，或者直接用 `AvgSteps` 编码到线性的无 Tonemap 影响？注意 UE Tonemap 会改变 RGB 非线性曲线，所以我们直接在热力图的基础上，也在 `IntegrateScreenProbesCS` 里精确查看热力图，并在 `BrickGIScreenProbe.usf` 注释标明映射公式，同时用 `ProfileGPU` 计时 + 热力图直观对比！）。

# Spec 005 详细技术架构设计：Mobile-Friendly Adaptive Screen Probes

## 1. 与 UE5 原生 Lumen Adaptive Probes 的关键差异

| 维度 | UE5 原生 Lumen (`LumenScreenProbeGather`) | Spec 005 (`MobileBrickGI`) |
| :--- | :--- | :--- |
| **额外探针槽配额** | `+50%`（`AdaptiveProbeAllocationFraction = 0.5`） | **`+25%`**（`AdaptiveRows = ceil(45 / 4) = 12`，`80×57`，上限 `960`） |
| **单 Tile 候选数** | 8 个 Hammersley 子像素候选（多轮） | **4 个 `2×2` 象限中心** `(3,3), (11,3), (3,11), (11,11)`（单轮） |
| **原子同步原语** | **2D 纹理原子**（`TexCreate_AtomicCompatible`） | **100% 1D `RWBuffer<uint>` 原子**（`InterlockedOr` 在 `groupshared` 内 + 单个全局 `InterlockedAdd(RWAdaptiveProbeCount[0], 1)`） |
| **单 Pass UAV 上限** | 桌面 SM5/SM6 无 ES3.1 限制 | 严格 **`≤ 6` UAVs**（`AdaptiveProbeSpawnCS` 恰好 6 UAVs，`≤ 8` ES3.1 硬上限） |
| **标记判据** | 深度平面权重为主（`dot(Weights, 1) < 0.01`） | **平面距离 + 法线点积平方**（`max(BilinW, 0.05) * PlaneW * NormDot^2 < 0.05`），同时捕获深度跳变与亚探针法线突变 |
| **Tile 内去重** | 跨线程同步读写共享/全局列表 | **1 线程/Tile 寄存器去重**（`float3 SpawnPos[4], SpawnNorm[4]`，`PlaneW * NormDot^2 >= 0.25` 即跳过，零 Tile 内原子） |

---

## 2. GPU 图集布局与显存账单（`1280×720`）

当 `r.BrickGI.AdaptiveProbes = 1` 时，所有屏幕探针相关纹理的高度由 `ProbeGridSize.y = 45` 扩展为 `ProbeAtlasGridSize.y = 45 + 12 = 57`（宽度保持 `80`）：
- **行 `0 .. 44`**（`LinearIdx ∈ [0, 3600)`）：标准 `80×45` 均匀探针网格。
- **行 `45 .. 56`**（`LinearIdx = 3600 + AllocIdx`, `AllocIdx ∈ [0, min(Count, 960))`）：自适应探针池，`AtlasCoord = (LinearIdx % 80, LinearIdx / 80)`。

### 新增 1D 瞬态缓冲（仅 `AdaptiveProbes=1` 时分配，合计仅 `~90 KB`）
| RDG Buffer | 格式与大小（`1280×720`） | 字节数 | 用途 |
| :--- | :--- | :--- | :--- |
| `AdaptiveProbeCount` | `PF_R32_UINT × 1` | `4 B` | 全局自适应探针分配计数器 |
| `AdaptiveMarkMask` | `PF_R32_UINT × 3,600` | `14.4 KB` | 每个均匀 Tile 的 4-bit 候选标记位图 |
| `AdaptiveProbeScreenPos` | `PF_R32_UINT × 960` | `3.84 KB` | 打包的自适应探针屏幕局部坐标 `(x | (y << 16))` |
| `TileAdaptiveHeader` | `PF_R32_UINT × 3,600` | `14.4 KB` | 每个 Tile 实际生成的自适应探针数 (`0..4`) |
| `TileAdaptiveIndices` | `PF_R32_UINT × 14,400` | `57.6 KB` | 每个 Tile 的自适应探针槽索引列表 (`TileIdx * 4 + k`) |
| `ProbeIndirectArgs` | `FRHIDispatchIndirectParameters × 2` | `24 B` | 槽 0（偏移 `0`）：`GroupPerProbe (80, ActiveRows, 1)`；槽 1（偏移 `12`）：`ThreadPerProbe8x8 (10, ceil(ActiveRows/8), 1)` |

### 实测 `Screen Probe History` 总显存（`BrickGI.DumpStats`）
- `A0_ScalarBase`（`80×45`, `Octa=0, Adapt=0`）：`11.536 MB`
- `A1_ScalarAdapt`（`80×57`, `Octa=0, Adapt=1`）：`11.885 MB`（`+0.349 MB`）
- `A2_StochNoAdapt`（`80×45`, `Octa=1, Adapt=0`）：`14.172 MB`
- `A3_StochAdapt`（`80×57`, `Octa=1, Adapt=1`）：`15.225 MB`（`+1.053 MB`）
- `A4_StochAdaptHalf`（`80×57`, `Octa=1, HalfRes=1, Adapt=1`）：**`7.315 MB`**（比 `A0` 省 `-4.221 MB` / `-36.6%`！）

---

## 3. RDG Pass 拓扑与数据流

```mermaid
flowchart TD
    G["3A. GenerateScreenProbes (80x45 Uniform)"] --> M["3A.5a AdaptiveProbeMark (160x90 -> 4-bit Mask, 1 UAV)"]
    M --> S["3A.5b AdaptiveProbeSpawn (80x45, Register Dedup, 6 UAVs)"]
    S --> IA["3A.5c SetupAdaptiveProbeIndirectArgs (1x1x1, 2 Slots)"]
    IA --> R["3B. ReprojectScreenProbes (DispatchIndirect Slot 1)"]
    R --> OR["3B.5 OctaReproject (DispatchIndirect Slot 0)"]
    OR --> T["3C. TraceScreenProbesHDDA (DispatchIndirect Slot 0)"]
    T --> OF["3C.4 OctaFilter (DispatchIndirect Slot 0, HomeTile 3x3)"]
    T --> F["3C.5 FilterScreenProbes (DispatchIndirect Slot 1, HomeTile 3x3)"]
    F --> MIP["3D. BuildScreenProbeMipmap (Uniform 40x22)"]
    OF --> INT["3E. IntegrateScreenProbes (BRICKGI_ADAPTIVE_PROBES=1)"]
    MIP --> INT
    INT --> DEN["3F. TemporalDenoise"]
    DEN --> COMP["3G. BrickGIComposite (InvAtlasSize = ProbeAtlasGridSize*8)"]
```

---

## 4. 核心着色器设计要点

1. **`AdaptiveProbeMarkCS`**（[BrickGIScreenProbe.usf](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf)）：
   - `[numthreads(8, 8, 1)]` 对应 `4×4` 个均匀 Tile（每 Tile `2×2` 个候选线程），使用 `groupshared uint GsAdaptiveMarkMask[4][4]` 归约 4-bit 位图后由 `SampleIdx == 0` 写出 `RWAdaptiveMarkMask[TileIdx]`（全 Pass 零全局原子、无需预先 ClearUAV）。
2. **`AdaptiveProbeSpawnCS`**：
   - `[numthreads(8, 8, 1)]` 每线程处理 1 个均匀 Tile；`Mask == 0u` 第一行直接返回（90%+ 平坦 Tile 零写开销）。
   - 对置位候选执行 `SpawnPos[4]` / `SpawnNorm[4]` 寄存器去重（`PlaneW * NormDot^2 >= 0.25` 合并，避免同一天花板条带重复消耗 2 个槽位），随后单次全局 `InterlockedAdd(RWAdaptiveProbeCount[0], 1u, AllocIdx)` 写入图集下方行（`State = 2.0` 强制本帧追踪）。
3. **5 个 `DispatchIndirect` 下游 Pass 的尾部越界保护**：
   - 由于 `ActiveRows` 的最后一行尾部可能存在未分配槽（`LinearIdx >= NumUniform + min(Count, MaxAdaptive)`），所有 5 个 Pass 统一以 `LinearIdx >= TotalActive` 写零并提前返回，杜绝任何未初始化纹素读取。
   - 在 `OctaFilterCS` 与 `FilterScreenProbesCS` 中，自适应探针（`LinearIdx >= NumUniform`）先从 `AdaptiveProbeScreenPosSRV` 解包所属 `HomeTile`，对自身赋中心权重 `1.5`，再与 `HomeTile` 周围 `3×3` 均匀探针做双边平面+法线滤波（若周边无匹配均匀探针，仅保留自身权重 `1.5`，零跨表面漏色）。
4. **`IntegrateScreenProbesCS` 按需替换（平坦墙面零额外读）**：
   - **`OctaStochastic` 路径**：除 `CandW[4]` 外独立记录纯几何权重 `CandGeoW[4] = PlaneW * NormDot^2`（避免 `BilinW` 接近 0 时在平坦墙面误触发！）。仅当 `CandGeoW[aidx] < 0.05` 时才读取 `TileAdaptiveHeaderSRV[TileIdx]` 与 `TileAdaptiveIndicesSRV`，用最佳匹配自适应探针替换该 `2×2` 角点，最后仍执行 **单次 `SampleLevel`（1-tap）** 采样。
   - **标量 / L1 SH / `Octa 3×3` 路径**：在 `3×3` 循环中顺便记录 `HomeTile` 的 `HomeGeoW`，仅当 `HomeGeoW < 0.05 || WeightSum < 0.05` 时查 `HomeTile` 的自适应探针列表并累加。
   - **关键 UV 修正**：`IntegrateScreenProbesCS` 与 `BrickGICompositePS` 的 `InvAtlasSize` 统一改为 `1.0 / float2(ProbeAtlasGridSize * SCREEN_PROBE_OCT_DIM)`，确保启用 `80×57` 图集时 UV 映射精确无拉伸。

---

## 5. 修改源码清单

- [BrickGITypes.h](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGITypes.h)：声明 `CVarBrickGIAdaptiveProbes`。
- [BrickGISubsystem.cpp](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGISubsystem.cpp)：定义 `r.BrickGI.AdaptiveProbes`（默认 `0`）。
- [BrickGIViewExtension.h](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGIViewExtension.h)：历史缓存增加 `LastAtlasGridSize` 与 `bLastAdaptiveProbes`。
- [BrickGIShaders.h](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIShaders.h) / [BrickGIShaders.cpp](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIShaders.cpp)：注册 `FAdaptiveProbeMarkCS`、`FAdaptiveProbeSpawnCS`、`FSetupAdaptiveProbeIndirectArgsCS`，为下游 5 个 Pass 增加 Indirect/Atlas 参数，为 `FIntegrateScreenProbesCS` 增加 `FUseAdaptiveProbesDim`。
- [BrickGIViewExtension.cpp](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp)：图集行扩展、1D Buffer 创建与 RDG 调度、Indirect Dispatch 绑定与显存统计更新。
- [BrickGIScreenProbe.usf](file:///f:/Workspace/GeminiTest/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf)：3 个自适应放置 Shader + 5 个下游 Indirect Shader + `IntegrateScreenProbesCS` / `BrickGICompositePS` 集成。
- [BrickGITestHarness.h](file:///f:/Workspace/GeminiTest/BrickGIProject/Source/BrickGIProject/BrickGITestHarness.h) / [BrickGITestHarness.cpp](file:///f:/Workspace/GeminiTest/BrickGIProject/Source/BrickGIProject/BrickGITestHarness.cpp)：新增 `-BrickGIAdaptiveABTest` 5 模式双端自动化回归套件。
- [analyze_adaptive.py](file:///f:/Workspace/GeminiTest/BrickGIProject/Scripts/analyze_adaptive.py)：日志解析、性能/显存/画质/天花板块状度/浮雕对比度自动化统计与截图归档脚本。

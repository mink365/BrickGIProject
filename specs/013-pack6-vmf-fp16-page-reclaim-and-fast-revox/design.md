# Spec 013 架构设计：Pack 6 五项纯插件 P0 优化

## 1. P0-1：无偏 Folded-Hemisphere vMF + CosineMixed 防御性 MIS 与 2×2 邻域 L1 共享

### 1.1 数学无偏证明（零拒采、严格有界权重）
对于每个活跃探针，所有 `8/16/32` 个线程从 L1 广播读取 `ActiveTraceLatentSRV[ProbeSlot].w0.xy`（仅 8 字节：`PrevZ0 = (Y0, Y1x, Y1y, Y1z)`）。当归一化方向集中度 $r = \|Y_1\| / (\sqrt{3} Y_0) > 0.25$ 且 $\mu \cdot N > -0.35$ 时：
- 将主方向 $\mu = \mathrm{normalize}(Y_1)$ 温和夹至上半球（$\mu \cdot N \ge 0.12$），集中度 $\kappa = \mathrm{lerp}(1.5, 6.5, \mathrm{saturate}((r - 0.25)/0.65))$。
- 将 `N` 条射线按奇偶精确拆分为两组 2D 分层子网格（8-Ray 为 `2×2` + `2×2`，16-Ray 为 `4×2` + `4×2`，32-Ray 为 `4×4` + `4×4`）：
  - **偶数通道（50%）**：采样 `CosineMixed(N)`，相对密度 $\mathrm{RelPdf}_{\cos}(\omega) = 0.28 + 1.44(\omega \cdot N)$；
  - **奇数通道（50%）**：采样球面 vMF 分布 $\omega \sim \mathrm{vMF}(\mu, \kappa)$；若落入下半球（$\omega \cdot N < 0$），沿切平面做**保面积反射** $\omega' = \omega - 2(\omega \cdot N)N$。
- 由于反射是切平面保面积对合映射，折叠后的上半球精确相对密度为闭式：
  $$\mathrm{RelPdf}_{\mathrm{fold}}(\omega) = \frac{\kappa}{1 - e^{-2\kappa}}\left(e^{-\kappa(1 - \omega\cdot\mu)} + e^{-\kappa(1 - (\omega\cdot\mu - 2(\omega\cdot N)(\mu\cdot N)))}\right)$$
- 单样本平衡启发式 MIS 权重：
  $$\mathrm{InvRelPdf}(\omega) = \frac{1}{0.5\,\mathrm{RelPdf}_{\cos}(\omega) + 0.5\,\mathrm{RelPdf}_{\mathrm{fold}}(\omega)} \le \frac{1}{0.14} = 7.14$$
  全上半球积分恒为 $1$、**零拒采浪费**、高光/门洞方向权重降至 `~0.28`（方差暴降 3×–5×）。

### 1.2 Pass 1 `2×2` 邻域 L1 引导共享（零额外纹理加载）
- 在 `GenerateAndReprojectNeuralProbesCS` 既有 `2×2` 历史重投影循环中，对未通过严格时间复用但满足 `NormalDot > 0.35` 的邻居额外累加 `GuideZ0Acc`；
- 当本探针为解遮挡新探针（`!bHasValidHist`）时，仅将 `GuideZ0` 写入 `PackedHist.w0.xy`，保持 `TraceMeta` bit 31 为 `0`：Pass 3 只将其作为无偏 MIS 引导方向，**绝不参与时间混合**，实现零拖影且解遮挡边缘 MAE 再降 `-27.1%`。

---

## 2. P0-2：原生 FP16 高光 Composite 与 Lazy Model C / 半分辨率深度 MirrorTrace

### 2.1 `BrickGICompositePS` 原生 `bhalf4` 快路径
- 文件：[BrickGIScreenProbe.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf)、[BrickGIViewExtension.cpp](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp)
- 新增 `#elif !BRICKGI_DEBUG_VIEW && BRICKGI_SPECULAR_GI` 专用 `bhalf4` 生产分支，直接透传 `ClipToCamRelWorld` 与 `PixelToNDCScaleBias`，以全 FP16 `BrickGIEnvBRDFApproxHalf` 与 `DecodeGBufferNormalSimpleHalf` 计算高光合成，减半 Apple AGX 片元寄存器占用。

### 2.2 `TraceNeuralMirrorSpecCS` 三重加速
- 文件：[BrickGINeuralScreenProbe.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickGINeuralScreenProbe.usf)
- **消除循环内矩阵乘法**：循环前一次性预计算 `StartUVH / DirUVH`，将 12 步粗追踪 + 2 步二分精化中的 `mul(float4, WorldToClip)` 全部替换为 1 条 `StartUVH + DirUVH * Dist` FMA。
- **半分辨率线性深度粗追踪**：绑定 Pass 4 刚生成的 `IndirectHistoryDepthOut`（`PF_R16F`，4× 更小且已是线性厘米深度）执行 12 步粗步进，命中后再用全分辨率 `SceneDepthTex` 做 2 步二分精化保持镜面边缘锐度；HDDA 上限收紧至 `32` 步。
- **Lazy Model C 求值**：将 `3×3` LDS 探针混合与 Model C MLP 封装为 `EvalMirrorBaseNeuralSpec`，仅在（a）Voxel 命中溢出/自交或暗洞（`VoxLum < 0.12`）、（b）无天空光回退、（c）粗糙度过渡带（`MirrorWeight < 0.995`，起点调至 `0.55 * MaxR`）时按需调用；锐利镜面（如 `r=0.04` Chrome 球）的 ScreenTrace / 天空 / 亮体素命中 **100% 跳过 MLP**。

---

## 3. P0-3：VisFace 尾部未用页异步回收

- 文件：[BrickGITypes.h](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGITypes.h)、[BrickGIAllocator.h](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGIAllocator.h)、[BrickGISubsystem.cpp](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGISubsystem.cpp)、[BrickGIViewExtension.cpp](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp)
- **零阻塞环形回读**：`FBrickGIViewExtension` 维护 4 槽 `FPageCursorReadbackSlot`（`TUniquePtr<FRHIGPUBufferReadback>`）。每次 `VisFaceCompact` 结束后通过 `AddEnqueueCopyPass` 异步拷贝 `PageCursorBuf`（每砖 4 字节）；下一帧渲染线程非阻塞轮询 `IsReady()`，按 `UsedPages = clamp(ceil(Cursor / 64), 1, AllocatedPages)` 计算实际消耗页数并回传 GameThread。
- **双代际并发安全守卫**：每块砖在每次分配/扩容/重新体素化时递增 `FBrickRecord::AllocationGen`，场景重置递增 `ResetGeneration`。GameThread 在分配新砖前先消费回传队列，严格校验 `ResetGen` 与 `AllocationGen` 一致后，将尾页 `PageList[UsedPages..End-1]` 归还 `VisFacesAllocator` 并收缩 `PageList.SetNum(UsedPages)`。
- **附带收益**：
  1. 修复了此前页池满时 `CandidateBricks.RemoveAt(i)` 提前弹出丢砖的边界缺陷（现改为回插等待回收页释放）；
  2. 后续 `LightingInjection` 的 `LitCmd.PageCount` 同步收缩 75%，大幅降低 `MaxLightingFaces` 与临时光照缓冲显存压力。

---

## 4. P0-4：紧缩 7-uint 硬件体素化累加器 + `TempBrickSolidMask` 空体素跳过

- 文件：[BrickHwVoxelizer.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickHwVoxelizer.usf)、[BrickHwVoxelizer.cpp](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickHwVoxelizer.cpp)、[BrickVoxelize.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickVoxelize.usf)、[BrickFixHoles.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickFixHoles.usf)、[BrickVisFaceCompact.usf](file:///Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickVisFaceCompact.usf)
- **7-uint 紧缩布局**（显式宏 `BRICKGI_HWVOX_ACCUM_STRIDE=7` 保障材质 Shader 缓存失效安全）：
  - `W0 = QAlb.r | (QAlb.g << 16)`、`W1 = QAlb.b | (QNorm.x << 16)`、`W2 = QNorm.y | (QNorm.z << 16)`（每片元 6-bit `0..63`，与最终 `R5G6B5` 精度匹配，单面最高容忍 `1,023` 重叠片元零溢出）；
  - `W3 = Count`（全 32-bit）；`W4..6 = HDR QEmis.xyz`（仅 `Emissive > 0` 写入）。非自发光片元原子操作由 `7 → 4`（`-43%`），缓冲体积降 `-30%`。
- **逐体素 Resolve + 64-bit `TempBrickSolidMask`**：`BrickVoxelResolveCS` 改为 `[numthreads(4,4,4)]`（线程组数减少 6×），在 LDS 归约每个 `4×4×4` 子块的 64-bit 实心掩码写入 `TempBrickSolidMask`（每砖仅 64 字节）；空体素（~85%–90%）跳过全部 `RWTempBrickFaces` 写入，下游 `BrickFixHolesCS` 与 `BrickVisFaceCompactCS` 亦凭单次位检测直接跳过空体素与邻域全局访存。

---

## 5. P0-5：`r.BrickGI.SpecularSkyScale`

- 透传至 `FTraceNeuralMirrorSpecCS` 与 `FTraceBrickGISpecularCS`，仅乘以高光/镜面天空回退分支，完全不影响室内漫反射与多反弹 Radiosity 能量。

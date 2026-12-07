# ADR 001: `MobileBrickGI` 架构决策记录（Architecture Decision Records）

本文档记录 `001-mobile-brickgi` 在架构设计与 UE 5.8.4 实机落地过程中做出的关键决策（含已验证的工程排障结论），供团队 Design Review 追溯「为什么这样设计」。

---

## ADR-001：采用 6 朝向面独立体素（BrickVisFacesAtlas）而非各向同性体素 / 3D Probe Volume
- **状态**：`Accepted & Verified`
- **背景**：移动端大世界室内外并存，隔墙常为 `0.3–0.5 m` 薄墙。传统各向同性体素或粗粒度 3D Probe Grid（如 1–2m 间距）在薄墙两侧极易产生严重漏光。
- **决策**：采用 SIGGRAPH 2024 BrickGI 的 6 朝向面（`±X/±Y/±Z`）独立存储设计，通过 `BrickFixHolesCS` 剔除内部遮挡面，再用 `8×8` 页紧缩至 2D `1024×1024` Atlas（`4 MB/通道`），配合 32-bit `BrickMappingAtlas`（`13b X | 13b Y | 6b FaceBit`）实现 O(1) 寻址。
- **代价与收益**：
  - ✅ 实测 `50 cm` 单体素薄墙在室外强阳光直照下，室内暗室零漏光（见 [verification.md](./verification.md) Zone 2）。
  - ✅ 核心 9 纹理严格锁定在 `28.094 MB`（覆盖 `512×512×128 m`）。
  - ⚠️ 仅支持漫反射间接光，不适合高光镜面反射。

---

## ADR-002：采用 GPU Compute 保守 Tri-AABB 体素化，替代三轴 Geometry Shader 光栅化
- **状态**：`Accepted & Verified`
- **背景**：传统体素化常用三轴正交投影 + Geometry Shader 或 MultiView 光栅化，但 Android Vulkan / Apple Metal 移动端对 GS 支持极差或性能崩塌，且容易遗漏离屏或掠射面。
- **决策**：在 [BrickVoxelize.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVoxelize.usf) 中实现纯 Compute Shader 的 Akenine-Möller 三角形-AABB 保守相交测试，按 `dot(TriNormal, kFaceNormals[f]) > 0.25` 直接写入 6 个方向面。
- **代价与收益**：
  - ✅ 100% 兼容 `PCD3D_ES3_1` / Vulkan / Metal / D3D12，零 GS 依赖，完整覆盖离屏与背面几何。
  - ✅ 动态物体移动帧 `BrickGI.VoxelizeAndCompact` 仅 `0.062 ms`（RTX 5080）。
  - ⚠️ 需 CPU 侧缓存静态网格三角形并按 Brick 裁剪上传（后续可通过 T-106 空间加速结构与后台任务进一步降低大场景 CPU 开销）。

---

## ADR-003：零引擎源码修改 — 通过 `ISceneViewExtension` 双端 Hook 接入
- **状态**：`Accepted & Verified`
- **背景**：直接魔改 `FMobileSceneRenderer` 会带来极高的引擎升级合并成本。
- **决策**：通过 `FSceneViewExtensionBase` 同时覆写 `PrePostProcessPassMobile_RenderThread`（移动端）与 `PrePostProcessPass_RenderThread`（桌面端），合成阶段使用全屏单三角形 Pixel Shader 写入 **`SceneTextures.Color.Resolve`**（而非 `Inputs.ViewFamilyTexture`，避免被后置 `AddMobilePostProcessingPasses` 覆盖，同时不要求 SceneColor 具备 UAV 权限）。
- **验证**：零行修改 `F:\DCProject\DCEngine`，移动端 `ES3_1` 与桌面端 `SM6` 均一次跑通。

---

## ADR-004：消除全部 Typed UAV Load 以严格满足 `PCD3D_ES3_1` / 移动端硬件约束
- **状态**：`Accepted & Verified`
- **背景**：初版 `ReprojectScreenProbesCS` 原地读取 `RWProbeWorldPosDepth` / `RWProbeNormalState`（`RWTexture2D<float4>`），触发 UE `PCD3D_ES3_1` 报错：*`Shader uses UAV loads from additional typed formats, which are not supported on all D3D11 hardware`*；同时移动端 TBDR GPU 对 typed UAV load 亦有额外开销。
- **决策**：将 `ReprojectScreenProbesCS` 改为只读 SRV（`ProbeWorldPosDepthTex`、`ProbeNormalStateTex`）+ 纯只写 UAV 输出至瞬态 `ProbeNormalStateReproj`。
- **结果**：全部 19 个全局着色器无需开启 `CFLAG_AllowTypedUAVLoads` 即可通过 `PCD3D_ES3_1` 校验。

---

## ADR-005：UE 5.8.4 Mobile Deferred `GBufferA` 法线编码精确判别
- **状态**：`Accepted & Verified`
- **背景**：实拍初版时，平墙出现环形重投影噪斑且体素调试图选面错乱。排查 UE 5.8.4 [DeferredShadingCommon.ush](file:///F:/DCProject/DCEngine/Engine/Shaders/Private/DeferredShadingCommon.ush#L721-L725) 发现：当 `MOBILE_EXTENDED_GBUFFER && !ALLOW_STATIC_LIGHTING` 时，Mobile Deferred 将世界法线线性编码于 `GBufferA.rgb`（`N*0.5+0.5`），仅在不满足该条件时才使用八面体 `GBufferA.rg`。
- **决策**：在 [BrickGIViewExtension.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp) 中调用引擎公开接口 `MobileUsesExtendedGBuffer(ViewInfo.GetShaderPlatform()) && !IsStaticLightingAllowed()` 动态选择 Mode 1（RGB）或 Mode 2（八面体），Mobile Forward 无 `GBufferA` 时回退 Mode 0（深度导数）。
- **结果**：平墙伪影、体素选面错乱与薄墙法线偏斜一次性彻底根除。

---

## ADR-006：水密体素化 `HalfExtent = 0.505` + `PagesPerBrick = 12` + 无竞争跨页分配
- **状态**：`Accepted & Verified`
- **背景**：
  1. 初版 `HalfExtent = 0.52` + `PagesPerBrick = 6` + 并发 `Padding` 导致角部 Brick（同时含地板/背墙/侧墙/立方体）溢出丢面出现黑洞；
  2. 测试 `HalfExtent = 0.495` 时，恰好落在 `50 cm` 整数网格平面（如 `X=400cm`）的墙体因距离体素中心 `0.500 × VoxelSize > 0.495` 落入缝隙而被整体剔除。
- **决策**：
  1. 将 `HalfExtent` 定为 **`0.505 × VoxelSize`**，确保所有整数边界轴对齐墙与斜三角面 100% 水密；
  2. 将 `PagesPerBrick` 从 `6` 增至 **`12`**（`VisFacesAtlas` 保持 `1024×1024 = 4 MB` **零额外显存**，436 砖仅占用 `5,232 / 16,384` 页）；
  3. 移除 `BrickVisFaceCompact.usf` 中存在线程竞争的 `Padding` 原子加，改为无竞争 `4` 次 `InterlockedAdd` 重试循环（跨页时游标已自然进入下一页，直接重试即可无缝落入下一页）。
- **结果**：所有体素空洞彻底消失，Zone 2 薄墙完全封闭零漏光。

---

## ADR-007：在 `IntegrateScreenProbesCS` 采用 3×3 平面加权高斯滤波
- **状态**：`Accepted & Verified`
- **背景**：单探针 64 条余弦加权光线在 `2×2` 双线性插值下，暗部白墙存在轻微蒙特卡洛低频斑驳。
- **决策**：在 [BrickGIScreenProbe.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf) 的 `IntegrateScreenProbesCS` 中改为 `3×3` 探针邻域采样（高斯空间权重 × `PLANE_WEIGHTING` × `dot(N, N_p)^6`），等效每像素融合 `~576` 条光线，无需新增 RDG Pass 或纹理。
- **实测代价**：`IntegrateScreenProbes` 仅由 `0.015 ms` 增至 `0.027 ms`（`+0.012 ms`），画面噪斑完全消除且柱廊转角无渗色。

---

## ADR-008：首帧 RDG 资源池初始化与 `SceneColorCopy` 标志清洗
- **状态**：`Accepted & Verified`
- **背景**：`QueueTextureExtraction` 在 `GraphBuilder.Execute()` 结束时才回填外部指针，第 0 帧立即 `RegisterExternalTexture` 会触发空指针断言；且直接复制 `SceneColorTarget->Desc` 会继承 `Presentable` / `ResolveTargetable` 标志导致 D3D12 瞬态堆校验失败。
- **决策**：封装 `AcquirePoolTextures()` 在首帧/Reset 帧直接创建清零并直返 `FRDGTextureRef`（同时排队提取）；`SceneColorCopy` 改用干净的 `FRDGTextureDesc::Create2D(..., TexCreate_ShaderResource | TexCreate_RenderTargetable)` 创建。

---

## ADR-009：深度 Review 根除实时画面剧烈抖动与 3 项隐藏正确性问题
- **状态**：`Implemented（Pending Editor Close to Link DLL & Re-Verify）`
- **背景**：在 UE Editor 实时预览中出现剧烈闪烁/抖动。经逐行 Review 全管线着色器与 C++，定位到 **4 个直接致抖 Bug** 与 **3 个隐藏 Bug**：
  1. **屏幕级 `TemporalDenoiseCS` 误用 TAA 紧钳制**：对 `16×16` 低频 Screen Probe GI 使用 `3×3` 像素 `±15%` 紧邻域 Clamp（相邻 3×3 像素值几乎相等），反而把历史值每帧强行拽向当前帧蒙特卡洛尖峰，彻底失效；
  2. **活跃 Screen Probe（1/4）缺失 Probe 级时域累积**：每 4 帧用纯白噪声 64 条射线直接覆写 `ProbeIrradiance`，随后 3 帧被拷贝复用，引发全屏 4 帧周期抽搐；
  3. **探针锚点每帧 `[2..13]` 大幅乱跳 + 缺失 Probe 级空域滤波**：静止相机下探针反复跨过阴影/薄墙边缘；
  4. **`BrickRadiosityCS` 呼吸闪烁**：16 条纯随机射线却以 `0.35` 高权重轮转刷新，导致体素光照源头每隔 ~13 帧剧烈跳动；
  5. **编辑器多视口历史互相冲毁**：全局单一 `PrevIndirectHistory` 未按 `InView.State` 隔离，缩略图/副视口会频繁清空主视口时域历史；
  6. **`MaxLightingFaces` 截断**：仍硬编码 `384`，未同步扩容后的 `PagesPerBrick = 12`（`768`）；
  7. **`ResolveVisFaceTexel` 反面回退漏洞**：精确面缺失时 `firstbitlow` 可能回退借用薄墙反面（`FaceIdx ^ 1`）的室外光照。
- **决策**：
  1. 移除 `TemporalDenoiseCS` 紧钳制，改用深度相对差 `< 4.5%` + 宽松统计方差边界 `max(3σ, 0.5*Mean + 0.12)` + `TemporalAlpha = 0.08`；
  2. `GenerateScreenProbesCS` 改用静止确定的子瓦片锚点；`ReprojectScreenProbesCS` 改为对全部探针（含 1/4 活跃探针）重投影历史；`TraceScreenProbesHDDACS` 改用严格 `8×8` 分层 + R2 低差异序列，并与 `ProbeIrradianceReprojTex` 做 Probe 级时域累积（`alpha = 0.14`）；
  3. 新增 `FilterScreenProbesCS`（80×45 网格 `3×3` 平面/法线双边滤波，仅送下游 Mipmap/Integrate，不回灌下一帧时域历史）；
  4. `BrickRadiosityCS` 改为 `4×4` 分层 R2 采样 + `alpha = 0.08`（首帧空值 `alpha = 1.0`）；
  5. `FBrickGIGPUPool` 改用 `TMap<const void*, FBrickGIViewHistory>` 按 `InView.State` 隔离多视口历史，跳过 `< 128px` 缩略图；
  6. `MaxLightingFaces` 改为 `NumLightBricks * PagesPerBrick * 64`；
  7. `ResolveVisFaceTexel` 严格屏蔽反面 `OppositeMask = 1u << (FaceIdx ^ 1u)`。
- **验证结果（Accepted & Verified，2026-12-07）**：
  - 全部 20 个 Global Shader 在 `PCD3D_ES3_1` 下零错误零警告通过（零 typed UAV load）。
  - 连续帧稳定性实测（`1280×720` 全帧，覆盖完整 4 帧 1/4-Rate 周期）：`T0 vs T3` **`MAE = 0.246 / 255`（0.096%，RMSE = 0.519，P99 = 1/255）**，`T3 vs T6` **`MAE = 0.235 / 255`（0.092%）**，实机抖动彻底消除。
  - 新增 `FilterScreenProbesCS` 仅增耗时 **`0.005 ms`**。

---

## ADR-010：FIFO 增量体素变更队列（零丢包）与 50cm 边界紧致体素化（防薄墙膨胀与漏光）

- **状态**：Accepted & Verified（2026-12-07）
- **背景**：
  1. 原 `FBrickGIViewExtension::SubmitWorldUpload` 使用单槽位覆盖 `WorldUploads[World]`。当启动加载、Shader 编译或 `ProfileGPU` 卡顿导致 GameThread 连续 Tick 多次而 RenderThread 尚未消费时，中间批次的 15 个 Brick 在 CPU 侧被标记为 `bVoxelized = true` 却从未上传至 GPU，导致场景中随机丢失整面墙体（`BrickTexture == 0xFFFF`），进而造成 Zone 2 隔断墙缺失与跨区漏光。
  2. 原 `BrickVoxelize.usf` 使用 `HalfExtent = VoxelSizeCm * 0.505` 对称膨胀，使位于精确 50cm 网格面上的单体素薄墙同时落入相邻空气体素，导致 `BrickFixHolesCS` 误剔除墙体真实可见面。
- **决策**：
  1. **FIFO 变更队列（`PendingWorldMutations`）**：`SubmitWorldUpload` 将含 `bResetAll / Reprojection / BricksToClear / BricksToVoxelize` 的上传包按 World 追加入队列；`ExecuteBrickGI_RenderThread` 每次渲染按严格 FIFO 顺序全部消费，并将新体素化 Brick 自动并入当帧 `CombinedLightBricks` 立即完成首帧光照注入（且略过 `<128px` 缩略图视口时归还队列，确保永不丢失）。
  2. **紧致半边长 + 2% 内向法线偏置**：`BrickVoxelize.usf` 改为 `HalfExtent = VoxelSizeCm * 0.4995` 且先将三角形沿 `-TriNormal * (VoxelSizeCm * 0.02)` 内推 `1.0 cm` 再执行 AABB 相交测试，使精确对齐 50cm 网格的薄墙双面严格归属单一实体体素，零膨胀进相邻空气体素。
  3. **测试关卡修复**：将 `GlobalGround` 顶面从 `Z = 0` 下移至 `Z = -30 cm` 消除全场景地板共面 Z-fighting；校准 Zone 1 聚光灯锥角（`OuterCone = 38°`, `Yaw = ±90°`, `Radius = 720 cm`）并使 `Z2_ExteriorSun` 与薄墙齐平不穿插。
- **验证结果**：
  - `DebugView 2` 中 Zone 1 全部墙面与立方体 100% 完整无缺失块，背墙呈现平滑的左红右绿体素 Radiosity 渐变。
  - Zone 2 `0.5 m` 薄墙暗室均值从漏光态 `[41.31, 44.60, 32.34]` 降至 **`[1.15, 2.67, 4.49]`**（与 `DirectOnly` `[0.63, 1.37, 2.67]` 仅差微弱蓝灯内部反射，零外侧阳光/绿墙漏光）。

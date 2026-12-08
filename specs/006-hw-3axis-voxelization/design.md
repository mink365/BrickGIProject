# Spec 006 详细技术架构设计（Design）

---

## 1. 零引擎源码修改的 UE 5.8 渲染管线集成

为避免修改 `F:\DCProject\DCEngine\` 中的任何引擎文件，本方案利用 UE 5.8.4 已导出的 4 个公开渲染扩展点：

1. **插件级 `FMeshMaterialShader`**（`Renderer/Public/MeshMaterialShader.h`）：
   - 实现 `FBrickHwVoxelVS` 与 `FBrickHwVoxelPS`（源码：[BrickHwVoxelizer.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickHwVoxelizer.cpp)、[BrickHwVoxelizer.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickHwVoxelizer.usf)）。
   - 编译裁剪过滤器 `ShouldCompileBrickHwVoxelShaders` 仅对 `MD_Surface && IsOpaqueOrMaskedBlendMode && !SupportsNaniteRendering && (FLocalVertexFactory || FInstancedStaticMeshVertexFactory)` 编译，并设置 `SCENE_TEXTURES_DISABLED=1`、`SUBSTRATE_INLINE_SHADING=1`、`SUBSTRATE_USE_FULLYSIMPLIFIED_MATERIAL=1`，大幅控制变体数量与编译时长。
2. **命名型 `FMeshPassProcessor`**（`Renderer/Public/MeshPassProcessor.h`）：
   - `FBrickHwVoxelMeshProcessor` 使用 `FMeshPassProcessor(TEXT("BrickHwVoxelization"), ...)` 构造（内部使用 `EMeshPass::Num`），无需修改引擎 `EMeshPass` 枚举。
   - 渲染状态：`TStaticBlendState<CW_NONE>`（零颜色写回带宽）、`TStaticDepthStencilState<false, CF_Always>`（禁用深度测试以捕获所有内部几何层）、`CM_None`（禁用背面剔除以覆盖全部 6 个体素面朝向）。
3. **单次 `AddSimpleMeshPass` 多砖×三轴合批**（`Renderer/Public/SimpleMeshDrawCommandPass.h`）：
   - 在 `AddBrickHwVoxelizationPass` 中预计算所有脏砖的联合包围盒 `UnionBox`，仅扫描一次 `Scene->Primitives` 得到候选 `Primitive` 列表。
   - 每个相交 `(BrickIdx, StaticMesh, Axis ∈ {0,1,2})` 通过自定义 `FBrickVoxelShaderElementData` 传递 `BrickOriginTranslatedCm`、`BrickSizeCm`、`BrickSlotIndex` 与 `AxisIndex`，全部打包进 **1 个 RDG Raster Pass**（`HwVoxelize3AxisRaster`），避免逐砖开关 RenderPass 的巨额开销。
   - 绑定 `PassParams->Scene = ViewInfo.GetSceneUniforms().GetBuffer(GraphBuilder)` 以满足 `FLocalVertexFactory` 的 GPUScene `Scene` UniformBuffer 要求。
4. **单 UAV 1D 原子累加 Uniform Buffer**（参照 UE 5.8 `HairStrandsVisibility.cpp`）：
   - 使用 `IMPLEMENT_STATIC_UNIFORM_BUFFER_STRUCT(FBrickVoxelPassUniformParameters, "BrickVoxelPass", SceneTextures)` 在光栅化像素着色器中绑定唯一的 `RWBuffer<uint> RWTempVoxelAccum`（**仅占 1 个 UAV 槽位**）。

---

## 2. 零 Geometry Shader 三轴正交投影与定点数原子累加

### 2.1 顶点着色器（`BrickHwVoxelizeVS`）
- 调用 `VertexFactoryGetWorldPosition`（返回 Translated World Position）并叠加 `GetMaterialWorldPositionOffset(VertexParameters)`，完整支持 WPO。
- 计算砖内归一化坐标 `LocalPos01 = (WorldPosition.xyz - BrickOriginTranslatedCm) / BrickSizeCm`。
- 根据 `AxisIndex` 做无 GS 的三轴正交 swizzle 投影：
  - `Axis 0 (X)`: `(y, z, x)`
  - `Axis 1 (Y)`: `(x, z, y)`
  - `Axis 2 (Z)`: `(x, y, z)`
- 映射到 `16×16` dummy `PF_R8` RT（对 `8×8` 体素切片形成 `2×2` 超采样，防止斜向细小三角面漏光栅化，总 RT 仅 256 字节且 `CW_NONE` 零带宽）。

### 2.2 像素着色器（`BrickHwVoxelizePS`）与薄墙防漏光
1. **快速深度裁剪**：先检查 `RawLocal01 ∈ [-0.02, 1.02]`，越界片元在执行材质图之前立即 `discard`。
2. **完整材质求值**：调用 `CalcMaterialParametersEx(..., /*bIsFrontFace=*/true, ...)`，保证在 `CM_None` + 正交三轴投影下，单面网格始终保持其真实的几何外法线而不会随观察轴方向翻转。
3. **AlphaTest 镂空**：`#if MATERIALBLENDING_MASKED` 时执行 `if (GetMaterialMask(PixelMaterialInputs) < 0.0) discard;`。
4. **双材质模型支持**：
   - `#if TEMPLATE_USES_SUBSTRATE`（`DesktopSM6`）：遍历 `SubstratePixelHeader.SubstrateTree.BSDFs`，按 `LumenCardBasePass.ush` 标准汇总 `DiffuseAlbedo`、`WorldNormal` 与 `Emissive`。
   - `#else`（`MobileES31`）：直接读取 `GetMaterialBaseColor`、`GetMaterialMetallic`、`GetMaterialEmissive`。
5. **薄墙防漏光偏移**：对单面表面沿几何法线内偏 `-GeoNorm * (0.02 / 8.0)`，与 Spec 001 Compute 路径完全对齐，确保 `0.5m`（1 个体素厚）薄墙锁定在实体体素内；对 `MATERIAL_TWOSIDED` 帷幔/树叶写入 `+WorldNormal` 与 `-WorldNormal` 双向体素面。
6. **10-uint 定点数原子累加**：每个 `(BrickSlot, Voxel[0..511], Face[0..5])` 占 10 个 `uint`（`QAlb.rgb` ×1024、`QNorm.rgb` ×1024、`QEmis.rgb` ×1024、`Count`），仅当 `any(QEmis > 0)` 时追加 3 次自发光原子加，减少非自发光表面的原子争用。

### 2.3 Resolve Compute Pass（`BrickVoxelResolveCS`）
紧随光栅化 Pass 执行（[BrickVoxelize.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVoxelize.usf)），每线程处理 1 个体素面，将 `RWTempVoxelAccum` 除 `Count` 还原为标准 `FTempVoxelFace` 写入 `TempFacesA`，随后直接进入完全未修改的 `BrickFixHolesCS → BrickPrepareCompactCS → BrickVisFaceCompactCS → BrickBuildBitMasksCS`。

---

## 3. CPU 零三角形上传与按需着色器编译自愈机制

- **零 CPU 顶点拷贝**：[BrickGISubsystem.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGISubsystem.cpp) 在 `bUseHwVox == true` 时跳过 `GatherWorldTrianglesForBrick`，仅对 `TrackedPrimitives` 做 `WorldBounds.Intersect(BrickBox)` AABB 判定，每帧上传 `0` 字节三角形数据。
- **按需编译自愈（`PendingHwVoxRetryBricks`）**：
  - UE 5.8 编辑器/按需着色器模式下，首次遇到新材质调用 `Material->TryGetShaders` 可能返回 `false` 并临时回退至 `WorldGridMaterial`（异步由 `ShaderCompileWorker` 编译，约 `40–600 ms` 后完成）。
  - `AddVoxelMeshBatch` 检测 `MaterialRenderProxy != OriginalProxy` 时将对应砖块的 `GlobalBrickCoord` 回传至 `FBrickGIViewExtension::PendingHwVoxRetryBricks`；GameThread 下一帧通过 `ConsumeHwVoxRetryBricks` 自动将其重新标脏，直至真实材质着色器就绪并覆盖写入，彻底杜绝永久性灰砖。

---

## 4. 数据流拓扑

```mermaid
flowchart LR
    Sub["UBrickGISubsystem::Tick<br/>(AABB Overlap Only, 0 B Tri Upload)"] --> Dispatch["DispatchBricks (k=15/frame)"]
    Dispatch --> ClearAccum["ClearUAV: HwVoxelAccum<br/>(1D RWBuffer&lt;uint&gt;)"]
    ClearAccum --> HwRaster["AddSimpleMeshPass: HwVoxelize3AxisRaster<br/>(16x16 Dummy RT, CW_NONE, CM_None, 3 Axes)"]
    HwRaster -->|"Fallback Bricks"| Retry["PendingHwVoxRetryBricks -> Auto Re-Dirty"]
    HwRaster --> Resolve["BrickVoxelResolveCS<br/>(Fixed-Point -> FTempVoxelFace)"]
    Resolve --> Existing["Existing Unchanged Pipeline:<br/>FixHoles -> VisFaceCompact -> BitMasks -> HDDA -> Octa+Adaptive"]
```

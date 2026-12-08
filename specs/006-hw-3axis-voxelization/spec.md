# Spec 006：零引擎源码修改的三轴硬件光栅化体素化（`r.BrickGI.HwVoxelize`）

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `006-hw-3axis-voxelization` |
| **状态** | `Implemented & Verified`（AC 5 / 5 全部通过；`MobileES31` + `DesktopSM6` 双场景零报错通过） |
| **目标引擎** | UE 5.8.4（`PCD3D_ES3_1` + `PCD3D_SM6`，**0 行引擎源码修改**） |
| **CVar 开关** | `r.BrickGI.HwVoxelize 0|1`（默认 `0` = Compute Triangle-AABB，`1` = 3-Axis HW Raster） |
| **依赖前置** | Spec 001–005（`MobileBrickGI`、`BrickFixHolesCS` → `BrickVisFaceCompactCS` → `HDDA` → `Octa + Adaptive`） |

---

## 1. 背景与动机（Why）

此前 `MobileBrickGI`（Spec 001）使用 CPU 收集三角形 + Compute Shader 三角形-AABB 体素化（`FBrickVoxelizeTrianglesCS`），存在四项结构性瓶颈：

1. **无法执行完整 UE Material Graph**：只能通过 CPU 反射提取材质单色参数或贴图全局均值（`SampleTextureAverageLinearColor`），导致 Sponza 绣金帷幔、彩绘拱顶、砖石地面在体素网格中退化为单色块，且无法支持 `Masked` AlphaTest 镂空树叶、法线贴图、顶点偏移（WPO）或节点式材质图。
2. **CPU 顶点读取与上传开销**：依赖静态网格顶点缓冲区 CPU 可读（`bAllowCPUAccess`）及每帧 `GatherWorldTrianglesForBrick` CPU→GPU 上传，单砖还被迫截断在 `MaxTrisPerBrick = 6144`。
3. **高面数场景下 Compute 逐体素遍历三角形开销高**：在 262k 三角形的经典 Crytek Sponza 场景中，单帧 15 砖体素化耗时达 `0.78–0.86 ms`。
4. **GDC 经典三轴体素化（VCT / VXGI / Sparse Voxel Octree）在 UE 中的工程痛点**：传统方案通常依赖 Geometry Shader 选轴（移动端 ES3.1 / Metal 不支持），或侵入修改引擎 `EMeshPass` 枚举与 `ScenePrivate`。

---

## 2. 目标与非目标（What）

### 2.1 目标
1. **0 行 UE 5.8.4 引擎源码修改**：纯插件级实现，复用 UE 5.8 公开的 `AddSimpleMeshPass`、`FMeshMaterialShader`、`FMeshPassProcessor(const TCHAR*, ...)`（`EMeshPass::Num`）及静态 Uniform Buffer（`IMPLEMENT_STATIC_UNIFORM_BUFFER_STRUCT(..., "BrickVoxelPass", SceneTextures)`）。
2. **零 Geometry Shader，全平台可移植**：通过 `AxisIndex = 0, 1, 2`（X/Y/Z 正交轴 swizzle）在 **单次 `AddSimpleMeshPass`** 内覆盖本帧所有脏砖 × 3 轴，同时兼容 `PCD3D_ES3_1`（FXC `ps_5_0`）、`PCD3D_SM6`（DXC）及未来 Vulkan/Metal 移动端。
3. **完整 UE 材质求值 + 无缝衔接现有下游管线**：像素着色器直接调用 `CalcMaterialParametersEx`，同时支持 Legacy PBR（ES3.1）与 Substrate PBR（SM6）、`Masked` AlphaTest、WPO 与 `MATERIAL_TWOSIDED` 双面布料，输出 100% 兼容的 `FTempVoxelFace` 给现有 `BrickFixHolesCS → BrickVisFaceCompactCS → HDDA → Radiosity → Octa/Adaptive`。
4. **零 CPU 三角形拷贝**：`r.BrickGI.HwVoxelize 1` 时完全跳过 `GatherWorldTrianglesForBrick` 与 `VoxelizerTriangles` 上传。
5. **自动容错 UE5 按需材质着色器编译**：当首次遇到未编译完成的新材质回退至 `WorldGridMaterial` 时，自动记录受影响砖块坐标并在着色器就绪后无感重体素化，绝不残留灰砖。

### 2.2 非目标
- 本期不移除 `r.BrickGI.HwVoxelize 0`（Compute 路径），保留运行时 A/B 切换用于回归对比与不支持 PS UAV 的极老旧设备回退。
- 本期不实现硬件保守光栅化（`ConservativeRasterization`）；采用 `16×16`（对 `8×8` 砖切片做 `2×2` 超采样）dummy RT + 3 轴正交投影替代，100% 兼容移动端硬件。

---

## 3. 接口契约（CVar 与自动化测试）

| 入口 | 契约说明 |
| :--- | :--- |
| `r.BrickGI.HwVoxelize 0|1` | `0`=Compute Triangle-AABB（默认）；`1`=3-Axis 硬件光栅化体素化。运行时切换自动触发 `ResetBrickScene()` |
| `BrickGI.DumpStats` | 输出 `CVars: ... HwVox=%d` 与活跃砖块/Page 数量 |
| `-BrickGIHwVoxABTest` | 自动识别 `L_Sponza_BrickGI` 与 `L_BrickGI_Test`，对比 `H0_ComputeVox` vs `H1_HwRaster3Axis` 的活跃体素化 `ProfileGPU`、动态移动重体素化、稳态耗时及截图 |

---

## 4. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | 零引擎修改 + 双端零错误 | `F:\DCProject\DCEngine\` 0 修改；ES31 + SM6 双场景 `ERR_COUNT = 0` | **PASS**（4/4 运行 `ERR_COUNT = 0`，`Pending Queue = 0`） |
| **AC-2** | 完整 UE 材质图保真 | Sponza `Voxel6Face` 呈现逐像素贴图纹理（绣金帷幔花纹、砖石肌理、AlphaTest 树叶）及 `MID` 颜色 | **PASS**（绿幕 `(R-G)` 空间色度标准差提升 **2.10× ES31 / 2.16× SM6**；Cornell `MID` MAE `0.82–1.33`） |
| **AC-3** | 活跃体素化 GPU 性能 | 在 262k 三角形 Sponza（`k=15` 砖/帧）与 Zone 3 动态移动场景下，GPU 耗时不劣于 Compute 基线 | **PASS（大幅超越）**：Sponza **-28.8% ES31 / -36.8% SM6**；Zone 3 动态 **-46.0% ES31 / -31.0% SM6** |
| **AC-4** | `0.5m` 薄墙防漏光 | Zone 2 `0.5m` 单体素薄墙背面无阳光漏光 | **PASS**（与 `H0` 保持完全防漏光特性） |
| **AC-5** | 按需着色器编译自愈 | 冷启动触发 `TryGetShaders` 回退后能自动重体素化恢复真实材质 | **PASS**（`PendingHwVoxRetryBricks` 自动回队修复） |

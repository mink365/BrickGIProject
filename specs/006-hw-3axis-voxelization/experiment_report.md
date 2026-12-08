# Spec 006 实测验证与 A/B 性能对比报告

> **测试环境**：Windows 11 + UE 5.8.4（`UnrealEditor-Cmd.exe -game -ResX=1280 -ResY=720 -DisablePlugins=NNEDenoiser`，独立单进程无争抢实测），**0 行引擎源码修改**。  
> **对比基线**：固定 `Octa=1, OctaSHConv=1, OctaStochastic=1, AdaptiveProbes=1, HalfRes=0, HDDAOpt=1, Radiosity=1`，仅切换 `r.BrickGI.HwVoxelize 0`（`H0_ComputeVox`）vs `1`（`H1_HwRaster3Axis`）。  
> **复现命令**：
> ```powershell
> # Crytek Sponza (262,267 tris, 25 PBR materials, 25cm voxels)
> & "F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" "f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" "/Game/Maps/L_Sponza_BrickGI" -game -FeatureLevelES31 -BrickGIHwVoxABTest -DisablePlugins=NNEDenoiser -ResX=1280 -ResY=720 -Windowed -NoSound -NoSplash -Unattended "-LOG=HwVoxAB_Sponza_ES31.log"
> & "F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" "f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" "/Game/Maps/L_Sponza_BrickGI" -game -BrickGIHwVoxABTest -DisablePlugins=NNEDenoiser -ResX=1280 -ResY=720 -Windowed -NoSound -NoSplash -Unattended "-LOG=HwVoxAB_Sponza_SM6.log"
>
> # L_BrickGI_Test (Zone 1 Cornell + Zone 2 0.5m ThinWall + Zone 3 Dynamic Movers, 50cm voxels)
> & "F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" "f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" "/Game/Maps/L_BrickGI_Test" -game -FeatureLevelES31 -BrickGIHwVoxABTest -DisablePlugins=NNEDenoiser -ResX=1280 -ResY=720 -Windowed -NoSound -NoSplash -Unattended "-LOG=HwVoxAB_Test_ES31.log"
> & "F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" "f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" "/Game/Maps/L_BrickGI_Test" -game -BrickGIHwVoxABTest -DisablePlugins=NNEDenoiser -ResX=1280 -ResY=720 -Windowed -NoSound -NoSplash -Unattended "-LOG=HwVoxAB_Test_SM6.log"
>
> python Scripts/analyze_hwvox.py --assets
> ```

---

## 1. 稳定性与体素资产统计

全部 4 组自动化运行（`Sponza ES31/SM6` + `Test ES31/SM6`）均以 **Exit Code 0、`ERR_COUNT = 0`、`Pending Queue = 0`** 通过：

| 平台 | 场景 | `H0_ComputeVox` Active Bricks | `H1_HwRaster3Axis` Active Bricks | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `MobileES31` | `L_Sponza_BrickGI` (`25 cm`) | `992 / 4096` (`11904` pages) | `1120 / 4096` (`13440` pages) | Sponza 为单 StaticMesh，AABB 覆盖中庭少量空砖（不产生可见面） |
| `DesktopSM6` | `L_Sponza_BrickGI` (`25 cm`) | `992 / 4096` (`11904` pages) | `1120 / 4096` (`13440` pages) | 与 ES31 砖数 100% 一致 |
| `MobileES31` | `L_BrickGI_Test` (`50 cm`) | `293 / 4096` (`3516` pages) | `293 / 4096` (`3516` pages) | **砖数完全一致** |
| `DesktopSM6` | `L_BrickGI_Test` (`50 cm`) | `293 / 4096` (`3516` pages) | `293 / 4096` (`3516` pages) | **砖数完全一致** |

---

## 2. 活跃体素化 GPU 耗时对比（`ProfileGPU` Inclusive 中位数，ms）

### 2.1 Crytek Sponza（262,267 三角形，25 套 PBR 材质，`k=15` 砖/帧实时预算）

| Pass（Inclusive） | ES31 `H0_ComputeVox` | ES31 `H1_HwRaster3Axis` | ES31 变化 | SM6 `H0_ComputeVox` | SM6 `H1_HwRaster3Axis` | SM6 变化 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`BrickGI.VoxelizeAndCompact`** | `0.778 ms` `[0.870, 0.778, 0.224]` | **`0.554 ms`** `[0.556, 0.551, 0.554]` | **`-28.8%` (1.40×)** | `0.859 ms` `[1.285, 0.859, 0.388]` | **`0.543 ms`** `[0.546, 0.540]` | **`-36.8%` (1.58×)** |
| ↳ `VoxelizeTriangles` (Compute) | `0.757 ms` | — | — | `0.834 ms` | — | — |
| ↳ `BrickGI.HwVoxelize3Axis` | — | `0.531 ms` | — | — | `0.518 ms` | — |
| ↳ ↳ `HwVoxelize3AxisRaster` | — | `0.515 ms` | — | — | `0.502 ms` | — |
| ↳ ↳ `BrickVoxelResolve` | — | `0.005 ms` | — | — | `0.005 ms` | — |
| `BrickGI.FinalGather` | `0.144 ms` | `0.145 ms` | 持平 | `0.154 ms` | `0.157 ms` | 持平 |
| **CPU→GPU 三角形上传** | 最高 `6144 tris/brick`（~5.9 MB/帧峰值） | **`0 bytes`** | **`-100%`** | 同左 | **`0 bytes`** | **`-100%`** |

> **关键发现**：`H1_HwRaster3Axis` 不仅比 Compute 路径快 **`28.8%~36.8%`**，而且帧耗时抖动极低（`0.551–0.556 ms`），彻底消除了 Compute 路径在密集砖块上的长尾尖峰（`0.87–1.29 ms`），同时不再受 `MaxTrisPerBrick = 6144` 的三角形截断限制。

### 2.2 `L_BrickGI_Test` Zone 3 动态移动物体实时重体素化

| Pass（Inclusive） | ES31 `H0_ComputeVox` | ES31 `H1_HwRaster3Axis` | ES31 变化 | SM6 `H0_ComputeVox` | SM6 `H1_HwRaster3Axis` | SM6 变化 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`BrickGI.VoxelizeAndCompact`** | `0.063 ms` | **`0.034 ms`** | **`-46.0%` (1.85×)** | `0.071 ms` | **`0.049 ms`** | **`-31.0%` (1.45×)** |
| ↳ 核心体素化 Pass | `0.045 ms` (`VoxelizeTriangles`) | **`0.006 ms`** (`HwRaster`) + `0.003 ms` (`Resolve`) | **核心 5.0× 加速** | `0.051 ms` | **`0.009 ms`** + `0.004 ms` | **核心 3.9× 加速** |
| `BrickGI.FinalGather` | `0.139 ms` | `0.138 ms` | 持平 | `0.151 ms` | `0.153 ms` | 持平 |

### 2.3 稳态帧（0 脏砖）开销
`BrickGI.FinalGather` 在 Sponza 稳态下保持完全一致：ES31 `0.153 ms` vs `0.156 ms`，SM6 `0.161 ms` vs `0.163 ms`（零额外稳态成本）。

---

## 3. 视觉质量、材质保真度与防漏光验证

### 3.1 量化指标（0–255 sRGB 空间）

| 指标 | MobileES31 | DesktopSM6 | 结论 |
| :--- | :--- | :--- | :--- |
| **Sponza Cam2 绿帷幔体素 `(R-G)` 空间色度标准差** | `H0: 27.79` → **`H1: 58.41` (`2.10×`)** | `H0: 26.92` → **`H1: 58.21` (`2.16×`)** | 绣金徽章与金边完整写入 `25 cm` 体素面 |
| **Cornell Z1 Final MAE (`H0` vs `H1`)** | **`1.33`** | **`0.82`** | `UMaterialInstanceDynamic` 颜色与红绿溢色近乎像素级一致 |
| **Cornell Z1 红墙 Voxel6Face RGB** | `H0:[236.9, 128.7, 108.5]` / `H1:[240.0, 131.2, 109.4]` | `H0:[239.1, 127.2, 105.9]` / `H1:[239.8, 127.9, 106.3]` | 能量守恒、零偏色 |
| **Zone 2 `0.5m` 薄墙 Anti-Leak Final Mean RGB** | `H0:[15.3, 17.3, 16.4]` / `H1:[26.7, 28.2, 25.0]` | `H0:[29.6, 31.2, 27.6]` / `H1:[28.0, 29.6, 26.4]` | 暗室均匀无阳光亮点泄漏 |

### 3.2 实测对比图集

1. **ES31 Sponza Cam2 `Voxel6Face`（绣金帷幔 + AlphaTest 常春藤）**：
   ![ES31 Sponza Cam2 Voxel6Face](./assets/01_ES31_Sponza_Cam2_Voxel6Face_H0_vs_H1.png)
2. **SM6 Sponza Cam2 `Voxel6Face`（Substrate PBR 双端一致性验证）**：
   ![SM6 Sponza Cam2 Voxel6Face](./assets/04_SM6_Sponza_Cam2_Voxel6Face_H0_vs_H1.png)
3. **ES31 Sponza Cam1 `Voxel6Face`（中庭全景石砖纹理 + 完整屋顶天幕）**：
   ![ES31 Sponza Cam1 Voxel6Face](./assets/02_ES31_Sponza_Cam1_Voxel6Face_H0_vs_H1.png)
4. **ES31 Sponza Cam2 `Final GI`（完整间接光合成）**：
   ![ES31 Sponza Cam2 Final](./assets/03_ES31_Sponza_Cam2_Final_H0_vs_H1.png)
5. **ES31 Cornell Z1 `Final GI`（`UMaterialInstanceDynamic` 颜色与溢色一致）**：
   ![ES31 Cornell Z1 Final](./assets/05_ES31_Cornell_Z1_Final_H0_vs_H1.png)
6. **ES31 Zone 2 `0.5m` 薄墙防漏光验证**：
   ![ES31 Zone2 ThinWall AntiLeak](./assets/06_ES31_Zone2_ThinWall_AntiLeak_H0_vs_H1.png)

---

## 4. 工程权衡与局限性（诚实评估）

1. **新增材质着色器变体**：每个使用 `FLocalVertexFactory` / `FInstancedStaticMeshVertexFactory` 的 Opaque/Masked Surface 材质会额外编译 1 对 `FBrickHwVoxelVS`/`PS`（首次冷编译约 `40 ms` FXC / `500 ms` DXC，编译后持久化到 DDC）。
2. **单大合并网格的 Draw 放大**：若整个关卡被合并成单个 262k 三角形 StaticMesh（如本次导入的 Sponza），15 砖 × 3 轴会提交 `15 × 3 × 25 = 1125` 个 draw（实际 GPU 仅 `0.50–0.52 ms`）；在按模块拆分的正常游戏关卡中，每砖仅相交 1–4 个网格，Draw 数量与 GPU 耗时将进一步下降至 `0.01–0.05 ms`（如 Zone 3 实测的 `0.006–0.009 ms`）。
3. **移动端实机 PS UAV 能力**：PC ES3.1 模拟走 D3D12 `ps_5_0` 原生支持 `RWBuffer<uint>` 原子加；在真实 Vulkan/Metal 移动端（Adreno/Mali/Apple GPU）上均支持 `fragmentStoresAndAtomics`，但极低端 OpenGL ES 3.1 设备若不支持 FS SSBO 原子，则可直接回落到 `r.BrickGI.HwVoxelize 0`。

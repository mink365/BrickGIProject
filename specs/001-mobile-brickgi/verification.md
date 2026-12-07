# Verification 001: `MobileBrickGI` 实测效果、显存账单与 `ProfileGPU` 性能报告

| 元数据 | 内容 |
| :--- | :--- |
| **对应 Spec** | [spec.md](./spec.md) · [design.md](./design.md) |
| **验证日期** | `2026-12-07` |
| **验证状态** | **ALL PASS（AC-1 ~ AC-6 全部通过）** |
| **原始日志** | [BrickGI_ES31.log](../../Saved/Logs/BrickGI_ES31.log) · [BrickGI_Desktop.log](../../Saved/Logs/BrickGI_Desktop.log) |

---

## 1. 测试环境与采样参数

| 项目 | 实测配置 |
| :--- | :--- |
| **引擎** | Unreal Engine **5.8.4**（零引擎源码修改） |
| **双渲染路径** | Mobile Deferred Preview (`-FeatureLevelES31` + `r.Mobile.ShadingPath=1`) 与 Desktop Deferred (`PCD3D_SM6`) |
| **测试硬件** | CPU: `AMD Ryzen 9 9950X` (16C/32T) · GPU: `NVIDIA GeForce RTX 5080` (16 GB VRAM, Driver 621.24) |
| **分辨率与探针规模** | `1280 × 720`；`ProbeGrid = 80 × 45 = 3,600` probes；1/4 速率每帧 `900` 活跃探针 × `64` 条 HDDA 光线 = `57,600` rays/frame |
| **场景活跃体素规模** | 4 个测试区域（持久化关卡 `/Game/Maps/L_BrickGI_Test.umap`）合计 `293 / 4096` Bricks，`3,516 / 16,384` VisFace Pages（`Pending Queue = 0`，FIFO 零丢包） |

---

## 2. 4 场景实拍效果验证（归档于 `./assets/`）

### Zone 1：Cornell 色溢室 + 单/多弹射 + 调试视图 + 双端一致性

| Direct Only（关闭 GI） | BrickGI（Radiosity Off / 单弹射） | BrickGI（Radiosity On / 多弹射） |
| :---: | :---: | :---: |
| ![DirectOnly](./assets/ES31_01_Z1_Cornell_DirectOnly.png) | ![RadOff](./assets/ES31_02_Z1_Cornell_BrickGI_RadOff.png) | ![RadOn](./assets/ES31_03_Z1_Cornell_BrickGI_RadOn.png) |

| Indirect Only（纯间接光） | Voxel 6-Face Debug（DebugView 2） | Screen Probe Atlas（DebugView 3） |
| :---: | :---: | :---: |
| ![IndirectOnly](./assets/ES31_04_Z1_Cornell_IndirectOnly.png) | ![VoxelDebug](./assets/ES31_05_Z1_Cornell_Voxel6FaceDebug.png) | ![ProbeAtlas](./assets/ES31_06_Z1_Cornell_ScreenProbes.png) |

- **Desktop SM6 同视角一致性对照**：![DesktopSM6](./assets/SM6_03_Z1_Cornell_BrickGI_RadOn.png)
- **验收结论**：纯直接光死黑的背墙、顶面与左侧立方体暗面均被平滑间接光照亮，红/绿双侧色溢清晰自然，开启 `Radiosity` 后背墙中上部二次弹射亮度明显增强；Mobile ES3_1 与 Desktop SM6 画面一致。

---

### Zone 2：`0.5 m`（单体素厚度）薄墙室内外防漏光测试

| Direct Only（封闭暗室） | Mobile BrickGI Anti-Leak（外侧强光直照 50cm 薄墙） |
| :---: | :---: |
| ![Z2_Direct](./assets/ES31_07_Z2_ThinWall_DirectOnly.png) | ![Z2_BrickGI](./assets/ES31_08_Z2_ThinWall_BrickGI_AntiLeak.png) |

- **验收结论**：外侧太阳光（Intensity `4.5`）+ 高亮橙色反光板紧贴 `50 cm` 单体素薄墙（`Z2_ThinWall`），室内侧保持暗室状态，**零阳光与橙色穿透漏光**（实测全帧均亮 `DirectOnly = [0.63, 1.37, 2.67]` → `BrickGI = [1.15, 2.67, 4.49]`，仅含室内 `1.2 cd` 蓝色微灯自身的物理间接弹射）。

---

### Zone 3：动态移动墙体与遮挡体实时增量体素化

| 移动前（Before Move） | 移动后（After Move — 脏 Brick 实时重体素化） |
| :---: | :---: |
| ![Z3_Before](./assets/ES31_10_Z3_Dynamic_BeforeMove.png) | ![Z3_After](./assets/ES31_11_Z3_Dynamic_AfterMove.png) |

- **验收结论**：可移动橙色反光墙与蓝色遮挡柱位移后，CPU 自动检测脏 Brick 并在 GPU 侧增量重体素化（`BrickGI.VoxelizeAndCompact = 0.062 ms`），实时刷新间接光照与遮挡阴影。

---

### Zone 4：多柱廊场景（`PLANE_WEIGHTING` 抗转角渗色）

| Direct Only（走廊内部全黑） | Mobile BrickGI（暖色砂岩 + 远端蓝墙间接光 + 锐利柱缘） |
| :---: | :---: |
| ![Z4_Direct](./assets/ES31_12_Z4_Corridor_DirectOnly.png) | ![Z4_BrickGI](./assets/ES31_13_Z4_Corridor_BrickGI.png) |

- **验收结论**：纯直接光下几乎全黑的走廊被室外太阳光经砂岩墙与地板的弹射平滑照亮，远端蓝墙与 4 根柱子轮廓清晰、无转角渗色。

---

## 3. 显存占用实测（`BrickGI.DumpStats`）

| 资源名称 | 维度与格式 | 实测显存 | 备注 |
| :--- | :--- | ---: | :--- |
| `BrickGroupBitMask` | `32×64×8` (`PF_R32_UINT`) | `0.062 MB` | 核心 9 纹理 |
| `BrickTexture` | `128×128×32` (`PF_R16G16_UINT`) | `2.000 MB` | 核心 9 纹理 |
| `BrickBitMask` | `64×128` (`PF_R32_UINT`) | `0.031 MB` | 核心 9 纹理 |
| `BrickOpacityAtlas` | `512×512×8` (`PF_G8`) | `2.000 MB` | 核心 9 纹理 |
| `BrickMappingAtlas` | `512×512×8` (`PF_R32_UINT`) | `8.000 MB` | 核心 9 纹理 |
| `VisFacesAlbedoAtlas` | `1024×1024` (`PF_R32_UINT`) | `4.000 MB` | 核心 9 纹理 |
| `VisFacesNormalAtlas` | `1024×1024` (`PF_R32_UINT`) | `4.000 MB` | 核心 9 纹理 |
| `VisFacesLightingAtlas` | `1024×1024` (`PF_FloatR11G11B10`) | `4.000 MB` | 核心 9 纹理 |
| `VisFacesEmissiveAtlas` | `1024×1024` (`PF_FloatR11G11B10`) | `4.000 MB` | 核心 9 纹理 |
| **核心 9 纹理合计** | **精确对齐论文 28 MB 布局** | **`28.094 MB`** | **`29,458,432 bytes`** |
| `VisFacesDirectAtlas` | `1024×1024` (`PF_FloatR11G11B10`) | `4.000 MB` | 辅助分离直接光缓存（见 T-102 优化项） |
| Screen Probe & History | `1280×720` / `80×45` ProbeGrid | `11.522 MB` | 视口相关（见 T-101 半分优化项） |

---

## 3.5 双管线全量稳定性与物理正确性定量核验（8 项自动化断言）

在持久化关卡 `/Game/Maps/L_BrickGI_Test.umap` 上同时运行 **Mobile Deferred (`PCD3D_ES3_1`)** 与 **Desktop Deferred (`PCD3D_SM6`)** 全量核验套件：

| # | 核验项目 | Mobile Deferred (`PCD3D_ES3_1`) | Desktop Deferred (`PCD3D_SM6`) | 结论 |
| :---: | :--- | :--- | :--- | :---: |
| **1** | **纯间接光（`DebugView 1`）连续 8 帧逐帧抖动**<br>（跨完整 2 轮 4 帧 QuarterRate 周期，无直接光稀释） | 逐帧 MAE = `0.189 ~ 0.207 / 255`<br>（**0.081%**），全部 **P99 = 1.0 / 255** | 逐帧 MAE = `0.268 ~ 0.282 / 255`<br>（**0.111%**），全部 **P99 = 2.0 / 255** | **PASS** |
| **2** | **最终画面稳态 & 长时程收敛（+45 帧）** | 稳态 `T0-T3 MAE = 0.248 / 255`；单→多弹射切换后单调收敛至平衡态（`139.70 -> 145.44`，零发散） | 稳态 `T0-T3 MAE = 0.288 / 255`；单调收敛（`136.88 -> 142.97`，零发散） | **PASS** |
| **3** | **Cornell 双侧红/绿色溢物理方向性**（纯间接光） | 左侧红偏 **`+24.1`**，右侧绿偏 **`+17.3`** | 左侧红偏 **`+23.8`**，右侧绿偏 **`+16.5`** | **PASS** |
| **4** | **1-Bounce 与 Multi-Bounce 物理能量增益**（暗背墙） | Direct `0.44` → 1-Bounce `73.43` → Multi-Bounce **`111.93`**（**+52.4%**） | Direct `0.44` → 1-Bounce `76.27` → Multi-Bounce **`114.80`**（**+50.5%**） | **PASS** |
| **5** | **体素 6 面法线真值（`DebugView 5`）** | `-X / +Y / -Y / +Z / -Z` 五向法线 100% 精确 | 五向法线 100% 精确 | **PASS** |
| **6** | **Zone 2 `0.5 m` 薄墙防漏光** | 全帧均值 `[2.48, 4.91, 7.35]`（`B > G > R`，仅含室内蓝灯内部弹射，零外侧橙/太阳漏光） | 全帧均值 `[2.67, 5.27, 7.99]`（纯室内蓝灯弹射，零外侧漏光） | **PASS** |
| **7** | **Zone 3 动态物体重体素化 & 旧位置残留清理**（纯间接光） | 移动前左暖偏 **`+68.5`** → 移动后右暖偏 **`+40.0`**（旧位置零鬼影） | 移动前左暖偏 **`+68.7`** → 移动后右暖偏 **`+38.7`**（旧位置零鬼影） | **PASS** |
| **8** | **相机平移 + 旋转运动与反遮挡恢复** | 运动中无黑斑/NaN/过曝，停稳后 **`End->Settled MAE = 0.43 / 255`** | 运动中平滑无伪影，停稳后 **`End->Settled MAE = 1.28 / 255`** | **PASS** |
| **9** | **双管线跨端一致性（ES3_1 vs SM6 纯间接光）** | `ES31 [206.97, 197.84, 174.19]` vs `SM6 [207.27, 198.06, 175.00]` → **全帧 `MAE = 0.88 / 255`（0.34%）** | — | **PASS** |

---

## 4. GPU 逐 Pass 实测数据（UE 5.8.4 `ProfileGPU`，RTX 5080, 1280×720）

### 4.1 四种运行工况总耗时对比

| 工况 | Mobile Deferred (`PCD3D_ES3_1`，ADR-009/010 最终版) | Desktop Deferred (`PCD3D_SM6` 基线) |
| :--- | ---: | ---: |
| 稳态 · Radiosity OFF（1/4 速率） | **`0.124 ms`** | **`0.127 ms`** |
| 稳态 · Radiosity ON（1/4 速率） | **`0.349 ms`** | **`0.359 ms`**\* |
| 稳态 · Radiosity ON（全速率） | **`0.308 ms`** | **`0.359 ms`** |
| **动态物体移动（实时重体素化 + Radiosity ON）** | **`0.393 ms`** | **`0.415 ms`** |

*\* Desktop SM6 在 `STEADY_STATE_RADIOSITY_ON_QUARTER_RATE` 采样帧恰好无新上传（纯 `FinalGather = 0.115 ms`），完整光照注入帧数据取自相邻 `FULL_RATE` 帧（`0.359 ms`）。*

### 4.2 最重动态帧（`DYNAMIC_REVOXELIZE_ACTIVE`）逐 Pass 拆解

| 阶段 / RDG Pass | Mobile ES3_1 (ms) | Desktop SM6 (ms) |
| :--- | ---: | ---: |
| **Stage 1: `BrickGI.VoxelizeAndCompact`** | **`0.065 ms`** | **`0.065 ms`** |
| **Stage 2: `BrickGI.LightingInjection`** | **`0.210 ms`** | **`0.241 ms`** |
| ├─ `BrickDirectLighting` | `0.020 ms` | `0.018 ms` |
| └─ `BrickRadiosity` | `0.172 ms` | `0.207 ms` |
| **Stage 3: `BrickGI.FinalGather`** | **`0.116 ms`** | **`0.106 ms`** |
| ├─ `TraceScreenProbesHDDA` | `0.030 ms` | `0.023 ms` |
| ├─ `FilterScreenProbes`（ADR-009 新增） | `0.005 ms` | — |
| ├─ `IntegrateScreenProbes` | `0.029 ms` | `0.028 ms` |
| ├─ `TemporalDenoise` | `0.015 ms` | `0.014 ms` |
| └─ 其余（Generate / Reproject / Mipmap / Copy / Composite） | `0.037 ms` | `0.041 ms` |
| **`MobileBrickGI` 总计** | **`0.393 ms`** | **`0.415 ms`** |

---

## 5. 一键复现命令

```powershell
# 1. 编译插件与测试工程（UE 5.8.4）
F:\DCProject\DCEngine\Engine\Build\BatchFiles\Build.bat BrickGIProjectEditor Win64 Development -Project="f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" -NoHotReloadFromIDE -WaitMutex -FromMsBuild

# 2. 重新生成持久化测试关卡 /Game/Maps/L_BrickGI_Test.umap
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject -ExecutePythonScript=f:\Workspace\GeminiTest\BrickGIProject\Scripts\generate_brickgi_test_map.py -unattended -nosound -NoSplash

# 3. 运行移动端延迟预览（PCD3D_ES3_1）全自动截屏 + 连续帧稳定性 + ProfileGPU 基准
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test -game -FeatureLevelES31 -ResX=1280 -ResY=720 -Windowed -BrickGIBench -unattended -nosound -NoSplash -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_ES31.log
```

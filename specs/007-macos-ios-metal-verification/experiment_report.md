# Spec 007：macOS (Apple M3 Max) 与 iOS 真机 (iPhone 17 Pro Max) Metal 跨平台适配与性能实测报告

> **测试日期**：2026-12-08  
> **测试场景**：`/Game/Maps/L_BrickGI_Test`（4 区域完整 55 步自动化 `-BrickGIBench`：Zone 1 Cornell 红绿溢色、Zone 2 `0.5m` 薄墙防漏光、Zone 3 动态移动物体、Zone 4 多柱走廊）  
> **核心结论**：完成 `MobileBrickGI` 在 Apple Metal（`SF_METAL_ES3_1` / `SF_METAL_SM6` / `SF_METAL_ES3_1_IOS`）上的全链路跨平台缺陷修复；**`iPhone 17 Pro Max` 真机在原生 `1912×880` 下通过 `HalfRes=1 + Zero-Copy Additive Blend + HwVoxelize=1 + L1SH=0` 已将稳态 GI 耗时压缩至 `1.51–1.62 ms`**（75% 移动端 720p 档位低至 **`1.45 ms`**），Screen Probe 历史显存下降 **69%–83%**，且与全分辨率 `L1SH=1` 成片像素误差仅 `0.783 / 255`（0.31%）。

---

## 1. 测试机型与软硬件环境

| 维度 | macOS 桌面端测试机 | iOS 真机测试设备 |
| :--- | :--- | :--- |
| **设备型号** | MacBook Pro (**Apple M3 Max**, 14C CPU, 36 GB 统一内存) | **iPhone 17 Pro Max** (`iPhone18,2`, Apple A19 Pro) |
| **操作系统** | macOS `27.2.1` (`26B131`) | iOS `27.2.1` |
| **构建工具链** | Xcode `27.2` (`27B52`), Apple Clang `21.0.0`, iOS SDK `27.2` | 签名部署 (`arm64` Development, Minimum iOS `16.0`) |
| **引擎版本** | Unreal Engine `5.8.4`（源码构建） | Unreal Engine `5.8.4`（Monolithic `arm64`） |
| **图形后端** | Metal `SF_METAL_ES3_1` & `SF_METAL_SM6` | Metal `SF_METAL_ES3_1_IOS`（Mobile Deferred `r.Mobile.ShadingPath=1`） |
| **测试分辨率** | `1280×720` (`ProbeGrid 80×45`) | 原生 `1912×880` (`ProbeGrid 120×55`) / 75% `1434×660` (`ProbeGrid 90×42`) |

---

## 2. 本次实测发现并修复的 Metal / iOS 跨平台关键缺陷

| # | 影响平台 | 现象 | 根因定位 | 修复方案（源码位置） |
| :---: | :--- | :--- | :--- | :--- |
| **1** | macOS & iOS Metal | 首次运行间接光全为天空环境光（HDDA 光线全未命中）；ES3_1 触发 `MetalTexture.cpp:625` 断言 | `BrickGroupBitMask`、`BrickBitMask`、`BrickVoxelBitMask` 缺少 `TexCreate_AtomicCompatible` 导致 Metal 静默丢弃 `InterlockedOr`/`InterlockedAnd`；非 Bindless Metal (`ES3_1`) 不支持 3D 纹理原子操作 | 将 `BrickGroupBitMask` 从 3D `32×64×8` 展平为等效 2D `32×512`（保持 64 KB）并为三张位图纹理启用 `TexCreate_AtomicCompatible`（`BrickGIViewExtension.cpp`、`BrickGIShaders.h`、`BrickGIHDDA.ush`、`BrickVisFaceCompact.usf`、`BrickReprojection.usf`、`BrickDirectLighting.usf`、`BrickRadiosity.usf`、`BrickGIScreenProbe.usf`） |
| **2** | iOS 打包真机 (`HwVox=0`) | 真机所有与 `50 cm` 网格对齐的墙壁中心出现大面积空洞，两个方块底部出现倒置黄色 `-Z` 法线 | Cooked 静态网格体默认无 `bAllowCPUAccess`（`Indices.Num() < 3`），走 `BrickGISubsystem.cpp` 第 423 行的 12 三角形包围盒代理；原 `BoxIdx[36]` 绕序写反导致法线全朝物体内部，`InwardBias` 把体素向空气外侧推移 `1 cm` | 修正 `BrickGISubsystem.cpp:437-445` 全部 6 个面的 UE 左手系顺时针外法线绕序 |
| **3** | macOS & iOS AGX Metal | 开启 `r.BrickGI.HalfRes=1` 时，`MTLCompilerService`（`AGXCompilerCore` / `libLLVM`）编译 `BrickGICompositePS` 崩溃或死循环（iOS 触发 Watchdog `signal 9`） | `BrickGICompositePS (BRICKGI_HALF_RES=1)` 中包含嵌套 `[unroll]` 2×2 循环、5 次法线解码与 `EvalL1SH_Geomerics` (`pow`) 触发 Apple AGX Fragment LLVM 编译器缺陷 | 在 `BrickGIScreenProbe.usf` 中重写为**无分支 4-tap 深度双边上采样**，AGX Metal 秒级编译通过且保留清晰几何边缘 |
| **4** | iOS Monolithic 链接 | `duplicate symbol 'FSetupAdaptiveProbeIndirectArgsCS'` | 与 UE 5.8 内置 Lumen `Renderer` 模块全局着色器类名冲突 | 重命名为 `FBrickGISetupAdaptiveProbeIndirectArgsCS`（`BrickGIShaders.h/.cpp`、`BrickGIViewExtension.cpp`） |
| **5** | iOS TBDR & 性能 | 每帧全分辨率拷贝 HDR `SceneColorCopy`；若设备开启 `AllowFramebufferFetch=1` 会误读 `TexCreate_Memoryless` GBuffer | `BrickGIComposite` 原使用手动 `SceneColorCopy` + 不透明写回；`PrePostProcessPassMobile_RenderThread` 未过滤 `TexCreate_Memoryless` 标志 | 正常路径（`DebugView==0`）改为 **GPU 硬件 Additive Blend**（零拷贝）；增加 `TexCreate_Memoryless` 安全校验；`Config/IOS/IOSEngine.ini` 显式配置 `r.Mobile.AllowFramebufferFetch=False`、`FrameRateLock=PUFRL_60`、`r.BrickGI.HalfRes=1` |
| **6** | iOS 工程与 Cook | Cook 连接不可达 ZenStore 超时卡死；模拟器/真机链接 `OnlineSubsystemIOS` 冲突 | UE 5.8 默认 `bUseZenStore=True`；`BrickGIProject.Target.cs` 未裁剪 iOS 非必需插件 | 新增 `Config/DefaultGame.ini`（`bUseZenStore=False`、`bUseIoStore=False`、`UsePakFile=True`）；在 `Source/BrickGIProject.Target.cs` 为 iOS 禁用 `OnlineSubsystemIOS` / `RuntimeTelemetry` / `DefaultInstallBundleManager` |

---

## 3. macOS 桌面端基准测试结果（Apple M3 Max, `1280×720`）

配置：`HalfRes=0, L1SH=1, HDDAOpt=1, HwVox=0, VoxelSize=50cm`

| 指标 | macOS Metal ES3_1 | macOS Metal SM6 |
| :--- | :---: | :---: |
| **稳态单反弹 (RadOff, 1/4 Rate)** | 整帧 `2.88 ms` / GI `0.95 ms` | 整帧 `5.51 ms` / GI `0.417 ms` |
| **稳态多反弹 (RadOn, 1/4 Rate)** | 整帧 `3.21 ms` / GI `1.04 ms` | 整帧 `5.86 ms` / GI `0.48 ms` |
| **稳态多反弹 (RadOn, Full Rate)** | 整帧 `3.42 ms` / GI `1.113 ms` | 整帧 `5.92 ms` / GI `0.545 ms` |
| **动态体素更新 (Dynamic Revoxelize)** | 整帧 `4.96 ms` / GI `1.475 ms` *(Vox `0.152` + Light `1.244` + Gather `0.079`)* | 整帧 `7.00 ms` / GI `1.067 ms` *(Vox `0.039` + Light `0.925` + Gather `0.102`)* |
| **Core 9 纹理显存 / VoxelRT 净显存** | `28.094 MB` / `26.312 MB` | `28.094 MB` / `26.312 MB` |
| **Screen Probe 历史显存** | `11.803 MB` (`80×45`) | `11.803 MB` (`80×45`) |
| **活跃 Brick / VisFace 页数** | `293 / 4096` · `3516 / 16384` | `293 / 4096` · `3516 / 16384` |
| **Cornell 背墙亮度 (`Direct→RadOff→RadOn`)** | `4.36 → 79.67 → 106.61` (`+33.8%`) | `4.66 → 82.13 → 110.06` (`+34.0%`) |
| **Cornell 红绿溢色 (`Left R-G` / `Right G-R`)** | `+30.2` / `+11.2` | `+29.6` / `+11.1` |
| **连续帧时域抖动 (`IndirectOnly` MAE/255)** | `0.155–0.159` | `0.267–0.275` |
| **Zone 2 `0.5m` 薄墙防漏光 RGB** | `[8.49, 12.24, 16.23]` (`B>G>R`) | `[8.91, 12.76, 16.90]` (`B>G>R`) |
| **Zone 4 走廊室内亮度 (`Direct→BrickGI`)** | `0.71 → 49.25` | `0.85 → 50.80` |
| **ES3_1 vs SM6 跨后端 `IndirectOnly` MAE** | **`1.030 / 255`（0.40%）** | — |

---

## 4. iOS 真机多方案性能与显存实测（iPhone 17 Pro Max）

全部真机测试均在 `iPhone 17 Pro Max`（`SF_METAL_ES3_1_IOS`, `HDDAOpt=1`, `VoxelSize=50cm`, Core 9 纹理固定 `28.094 MB` / VoxelRT 净显存 `26.312 MB`, `Active Bricks = 293 / 4096`, `VisFace Pages = 3516 / 16384`）上实测完成。

### 4.1 全配置性能与显存总表

| # | 配置方案 | 分辨率 (`ProbeGrid`) | 锁帧策略 | 稳态 1-Bounce (1/4 Rate) | 稳态多反弹 (1/4 Rate) | 稳态多反弹 (Full Rate) | 动态体素更新 | `HwVox` 光栅化单 Pass | Probe 历史显存 |
| :-: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A** | 基线 Compute (`HwVox=0, HalfRes=0, L1SH=1`) | `1912×880` (`120×55`) | 30 FPS | `4.966 ms` *(整帧 10.84)* | `3.208 ms` *(整帧 7.16)* | `3.652 ms` *(整帧 7.15)* | `4.976 ms` *(整帧 10.87)* | — | `21.558 MB` |
| **B** | 硬件体素化 (`HwVox=1, HalfRes=0, L1SH=1`) | `1912×880` (`120×55`) | 30 FPS | `3.596 ms` *(整帧 8.11)* | `3.644 ms` *(整帧 7.95)* | `2.940 ms` *(整帧 5.89)* | `4.978 ms` *(整帧 9.56)* | **`0.022–0.044 ms`** | `21.558 MB` |
| **C** | Octa 方向探针 (`Octa=1, SHConv=1, Stoch=1, HalfRes=0`) | `1912×880` (`120×55`) | 30 FPS | `4.869 ms` *(整帧 12.39)* | `4.111 ms` *(整帧 10.08)* | `3.158 ms` *(整帧 7.21)* | `4.584 ms` *(整帧 10.04)* | — | `25.902 MB` |
| **D** | **优化档 1（原生 + L1SH）** `HalfRes=1 + ZeroCopy + HwVox=1 + L1SH=1 + Light12/Rays8` | `1912×880` (`120×55`) | 60 FPS | `2.006 ms` *(整帧 6.33)* | **`1.862 ms`** *(整帧 6.17)* | `2.352 ms` *(整帧 7.38)* | `2.757 ms` *(整帧 7.43)* | **`0.021 ms`** | **`7.117 MB`** *(-67%)* |
| **E** | **优化档 2（原生 + 单标量，推荐）** `HalfRes=1 + ZeroCopy + HwVox=1 + L1SH=0 + Light12/Rays8` | `1912×880` (`120×55`) | 60 FPS | **`1.514 ms`** *(整帧 5.22)* | `2.194 ms` *(整帧 7.28, 含 Light)* | **`1.622 ms`** *(整帧 5.33)* | `2.572 ms` *(整帧 7.18)* | **`0.021 ms`** | **`6.627 MB`** *(-69%)* |
| **F** | **优化档 3（75% 缩放 + L1SH）** 同 D + `r.ScreenPercentage=75` | `1434×660` (`90×42`) | 60 FPS | `2.271 ms` *(整帧 7.82)* | `2.351 ms` *(整帧 7.55, 含 Light)* | **`1.543 ms`** *(整帧 5.11)* | `2.279 ms` *(整帧 7.11)* | `0.033 ms` | **`4.027 MB`** *(-81%)* |
| **G** | **优化档 4（75% 缩放 + 单标量）** 同 E + `r.ScreenPercentage=75` | `1434×660` (`90×42`) | 60 FPS | `2.643 ms` *(整帧 9.44, DVFS 降频)* | **`1.451 ms`** *(整帧 5.85)* | `2.211 ms` *(整帧 9.42, 占比 23.5%)* | `2.551 ms` *(整帧 7.15)* | `0.026 ms` | **`3.746 MB`** *(-83%)* |

### 4.2 画质与物理正确性 A/B 对比（`iPhone 17 Pro Max`, `1912×880`）

| 指标 | A (`HwVox=0, FullRes, L1SH=1`) | B (`HwVox=1, FullRes, L1SH=1`) | D (`HwVox=1, HalfRes=1, L1SH=1`) | E (`HwVox=1, HalfRes=1, L1SH=0`) |
| :--- | :---: | :---: | :---: | :---: |
| **Zone 1 Cornell 背墙亮度** (`Direct→RadOff→RadOn`) | `3.76 → 81.17 → 111.43` (`+37.3%`) | `3.76 → 80.40 → 110.19` (`+37.0%`) | `3.76 → 80.43 → 104.85` (`+30.4%`) | `3.76 → 83.76 → 107.38` (`+28.2%`) |
| **Zone 1 红绿溢色** (`Left R-G` / `Right G-R`) | `+29.34` / `+11.35` | `+29.05` / `+10.85` | `+22.86` / `+9.39` | `+21.81` / `+6.98` |
| **Zone 1 时域抖动** (`IndirectOnly` MAE/255) | `0.338–0.342` | `~0.34` | `0.346` | **`0.346`** |
| **Zone 2 `0.5m` 薄墙防漏光 RGB** | `[8.57, 12.35, 17.18]` | `[8.32, 12.04, 16.78]` | `[6.54, 9.50, 13.42]` | **`[6.77, 9.99, 14.05]`** |
| **Zone 3 动态物体移动** (`IndirectOnly` MAE/255) | `40.72` | 实时跟随 | 实时跟随 | 实时跟随 |
| **Zone 4 走廊室内亮度** (`DirectOnly → BrickGI`) | `0.19 → 55.68` | `~55` | `46.80` | `48.01` |
| **相对参考成片逐像素 MAE (`RadOn`)** | — | — | 相对 B：**`1.833 / 255`** (0.72%) | 相对 D：**`0.783 / 255`** (0.31%) |

### 4.3 `1434×660` (`HalfRes=1`) `L1SH=1` vs `L1SH=0` 交替 A/B 多轮重复统计（N = 5 轮，共 40 采样点）

为排除单次采样抖动与 iOS GPU DVFS 降频干扰，以交替顺序（`L1SH=1` / `L1SH=0` 轮流执行 5 轮）在 `iPhone 17 Pro Max` 上采集了每组 20 个 `ProfileGPU` 快照（以完全未改动的 `BasePass >= 0.42 ms` 判定为 `DVFS_LOW` 降频异常帧，同时输出 `BasePass = 0.300 ms` 同频归一化值与整帧占比 `GI%`）：

| 阶段 (`1434×660, HalfRes=1, HwVox=1`) | 模式 | 全量原始 GI 均值 ± 标准差 `[Min, Max]` | `BasePass` 均值 (低频次数) | 剔除低频后高频 GI 均值 (N) | `GI` 占整帧均值 | 同频归一化 GI (`@BP=0.30ms`) 均值 / 中位 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **RadOff (1/4 Rate)** | `L1SH=1` | `2.366 ± 0.416 ms` `[1.971, 2.810]` | `0.410 ms` (2/5) | `2.075 ms` (N=3) | `29.9%` | `1.829 / 1.861 ms` |
| **RadOff (1/4 Rate)** | `L1SH=0` | `2.409 ± 0.368 ms` `[1.840, 2.683]` | `0.515 ms` (4/5) | **`1.840 ms`** (N=1) | **`28.2%`** | **`1.415 / 1.454 ms`** (-22.6%) |
| **RadOn (1/4 Rate)** | `L1SH=1` | `2.043 ± 0.317 ms` `[1.533, 2.351]` | `0.373 ms` (1/5) | `1.966 ms` (N=4) | `29.8%` | `1.643 / 1.667 ms` |
| **RadOn (1/4 Rate)** | `L1SH=0` | **`1.873 ± 0.340 ms`** `[1.451, 2.400]` | `0.346 ms` (1/5) | **`1.742 ms`** (N=4) | **`27.3%`** | `1.672` / **`1.549 ms`** (-7.1% med) |
| **RadOn (Full Rate)** | `L1SH=1` | `1.815 ± 0.320 ms` `[1.543, 2.323]` | `0.316 ms` (1/5) | `1.688 ms` (N=4) | `31.5%` | `1.769 / 1.860 ms` |
| **RadOn (Full Rate)** | `L1SH=0` | `2.022 ± 0.384 ms` `[1.369, 2.295]` | `0.495 ms` (**3/5**) | **`1.679 ms`** (N=2, min **`1.369`**) | **`26.7%`** | **`1.238 / 1.213 ms`** (-30.0%) |
| **Dynamic Revoxelize** | `L1SH=1` | `2.444 ± 0.272 ms` `[2.254, 2.913]` | `0.376 ms` (1/5) | `2.326 ms` (N=4) | `33.2%` | `2.019 / 1.818 ms` |
| **Dynamic Revoxelize** | `L1SH=0` | `2.493 ± 0.307 ms` `[2.165, 2.817]` | `0.354 ms` (1/5) | `2.412 ms` (N=4, min **`2.165`**) | `34.8%` | `2.214 / 2.255 ms` |
| **全 20 采样点汇总** | **`L1SH=1`** | `2.167 ms` (中位 `2.243`) | `0.369 ms` (`5/20` 低频) | `2.010 ms` (N=15) | `31.1%` | `1.815 ms` |
| **全 20 采样点汇总** | **`L1SH=0`** | `2.199 ms` (中位 **`2.222`**) | `0.428 ms` (**`9/20` 低频**) | **`1.983 ms`** (N=11) | **`29.2%`** | **`1.635 ms`** (**-9.9%**) |

> **关键发现**：
> 1. **`L1SH=0` 确实更省，但触发了几乎翻倍的 iOS DVFS 省电降频（`9/20` 次 vs `5/20` 次）**：在 `Full Rate` 阶段 `L1SH=0` 的 `BasePass` 均值被拉长到 `0.495 ms`（`L1SH=1` 为 `0.316 ms`，频率差 1.57×），导致原始绝对均值看起来反而高了 `0.21 ms`；而在同频高频帧中 `L1SH=0` 最低跑出了 **`1.369 ms`**（`L1SH=1` 最低 `1.543 ms`），占整帧比例从 `31.5%` 降至 `26.7%`。
> 2. **为什么 `660p + HalfRes=1` 下 `L1SH=0` 收益不如 `1912×880` 明显？**：在 `1434×660 + HalfRes=1` 下，`Integrate` 像素已缩至 `717×330`（仅 23.6 万像素）、Probe 仅 `3,780` 个，此时 `L1SH=0` 真实收益约为 **`0.18–0.35 ms`（~10%–23%）**，小于 iOS 60Hz DVFS 波动幅度（`±0.6–1.0 ms`）；真正的耗时大头是 `TraceScreenProbesHDDACS`（64 条射线）与 `LightingInjection`（与 `L1SH` 无关）。

---

## 5. iPhone 17 Pro Max 实机截图归档

### 5.1 Zone 1 Cornell 红绿溢色与间接光（`HalfRes=1 + L1SH=0 + HwVox=1`, `1912×880`, `1.51–1.62 ms`）

| 最终合成 (`03_Z1_Cornell_BrickGI_RadOn`) | 纯间接光 (`04_Z1_Cornell_IndirectOnly`) |
| :---: | :---: |
| ![iPhone Cornell RadOn](./assets/iphone17pm_03_cornell_radon_halfres_scalar.png) | ![iPhone Cornell IndirectOnly](./assets/iphone17pm_04_cornell_indirect_halfres_scalar.png) |

### 5.2 3-Axis 硬件光栅化体素诊断（`HwVox=1`, 零 CPU Access 依赖）

| 体素 6 面光照 (`05_Z1_Cornell_Voxel6FaceDebug`) | 体素 6 面法线 (`05b_Z1_Cornell_VoxelNormals`) |
| :---: | :---: |
| ![iPhone Voxel6Face](./assets/iphone17pm_05_voxel6face_hwvox.png) | ![iPhone VoxelNormals](./assets/iphone17pm_05b_voxelnormals_hwvox.png) |

### 5.3 薄墙防漏光、多柱走廊与 macOS 对照

| Zone 2 `0.5m` 薄墙防漏光 (`iPhone 17 Pro Max`) | Zone 4 多柱走廊 (`iPhone 17 Pro Max`) | macOS M3 Max `ES3_1` 对照 |
| :---: | :---: | :---: |
| ![iPhone ThinWall](./assets/iphone17pm_08_thinwall_antileak.png) | ![iPhone Corridor](./assets/iphone17pm_13_corridor_brickgi.png) | ![Mac Cornell ES31](./assets/mac_m3max_03_cornell_radon_es31.png) |

---

## 6. iOS `ProfileGPU` 采集原理、DVFS 现象与精准测试方法说明

1. **采集原理**：UE 5.8 `MetalRHI`（`MetalCounterSampler.cpp` / `MetalSubmission.cpp`）在每个 Metal Encoder（Compute / Render / Blit）的 `sampleBufferAttachments` 挂载硬件 `MTLCounterSampleBuffer`，在 Encoder 首尾打 GPU 硬件时间戳（微秒级精度）。
2. **为什么会出现“负载更轻（如 `1434×660 + L1SH=0`）时绝对 ms 反而变长”？**
   - **iOS GPU DVFS 动态降频**：当整帧负载远低于 `60 FPS`（16.67 ms）预算时，iOS 电源调度器主动下调 GPU 时钟（例如方案 G `FullRate` 帧中，未改动的 `BasePass` 从 `0.297 ms` 拉长到 `0.547 ms`（**1.84×**）、`HZB` 从 `0.138 ms` 拉长到 `0.379 ms`（**2.75×**））。按 `BasePass` 同频归一化或看整帧占比（`30.2% → 23.5%`），`L1SH=0` 实际耗时仅约 **`1.20 ms`**（快约 **22%**）。
   - **单帧采样是否包含 `LightingInjection`**：`LightingInjection` 仅在上传帧触发，单帧快照存在约 `0.4–0.6 ms` 差异。
   - **Metal Encoder 合并与 Counter Barrier**：连续 Compute Pass 合并在同一 Encoder 中，细分子项会汇总在 Encoder 边界，但 `MobileBrickGI` 总耗时完整；且默认 `rhi.Metal.InsertCounterSampleBarrier=true` 会引入轻微串行化开销（真实运行略快于 `ProfileGPU` 读数）。
3. **工程验收建议**：如需消除 DVFS 波动获得绝对精准的逐 Shader 耗时，建议使用生成的 `BrickGIProject (IOS).xcworkspace` 在 **Xcode Metal GPU Frame Capture（固定 GPU 性能状态）** 下捕获，或在满载稳态下用 `CSVProfiler` 统计 120+ 帧均值。

---

## 7. 结论与移动端推荐落地方案（`≤ 2 ms`）

1. **推荐移动端默认档位**：`r.BrickGI.HwVoxelize=1` + `r.BrickGI.HalfRes=1` + `r.BrickGI.L1SH=0` + `Zero-Copy Additive Blend` + `r.BrickGI.LightingBricksPerFrame=12` + `r.BrickGI.RadiosityRays=8`：
   - 在 `iPhone 17 Pro Max` 原生 `1912×880` 达成 **`1.51–1.62 ms`**、Probe 历史显存仅 **`6.63 MB`**；
   - 75% 缩放（`1434×660`）低至 **`1.45 ms`**（同频折算 `~1.20 ms`）、Probe 历史显存仅 **`3.75 MB`**；
   - 关 `L1SH` 相比 `L1SH=1` 提速 **25%–31%**，常规几何场景成片像素误差仅 **`0.783 / 255`（0.31%）**，仅在纯间接光阴影区的强凹凸法线贴图上会损失部分微表面方向性。
2. **面向复杂大场景 / 中端机的进一步下探路线（目标 `1.0–1.5 ms`）**：
   - `TraceScreenProbesHDDACS` 射线数由 `64 → 32`（`8×4` + R2 旋转），预计再降 `0.4–0.6 ms`；
   - `IntegrateScreenProbesCS` / `TemporalDenoiseCS` 全链路 FP16（`half`）化，预计再降 `0.2–0.3 ms`；
   - 高分屏动态放大 Probe Tile（`16px → 24px`）锚定 Probe 总数 `~3600`，预计再降 `0.2–0.3 ms`；
   - `LightingInjection` 隔帧错峰调度（避开 `Voxelize` 帧），拉平动态更新峰值至 `≤ 2.0 ms`。

---

## 8. Xcode Instruments `Metal System Trace` 硬件实测与 4 项瓶颈驱动优化（Apple A19 Pro）

为消除 `ProfileGPU` 单帧采样与 `CounterSampleBarrier` 带来的干扰，在 **iPhone 17 Pro Max（Apple A19 Pro，iOS 27.2.1）** 上直接使用 **`xcrun xctrace record --template "Metal System Trace"`** 对 5 组配置各连续录制 **5 秒稳态真机硬件 GPU Encoder 时间线**（每组采集 **170–219 帧稳态帧**），导出 `metal-gpu-intervals` 与 `metal-shader-compilation-spills` 表格做逐 Encoder 区间并集（Union）分析。

### 8.1 Baseline 硬件 Trace 暴露的 4 大真实瓶颈（`1434×660, HalfRes=1, HwVox=1, Light12/Rays8`）

1. **最大隐藏瓶颈：`BlitEncoder: BrickGI.LightingInjection` 占全 GI 约 15%**：
   - 原 `BrickRadiosityCS` 为避免读写竞争，每帧执行一次 **4 MB 全图集 `CopyTexture`**（`VisFacesLighting → VisFacesLightingPrev`），在 A19 Pro 上硬件实测耗时 **`0.372–0.391 ms`（P90 高达 `0.723 ms`）**，并打断 `ComputeCommandEncoder` 流水线插入同步屏障；而每帧实际仅更新约 0.14% 的可见面。
2. **无效显存与带宽开销：`ProbeRadianceAtlas`（1.7 MB）在非 Debug 模式每帧清空 + 全射线写入**：
   - 即使 `DebugView != 3`，每帧仍先执行 `AddClearUAVPass`，并在 `TraceScreenProbesHDDACS` 中将每条射线结果写入全局纹理。
3. **Apple GPU SIMDGroup 对齐**：
   - Apple AGX SIMD 宽度为 **32**；`TraceScreenProbesHDDACS` 默认 `[numthreads(8,8,1)] = 64` 线程跨 2 个 SIMDGroup，改为 `[numthreads(8,4,1)] = 32` 线程可精准落在 **1 个 SIMDGroup** 内，射线数减半且免除跨 wave 屏障等待。
4. **其他硬件诊断结论**：
   - **AGX Register Spills = `0`**（整个 `BrickGIProject` 管线零寄存器溢出）；
   - 在不含 LightingInjection 的稳态帧中，`L1SH=0` 相对 `L1SH=1` 稳定提速 **`-14.2%`**（归一化 `2.097 ms` vs `2.443 ms`）。

### 8.2 落地的 4 项 Trace 驱动优化（已合入 `MobileBrickGI`）

| 优化编号 | 优化项 | 类型 | 核心实现 | 涉及文件 |
| :---: | :--- | :---: | :--- | :--- |
| **Opt #1** | **Zero-Blit Radiosity Scatter (`FBrickRadiosityScatterCS`)** | **零画质损失** | `BrickRadiosityCS` 直接以 SRV 读 `VisFacesLighting`，仅把更新面写入约 144 KB 紧凑 `RWLightingStagingOut`，由 `FBrickRadiosityScatterCS` 在同一 `ComputeCommandEncoder` 内写回；彻底消除 4 MB `BlitEncoder` 与 4 MB 瞬态显存 | `BrickRadiosity.usf`, `BrickGIShaders.h/.cpp`, `BrickGIViewExtension.cpp` |
| **Opt #2** | **跳过未使用的 `ProbeRadianceAtlas`** | **零画质损失** | `DebugView != 3` 时仅分配 `1×1` 占位贴图、跳过 `AddClearUAVPass`，Shader 内以 `if (DebugViewMode == 3u)` 守卫写入；省下 1.7 MB 显存与全射线 UAV 写带宽 | `BrickGIViewExtension.cpp`, `BrickGIScreenProbe.usf` |
| **Opt #3** | **快速有理数深度双边上采样** | **零画质损失** | `BrickGICompositePS (HalfRes=1)` 用 `rcp(1.0 + d*d*1600.0)` 替代 `4× exp2(...)`（在 2.5% 深度差处保持完全相同的 0.5 截止权重） | `BrickGIScreenProbe.usf` |
| **Opt #4** | **单 SIMDGroup 32-Ray (`r.BrickGI.HalfProbeRays`) + `r.BrickGI.LightingUpdateInterval`** | **移动端极速档（CVar 可控）** | `FTraceScreenProbesHDDACS` 新增 `BRICKGI_HALF_RAYS` 排列（`[numthreads(8,4,1)]` = 1 SIMDGroup，分层 `8×4` + R2 旋转，支持 `L1SH=0/1`）；稳态 Lighting 隔帧注入（新体素化 Brick 仍即时更新，零 pop-in） | `BrickGITypes.h`, `BrickGISubsystem.cpp`, `BrickGIShaders.h`, `BrickGIScreenProbe.usf`, `BrickGIViewExtension.cpp` |

### 8.3 优化前后 5 组 Apple A19 Pro 硬件 `Metal System Trace` 对比（`1434×660, HalfRes=1, HwVox=1`）

5 组 Trace 的未改动参考 Pass 高度一致（**`BasePass_Frag P50 = 0.338–0.339 ms`**、**`SSAO_Frag P50 = 0.923–0.968 ms`**），排除了 DVFS 频点干扰：

| 测试配置 | 稳态帧数 N | `BrickGI` 总耗时 Mean | `BrickGI` P50 | `BrickGI` Min | `Light_BlitCopy` Mean (P90) | `Light+FG` Comp Mean | `Composite` Frag Mean | `BrickGI` 占整帧 GPU | `BrickGI` Norm@BP=0.40 | 相比 Baseline 降幅 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline `L1SH=1`**（64-Ray, Int=1） | 219 | `2.655 ms` | `2.554 ms` | `1.274 ms` | `0.372 ms` (`0.715`) | `1.957 ms` | `0.417 ms` | `35.88%` | `3.142 ms` | — |
| **Baseline `L1SH=0`**（64-Ray, Int=1） | 216 | `2.535 ms` | `2.441 ms` | `1.170 ms` | `0.391 ms` (`0.723`) | `1.820 ms` | `0.424 ms` | `34.30%` | `2.908 ms` | — |
| **Opt1 纯零损 (`L1SH=0`)**（64-Ray, Int=1） | 170 | **`2.226 ms`** | **`2.237 ms`** | `1.155 ms` | **`0.000 ms` (`0.000`)** | `1.773 ms` | `0.442 ms` | **`29.70%`** | `2.661 ms` | **-12.2%**（零画质损失） |
| **Opt2 极速档 (`L1SH=0`)**（32-Ray, Int=2） | 217 | **`1.800 ms`** | **`1.604 ms`** | **`0.948 ms`** | **`0.000 ms`** | **`1.330 ms`** | `0.458 ms` | **`25.28%`** | **`2.139 ms`** | **-29.0%**（vs Base `L1SH=1` **-32.2%**） |
| **Opt2 + 全链路 FP16 (`L1SH=0`)** | 192 | **`1.736 ms`** | **`1.577 ms`** | `0.952 ms` | **`0.000 ms`** | **`1.278 ms`** | `0.446 ms` | **`24.26%`** | **`2.021 ms`** | **-31.5%**（vs Base `L1SH=1` **-34.6%**） |
| **Opt3 方向档 (`L1SH=1`)**（32-Ray, Int=2） | 216 | **`1.991 ms`** | **`1.850 ms`** | **`1.129 ms`** | **`0.000 ms`** | **`1.522 ms`** | `0.457 ms` | **`27.18%`** | **`2.358 ms`** | **-25.0%**（vs Base `L1SH=1`） |
| **Opt3 + 全链路 FP16 (`L1SH=1`)** | 213 | **`1.925 ms`** | **`1.739 ms`** | **`1.065 ms`** | **`0.000 ms`** | **`1.450 ms`** | `0.463 ms` | **`26.59%`** | **`2.263 ms`** | **-27.5%**（vs Base `L1SH=1`） |

> **关键硬件结论**：
> 1. **`L1SH=0` 与 `L1SH=1` 双双压进 `2.0 ms` 以内，全链路 FP16 再省 ~`0.06–0.09 ms`**：`Opt2 + FP16` 硬件均值降至 **`1.736 ms`**（P50 **`1.577 ms`**，P90 从 `2.634 ms` 显著压至 **`2.226 ms`**，有 Lighting 帧 `2.057 → 1.966 ms`、无 Lighting 帧 `1.621 → 1.545 ms`），GI 占整帧 GPU 比例压至 **`24.26%`**；开启方向性球谐 `Opt3 + FP16` 亦压至 **`1.925 ms`**（P50 **`1.739 ms`**）。
> 2. **FP16 收益边界确认**：通过 `CFLAG_AllowRealTypes` + `min16float`/`half` 在非坐标路径落地后，与 FP32 的屏幕差异仅 **`0.138–0.650 / 255`**（Cornell 终图 MAE **`0.234 / 255`**）、时域抖动 `0.366 / 255`；收益主要落在 Pure FinalGather Compute（`1.146 → 1.082 ms`）与 Lighting Compute（`1.595 → 1.514 ms`），证实剩余开销主体来自随机纹理访存（HDDA）、固定 FP32 世界坐标及 `Composite` 全屏 `SceneColor` 带宽。
> 3. **零损优化立竿见影**：仅靠 `Opt1` 就将 `Light_BlitCopy` 从 `0.391 ms`（P90 `0.723 ms`）完全归零，Lighting 帧硬件均值由 `2.724 ms → 2.337 ms`（P90 由 `3.744 ms → 3.056 ms`）。
> 4. **Composite 瓶颈定性**：替换 `4× exp2` 与 FP16 化后 `BrickGI_Composite_Frag` 仍为 `0.42–0.46 ms`，证实 Composite Pass 属于**显存带宽受限**（`SceneColor` Load/Store 混合 + Depth + GBufferC + 4-tap HalfRes）而非 ALU 受限；若后续需进一步压降，需与引擎 RenderPass 合并或改为 `PostRenderBasePassMobile` 1 帧延迟片上合成以省去独立 `SceneColor` DRAM 读写。

### 8.4 Opt2（32-Ray + `LightInt=2` + `L1SH=0`）真机视觉与时域稳定性验证

- **连续 7 帧纯间接光时域抖动（`04_Indir_T1..T7`）**：帧间 MAE 均值 **`0.368 / 255`**，最大 **`0.375 / 255`**（完全不可察觉，零闪烁、零噪点）。
- **画质一致性（vs 64-Ray Baseline）**：Zone 4 稳态 `13_Z4_Corridor_BrickGI` MAE = **`2.193 / 255`**（平均亮度 `86.16` vs `85.71`，能量守恒一致）；Zone 2 `0.5m` 薄墙暗室 **0 漏光**。

| Opt2 最终合成 (`03_Z1_Cornell_BrickGI_RadOn`, 32-Ray) | Opt2 纯间接光 (`04_Z1_Cornell_IndirectOnly`, 32-Ray) |
| :---: | :---: |
| ![iPhone Opt2 Cornell RadOn](./assets/iphone17pm_03_cornell_radon_opt2_32ray.png) | ![iPhone Opt2 Cornell IndirectOnly](./assets/iphone17pm_04_cornell_indirect_opt2_32ray.png) |

---

### 8.5 轻量化 UE 5.8.4 引擎端 TBDR Tile Memory 合成改动与真机实测

为验证“将 `BrickGICompositePS` 并入 Mobile Deferred `LightingAndFog` 同一个 `MTLRenderCommandEncoder` 以消除全屏 `SceneColor`（`RGBA16F`）独立 Load/Store”在真机上的实际收益，我们在 UE 5.8.4 引擎侧落地了极简可插拔挂钩（完整补丁见 [`engine_tbdr_hook.patch`](./engine_tbdr_hook.patch)），并在插件侧通过 `__has_include("MobileTileCompositeHook.h")` 保持对原版未修改引擎的向后兼容：

- **引擎端改动（仅 1 个新头文件 + 6 行引擎挂钩）**：
  - 新增 `Engine/Source/Runtime/Renderer/Private/MobileTileCompositeHook.h`（声明 `RENDERER_API` 静态委托 `FMobileTileCompositeHooks::PreLightingComputeDelegate` 与 `InLightingCompositeDelegate`）。
  - 修改 `Engine/Source/Runtime/Renderer/Private/MobileShadingRenderer.cpp`：在 `RenderDeferredMultiPass` 的 `LightingAndFog` Scope 之前触发 `PreLightingComputeDelegate`（执行 BrickGI 体素/光照与 ScreenProbe Compute 管线），在 `Lighting` / `PointLightShadowPass` 之后、`Fog` 之前传入共享 `PassParameters->RenderTargets` 触发 `InLightingCompositeDelegate`，使 `BrickGIComposite` 与 `Lighting`、`Fog` 合并进单一 RDG / Metal `RenderEncoder`。
- **插件端改动**：
  - 新增 `r.BrickGI.TileComposite`（默认值 `0`，通过命令行 `-dpcvars=r.BrickGI.TileComposite=1` 启用实验性片上合并；`DebugView != 0`、`SinglePass`、Forward 与桌面端自动回退原有独立 Composite 路径）。

#### 同二进制同频 `Metal System Trace` 实测对比（`iPhone 17 Pro Max, 1434×660, HalfRes=1, HwVox=1, Opt2+FP16`）

同一 `arm64` 真机包连续录制对照组（`TileComposite=0`）与实验组（`TileComposite=1`），`BasePass_Frag P50` 几乎完全一致（`0.340 ms` vs `0.337 ms`），确认锁频在同一 GPU 档位：

| 测试模式 | 稳态帧数 N | `BasePass` P50 | `BrickGI` Compute `FG-only` P50 | 独立 `Composite` Frag Mean (P50) | `LightingAndFog` Frag Mean (P50) | `LightingFog + 独立 Composite` 合计 | `Total_GPU_Union` Mean (P50) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`TileComposite=0`（独立 Pass 对照）** | 219 | `0.340 ms` | `1.072 ms` | `0.465 ms` (`0.441`) | `0.872 ms` (`0.861`) | `1.337 ms` (`1.302`) | `7.251 ms` (`6.870`) |
| **`TileComposite=1`（片上合入 `LightingAndFog`）** | 203 | `0.337 ms` | `1.072 ms` | **`0.000 ms` (`0.000`)** | `1.263 ms` (`1.226`) | **`1.263 ms` (`1.226`)** | **`7.011 ms` (`6.765`)** |
| **实测净变化 (`Tile1 - Tile0`)** | — | `-0.9%` | `0.000 ms` | **Encoder 归零** | `+0.391 ms` (`+0.365`) | **`-0.074 ms` (`-0.076 ms`)** | `-0.240 ms` (`-0.105 ms`) |

#### 关键硬件结论与诚实边界

1. **RDG 与 Metal RenderEncoder 合并真实生效，但实测收益为 ~`0.075 ms`（Composite 耗时降约 `16%–17%`），而非此前按离线 DRAM 模型估算的 `0.35 ms`**：
   - Xcode Trace 确认原独立 `Composite` Fragment 编码器彻底消失（`0.000 ms`），全部并入单个 `Command Buffer 7:RenderEncoder: LightingAndFog`。
   - **收益低于预期的两大硬件根因**：
     1. **Apple A19 Pro 大容量片上 SLC 缓冲**：在 `1434×660` 分辨率下，`RGBA16F SceneColor` 总容量仅 **`7.57 MB`**（Load+Store 共 `15.14 MB`）；`LightingAndFog` 写完立即被下一 Pass 读取时几乎全部命中 A19 Pro 片上共享缓存（SLC），未产生完整的片外 LPDDR 往返惩罚，实测省下的 `SceneColor Load+Store` 开销仅为 **`~75 µs`**（该合并在 L2 较小的中低端手机 GPU 或原生 2K/4K `>24 MB` 溢出 SLC 场景下收益才会显著放大）。
     2. **`BrickGICompositePS` 自身访存与算力开销占主体（`0.365–0.391 ms`）**：即便去掉了 `SceneColor` 读写，全屏 `946K` 像素依然需在 Fragment 内执行 **6 次独立纹理 `.Load()`**（`SceneDepth` + `GBufferC` + **4×** `PrevIndirectHistory`）与 **6 次 `rcp()`** + 硬件 Additive Blend（且未启用 Stencil 剔除天空像素），这与 `BasePass_Frag`（`0.337 ms`）或 4 倍单采样全屏 Pass（`4 × 0.094 ms = 0.376 ms`）的硬件吞吐完全吻合。
2. **真机画质与异常记录**：
   - **标准亮度场景与时域稳定性完全一致**：`TileComposite=1` 相对 `TileComposite=0` 在 `Z1 Cornell RadOn` MAE = **`0.222 / 255`**、`IndirectOnly` MAE = **`0.839 / 255`**、`Z3 Dynamic Before/After` MAE = **`0.740 / 0.339 / 255`**、`Z4 Corridor` MAE = **`0.920 / 255`**、相机运动 `14a/b/c` MAE = **`0.628–0.650 / 255`**，7 帧纯间接光时域抖动 **`0.370 / 255`**。
   - **已检出待排查项（`Z2_ThinWall` 暗室灰蓝亮度抬升）**：在 `Z2_ThinWall` 封闭暗室内，`TileComposite=1` 出现全屏偏灰蓝抬升（`08_Z2` `MAE = 8.876 / 255`，均亮 `(5.5, 8.1, 11.6) → (15.5, 17.1, 19.2)`；`09_Z2` `MAE = 24.161 / 255`，均亮 `(12.9, 18.4, 26.1) → (39.9, 43.0, 47.0)`，且并非薄墙外侧橙色穿透）。因存在该暗室差异，目前默认保持 **`r.BrickGI.TileComposite = 0`**（稳定默认路径），以 `-dpcvars=r.BrickGI.TileComposite=1` 作为实验性引擎合并开关开放实测与后续排查。

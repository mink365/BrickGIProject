# Spec 007：macOS (Apple M3 Max) 与 iOS 真机 (iPhone 17 Pro Max) Metal 跨平台适配与性能实测报告

> **测试日期**：2026-12-08 ~ 2026-12-10（含 Medium GPU 锁频 11 组全量复测）  
> **测试场景**：`/Game/Maps/L_BrickGI_Test`（4 区域完整 55 步自动化 `-BrickGIBench`：Zone 1 Cornell 红绿溢色、Zone 2 `0.5m` 薄墙防漏光、Zone 3 动态移动物体、Zone 4 多柱走廊）  
> **核心结论**：完成 `MobileBrickGI` 在 Apple Metal（`SF_METAL_ES3_1` / `SF_METAL_SM6` / `SF_METAL_ES3_1_IOS`）上的全链路跨平台缺陷修复与多轮瓶颈驱动优化。在 **Medium GPU 锁频（N=5 重复，220 快照 SSAO 稳态校验）** 下，叠加基础优化与最新优化（32-Ray + 隔帧/门控自适应重光照 + `Light12/Rays8`）后：**`iPhone 17 Pro Max` 原生 `1912×880`（配置 H）全场景 GI 均值压至 `0.959 ms`**（相对基线 A 降低 **-70.5% / 3.39× 加速**，Probe 显存 **-74.9%**）；**75% 分辨率 `1434×660`（配置 I）降至 `0.669 ms`**（相对基线 A 降低 **-79.4% / 4.86× 加速**，纯 FG 帧低至 `0.50 ms`，Probe 显存 **-85.8%**）。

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

## 3. macOS 桌面端初始跨平台基线（Apple M3 Max, `1280×720`）

> 2026-12-08 跨平台正确性验收基线（`HalfRes=0, L1SH=1, HDDAOpt=1, HwVox=0, VoxelSize=50cm`，早于第 6–7 节移动端优化）。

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

## 4. iOS 真机全配置性能、显存与画质实测（iPhone 17 Pro Max）

全部真机性能测试均在 **iPhone 17 Pro Max**（`SF_METAL_ES3_1_IOS`, `HDDAOpt=1`, `VoxelSize=50cm`, Core 9 纹理固定 `28.094 MB` / VoxelRT 净显存 `26.312 MB`, `Active Bricks = 293 / 4096`, `VisFace Pages = 3516 / 16384`）上通过 `Scripts/rerun_sec41_ios.py`（`-BrickGIBench -BrickGINoScreenshot` + `BrickGI_Metal_Med.tracetemplate`）完成，共 **11 组配置 × N=5 轮 = 55 次运行、220 个 `ProfileGPU` 快照**（原始明细见 `Saved/sec41_rerun_Med_summary.md`，时间 `2026-12-10 13:31:59`）。

- **硬件锁频校验**：`gpu-performance-state-intervals` 确认全部 55 次运行锁定在 Medium 档（`A–C` 占比 `96.8%–98.8%`，`D–G` 与 `H / I / H32 / I32` 占比 **`99.4%–100.0%`**）。
- **统计口径**：`MobileBrickGI` 包含独立 `Composite` Pass（`1912×880` 稳定 `0.342–0.361 ms`，`1434×660` 稳定 `0.196–0.207 ms`）；启用硬件体素化时 `HwVox` 单 Pass 稳定 `0.016–0.018 ms`。

### 4.1 全配置性能与显存总表（Medium GPU 锁频 N=5 均值，含最新优化 H / I / H32 / I32）

| # | 配置方案 | 分辨率 (`ProbeGrid`) | 稳态 1-Bounce (1/4 Rate) | 稳态多反弹 (1/4 Rate) | 稳态多反弹 (Full Rate) | 动态体素更新 | `HwVox` 单 Pass | Probe 历史显存 | SSAO 参考（阶段均值） |
| :-: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A** | 基线 Compute (`HwVox=0, HalfRes=0, L1SH=1, Light32/Rays16`) | `1912×880` (`120×55`) | `2.792 ms` *(整帧 6.49)* | `3.362 ms` *(整帧 7.78)* | `3.475 ms` *(整帧 7.16)* | `3.380 ms` *(整帧 7.23)* | — | `19.947 MB` | `0.770–0.776 ms`* |
| **B** | 硬件体素化 (`HwVox=1, HalfRes=0, L1SH=1, Light32/Rays16`) | `1912×880` (`120×55`) | `2.783 ms` *(整帧 6.50)* | `3.514 ms` *(整帧 7.33)* | `3.268 ms` *(整帧 6.97)* | `3.467 ms` *(整帧 7.39)* | `0.017 ms` | `19.947 MB` | `0.770–0.772 ms`* |
| **C** | Octa 方向探针 (`Octa=1, SHConv=1, Stoch=1, HalfRes=0, 32/16`) | `1912×880` (`120×55`) | `2.297 ms` *(整帧 5.96)* | `3.077 ms` *(整帧 6.71)* | `3.006 ms` *(整帧 6.71)* | `3.114 ms` *(整帧 6.99)* | — | `24.291 MB` | `0.770–0.774 ms` |
| **D** | **基础优化 1（原生 + L1SH）** `HalfRes=1 + HwVox=1 + L1SH=1 + Light12/Rays8` | `1912×880` (`120×55`) | `1.219 ms` *(整帧 5.04)* | `1.375 ms` *(整帧 5.30)* | `1.404 ms` *(整帧 5.15)* | `1.647 ms` *(整帧 5.63)* | `0.017 ms` | `5.506 MB` *(-72%)* | `0.770–0.771 ms` |
| **E** | **基础优化 2（原生 + 单标量）** `HalfRes=1 + HwVox=1 + L1SH=0 + Light12/Rays8` | `1912×880` (`120×55`) | `1.117 ms` *(整帧 4.92)* | `1.269 ms` *(整帧 5.10)* | `1.301 ms` *(整帧 5.07)* | `1.559 ms` *(整帧 5.55)* | `0.016 ms` | `5.015 MB` *(-75%)* | `0.770–0.780 ms` |
| **F** | **基础优化 3（75% + L1SH）** 同 D + `r.ScreenPercentage=75` | `1434×660` (`90×42`) | `0.746 ms` *(整帧 3.56)* | `0.836 ms` *(整帧 3.67)* | `0.867 ms` *(整帧 3.57)* | `1.135 ms` *(整帧 3.99)* | `0.016 ms` | `3.104 MB` *(-84%)* | `0.437–0.439 ms` |
| **G** | **基础优化 4（75% + 单标量）** 同 E + `r.ScreenPercentage=75` | `1434×660` (`90×42`) | `0.680 ms` *(整帧 3.52)* | `0.850 ms` *(整帧 3.60)* | `0.810 ms` *(整帧 3.58)* | `1.046 ms` *(整帧 3.92)* | `0.017 ms` | `2.823 MB` *(-86%)* | `0.436–0.439 ms` |
| **H** | **最新优化（原生推荐）** 同 E + `32-Ray + LightInt=2 + Adaptive=3 + Hold=30` | `1912×880` (`120×55`) | **`0.861 ms`** *(整帧 4.69)* | **`0.864 ms`** *(整帧 4.66)* | **`0.924 ms`** *(整帧 4.67)* | **`1.186 ms`** *(整帧 5.20)* | `0.017 ms` | **`5.015 MB`** *(-75%)* | `0.770–0.772 ms` |
| **H32** | 最新优化（原生 + 默认 `Light32/Rays16`）同 H 改为 `32/16` | `1912×880` (`120×55`) | `0.862 ms` *(整帧 4.69)* | `1.132 ms` *(整帧 4.89)* | `1.137 ms` *(整帧 4.92)* | `1.436 ms` *(整帧 5.39)* | `0.018 ms` | `5.015 MB` *(-75%)* | `0.769–0.773 ms` |
| **I** | **最新优化（75% 极速推荐）** 同 H + `r.ScreenPercentage=75` | `1434×660` (`90×42`) | **`0.525 ms`** *(整帧 3.32)* | **`0.625 ms`** *(整帧 3.46)* | **`0.670 ms`** *(整帧 3.52)* | **`0.858 ms`** *(整帧 3.76)* | `0.017 ms` | **`2.823 MB`** *(-86%)* | `0.437–0.442 ms` |
| **I32** | 最新优化（75% + 默认 `Light32/Rays16`）同 I 改为 `32/16` | `1434×660` (`90×42`) | `0.539 ms` *(整帧 3.39)* | `0.978 ms` *(整帧 3.76)* | `0.804 ms` *(整帧 3.61)* | `1.079 ms` *(整帧 3.92)* | `0.016 ms` | `2.823 MB` *(-86%)* | `0.436–0.440 ms` |

### 4.2 相对原始基线 A 的优化演进、双峰帧拆解与 SSAO 稳定性校验

#### 1. 相对原始基线 A 的变动说明（代码级基础优化 + CVar 演进路线）

- **始终生效的代码级基础优化（12-08 原始 A → 12-10 复测 A 已内置，无 CVar 开关）**：
  - **Zero-Blit Radiosity Scatter（Opt #1）**：消除每帧 4 MB `BlitEncoder` 全图集拷贝；
  - **跳过未使用 `ProbeRadianceAtlas`（Opt #2）**：非 Debug 模式仅分配 `1×1` 占位贴图并跳过 `AddClearUAVPass`（Probe 历史显存基线由 12-08 的 `21.558 MB` 降至 `19.947 MB`）；
  - **快速有理数深度双边上采样（Opt #3）**、**全链路 FP16（`min16float`/`half`）**、**Zero-Copy Additive Blend** 与 **2D 原子位图**。
- **`Light12/Rays8` 参数含义**：`r.BrickGI.LightingBricksPerFrame=12`（插件默认 `32`，控制单次 LightingInjection 最多更新的 Brick 数量，新体素化 Brick 优先、其余轮询）与 `r.BrickGI.RadiosityRays=8`（插件默认 `16`，控制每个可见体素面的多弹跳余弦半球 HDDA 光线数）。两者乘积从默认 `32×16=512` 降至 `12×8=96`（约 **1/5.3** 计算量），显著压低单帧注入峰值；代价是灯光/几何突变后的多弹跳轮询收敛帧数变长。

| 配置 | 阶段定位 | 相对基线 A 的核心 CVar 变动 | All-20 均值 / 中位 (GI%) | 相对基线 A 变化 |
| :-: | :--- | :--- | :---: | :---: |
| **A** | 基线（含代码级基础优化） | 无（`HwVox=0, HalfRes=0, L1SH=1, 64-Ray, LightInt=1, Adaptive=1, 32/16, 100%`） | **`3.252`** / `3.443` (`45.5%`) | — |
| **B** | 基础优化：硬件体素化 | `+ HwVoxelize=1`（3 轴硬件光栅化，零 CPU 顶点依赖） | `3.258` / `3.447` (`46.1%`) | `+0.2%` |
| **C** | 方向探针对照 | `+ Octa=1, OctaSHConv=1, OctaStochastic=1, L1SH=0` | `2.873` / `3.021` (`43.4%`) | `-11.7%` |
| **D** | 基础优化 1（原生 + L1SH） | `+ HwVoxelize=1, HalfRes=1, Light12/Rays8` | `1.411` / `1.390` (`26.7%`) | `-56.6%` (`2.30×`) |
| **E** | 基础优化 2（原生 + 单标量） | 同 D `+ L1SH=0` | `1.312` / `1.289` (`25.3%`) | `-59.7%` (`2.48×`) |
| **F** | 基础优化 3（75% + L1SH） | 同 D `+ r.ScreenPercentage=75` | `0.896` / `0.905` (`24.1%`) | `-72.4%` (`3.63×`) |
| **G** | 基础优化 4（75% + 单标量） | 同 E `+ r.ScreenPercentage=75` | `0.846` / `0.850` (`23.0%`) | `-74.0%` (`3.84×`) |
| **H** | **最新优化（原生 + `12/8`）** | 同 E `+ HalfProbeRays=1 (32-Ray), LightInt=2, Adaptive=3, Hold=30` | **`0.959`** / `0.869` (**`19.9%`**) | **`-70.5%` (`3.39×`)** |
| **H32** | 最新优化（原生 + `32/16`） | 同 H，保持插件默认 `Light32/Rays16` | `1.142` / `0.889` (`22.6%`) | `-64.9%` (`2.85×`) |
| **I** | **最新优化（75% + `12/8`）** | 同 H `+ r.ScreenPercentage=75` | **`0.669`** / `0.703` (**`18.9%`**) | **`-79.4%` (`4.86×`)** |
| **I32** | 最新优化（75% + `32/16`） | 同 H32 `+ r.ScreenPercentage=75` | `0.850` / `0.788` (`22.5%`) | `-73.9%` (`3.83×`) |

#### 2. 最新优化增量与 `Light12/Rays8` vs `Light32/Rays16` 双峰帧拆解

- **分层增量收益**：基础优化阶段（`A → E / G`）已将原生 All-20 GI 压低 **-59.7%**（`3.252 → 1.312 ms`）、75% 档压低 **-74.0%**（`0.846 ms`）。在此基础上叠加最新优化（`E → H`、`G → I`）后，原生 `1912×880`（H）再降 **-26.9%** 至 **`0.959 ms`**（首次压进 `1.0 ms` 内，`RadOn 1/4` `-31.9%`、`RadOn Full` `-29.0%`、`Dynamic` `-23.9%`）；75% 分辨率（I）再降 **-20.9%** 至 **`0.669 ms`**（GI 占比 `18.9%`）。
- **双峰帧结构（解释 `H32/I32` 标准差 `~0.42 ms`）**：开启 `LightingUpdateInterval=2`（静帧叠加 `Adaptive=3`）后，单帧 `ProfileGPU` 自然分裂为两类帧：
  - **纯 FinalGather 帧（`12/8` 与 `32/16` 完全一致）**：`1912×880` 为 `0.820–0.851 ms`（`H` 与 `H32`）；`1434×660` 为 `0.499–0.513 ms`（`I` 与 `I32`）。
  - **含 LightingInjection 帧（峰值相差 `~0.55 ms`）**：`Light12/Rays8` 单次注入增量仅 **`+0.19–0.21 ms`**（原生峰值 `1.046 ms`，75% 峰值 `0.714 ms`）；`Light32/Rays16` 单次注入增量高达 **`+0.73–0.80 ms`**（原生峰值 `1.598 ms`，75% 峰值 `1.307 ms`）。
  - **动态场景（Dynamic）**：`H`（`1.186 ± 0.006 ms`）比 `H32`（`1.436 ± 0.091 ms`）低 `0.250 ms`；`I`（`0.858 ± 0.038 ms`）比 `I32`（`1.079 ± 0.084 ms`）低 `0.221 ms`。移动端采用 `Light12/Rays8` 不仅均值更低，且帧时间尖刺显著收敛。

#### 3. 未改动参考 Pass（SSAO）全量稳定性核验（220 快照频率锚点）

`ScreenSpaceAO` 与 BrickGI 完全解耦，耗时仅取决于分辨率与 GPU 频率，用作全轮 55 次运行锁频有效性的独立硬件锚点：

| 分辨率组 | 涵盖配置（快照数） | 4 阶段均值范围 | 稳态分布与毛刺记录 |
| :--- | :--- | :---: | :--- |
| **`1912×880`** | `A, B, C, D, E, H, H32`（140 快照） | **`0.769–0.776 ms`** *(剔除 3 次毛刺)* | **137/140（97.9%）落在 `0.768–0.790 ms`**；其中 `C / D / H / H32` 共 80 快照 **100% 落在 `0.768–0.779 ms`**。仅 3 次单帧系统抖动：`A` RadOn 1/4 Run 1（`0.877 ms`，同期 BasePass `1.796 ms`）、`B` RadOn Full Run 2（`1.090 ms`）、`E` RadOn 1/4 Run 2（`0.827 ms`） |
| **`1434×660`** | `F, G, I, I32`（80 快照） | **`0.436–0.442 ms`** | **80/80（100%）落在 `0.434–0.449 ms`**，零异常点 |

- **跨分辨率频率一致性**：`0.437 / 0.771 = 0.567`，与渲染像素面积比 `0.75² = 0.5625` 误差 `< 1%`，直接证明 11 组配置严格锁定在同一 Medium 频率下，无 DVFS 频点漂移。

### 4.3 画质与物理正确性 A/B 对比（`iPhone 17 Pro Max`, `1912×880`）

| 指标 | A (`HwVox=0, FullRes, L1SH=1`) | B (`HwVox=1, FullRes, L1SH=1`) | D (`HwVox=1, HalfRes=1, L1SH=1`) | E (`HwVox=1, HalfRes=1, L1SH=0`) |
| :--- | :---: | :---: | :---: | :---: |
| **Zone 1 Cornell 背墙亮度** (`Direct→RadOff→RadOn`) | `3.76 → 81.17 → 111.43` (`+37.3%`) | `3.76 → 80.40 → 110.19` (`+37.0%`) | `3.76 → 80.43 → 104.85` (`+30.4%`) | `3.76 → 83.76 → 107.38` (`+28.2%`) |
| **Zone 1 红绿溢色** (`Left R-G` / `Right G-R`) | `+29.34` / `+11.35` | `+29.05` / `+10.85` | `+22.86` / `+9.39` | `+21.81` / `+6.98` |
| **Zone 1 时域抖动** (`IndirectOnly` MAE/255) | `0.338–0.342` | `~0.34` | `0.346` | **`0.346`** |
| **Zone 2 `0.5m` 薄墙防漏光 RGB** | `[8.57, 12.35, 17.18]` | `[8.32, 12.04, 16.78]` | `[6.54, 9.50, 13.42]` | **`[6.77, 9.99, 14.05]`** |
| **Zone 3 动态物体移动** (`IndirectOnly` MAE/255) | `40.72` | 实时跟随 | 实时跟随 | 实时跟随 |
| **Zone 4 走廊室内亮度** (`DirectOnly → BrickGI`) | `0.19 → 55.68` | `~55` | `46.80` | `48.01` |
| **相对参考成片逐像素 MAE (`RadOn`)** | — | — | 相对 B：**`1.833 / 255`** (0.72%) | 相对 D：**`0.783 / 255`** (0.31%) |

**配置 H（`1912×880` 最新全量优化：`32-Ray + LightInt=2 + Adaptive=3 + Hold=30 + Light12/Rays8`）独立 4 区域画质补测（`Saved/iPhone17ProMax_H_Quality/quality_summary.md`）**：
- **时域稳定性（`04_Indir_T1..T7` 连续 7 帧纯间接光）**：帧间 MAE 均值 **`0.371 / 255`**，最大 **`0.388 / 255`**（与 64-Ray 配置 E 的 `0.346 / 255` 处于同一不可察觉水平）。
- **Zone 2 `0.5m` 薄墙防漏光**：最终合成全图均色 **`[5.58, 8.23, 11.79]`**（`B>G>R`，纯间接光 `[13.11, 18.62, 26.53]`），**零漏光**。
- **Zone 3 动态移动响应**：移动前后纯间接光 MAE **`42.91 / 255`**（与基线 A `40.72` 一致，实时跟随）。
- **Zone 4 多柱走廊整图亮度**：`DirectOnly → BrickGI` 由 **`44.38 → 82.16`**；相对配置 D（64-Ray `L1SH=1`）逐像素 MAE 为 **`3.603 / 255`**（1.41%），相对配置 E 为 **`4.293 / 255`**（1.68%）。
- **Zone 1 Cornell 终图逐像素 MAE**：相对配置 D 为 **`4.746 / 255`（1.86%）**，相对配置 E 为 **`5.151 / 255`（2.02%）**；该差异主要源于 `LightInt=2 + Light12/Rays8` 在 `-BrickGIBench` 的 55 帧短暂等待窗口内多弹跳轮询次数少于 `LightInt=1`（见 §7.2 动态收敛定量实测）。

---

## 5. iPhone 17 Pro Max 实机截图归档

### 5.1 Zone 1 Cornell 红绿溢色与间接光（最新优化配置 H vs 基础优化配置 E，`1912×880`）

| 配置 H 最终合成（Medium All-20 **`0.959 ms`**） | 配置 H 纯间接光 (`04_Z1_Cornell_IndirectOnly`) |
| :---: | :---: |
| ![iPhone Config H Cornell RadOn](./assets/iphone17pm_03_cornell_radon_cfgH.png) | ![iPhone Config H Cornell IndirectOnly](./assets/iphone17pm_04_cornell_indirect_cfgH.png) |

| 配置 E 最终合成（Medium `1.12–1.30 ms`） | 配置 E 纯间接光 (`04_Z1_Cornell_IndirectOnly`) |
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

## 6. Xcode Instruments 瓶颈驱动优化（Opt #1–4 + FP16）

### 6.1 硬件 `Metal System Trace` 暴露的 4 大真实瓶颈（Apple A19 Pro）

1. **最大隐藏瓶颈：`BlitEncoder: BrickGI.LightingInjection` 占全 GI 约 15%**：原 `BrickRadiosityCS` 为避免读写竞争，每帧执行一次 **4 MB 全图集 `CopyTexture`**（`VisFacesLighting → VisFacesLightingPrev`），打断 `ComputeCommandEncoder` 流水线并插入同步屏障；而每帧实际仅更新约 0.14% 的可见面。
2. **无效显存与带宽开销：`ProbeRadianceAtlas`（1.7 MB）在非 Debug 模式每帧清空 + 全射线写入**：即使 `DebugView != 3`，每帧仍执行 `AddClearUAVPass` 并向全局纹理写入所有射线结果。
3. **Apple GPU SIMDGroup 对齐**：Apple AGX SIMD 宽度为 **32**；`TraceScreenProbesHDDACS` 默认 `[numthreads(8,8,1)] = 64` 线程跨 2 个 SIMDGroup，改为 `[numthreads(8,4,1)] = 32` 线程可精准落在 **1 个 SIMDGroup** 内，射线数减半且免除跨 wave 屏障等待。
4. **AGX 寄存器压力**：`metal-shader-compilation-spills` 确认整个 `BrickGIProject` 管线 **AGX Register Spills = `0`**。

### 6.2 落地的 4 项核心优化与 FP16 化（已合入 `MobileBrickGI`）

| 优化编号 | 优化项 | 类型 | 核心实现 | 涉及文件 |
| :---: | :--- | :---: | :--- | :--- |
| **Opt #1** | **Zero-Blit Radiosity Scatter (`FBrickRadiosityScatterCS`)** | **零画质损失** | `BrickRadiosityCS` 直接以 SRV 读 `VisFacesLighting`，仅把更新面写入约 144 KB 紧凑 `RWLightingStagingOut`，由 `FBrickRadiosityScatterCS` 在同一 `ComputeCommandEncoder` 内写回；彻底消除 4 MB `BlitEncoder` 与 4 MB 瞬态显存 | `BrickRadiosity.usf`, `BrickGIShaders.h/.cpp`, `BrickGIViewExtension.cpp` |
| **Opt #2** | **跳过未使用的 `ProbeRadianceAtlas`** | **零画质损失** | `DebugView != 3` 时仅分配 `1×1` 占位贴图、跳过 `AddClearUAVPass`，Shader 内以 `if (DebugViewMode == 3u)` 守卫写入；省下 1.7 MB 显存与全射线 UAV 写带宽 | `BrickGIViewExtension.cpp`, `BrickGIScreenProbe.usf` |
| **Opt #3** | **快速有理数深度双边上采样** | **零画质损失** | `BrickGICompositePS (HalfRes=1)` 用 `rcp(1.0 + d*d*1600.0)` 替代 `4× exp2(...)`（在 2.5% 深度差处保持完全相同的 0.5 截止权重） | `BrickGIScreenProbe.usf` |
| **Opt #4** | **单 SIMDGroup 32-Ray (`r.BrickGI.HalfProbeRays`) + `r.BrickGI.LightingUpdateInterval`** | **移动端极速档（CVar 可控）** | `FTraceScreenProbesHDDACS` 新增 `BRICKGI_HALF_RAYS` 排列（`[numthreads(8,4,1)]` = 1 SIMDGroup，分层 `8×4` + R2 旋转，支持 `L1SH=0/1`）；稳态 Lighting 隔帧注入（新体素化 Brick 仍即时更新，零 pop-in） | `BrickGITypes.h`, `BrickGISubsystem.cpp`, `BrickGIShaders.h`, `BrickGIScreenProbe.usf`, `BrickGIViewExtension.cpp` |
| **FP16** | **非坐标路径全链路 `min16float`/`half`** | **零可见差异** | 通过 `CFLAG_AllowRealTypes` 在非世界坐标路径落地 FP16，与 FP32 的屏幕差异仅 `0.138–0.650 / 255`（Cornell 终图 MAE `0.234 / 255`） | `BrickGIScreenProbe.usf`, `BrickRadiosity.usf` |

### 6.3 早期同频 Trace 相对收益与 Opt2（32-Ray）视觉稳定性验证

> 注：下表为早期未锁频 `Metal System Trace` 相对收益验证（5 组 `BasePass_Frag P50 = 0.338–0.339 ms` 内部同频，绝对毫秒数请以第 4.1 节与第 7.3 节 Medium 锁频数据为准）。

| 测试配置（`1434×660, HalfRes=1, HwVox=1`） | 稳态帧数 N | `Light_BlitCopy` Mean | `BrickGI` 占整帧 GPU | 相比 Baseline `L1SH=0` 降幅 | 相比 Baseline `L1SH=1` 降幅 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Baseline `L1SH=1`**（64-Ray, Int=1） | 219 | `0.372 ms` | `35.88%` | — | — |
| **Baseline `L1SH=0`**（64-Ray, Int=1） | 216 | `0.391 ms` | `34.30%` | — | `-4.5%` |
| **Opt1 纯零损 (`L1SH=0`)**（64-Ray, Int=1） | 170 | **`0.000 ms`** | `29.70%` | **-12.2%**（零画质损失） | `-16.2%` |
| **Opt2 极速档 (`L1SH=0`)**（32-Ray, Int=2） | 217 | **`0.000 ms`** | `25.28%` | **-29.0%** | **-32.2%** |
| **Opt2 + 全链路 FP16 (`L1SH=0`)** | 192 | **`0.000 ms`** | **`24.26%`** | **-31.5%** | **-34.6%** |
| **Opt3 + 全链路 FP16 (`L1SH=1`)** | 213 | **`0.000 ms`** | `26.59%` | `-24.1%` | **-27.5%** |

- **Opt2（32-Ray + `LightInt=2` + `L1SH=0`）视觉与时域稳定性**：
  - 连续 7 帧纯间接光时域抖动（`04_Indir_T1..T7`）：帧间 MAE 均值 **`0.368 / 255`**，最大 **`0.375 / 255`**（零闪烁、零噪点）。
  - 画质一致性（vs 64-Ray Baseline）：Zone 4 稳态 `13_Z4_Corridor_BrickGI` MAE = **`2.193 / 255`**（平均亮度 `86.16` vs `85.71`，能量守恒一致）；Zone 2 `0.5m` 薄墙暗室 **0 漏光**。

| Opt2 最终合成 (`03_Z1_Cornell_BrickGI_RadOn`, 32-Ray) | Opt2 纯间接光 (`04_Z1_Cornell_IndirectOnly`, 32-Ray) |
| :---: | :---: |
| ![iPhone Opt2 Cornell RadOn](./assets/iphone17pm_03_cornell_radon_opt2_32ray.png) | ![iPhone Opt2 Cornell IndirectOnly](./assets/iphone17pm_04_cornell_indirect_opt2_32ray.png) |

---

## 7. 自适应重光照（场景变化门控）与 Medium GPU 锁频方法论

### 7.1 测试方法论：iOS `ProfileGPU`、DVFS 干扰与 Medium 锁频模板

1. **`ProfileGPU` 采集原理**：UE 5.8 `MetalRHI` 在每个 Metal Encoder 首尾挂载硬件 `MTLCounterSampleBuffer` 记录微秒级 GPU 时间戳；连续 Compute Pass 会合并在同一 Encoder，但 `MobileBrickGI` 总耗时完整。
2. **DVFS 干扰与档位倍率**：当帧负载低于 60 FPS（16.67 ms）预算时，iOS 电源调度器会在热状态仍为 `Nominal` 时主动降频至 `Minimum` 档，导致未改动 Pass 耗时拉长约 **2.1–2.3×**（早期未锁频测试曾出现“更轻配置绝对 ms 反而变长”的假象）：

| 未改动参考 Pass（每帧中位数） | Minimum 档 | Medium 档 | 倍数 |
| :--- | ---: | ---: | ---: |
| TAA | 0.966 ms | 0.423 ms | 2.29× |
| ScreenSpace AO | 1.357 ms | 0.651 ms | 2.08× |
| 太阳阴影 | 0.762 ms | 0.348 ms | 2.19× |
| LightingAndFog | 1.517 ms | 0.695 ms | 2.18× |

3. **Medium 锁频方案**：通过 Xcode Instruments 制作 `BrickGI_Metal_Med.tracetemplate`（`Induced GPU Performance State: Medium`、`Counter Set: (null)`），使用 `xctrace record --template` 启动或附加录制，并导出 `gpu-performance-state-intervals` 按持续时长校验档位。实测 `Maximum` 模板在 A19 Pro 上无法维持（仅 7.4% Maximum），而 **`Medium` 模板可稳定维持 97%–100% Medium**，是 iPhone 17 Pro Max 跨配置对比的唯一可靠基准。

```bash
xcrun xctrace record --template ~/Workspace/GI/BrickGI_Metal_Med.tracetemplate \
  --device <UDID> --attach BrickGIProject --time-limit 260s --output X.trace
```

### 7.2 场景变化门控自适应重光照（`AdaptiveLightingInterval` + `Hold=30`）与动态收敛实测

#### 动机、口径与实现

- **Encoder 口径说明**：`BrickGI.FinalGather` 每帧无条件执行；Metal System Trace 把同一 Compute Encoder 标为其第一个 RDG scope，因此 LI 运行帧中 LI 与 FG 合并显示为 `BrickGI.LightingInjection`，纯 FG 帧则单独显示。GI 计算总量 = 两类标签之和。
- **实现机制（插件侧）**：
  - `r.BrickGI.AdaptiveLightingInterval`（默认 `1` 关闭，推荐开启 `3`）：场景静止时，将稳态重光照间隔乘以该系数；新体素化砖块仍立即注入光照。调度采用**累加计数器**（`FramesSinceLightingInjection`）而非 `FrameIndex % Interval`，避免间隔切换时取模长期不命中。
  - `r.BrickGI.AdaptiveChangeHoldUpdates`（默认 `30`）：引入 `bSceneStatic` 门控——需同时满足相机静止（`StaticCameraFrames=24`）、无砖块重体素化/清除、灯光数组与天空色 CRC32 未变，**且**最近一次变化后的保持期已结束。保持期 = `HoldUpdates × ⌈活跃砖块 / LightingBricksPerFrame⌉ × LightingUpdateInterval`（在默认 `Light32` 下为 `30 × ⌈293/32⌉ × 2 = 600` 帧）。

#### 动态收敛实测（`-BrickGIAdaptiveDynTest`）

相机静止、纯间接光（`DebugView=1`）下依次执行 5 个动态事件（关/开 Zone1 聚光灯、关/开太阳、移动 Zone3 彩墙），计算事件后第 10…1400 帧残差 $r(f)=\mathrm{MAE}(f,\text{final})/\mathrm{MAE}(\text{pre},\text{final})$（`final` 为第 2000 帧，`Scripts/analyze_adaptive_dyn.py`）：

**Mac（M3 Max）保持量标定**：残差降至 ≤0.10 所需帧数

| 场景 | 基线 | 仅相机门控（无场景门控） | Hold=20 | **Hold=30** |
| :--- | ---: | ---: | ---: | ---: |
| 关太阳 | 665 | >1400 | 1065 | **627** |
| 开太阳 | 303 | 744 | 319 | **298** |
| 移墙 | 323 | 1079 | 331 | **332** |

**iPhone 17 Pro Max 实机验证**（`Light32/Rays16` 基线 / 门控 vs **`Light12/Rays8` 门控**，`Adaptive=3 + Hold=30`）

| 场景 | 变化幅度 MAE/255 (`32/16` / `12/8`) | 残差≤0.25 帧 (`32/16` 基线 / 门控 / **`12/8` 门控**) | 残差≤0.10 帧 (`32/16` 基线 / 门控 / **`12/8` 门控**) |
| :--- | ---: | ---: | ---: |
| 关聚光灯 | 2.9 / 1.7 | 483 / 486 / **`>1400`** *(f1400=0.301)* | — / — / — |
| 开聚光灯 | 3.5 / 3.8 | 449 / 379 / **`1126`** | 1371 / 1374 / **`>1400`** *(f1400=0.170)* |
| 关太阳 | 160 / 131 | 551 / 484 / **`1115`** *(2.30×)* | 807 / 719 / **`~1410`** *(f1400=0.103)* |
| 开太阳 | 160 / 142 | 133 / 145 / **`359`** *(2.48×)* | 235 / 268 / **`664`** *(2.48×)* |
| 移墙 | 11.6 / 11.3 | 184 / 179 / **`434`** *(2.42×)* | 403 / 377 / **`1039`** *(2.76×)* |

- **门控有效性**：在 `Light32/Rays16`（保持期 `600` 帧）与 `Light12/Rays8`（保持期自动放大为 `30 × ⌈293/12⌉ × 2 = 1500` 帧）下，日志均确认 5 个事件在下一帧立即退出静止态（`lights` ×4、`geometry` ×1），**`Adaptive=3` 门控本身不引入额外动态延迟**。
- **`Light12/Rays8` 的物理收敛权衡**：相比 `Light32/Rays16`，`Light12/Rays8` 的动态收敛帧数拉长 **`2.30×–2.76×`**，与理论 Brick 轮询倍率 **`32 / 12 = 2.67×`** 高度吻合——这是以动态光照突变收敛变慢换取单帧注入峰值降低 `~0.55 ms`（§4.2）的真实物理权衡。

### 7.3 Medium 锁频下的静态 A/B 硬件 Trace 复测（`-BrickGISkyCullTest`, 约 4,700 帧）

在 `iPhone 17 Pro Max` 上以 **Medium 100.0% 锁频**（`1434×660, HalfRes=1, HwVox=1, 32-Ray, LightInt=2, FP16, Light32/Rays16`）连续录制 30 段稳态硬件 Trace：

| 指标 | `Adaptive=1`（基线） | `Adaptive=3` + 门控 (`Hold=30`) | 变化 |
| :--- | ---: | ---: | ---: |
| LI 执行帧占比 | 43.4% | 14.2% | 降至约 1/3 |
| LI 标签 Encoder 单次 | 1.218 ms | 1.208 ms | 不变 |
| 单独 FG Encoder 单次 | 0.526 ms | 0.517 ms | 不变 |
| **GI 计算总量（不含独立 Composite）** | **0.822 ms/帧** | **0.610 ms/帧** | **−0.212 ms（−25.8%）** |
| **整帧 GPU busy mean** | 4.277 ms | 4.082 ms | **−0.195 ms（−4.6%）** |
| 整帧 GPU busy P50 | 4.266 ms | 4.038 ms | −0.228 ms |
| **整帧 GPU busy P90** | 5.112 ms | 4.676 ms | **−0.436 ms（−8.5%）** |

- **A/B 有效性**：未改动 Pass 高度一致（`TAA 0.560/0.560`、`ScreenSpace AO 0.773/0.781`、`LightingAndFog 0.521/0.513` ms/帧）；15 个（机位 × 配置）分组中 **15/15** 组 GPU busy mean 与 P90 均下降。
- **画质一致性**：合成画面 MAE `0.03–0.70 / 255`、纯间接光 MAE `0.12–0.70 / 255`，均在同次运行时域噪声底（`0.23–0.70 / 255`）以内。

| S25 纯间接光 `Adaptive=1` | S25 纯间接光 `Adaptive=3` |
| :---: | :---: |
| ![base](./assets/adaptive/S25_Indirect_base.png) | ![adap](./assets/adaptive/S25_Indirect_adap.png) |

---

## 8. 实验性探索记录（默认关闭 / 参照附录）

### 8.1 轻量化 UE 5.8.4 引擎端 TBDR Tile Memory 合成（`r.BrickGI.TileComposite`）

为验证将 `BrickGICompositePS` 并入 Mobile Deferred `LightingAndFog` 同一个 `MTLRenderCommandEncoder` 的实际收益，我们在 UE 5.8.4 引擎侧落地了极简可插拔挂钩（完整补丁见 [`engine_tbdr_hook.patch`](./engine_tbdr_hook.patch)，仅 1 个头文件 + 6 行挂钩，未改引擎自动回退）：

- **同二进制同频实测（`1434×660, Opt2+FP16`，未锁频内部同频 `BasePass P50 0.340 vs 0.337 ms`）**：

| 测试模式 | 稳态帧数 N | 独立 `Composite` Mean (P50) | `LightingAndFog` Mean (P50) | `LAF + 独立 Composite` 合计 | `Total_GPU_Union` Mean (P50) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`TileComposite=0`（独立 Pass）** | 219 | `0.465 ms` (`0.441`) | `0.872 ms` (`0.861`) | `1.337 ms` (`1.302`) | `7.251 ms` (`6.870`) |
| **`TileComposite=1`（片上合并）** | 203 | **`0.000 ms` (`0.000`)** | `1.263 ms` (`1.226`) | **`1.263 ms` (`1.226`)** | **`7.011 ms` (`6.765`)** |
| **实测净变化** | — | **Encoder 归零** | `+0.391 ms` (`+0.365`) | **`-0.074 ms` (`-0.076 ms`)** | `-0.240 ms` (`-0.105 ms`) |

- **结论与诚实边界**：
  1. 实测仅省 **`~0.075 ms`**（约 16%–17%），主因是 `1434×660` 下 `RGBA16F SceneColor` 仅 `7.57 MB`，几乎全部命中 A19 Pro 大容量片上 SLC 缓存，且 `BrickGICompositePS` 自身 6 次纹理 `.Load()` 占主导。
  2. **待排查画质异常**：标准亮度场景 MAE 仅 `0.22–0.92 / 255`，但在 `Z2_ThinWall` 封闭暗室内出现全屏灰蓝抬升（`08_Z2` MAE `8.876 / 255`、`09_Z2` MAE `24.161 / 255`）。因此目前**默认保持 `r.BrickGI.TileComposite = 0`**。

### 8.2 合并 Pass 天空硬件 Early-Z 剔除（`r.BrickGI.CompositeSkyCull`）

仅在开启 `TileComposite=1` 时复用 `LightingAndFog` 只读深度附件（Reverse-Z `CF_DepthFarther`，`SV_POSITION.z = 1e-6`）执行硬件 Early-Z 剔除天空像素（零画质差异）。`-BrickGISkyCullTest` 5 机位（天空占比 `0.3%–90.2%`，每格 322 帧，未锁频约 `Medium × 1.7`）实测结果：

| 机位 | 天空占比 | `LAF` C0 独立 Pass mean (P50) | `LAF` C1 合并不剔除 mean (P50) | `LAF` C2 合并+剔除 mean (P50) | 剔除净收益 | 剔除比例 | `C2 vs C1` MAE / 255 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **S00** | 0.3% | `1.169 (1.196)` | `1.349 (1.230)` | `1.372 (1.228)` | `-0.023 ms` | `-1.7%` | 0.794 |
| **S25** | 25.2% | `0.728 (0.687)` | `1.141 (1.068)` | `1.129 (1.108)` | `+0.012 ms` | `1.0%` | 0.459 |
| **S50** | 50.1% | `0.600 (0.605)` | `0.977 (0.944)` | `0.896 (0.879)` | **`+0.082 ms`** | **`8.4%`** | 0.456 |
| **S75** | 75.1% | `0.456 (0.441)` | `0.734 (0.684)` | `0.666 (0.620)` | **`+0.068 ms`** | **`9.3%`** | 0.321 |
| **S90** | 90.2% | `0.622 (0.616)` | `0.920 (0.908)` | `0.791 (0.778)` | **`+0.130 ms`** | **`14.1%`** | 0.247 |

- `S50` 与 `S90` 的两 rep 重复性散布仅 `0.001–0.012 ms`，证明 `8.4%–14.1%` 的剔除收益稳定可复现；低于天空面积占比是 32×32 tile 粒度量化与延迟光照主体仍在几何像素所致。`r.BrickGI.CompositeSkyCull` 默认保持 `1`（在默认 `TileComposite=0` 下不生效，无风险）。

| S50 合并不剔除（`C1`） | S50 合并+天空剔除（`C2`） |
| :---: | :---: |
| ![S50 C1](./assets/skycull/SkyCull_S50_C1_Tile1Cull0.png) | ![S50 C2](./assets/skycull/SkyCull_S50_C2_Tile1Cull1.png) |

### 8.3 开关全关基线（P1）vs 当前配置对照（Minimum 档下限参考）

为衡量所有可开关 GI 优化的合计贡献，在最新代码下将所有可开关优化关闭（P1：`Octa=1, HalfRes=0, HDDAOpt=0, QuarterRate=0, HwVoxelize=0, HalfProbeRays=0, LightInt=1, Adaptive=1`）与当前配置在 `BrickGI_Metal_Min.tracetemplate` 下以 `-BrickGISkyCullTest` 对比（仅统计纯 Minimum 帧；P1 因过重仅 57.5% 帧留在 Minimum，同档子时钟仍偏高 `1.154×`）：

| 指标（纯 Minimum 帧，ms/帧，不含独立 Composite） | P1 开关全关 | 当前配置 | 差值（倍数） |
| :--- | ---: | ---: | ---: |
| 整帧 GPU busy 均值（未归一化 / SSAO 归一化） | `11.956` / `13.796` | `10.313` | `+1.643` / **`+3.483 ms`** |
| **GI（`BrickGI*` Encoder）均值（未归一化 / SSAO 归一化）** | `5.322` / `6.141` | `2.206` | `+3.116` (`2.41×`) / **`+3.935 ms` (`2.78×`)** |
| SSAO 每帧合计参考（归一化系数 `1.154`） | `1.840` | `2.124` | — |

> 注：P1 仍保留无开关的代码级基础优化（FP16、Zero-Blit Scatter 等）；端到端 Medium 锁频权威对比请以第 4.1 / 4.2 节的 `A → H / I` 为准。

---

## 9. 最终结论与移动端推荐落地方案（`< 1 ms`）

经过全链路 Metal 跨平台修复、代码级零损优化（Zero-Blit Scatter、跳过未用探针图集、FP16、Zero-Copy Additive Blend）与 CVar 级移动端优化（`HwVoxelize=1` + `HalfRes=1` + `L1SH=0` + `32-Ray` + 隔帧/场景门控自适应重光照 + `Light12/Rays8`），`MobileBrickGI` 在 **iPhone 17 Pro Max（Apple A19 Pro，Medium 锁频）** 上已达成 **Sub-1ms 移动端实时动态多弹跳 GI**：

| 推荐档位 | 渲染分辨率 | Medium 锁频 All-20 GI 均值 | 稳态纯 FG 帧 / 注入峰值 | 相对基线 A 提速 | Probe 历史显存 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **原生高画质档（配置 H）** | `1912×880` (`100%`) | **`0.959 ms`** (`19.9%` 整帧) | `0.82–0.85 ms` / `1.05 ms` | **`-70.5%`（`3.39×`）** | `5.015 MB` (`-74.9%`) |
| **移动端极速档（配置 I）** | `1434×660` (`75%`) | **`0.669 ms`** (`18.9%` 整帧) | `0.50–0.51 ms` / `0.71 ms` | **`-79.4%`（`4.86×`）** | `2.823 MB` (`-85.8%`) |

### 推荐 iOS 生产配置（`Config/IOS/IOSEngine.ini`）

```ini
[ConsoleVariables]
r.Mobile.AllowFramebufferFetch=False
r.BrickGI.HwVoxelize=1
r.BrickGI.HalfRes=1
r.BrickGI.L1SH=0
r.BrickGI.HalfProbeRays=1
r.BrickGI.LightingUpdateInterval=2
r.BrickGI.AdaptiveLightingInterval=3
r.BrickGI.AdaptiveChangeHoldUpdates=30
r.BrickGI.LightingBricksPerFrame=12
r.BrickGI.RadiosityRays=8
r.BrickGI.TileComposite=0
```

- **选型边界说明**：
  - **`Light12/Rays8` vs `Light32/Rays16` 定量权衡**：`12/8`（配置 `H / I`）将单次 LightingInjection 峰值压低约 **`0.55 ms`**（原生峰值 `1.05` vs `1.60 ms`），但大面积灯光/几何突变后的多弹跳收敛帧数会按 `32/12` 比例拉长 **`2.30×–2.76×`**（§7.2 实测：开太阳 `268 → 664` 帧、移墙 `377 → 1039` 帧）。若项目以频繁昼夜/强动态开关灯为主且对帧尖刺容忍度更高，可改用插件默认 `32 / 16`（配置 `H32: 1.142 ms` / `I32: 0.850 ms`）。
  - 若需保留纯间接光阴影区的强法线贴图方向性，可开启 `r.BrickGI.L1SH=1`（额外开销约 `+0.05–0.10 ms`、Probe 显存 `+0.28–0.49 MB`）。
  - `r.BrickGI.TileComposite` 待 `Z2_ThinWall` 暗室灰蓝抬升问题定位修复后再评估开启。

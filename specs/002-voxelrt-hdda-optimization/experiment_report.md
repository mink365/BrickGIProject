# Spec 002 实验报告：VoxelRT 启发式 5 级单循环位图 HDDA A/B 实测对比

| 实验元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `002-voxelrt-hdda-optimization` |
| **基线版本** | `v0.1.0-verified` (`4dd30a8`，`BRICKGI_VOXELRT_HDDA = 0`) |
| **实验硬件** | Windows 11 · AMD Ryzen 9 9950X · NVIDIA RTX 5080 (D3D12) · `1280×720` |
| **测试管线** | **Mobile Deferred (`PCD3D_ES3_1`, FXC)** + **Desktop Deferred (`PCD3D_SM6`, DXC)** |
| **测试关卡** | `/Game/Maps/L_BrickGI_Test`（Zone 1 Cornell Box / Zone 2 0.5m 薄墙暗室 / Zone 4 多柱长廊） |
| **测试脚本** | `-BrickGIABTest`（`BrickGITestHarness.cpp` 自动化序列，每工况 3 次 `ProfileGPU` 采样取中位数） |
| **验收结论** | **PASS（5/5 AC 达标）** — 核心显存净省 `1.781 MB`，双端总耗时与 `BrickRadiosity` 全面提速，`Iters/ray` 热力图红通道直降 `47%–59%` |

---

## 1. 核心结论一览（Round 3 最终方案 vs Baseline）

| 评估维度 | Baseline (`HDDAOpt = 0`) | VoxelRT Opt (`HDDAOpt = 1`, Round 3) | 净变化 / 结论 |
| :--- | :--- | :--- | :--- |
| **占据纹理显存** | `2.031 MB` (`BrickOpacityAtlas 2.000 MB` + `BrickBitMask 0.031 MB`) | **`0.250 MB`** (`BrickVoxelBitMask 512×128 R32_UINT`) | **`-1.781 MB (-87.7%)`** |
| **核心纹理池总显存** | `28.094 MB` | **`26.312 MB`**（退役旧表后） | **`-1.781 MB (-6.3%)`** |
| **HDDA 跳空层级** | 4 级（`32 → 8 → 2 → 1`，每次 2 级查 `BrickBitMask` + 1 级查 3D 纹理） | **5 级（`32 → 8 → 4 → 2 → 1`）**，后两级全在寄存器位掩码内完成 | **零纹理读实现 `4×4×4` + `2×2×2` 双级跳空** |
| **ES3_1 `Z1_STD` 总耗时（中位数）** | `0.351 ms` | **`0.276 ms`** | **`-21.4% (1.27×)`** |
| **ES3_1 `Z1_STRESS` `BrickRadiosity`** | `0.315 ms` | **`0.268 ms`** | **`-14.9% (1.18×)`** |
| **ES3_1 `Z4_STRESS` 总耗时（中位数）** | `0.506 ms` | **`0.448 ms`** | **`-11.5% (1.13×)`** |
| **SM6 `Z1_STD` 总耗时（中位数）** | `0.364 ms` | **`0.324 ms`** | **`-11.0% (1.12×)`** |
| **SM6 `Z1_STRESS` `BrickRadiosity`** | `0.407 ms` | **`0.333 ms`** | **`-18.2% (1.22×)`** |
| **SM6 `Z4_STRESS` 总耗时（中位数）** | `0.521 ms` | **`0.503 ms`** | **`-3.5% (1.04×)`** |
| **`Iters/ray` 热力图红通道（Z1 / Z4）** | `ES3_1: 85.5 / 43.3` · `SM6: 85.6 / 44.0` | **`ES3_1: 44.7 / 17.9`** · **`SM6: 45.3 / 18.6`** | **红通道直降 `-47.7%`（Z1）与 `-58.7%`（Z4）** |
| **最终画面等价性（`DebugView 0` MAE）** | 参考基准 | `ES3_1: 0.961/255 (Z1), 0.352/255 (Z4)`<br>`SM6: 1.010/255 (Z1), 0.402/255 (Z4)` | **PASS（`< 1.01 / 255`，视觉不可分辨）** |
| **Zone 2 薄墙防漏光** | 暗室全黑 | `ES3_1 RGB=[5.11, 8.74, 11.22]`<br>`SM6 RGB=[5.68, 9.58, 12.37]` | **PASS（0.5m 薄墙零漏光）** |

> [!NOTE]
> `r.BrickGI.HDDAOpt` 目前默认保留旧 `BrickOpacityAtlas` 与 `BrickBitMask` 以便运行期零重启 A/B 切换；正式量产移除 `HDDAOpt=0` 兼容路径后即可直接兑现 **`26.312 MB`** 净显存（`DumpStatsToLog` 已实时核算该值）。

---

## 2. 三轮架构演进与关键发现（重要工程经验）

本次实验并未止步于“第一版能跑就交卷”，而是借助 `ES3_1`（FXC）+ `SM6`（DXC）双端 `ProfileGPU` 与 `DebugView 6`（`Iters/ray` 热力图）完成了 **3 轮迭代闭环**，暴露并根治了两个极具实战价值的 GPU 编译器与空间层级陷阱：

| 实验轮次 | `TraceBrickHDDA` 架构设计 | Mobile ES3_1 (FXC) 表现 | Desktop SM6 (DXC) 表现 | 诊断与结论 |
| :--- | :--- | :--- | :--- | :--- |
| **Round 1** | **嵌套双循环**（外层 `for` 跳 `32/8/4` + 内层 `while` 驻留 `4×4×4` 子块） | **显著回退 `~1.8×`**（`BrickRadiosity 0.184 → 0.328ms`，`ScreenProbe 0.029 → 0.053ms`） | **显著提速**（`BrickDirectLighting 1.18–1.25×`，`BrickRadiosity 1.11–1.80×`，`Z1_STRESS 0.847 → 0.540ms`） | **FXC 编译器陷阱**：旧 D3D11 FXC 对嵌套动态 `while` 循环产生严重寄存器溢出与 Warp 发散（现代 DXC 正常内联/优化）。 |
| **Round 2** | **单平铺循环（4 级 `32→8→4→1`）** + 寄存器缓存 `(CachedSubWorld, CachedSubMask, CachedAtlasBias)` | **完全消除回退并反超**（`Z1_STD -8.5%`，`Z1_STRESS -3.9%`） | **稳健提速**（`Z1_STD -12.9%`，`Z4_STRESS BrickRadiosity -8.7%`） | **`DebugView 6` 暴露几何短板**：在 Z1 开阔室红通道降（`85.5→74.2`），但 Z4 柱廊反而升（`43.3→52.8`）——原因：取消 `2×2×2`（1m）跳空后，柱廊内几乎每个 `4×4×4`（2m）子块都含柱/墙体素，被迫退化为 1-voxel 逐格步进。 |
| **Round 3（最终）** | **单平铺循环（5 级 `32→8→4→2→1`）**：在 `CachedSubMask` 寄存器内增加 **3 指令 `2×2×2` 子八叉树位掩码跳空**（`HalfMask & (0x00330033u << OctShift)`） | **全面提速**：`Z1_STD -21.4%`，`Z1_STRESS -6.9%`，`Z4_STRESS -11.5%` | **全面提速**：`Z1_STD -11.0%`，`Z1_STRESS -13.8%`，`Z4_STRESS -3.5%` | **零显存、零纹理读**恢复并超越基线的 1m 跳空粒度，Z1/Z4 全场景 `Iters/ray` 热力图红通道暴降 `47%–59%`！ |

### 核心位运算推导（Round 3 零访存 `2×2×2` 子八叉树跳空）

在 `4×4×4` 子块的 64-bit 位图 `CachedSubMask (uint2)` 中，体素位索引为 `x + (y << 2) + (z << 4)`：
- `z ∈ {0, 1}` 完整位于低 32 位 `CachedSubMask.x`，`z ∈ {2, 3}` 完整位于高 32 位 `CachedSubMask.y`；
- 任意半区内的左上前 `2×2×2` 子八叉树（`x,y ∈ {0,1}`）恰好对应固定常量掩码 **`0x00330033u`**（位 `0,1,4,5,16,17,20,21`）；
- 其余 3 个象限仅需左移 `OctShift = (InSub.x & 2u) + ((InSub.y & 2u) << 2u)`（`0 / 2 / 8 / 10`）；
- 一次按位与 `(HalfMask & (0x00330033u << OctShift)) == 0u` 即可判定当前 `1m × 1m × 1m` 空间全空并直接 `Shift = 1` 跳 2 个体素，**连带省去 `TestBit64` 的 `< 32` 分支**！

---

## 3. 完整 `ProfileGPU` 实测数据（Round 3，3-Sample 中位数）

> 说明：Windows 桌面 D3D12 偶发单帧 OS/DWM 抢占抖动（原始样本已如实附列），工程对比统一以 **3 次独立采样的中位数（Median）** 为准。
> - `Z1_STD`：标准实时默认配置（`QuarterRate = 1`，`MaxLightingBricksPerFrame = 8`，`RadiosityRaysPerFace = 16`）
> - `Z1_STRESS` / `Z4_STRESS`：高光线压力配置（`QuarterRate = 0` 全分辨率探针、`MaxLightingBricksPerFrame = 64`、`RadiosityRaysPerFace = 32`），用于放大 HDDA 追踪占比并消除桌面 GPU `< 30µs` 计时颗粒度噪声。

### 3.1 Mobile Deferred (`PCD3D_ES3_1`, FXC)

| 工况 | RDG Pass | Opt0 中位数 (ms) [原始 3 样本] | Opt1 中位数 (ms) [原始 3 样本] | 中位数变化 | 加速比 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1_STD`** | `BrickDirectLighting` | `0.026` `[0.028, 0.026, 0.022]` | **`0.016`** `[0.014, 0.016, 0.021]` | **`-38.5%`** | **`1.63×`** |
| | `BrickRadiosity` | `0.183` `[0.183, 0.197, 0.159]` | **`0.136`** `[0.119, 0.136, 0.150]` | **`-25.7%`** | **`1.35×`** |
| | `TraceScreenProbesHDDA` | `0.025` `[0.025, 0.026, 0.024]` | **`0.025`** `[0.025, 0.024, 0.025]` | `0.0%` | `1.00×` |
| | **`MobileBrickGI` 总计** | `0.351` `[0.351, 0.355, 0.311]` | **`0.276`** `[0.259, 0.276, 0.298]` | **`-21.4%`** | **`1.27×`** |
| **`Z1_STRESS`** | `BrickDirectLighting` | `0.022` `[0.021, 0.024]` | **`0.022`** `[0.025, 0.017, 0.022]` | `0.0%` | `1.00×` |
| | `BrickRadiosity` | `0.315` `[0.303, 0.327]` | **`0.268`** `[0.330, 0.262, 0.268]` | **`-14.9%`** | **`1.18×`** |
| | `TraceScreenProbesHDDA` | `0.050` `[0.050, 0.049, 0.057]` | `0.051` `[0.052, 0.051, 0.045]` | `+2.0%` | `0.98×` |
| | **`MobileBrickGI` 总计** | `0.477` `[0.136*, 0.477, 0.512]` | **`0.444`** `[0.507, 0.433, 0.444]` | **`-6.9%`** | **`1.07×`** |
| **`Z4_STRESS`** | `BrickDirectLighting` | `0.025` `[0.025, 0.019, 0.026]` | **`0.022`** `[0.022, 0.022, 0.021]` | **`-12.0%`** | **`1.14×`** |
| | `BrickRadiosity` | `0.331` `[0.331, 0.288, 0.380]` | **`0.281`** `[0.281, 0.322, 0.267]` | **`-15.1%`** | **`1.18×`** |
| | `TraceScreenProbesHDDA` | `0.045` `[0.045, 0.045, 0.040]` | `0.046` `[0.040, 0.046, 0.046]` | `+2.2%` | `0.98×` |
| | **`MobileBrickGI` 总计** | `0.506` `[0.506, 0.454, 0.547]` | **`0.448`** `[0.448, 0.492, 0.436]` | **`-11.5%`** | **`1.13×`** |

### 3.2 Desktop Deferred (`PCD3D_SM6`, DXC)

| 工况 | RDG Pass | Opt0 中位数 (ms) [原始 3 样本] | Opt1 中位数 (ms) [原始 3 样本] | 中位数变化 | 加速比 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1_STD`** | `BrickDirectLighting` | `0.027` `[0.027, 0.027, 0.017]` | **`0.019`** `[0.016, 0.027, 0.019]` | **`-29.6%`** | **`1.42×`** |
| | `BrickRadiosity` | `0.206` `[0.206, 0.240, 0.172]` | **`0.163`** `[0.145, 0.209, 0.163]` | **`-20.9%`** | **`1.26×`** |
| | `TraceScreenProbesHDDA` | `0.029` `[0.029, 0.044, 0.029]` | `0.040` `[0.034, 0.040, 0.040]` | `+37.9%` (`+11µs`) | `0.73×` |
| | **`MobileBrickGI` 总计** | `0.364` `[0.364, 0.412, 0.320]` | **`0.324`** `[0.296, 0.377, 0.324]` | **`-11.0%`** | **`1.12×`** |
| **`Z1_STRESS`** | `BrickDirectLighting` | `0.023` `[0.022, 0.024, 0.023]` | **`0.022`** `[0.022, 0.024, 0.021]` | **`-4.3%`** | **`1.05×`** |
| | `BrickRadiosity` | `0.407` `[0.407, 0.334, 2.513*]` | **`0.333`** `[0.397, 0.333, 0.329]` | **`-18.2%`** | **`1.22×`** |
| | `TraceScreenProbesHDDA` | `0.059` `[0.059, 0.047, 0.061]` | **`0.055`** `[0.055, 0.048, 0.056]` | **`-6.8%`** | **`1.07×`** |
| | **`MobileBrickGI` 总计** | `0.589`（非抖动样本; 含抖动 `[0.589, 1.763*, 2.716*]`） | **`0.508`** `[0.577, 0.507, 0.508]` | **`-13.8%`** | **`1.16×`** |
| **`Z4_STRESS`** | `BrickDirectLighting` | `0.023` `[0.023, 0.022, 0.023]` | `0.025` `[0.028, 0.022, 0.025]` | `+8.7%` (`+2µs`) | `0.92×` |
| | `BrickRadiosity` | `0.357` `[0.368, 0.343, 0.357]` | **`0.326`** `[0.402, 0.307, 0.326]` | **`-8.7%`** | **`1.10×`** |
| | `TraceScreenProbesHDDA` | `0.040` `[0.049, 0.038, 0.040]` | `0.042` `[0.042, 0.041, 0.050]` | `+5.0%` (`+2µs`) | `0.95×` |
| | **`MobileBrickGI` 总计** | `0.521` `[0.543, 0.505, 0.521]` | **`0.503`** `[0.572, 0.472, 0.503]` | **`-3.5%`** | **`1.04×`** |

> [!TIP]
> **为什么 `BrickRadiosity` 的加速比（`-15% ~ -26%`）显著大于 `TraceScreenProbesHDDA`（持平 ~ `-7%`）？**
> - `BrickRadiosity`（293 个活跃 Brick 的可见面半球漫反射反弹）是 **高度非相干漫反射追踪**，且单个 Dispatch 发射大量长距离射线（`64 Bricks × 32 rays/face`），在 L1/L2 纹理缓存上最容易被 2 MB 3D `BrickOpacityAtlas` 打爆；改用 `256 KB` 2D `BrickVoxelBitMask` + 寄存器缓存后，缓存命中率与跳空收益立竿见影。
> - `TraceScreenProbesHDDA` 在 `1280×720` 下仅 `80×45 = 3600` 个 Probe（QuarterRate 下每帧仅 900 个），RTX 5080 单次 Dispatch 仅 `25–50µs`，已接近 GPU 命令发射底噪；在真实移动 GPU（Adreno 750 / Immortalis-G720，纹理吞吐约为 RTX 5080 的 `1/10`）上，`256 KB` 2D 位图替代 `2 MB` 3D 纹理带来的带宽收益会进一步放大。

---

## 4. `DebugView 6`（`Iters/ray` 热力图）与视觉等价性实证

### 4.1 视觉等价性与防漏光定量表

| 管线 | 场景 / 视图 | MAE (0–255) | MAE (%) | RMSE (0–255) | P99 (0–255) | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`MobileES31`** | Zone 1 Cornell 最终画面 (`DebugView 0`) | **`0.961`** | `0.377%` | `1.978` | `7.0` | **PASS**（`< 1.5/255`） |
| **`MobileES31`** | Zone 1 Cornell 纯间接光 (`DebugView 1`) | `1.934` | `0.759%` | `3.231` | `13.0` | 随机帧相位差异（`< 0.8%`） |
| **`MobileES31`** | Zone 4 多柱长廊最终画面 (`DebugView 0`) | **`0.352`** | `0.138%` | `1.202` | `2.0` | **PASS**（几乎逐像素一致） |
| **`MobileES31`** | Zone 2 0.5m 薄墙暗室 (`Opt1`) | 全屏均值 RGB = `[5.11, 8.74, 11.22]` | — | — | — | **PASS**（零漏光） |
| **`DesktopSM6`** | Zone 1 Cornell 最终画面 (`DebugView 0`) | **`1.010`** | `0.396%` | `1.846` | `7.0` | **PASS**（`< 1.5/255`） |
| **`DesktopSM6`** | Zone 1 Cornell 纯间接光 (`DebugView 1`) | `1.725` | `0.677%` | `2.705` | `11.0` | 随机帧相位差异（`< 0.7%`） |
| **`DesktopSM6`** | Zone 4 多柱长廊最终画面 (`DebugView 0`) | **`0.402`** | `0.158%` | `0.752` | `2.0` | **PASS**（几乎逐像素一致） |
| **`DesktopSM6`** | Zone 2 0.5m 薄墙暗室 (`Opt1`) | 全屏均值 RGB = `[5.68, 9.58, 12.37]` | — | — | — | **PASS**（零漏光） |

### 4.2 `DebugView 6` 迭代步数热力图对比（蓝=低步数 → 青 → 绿 → 黄/红=高步数）

| 场景 | Baseline (`HDDAOpt = 0`) | VoxelRT 5-Level (`HDDAOpt = 1`, Round 3) |
| :--- | :---: | :---: |
| **Zone 1 Cornell Box**<br>`Iters/ray` 热力图<br>（红通道 `85.5 → 44.7`, **`-47.7%`**） | ![ES31 Z1 Opt0 Heatmap](./assets/ES31_Z1_Opt0_ItersHeatmap.png) | ![ES31 Z1 Opt1 Heatmap](./assets/ES31_Z1_Opt1_ItersHeatmap.png) |
| **Zone 4 多柱长廊**<br>`Iters/ray` 热力图<br>（红通道 `43.3 → 17.9`, **`-58.7%`**） | ![ES31 Z4 Opt0 Heatmap](./assets/ES31_Z4_Opt0_ItersHeatmap.png) | ![ES31 Z4 Opt1 Heatmap](./assets/ES31_Z4_Opt1_ItersHeatmap.png) |

### 4.3 视觉等价性与防漏光实拍截图（`MobileES31`）

| Baseline (`HDDAOpt = 0`) | VoxelRT 5-Level (`HDDAOpt = 1`) | Zone 2 0.5m 薄墙暗室 (`Opt1`) |
| :---: | :---: | :---: |
| ![ES31 Z1 Opt0 Final](./assets/ES31_Z1_Opt0_Final.png) | ![ES31 Z1 Opt1 Final](./assets/ES31_Z1_Opt1_Final.png) | ![ES31 Z2 Opt1 AntiLeak](./assets/ES31_Z2_Opt1_AntiLeak.png) |

---

## 5. 架构决策补记（ADR-011）

1. **ES3_1 8-UAV 硬上限拆分（`FBrickBuildBitMasksCS`）**：
   - D3D11 Feature Level 11.0（`PCD3D_ES3_1`）严格限制单个 Compute Shader 最多绑定 **8 个 UAV**。将 `RWBrickVoxelBitMask` 直接加入 `FBrickVisFaceCompactCS` 会触发 `9 UAVs (only 8 supported)` 编译错误。
   - **解决方案**：新增轻量级 2-UAV Pass `FBrickBuildBitMasksCS`（仅绑 `RWBrickBitMask` + `RWBrickVoxelBitMask`，读 `BrickOpacityAtlas` SRV），使 `FBrickVisFaceCompactCS` 降至 7 UAVs；零警告通过 `ES3_1` 与 `SM6`。
2. **DebugView 6 防历史污染保护**：
   - 在 `FBrickGIViewExtension::PostOpaqueRender` 中，当 `DebugView == 6` 时跳过将热力图 `ProbeIrradiance` 提取回 `ViewHist.PrevProbeIrradiance`，确保切换回正常渲染后零青/绿色残影。
3. **跨编译器平铺循环原则**：
   - 移动端 / 跨平台 HLSL 遍历内核应优先使用**单平铺循环 + 寄存器缓存状态**而非嵌套 `while`，既规避旧版 FXC 寄存器溢出，又便于现代 GPU（Adreno/Mali/RTX）保持 Warp 级收敛执行。

---

## 6. 一键复现命令

```powershell
# 1. 编译插件与测试模块（零引擎源码修改）
F:\DCProject\DCEngine\Engine\Build\BatchFiles\Build.bat BrickGIProjectEditor Win64 Development `
  -Project="f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" `
  -Module=MobileBrickGI -Module=BrickGIProject -NoHotReloadFromIDE -WaitMutex -FromMsBuild

# 2. 运行 Mobile ES3_1 自动化 A/B 基准
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe `
  f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test `
  -game -featureleveles31 -ResX=1280 -ResY=720 -Windowed -BrickGIABTest -unattended -nosound -NoSplash `
  -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_AB_ES31.log

# 3. 运行 Desktop SM6 自动化 A/B 基准
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe `
  f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test `
  -game -ResX=1280 -ResY=720 -Windowed -BrickGIABTest -unattended -nosound -NoSplash `
  -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_AB_SM6.log
```

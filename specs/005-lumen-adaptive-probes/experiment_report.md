# Spec 005 实测验证与 A/B 对比实验报告

- **测试日期**：2026-12-07
- **测试引擎与分辨率**：UE 5.8.4，`1280×720`（`ProbeGrid = 80×45`，启用 Adaptive 后 `AtlasGrid = 80×57`），`Radiosity=1, QuarterRate=1, HDDAOpt=1`
- **双端日志审计**：
  - `MobileES31`（`PCD3D_ES3_1`）：`BRICKGI_ADAPTIVE_AB_COMPLETE = True`，**`ERR_COUNT = 0`**
  - `DesktopSM6`（`PCD3D_SM6`）：`BRICKGI_ADAPTIVE_AB_COMPLETE = True`，**`ERR_COUNT = 0`**
- **复现命令**：
  - ES31：`UnrealEditor-Cmd.exe BrickGIProject.uproject /Game/Maps/L_BrickGI_Test -game -ResX=1280 -ResY=720 -Windowed -nosplash -unattended -nop4 -FeatureLevelES31 -DisablePlugins=NNEDenoiser -BrickGIAdaptiveABTest "-LOG=BrickGI_AdaptiveAB_ES31.log"`
  - SM6：去掉 `-FeatureLevelES31`，`"-LOG=BrickGI_AdaptiveAB_SM6.log"`
  - 汇总脚本：`python Scripts/analyze_adaptive.py --assets`

---

## 1. 5 模式实验矩阵与实测显存账单（`BrickGI.DumpStats`）

| 模式代号 | 配置组合 | AtlasGrid | Screen Probe VRAM | 较 `A0_ScalarBase` | 较 `A2_StochNoAdapt` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`A0_ScalarBase`** | `Octa=0, Half=0, Adapt=0` | `80×45` | `11.536 MB` | 基线 | `-2.636 MB` |
| **`A1_ScalarAdapt`** | `Octa=0, Half=0, Adapt=1` | `80×57` | `11.885 MB` | `+0.349 MB (+3.0%)` | `-2.287 MB` |
| **`A2_StochNoAdapt`** | `Octa=1, SHConv=1, Stoch=1, Half=0, Adapt=0` | `80×45` | `14.172 MB` | `+2.636 MB (+22.9%)` | 基线 |
| **`A3_StochAdapt`** | `Octa=1, SHConv=1, Stoch=1, Half=0, Adapt=1` | `80×57` | `15.225 MB` | `+3.689 MB (+32.0%)` | **`+1.053 MB (+7.4%)`** |
| **`A4_StochAdaptHalf`** | `Octa=1, SHConv=1, Stoch=1, Half=1, Adapt=1` | `80×57` | **`7.315 MB`** | **`-4.221 MB (-36.6%)`** | **`-6.857 MB (-48.4%)`** |

> 全部 5 个 1D 自适应缓冲 + 2 槽 IndirectArgs 合计仅占用 `~90 KB`，显存增量主要来自 `+12` 行 Octa/Probe 纹理槽位；配合 `HalfRes=1`（`A4`）可将 Screen Probe 总显存压至 `7.315 MB`（比纯标量基线还低 `36.6%`）。

---

## 2. 实测 GPU 耗时（`ProfileGPU` 连续 3 帧中位数，单位 `ms`，含全链所有 Pass）

### 2.1 `MobileES31`（`PCD3D_ES3_1`）

| Pass（Z1 / Z4） | `A0_ScalarBase` | `A1_ScalarAdapt` | `A2_StochNoAdapt` | `A3_StochAdapt` | `A4_StochAdaptHalf` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AdaptiveProbeMark` | — | `0.003` / `0.003` | — | `0.003` / `0.003` | `0.003` / `0.003` |
| `AdaptiveProbeSpawn` | — | `0.004` / `0.007` | — | `0.004` / `0.006` | `0.004` / `0.006` |
| `SetupAdaptiveProbeIndirectArgs` | — | `0.002` / `0.002` | — | `0.002` / `0.002` | `0.002` / `0.002` |
| **Adaptive 3-Pass 合计** | — | **`0.009` / `0.012`** | — | **`0.009` / `0.011`** | **`0.009` / `0.011`** |
| `OctaReproject` | — | — | `0.009` / `0.009` | `0.011` / `0.011` | `0.011` / `0.010` |
| `TraceScreenProbesHDDA` | `0.038` / `0.037` | `0.040` / `0.037` | `0.026` / `0.027` | **`0.026` / `0.028`** (`+0.0% / +3.7%`) | `0.027` / `0.027` |
| `OctaFilter` | — | — | `0.013` / `0.013` | `0.014` / `0.014` | `0.015` / `0.015` |
| `IntegrateScreenProbes` | `0.029` / `0.028` | `0.031` / `0.033` | `0.017` / `0.017` | **`0.019` / `0.019`** (`-34.5%` vs A0) | **`0.009` / `0.009`** (`-69.0%` vs A0) |
| `TemporalDenoise` | `0.015` / `0.015` | `0.015` / `0.016` | `0.015` / `0.015` | `0.015` / `0.015` | `0.007` / `0.007` |
| `BrickGIComposite` | `0.009` / `0.007` | `0.007` / `0.007` | `0.007` / `0.007` | `0.008` / `0.007` | `0.027` / `0.026` |
| **Full FinalGather（全链所有 Pass）** | **`0.108` / `0.103`** | `0.119` / `0.123` | `0.097` / `0.098` | **`0.114` / `0.117`** (`+0.017 / +0.019 ms` vs A2) | `0.116` / `0.116` |

### 2.2 `DesktopSM6`（`PCD3D_SM6`）

| Pass（Z1 / Z4） | `A0_ScalarBase` | `A1_ScalarAdapt` | `A2_StochNoAdapt` | `A3_StochAdapt` | `A4_StochAdaptHalf` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Adaptive 3-Pass 合计** | — | **`0.010` / `0.012`** | — | **`0.009` / `0.014`** | **`0.009` / `0.012`** |
| `OctaReproject` | — | — | `0.009` / `0.008` | `0.011` / `0.011` | `0.011` / `0.011` |
| `TraceScreenProbesHDDA` | `0.025` / `0.025` | `0.042` / `0.039` | `0.028` / `0.028` | **`0.027` / `0.028`** (`-3.6% / +0.0%`) | `0.028` / `0.027` |
| `OctaFilter` | — | — | `0.011` / `0.011` | `0.013` / `0.013` | `0.012` / `0.012` |
| `IntegrateScreenProbes` | `0.030` / `0.029` | `0.030` / `0.029` | `0.019` / `0.017` | **`0.019` / `0.022`** | **`0.009` / `0.009`** |
| `TemporalDenoise` | `0.017` / `0.017` | `0.016` / `0.015` | `0.015` / `0.015` | `0.015` / `0.016` | `0.009` / `0.008` |
| `BrickGIComposite` | `0.010` / `0.010` | `0.010` / `0.010` | `0.010` / `0.009` | `0.009` / `0.009` | `0.025` / `0.024` |
| **Full FinalGather（全链所有 Pass）** | **`0.096` / `0.096`** | `0.125` / `0.121` | `0.101` / `0.097` | **`0.114` / `0.124`** (`+0.013 / +0.027 ms` vs A2) | `0.115` / `0.113` |

> **性能结论（坦诚账单）**：
> - 3 个自适应放置 Pass 自身极轻，仅 **`0.009–0.014 ms`**；借助 `DispatchIndirect`，`TraceScreenProbesHDDA` 在 Z1/Z4 下几乎零增加（`-3.6% ~ +3.7%`）；`IntegrateScreenProbes` 在 ES31 下仅 `+0.002 ms`（`0.017 → 0.019 ms`），依然比标量 `A0`（`0.029 ms`）快 **`34.5%`**。
> - 加上 `OctaReproject` / `OctaFilter` / `Reproject` 间接行增量后，全链 `Full FinalGather` 总开销为 **`+0.013 ~ +0.027 ms`**（`A3` 全链约 `0.114–0.124 ms`，其中 ES31 Z1 仅比 `A0_ScalarBase` `0.108 ms` 多 `+0.006 ms` / `+5.6%`！）。
> - `A4_StochAdaptHalf` 在桌面 RTX GPU 上因 `BrickGIComposite` 的双边上采样（`0.025–0.027 ms`）抵消了 `Integrate + Denoise` 的节省，但在移动端内存带宽受限设备上能直接节省 **`-52%` Screen Probe 显存（`15.225 → 7.315 MB`）与 `-75%` GI 读写带宽**。

---

## 3. 核心画质突破：亚探针 `±45°` 褶皱浮雕墙（`6.9 px` 微斜面）

| 模式 | ES31 `Relief_Final` R-G std | ES31 `Relief_Final` `P90-P10` | SM6 `Relief_Final` R-G std | SM6 `Relief_Final` `P90-P10` | ES31 `Relief_Indirect` `P90-P10` | 视觉评估 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `A0_ScalarBase` | `16.17` | `42.54` | `16.13` | `42.26` | `38.39` | 中部存在明显纵向拍频暗带 |
| **`A1_ScalarAdapt`** | `17.44` (`+7.9%`) | `43.95` (`+3.3%`) | `17.50` (`+8.5%`) | `44.20` (`+4.6%`) | `38.46` | **拍频暗带彻底消除**，全幅条纹锐利 |
| `A2_StochNoAdapt` | `12.64` | `34.18` | `12.52` | `33.63` | `28.97` | **严重 `16 px` 斑块/混叠空洞** |
| **`A3_StochAdapt`** | **`17.71` (`+40.1%`)** | **`44.96` (`+31.5%`)** | **`17.79` (`+42.1%`)** | **`45.30` (`+34.7%`)** | **`37.57` (`+29.7%`)** | **所有 `16 px` 斑块归零！全幅红绿微斜面清晰锐利，超越标量基线！** |
| `A4_StochAdaptHalf` | `11.89` | `29.95` | `12.52` | `31.56` | `25.99` | 所有 `16 px` 斑块归零；半分辨率上采样令峰值对比略柔和 |

### 视觉对比（MobileES31 浮雕墙实拍）

| `A2_StochNoAdapt`（关闭 Adaptive：严重 `16 px` 斑块空洞） | `A3_StochAdapt`（开启 Adaptive：斑块归零，锐利超越基线） |
| :---: | :---: |
| ![A2_StochNoAdapt Relief](./assets/es31_a2_stoch_noadapt_relief.png) | ![A3_StochAdapt Relief](./assets/es31_a3_stoch_adapt_relief.png) |

| `A0_ScalarBase`（标量无 Adaptive：中部拍频暗带） | `A1_ScalarAdapt`（标量 + Adaptive：拍频暗带消除） |
| :---: | :---: |
| ![A0_ScalarBase Relief](./assets/es31_a0_scalar_base_relief.png) | ![A1_ScalarAdapt Relief](./assets/es31_a1_scalar_adapt_relief.png) |

---

## 4. 窄天花板条带、平面一致性、时间稳定性与防漏光

### 4.1 Z1 顶部窄天花板条带 `16 px` 边界跳变（`Z1_Indirect`）
| 模式 | ES31 `16px-edge |dL|` | ES31 边界/内部比 | SM6 `16px-edge |dL|` | SM6 边界/内部比 |
| :--- | :--- | :--- | :--- | :--- |
| `A0_ScalarBase` | `0.316` | `1.91x` | `0.398` | `1.44x` |
| `A1_ScalarAdapt` | `0.291` | `1.79x` | `0.343` | `1.31x` |
| `A2_StochNoAdapt` | `0.181` | `1.03x` | `0.288` | `0.99x` |
| **`A3_StochAdapt`** | **`0.143` (`-21.0%`)** | **`0.78x`** | **`0.267`** | **`0.91x`** |
| `A4_StochAdaptHalf` | `0.152` | `0.86x` | `0.253` | `0.91x` |

> **坦诚残余观察**：在 Z1 顶部 `8 px` 窄天花板条带上，`A3_StochAdapt` 消除了锐利的 `16 px` 棋盘格跳变（ES31 边界跳变 `-21.0%`），但在视觉放大下仍可见微弱的 `~48–64 px` 宽带起伏——原因是 `GenerateScreenProbesCS` 的 `SubOffset.y` 以 4-tile 周期循环（`y=6..9`），其中 3/4 均匀探针已落在天花板上，而 `2×2` 随机 1-probe 在单行天花板上的水平混合跨度天然小于 `3×3` 高斯核。

### 4.2 其他回归指标汇总
- **Z1 平坦墙面一致性**：`A3_StochAdapt vs A2_StochNoAdapt` `MAE = 0.401 (0.157%)`（ES31）/ `0.512 (0.201%)`（SM6），四面墙亮度差异 `< 1/255`，证实平坦表面零扰动。
- **8 帧时间稳定性（DebugView 1）**：
  - `A3_StochAdapt`：ES31 `consec MAE = 0.436 → 0.352`（`max vs T0 = 2.44`），SM6 `0.442 → 0.388`（`max vs T0 = 2.38`），单调收敛无闪烁。
  - `A4_StochAdaptHalf`：ES31 `0.445 → 0.367`，SM6 `0.453 → 0.398`。
- **曲面球体（`Curved_Indirect`）**：`A3_StochAdapt` 达成全场最低表面粗糙度 `rough = 0.034`（ES31）/ `0.031`（SM6，优于 `A0` 的 `0.043 / 0.048`）。
- **Z2 `0.5m` 薄墙防漏光**：`A3_StochAdapt` 暗室均值 `[3.28, 6.33, 9.48]`（ES31）/ `[3.44, 6.74, 10.44]`（SM6），零漏光。

| Z1 Cornell Box（`ES31 A3_StochAdapt`） | Z4 多柱廊边缘（`ES31 A3_StochAdapt`） | Z2 0.5m 薄墙防漏光（`ES31 A3_StochAdapt`） |
| :---: | :---: | :---: |
| ![ES31 A3 Z1](./assets/es31_a3_stoch_adapt_z1.png) | ![ES31 A3 Z4](./assets/es31_a3_stoch_adapt_z4.png) | ![ES31 A3 Z2](./assets/es31_a3_stoch_adapt_z2_antileak.png) |

---

## 5. 推荐部署配置建议

| 目标档位 | 推荐 CVar 组合 | 特点与取舍 |
| :--- | :--- | :--- |
| **高画质全分辨率（桌面 / 旗舰移动）** | `Octa=1, OctaSHConv=1, OctaStochastic=1, AdaptiveProbes=1, HalfRes=0` (`A3`) | **综合最佳**：彻底修复 `OctaStochastic` 的亚探针微表面与窄边缘混叠，`Integrate` 仅 `0.019 ms`，ES31 Z1 全链 `0.114 ms`（仅比标量基线 `+0.006 ms`），显存 `15.225 MB`。 |
| **省显存/低带宽移动端档位** | `Octa=1, OctaSHConv=1, OctaStochastic=1, AdaptiveProbes=1, HalfRes=1` (`A4`) | 显存压至 **`7.315 MB`**（比标量基线省 `-36.6%`），GI 像素带宽 `-75%`，同样彻底消除 `16 px` 斑块，仅微斜面对比度因半分辨率上采样略柔和。 |
| **极致低开销基线（默认）** | `AdaptiveProbes=0` | 零额外显存、零额外 Pass，保持默认关闭供项目按需开启。 |

# Spec 003 实验报告：Brixelizer GI 启发式 L1 SH 方向探针与半分辨率双边上采样 A/B 实测对比

| 实验元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `003-brixelizer-l1sh-halfres` |
| **基线版本** | `v0.2.0-voxelrt-ab` (`1e6d911`，`r.BrickGI.L1SH = 0` + `r.BrickGI.HalfRes = 0`) |
| **实验硬件** | Windows 11 · AMD Ryzen 9 9950X · NVIDIA RTX 5080 (D3D12) · `1280×720` |
| **测试管线** | **Mobile Deferred (`PCD3D_ES3_1`, FXC)** + **Desktop Deferred (`PCD3D_SM6`, DXC)** |
| **测试关卡** | `/Game/Maps/L_BrickGI_Test`（Zone 1 Cornell Box / Zone 2 0.5m 薄墙暗室 / Zone 4 多柱长廊） |
| **测试脚本** | `-BrickGIBrixelABTest`（`BrickGITestHarness.cpp` 自动化序列，99 步；每工况 3 次 `ProfileGPU` 采样取中位数） |
| **分析脚本** | `Scripts/analyze_brixelab.py`（日志解析 + 截图 MAE/RMSE/P99 + 曲面指标 + 归档导出 + L1 SH 核 ground-truth 校验） |
| **验收结论** | **3 / 5 PASS** — AC-1、AC-2、AC-5 通过；AC-3 部分通过（4 组对比中 3 组达标，`SM6 Z1` 标量半分辨率 `MAE 2.101` 略超 `2.0`）；**AC-4 未被本次实验证实**（见 §4.3） |

> [!IMPORTANT]
> 本报告如实记录了三项与 Spec 预期不一致的发现：① 半分辨率的 **Pass 级加速（`-52% ~ -57%`）远大于后处理链净收益（`-4% ~ -23%`）**，因为全分辨率双边 `BrickGIComposite` 回吐了约 `+0.012 ~ 0.020 ms`；② `L1SH = 1` 相对标量基线存在 **`+3% ~ +10%` 的系统性辐照度偏移**（蓝通道最大）；③ 用于验证 AC-4 的光滑球体 **未能体现 L1 SH 的方向性优势**。当前 CVar 默认值为 `L1SH = 1, HalfRes = 1`（FullOpt），是否保持该默认值见 §6 待决策项。

---

## 1. 四种配置与核心结论一览

| 配置 | `L1SH` | `HalfRes` | Screen Probe 屏幕缓冲池 | `Integrate+Denoise` (`ES31 Z1`) | `BrickGIComposite` (`ES31 Z1`) | Z1 最终画面 vs Base `MAE` |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **Base** | 0 | 0 | `11.536 MB` | `0.043 ms` | `0.007 ms` | 参考基准 |
| **L1SH** | 1 | 0 | `11.803 MB` (`+0.267`) | `0.054 ms` (`+25.6%`) | `0.006 ms` | `5.713 / 255` |
| **Half** | 0 | 1 | **`3.625 MB` (`-68.6%`)** | **`0.019 ms` (`-55.8%`)** | `0.024 ms` | `1.783 / 255` |
| **FullOpt** | 1 | 1 | **`3.893 MB` (`-66.2%`)** | **`0.021 ms` (`-51.2%`)** | `0.027 ms` | `5.622 / 255` |

> `MAE` 中 L1SH 带来的 `~5.7 / 255` 差异主要来自 §4.4 的系统性亮度偏移，而非几何伪影；`Half` 与 Base 的 `1.78 / 255` 为时域噪声相位差异（§4.2）。

---

## 2. 验收项逐项结论

| 验收项 | 通过标准 | 实测结果 | 结论 |
| :--- | :--- | :--- | :--- |
| **AC-1 屏幕显存** | `IndirectDiffuse` / `IndirectHistory` 各降 `75%`；缓冲池净降 `> 7.0 MB` | 两张纹理各 `3.516 → 0.879 MB`、`7.031 → 1.758 MB`（`-75%`）；缓冲池 `11.536 → 3.893 MB`（**`-7.643 MB`**） | **PASS** |
| **AC-2 Pass 加速** | `Integrate+Denoise` 显著下降，如实记录 `Composite` 增量与净收益 | `Integrate+Denoise`：`ES31 -55.8% / -56.1%`，`SM6 -56.5% / -56.5%`（Z1 / Z4）；`Composite`：`+0.012 ~ +0.020 ms`；三 Pass 合计净降 `ES31 -14% / -15%`，`SM6 -23% / -25%`（标量半分辨率） | **PASS**（Pass 级）|
| **AC-3 画质等价** | `HalfRes=1` vs `0` 在 Zone 1 / Zone 4 `MAE < 2.0 / 255`；Zone 2 零漏光 | 标量探针：`ES31 Z1 1.783` ✅ · `SM6 Z1 2.101` ❌ · `ES31 Z4 0.789` ✅ · `SM6 Z4 0.836` ✅；L1 SH 下四组均 `< 0.82`；Zone 2 暗室全黑 | **部分通过（3 / 4）** |
| **AC-4 L1 SH 方向细节** | 曲面体上 `L1SH=0` vs `1` 的红绿方向色差分离度定量对比 | 光滑球体上 L1SH 的左右 `R-G` 分离度 **低于** 标量基线（`ES31: 1.70 vs 2.92`），仅平滑度略优（二阶差分 `0.032 vs 0.037`） | **未证实**（测试体设计不足，见 §4.3） |
| **AC-5 稳定性与编译** | `ES3_1`（`≤ 8 UAV`）与 `SM6` 零警告编译；`FullOpt` 静止 8 帧 `MAE < 0.5 / 255` | 双端着色器 `Error / Warning = 0`，`ensure = 0`，`Fatal = 0`；静止连续帧 `MAE`：`ES31 0.153 ~ 0.156`，`SM6 0.231 ~ 0.237`（对 T0 最大 `0.231 / 0.299`） | **PASS** |

---

## 3. 显存与 `ProfileGPU` 实测数据

### 3.1 Screen Probe 屏幕缓冲池显存（`BrickGI.DumpStats` 实时核算，`1280×720`，双端一致）

| 配置 | `HalfRes` / `L1SH` | 缓冲池总计 | 相对 Base | 说明 |
| :--- | :---: | :--- | :--- | :--- |
| Base | `0 / 0` | `11.536 MB` | — | `IndirectDiffuse 3.516 + IndirectHistory 7.031 + Probe 纹理 0.989` |
| L1SH | `0 / 1` | `11.803 MB` | `+0.267 MB` | 新增 `ProbeSH_R/G/B`（当前 + 重投影 + Filtered 各 `80×45 RGBA16F ×3`）+ `Mip 40×23 ×3` |
| Half | `1 / 0` | `3.625 MB` | `-7.911 MB (-68.6%)` | L1SH 纹理退化为未分配的 `1×1` 占位 |
| FullOpt | `1 / 1` | **`3.893 MB`** | **`-7.643 MB (-66.2%)`** | design.md 预估 `3.900 MB`，实测偏差 `< 0.2%` |

### 3.2 Mobile Deferred (`PCD3D_ES3_1`, FXC) — 3 样本中位数 [原始样本]

| 工况 | RDG Pass | Base | L1SH | Half | FullOpt |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1`** | `TraceScreenProbesHDDA` | `0.035` `[0.035, 0.476*, 0.024]` | `0.034` `[0.022, 0.035, 0.034]` | `0.023` `[0.023, 0.023, 0.024]` | `0.035` `[0.035, 0.035, 0.022]` |
| | `IntegrateScreenProbes` | `0.028` `[0.028, 0.032, 0.028]` | `0.041` `[0.041, 0.041, 0.040]` | **`0.012`** `[0.012, 0.011, 0.012]` | **`0.014`** `[0.013, 0.015, 0.014]` |
| | `TemporalDenoise` | `0.015` `[0.015, 0.016, 0.015]` | `0.013` `[0.013, 0.015, 0.013]` | **`0.007`** `[0.008, 0.007, 0.007]` | **`0.007`** `[0.006, 0.007, 0.007]` |
| | `BrickGIComposite` | `0.007` `[0.007, 0.008, 0.007]` | `0.006` `[0.006, 0.007, 0.006]` | `0.024` `[0.024, 0.023, 0.024]` | `0.027` `[0.025, 0.027, 0.027]` |
| | **Integrate + Denoise** | `0.043` | `0.054` (`+25.6%`) | **`0.019` (`-55.8%`)** | **`0.021` (`-51.2%`)** |
| | **三 Pass 合计** | `0.050` | `0.060` (`+20.0%`) | `0.043` (`-14.0%`) | `0.048` (`-4.0%`) |
| | `MobileBrickGI` 总计（inclusive） | `0.298` `[0.298, 0.801*, 0.264]` | `0.295` `[0.295, 0.351, 0.274]` | `0.275` `[0.275, 0.298, 0.252]` | `0.279` `[0.279, 0.330, 0.268]` |
| **`Z4`** | `TraceScreenProbesHDDA` | `0.030` `[0.036, 0.030, 0.025]` | `0.036` `[0.024, 0.036, 0.036]` | `0.023` `[0.023, 0.023, 0.021]` | `0.033` `[0.038, 0.021, 0.033]` |
| | `IntegrateScreenProbes` | `0.028` `[0.028, 0.028, 0.027]` | `0.039` `[0.039, 0.039, 0.040]` | **`0.011`** `[0.011, 0.011, 0.011]` | **`0.015`** `[0.015, 0.014, 0.015]` |
| | `TemporalDenoise` | `0.013` `[0.013, 0.013, 0.013]` | `0.013` `[0.013, 0.013, 0.015]` | **`0.007`** `[0.007, 0.007, 0.007]` | **`0.006`** `[0.007, 0.006, 0.006]` |
| | `BrickGIComposite` | `0.006` `[0.009, 0.006, 0.006]` | `0.006` `[0.006, 0.006, 0.007]` | `0.022` `[0.022, 0.023, 0.022]` | `0.026` `[0.026, 0.025, 0.026]` |
| | **Integrate + Denoise** | `0.041` | `0.052` (`+26.8%`) | **`0.018` (`-56.1%`)** | **`0.021` (`-48.8%`)** |
| | **三 Pass 合计** | `0.047` | `0.058` (`+23.4%`) | `0.040` (`-14.9%`) | `0.047` (`0.0%`) |
| | `MobileBrickGI` 总计（inclusive） | `0.306` `[0.503*, 0.289, 0.306]` | `0.295` `[0.325, 0.295, 0.292]` | `0.256` `[0.294, 0.248, 0.256]` | `0.300` `[0.320, 0.273, 0.300]` |

### 3.3 Desktop Deferred (`PCD3D_SM6`, DXC) — 3 样本中位数 [原始样本]

| 工况 | RDG Pass | Base | L1SH | Half | FullOpt |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1`** | `TraceScreenProbesHDDA` | `0.026` `[0.029, 0.025, 0.026]` | `0.026` `[0.026, 0.023, 0.028]` | `0.026` `[0.026, 0.026, 0.026]` | `0.025` `[0.025, 0.025, 0.025]` |
| | `IntegrateScreenProbes` | `0.029` `[0.029, 0.029, 0.029]` | `0.039` `[0.039, 0.039, 0.038]` | **`0.012`** `[0.012, 0.012, 0.012]` | **`0.013`** `[0.013, 0.014, 0.013]` |
| | `TemporalDenoise` | `0.017` `[0.022, 0.017, 0.017]` | `0.017` `[0.017, 0.017, 0.017]` | **`0.008`** `[0.009, 0.008, 0.008]` | **`0.008`** `[0.008, 0.007, 0.008]` |
| | `BrickGIComposite` | `0.010` `[0.011, 0.010, 0.010]` | `0.010` `[0.010, 0.010, 0.010]` | `0.023` `[0.023, 0.023, 0.023]` | `0.025` `[0.025, 0.025, 0.024]` |
| | **Integrate + Denoise** | `0.046` | `0.056` (`+21.7%`) | **`0.020` (`-56.5%`)** | **`0.021` (`-54.3%`)** |
| | **三 Pass 合计** | `0.056` | `0.066` (`+17.9%`) | `0.043` (`-23.2%`) | `0.046` (`-17.9%`) |
| | `MobileBrickGI` 总计（inclusive） | `0.341` `[0.341, 0.333, 0.349]` | `0.328` `[0.328, 0.355, 0.303]` | `0.309` `[0.309, 0.341, 0.275]` | `0.353` `[0.364, 0.353, 0.294]` |
| **`Z4`** | `TraceScreenProbesHDDA` | `0.025` `[0.025, 0.024, 0.026]` | `0.026` `[0.026, 0.027, 0.026]` | `0.026` `[0.024, 0.027, 0.026]` | `0.026` `[0.027, 0.026, 0.025]` |
| | `IntegrateScreenProbes` | `0.029` `[0.029, 0.029, 0.028]` | `0.038` `[0.039, 0.038, 0.038]` | **`0.012`** `[0.012, 0.012, 0.012]` | **`0.014`** `[0.014, 0.014, 0.014]` |
| | `TemporalDenoise` | `0.017` `[0.017, 0.017, 0.017]` | `0.016` `[0.016, 0.016, 0.016]` | **`0.008`** `[0.008, 0.008, 0.009]` | **`0.008`** `[0.007, 0.008, 0.008]` |
| | `BrickGIComposite` | `0.010` `[0.010, 0.010, 0.009]` | `0.010` `[0.010, 0.010, 0.010]` | `0.022` `[0.022, 0.022, 0.022]` | `0.025` `[0.025, 0.025, 0.024]` |
| | **Integrate + Denoise** | `0.046` | `0.054` (`+17.4%`) | **`0.020` (`-56.5%`)** | **`0.022` (`-52.2%`)** |
| | **三 Pass 合计** | `0.056` | `0.064` (`+14.3%`) | `0.042` (`-25.0%`) | `0.047` (`-16.1%`) |
| | `MobileBrickGI` 总计（inclusive） | `0.359` `[0.359, 0.317, 0.361]` | `0.324` `[0.376, 0.324, 0.307]` | `0.410` `[0.465*, 0.286, 0.410]` | `0.314` `[0.318, 0.311, 0.314]` |

> `*` 标记为桌面 D3D12 偶发的 OS/DWM 抢占抖动样本（中位数已剔除）。`GenerateScreenProbes`（`≤ 0.001 ms`）、`ReprojectScreenProbes`（`0.004 ~ 0.007 ms`）、`FilterScreenProbes`（`0.005 ms`）、`BuildScreenProbeMipmap`（`0.003 ms`）四项在所有配置下均处于计时颗粒度底噪，未列出。

### 3.4 耗时解读

- **半分辨率的收益被 `Composite` 部分回吐**：`Integrate + Denoise` 从 `0.043 ~ 0.046 ms` 降至 `0.019 ~ 0.022 ms`（`-52% ~ -57%`），但全分辨率 `BrickGIComposite` 从 `0.006 ~ 0.010 ms` 升至 `0.022 ~ 0.027 ms`（2×2 历史采样 + 偶像素锚点深度/法线读取 + L1 SH 调制）。三 Pass 合计：标量半分辨率净省 `0.007 ms`（`ES31`）/ `0.013 ms`（`SM6`），FullOpt 净省 `0 ~ 0.010 ms`。
- **`MobileBrickGI` 总耗时无显著变化**：总量由 `BrickRadiosity`（`0.135 ~ 0.208 ms`）主导，后处理链只占 `~15%`。半分辨率的主要价值在显存（`-7.6 MB`）与带宽，而非本机（RTX 5080）的桌面 GPU 时间；在纹理带宽约为其 `1/10` 的移动 GPU 上收益预计更大，但**本实验未在真机验证**。
- **L1 SH 的代价**：全分辨率 `IntegrateScreenProbes` 增加 `+31% ~ +46%`（每像素 3 张额外 SH 纹理采样 + Geomerics 求值）；半分辨率下仅增加 `+0.002 ~ 0.004 ms`。

---

## 4. 画质等价性、防漏光与方向细节

### 4.1 最终画面等价性（`DebugView 0`，`0–255` 尺度，全屏）

| 管线 | 对比 | MAE | MAE (%) | RMSE | P99 | 最大值 | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `MobileES31` | **HalfRes 效果（标量）Z1** `M0 vs M2` | **`1.783`** | `0.699%` | `3.139` | `8.7` | `50` | **PASS** |
| `MobileES31` | HalfRes 效果（L1SH）Z1 `M1 vs M3` | `0.686` | `0.269%` | `1.280` | `3.7` | `13` | **PASS** |
| `MobileES31` | **HalfRes 效果（标量）Z4** `M0 vs M2` | **`0.789`** | `0.309%` | `1.599` | `5.3` | `41` | **PASS** |
| `MobileES31` | HalfRes 效果（L1SH）Z4 `M1 vs M3` | `0.668` | `0.262%` | `1.190` | `3.7` | `16` | **PASS** |
| `MobileES31` | L1SH 效果（全分辨率）Z1 `M0 vs M1` | `5.713` | `2.240%` | `8.538` | `18.7` | `44` | 系统性亮度偏移（§4.4） |
| `MobileES31` | FullOpt vs Base Z1 `M0 vs M3` | `5.622` | `2.205%` | `8.458` | `18.7` | `47` | 同上 |
| `MobileES31` | FullOpt vs Base Z4 `M0 vs M3` | `4.536` | `1.779%` | `5.452` | `10.7` | `44` | 同上 |
| `DesktopSM6` | **HalfRes 效果（标量）Z1** `M0 vs M2` | **`2.101`** | `0.824%` | `3.460` | `10.0` | `34` | **FAIL（超 `0.101`）** |
| `DesktopSM6` | HalfRes 效果（L1SH）Z1 `M1 vs M3` | `0.817` | `0.321%` | `1.508` | `4.3` | `37` | **PASS** |
| `DesktopSM6` | HalfRes 效果（标量）Z4 `M0 vs M2` | `0.836` | `0.328%` | `1.459` | `5.0` | `29` | **PASS** |
| `DesktopSM6` | HalfRes 效果（L1SH）Z4 `M1 vs M3` | `0.819` | `0.321%` | `1.371` | `4.3` | `27` | **PASS** |
| `DesktopSM6` | L1SH 效果（全分辨率）Z1 / Z4 | `5.933` / `4.420` | `2.327%` / `1.734%` | — | — | — | 系统性亮度偏移（§4.4） |
| `DesktopSM6` | FullOpt vs Base Z1 / Z4 | `6.047` / `4.439` | `2.371%` / `1.741%` | — | — | — | 同上 |

> [!NOTE]
> `SM6 Z1` 标量半分辨率 `MAE 2.101` 略超阈值。差异热力图（`ES31_Z1_HalfRes_Scalar_DiffHeat.png` / `SM6_Z1_HalfRes_Scalar_DiffHeat.png`，`×12` 增益）显示：平面上是低频的**时域噪声相位差**（半分辨率与全分辨率各自维护独立历史缓冲，`QuarterRate` 下每探针每 4 帧更新一次）；方块轮廓处有 1 像素宽的细线；右侧方块阴影边界附近有一小片较亮的低频差异（历史缓冲不同步）。均非结构性几何伪影，无漏光光晕。同一场景在 L1 SH 下的半分辨率误差仅 `0.69 ~ 0.82`，说明阈值超标与标量探针的噪声水平有关，而非双边上采样本身。

### 4.2 边缘与薄墙防漏光

| 检查项 | 结果 | 结论 |
| :--- | :--- | :--- |
| Zone 4 多柱长廊 HalfRes 差异热力图（`ES31_Z4_HalfRes_Scalar_DiffHeat.png`） | 仅柱体轮廓处出现 1 像素宽的细线，无光晕、无宽带 | 偶像素锚点 2×2 深度/法线双边权重有效 |
| Zone 2 `0.5m` 薄墙暗室，`FullOpt` 全屏均值 RGB | `ES31: [3.87, 7.17, 10.69]` · `SM6: [4.30, 7.82, 11.45]` | **零漏光**（Spec 002 同机参考值 `[5.11, 8.74, 11.22]` / `[5.68, 9.58, 12.37]`，本实验持平或更低） |

### 4.3 曲面法线方向细节（AC-4）

测试体为 Zone 1 中央的哑光白球（引擎 BasicShapes 球体缩放 `1.35`，直径约 `1.35m`，屏宽约 `285 px`）与一对细圆柱，位于红墙（`-Y`）与绿墙（`+Y`）之间。指标在 `DebugView 1`（纯间接光）截图上、对三种模式**共用的球体中性色掩码**（`104,060 px`）统计：`sep` = 左 1/3 列均值 `R-G` − 右 1/3 列均值 `R-G`；`rough` = 列剖面二阶差分均值（越小越平滑）。

| 管线 | 配置 | 左 1/3 `R-G` | 右 1/3 `R-G` | `sep` | 中段 左−右 | `rough` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `MobileES31` | Base | `+4.87` | `+1.94` | `2.92` | `-0.27` | `0.037` |
| `MobileES31` | L1SH | `+3.47` | `+1.77` | `1.70` | `-0.73` | `0.032` |
| `MobileES31` | FullOpt | `+3.31` | `+1.69` | `1.62` | `-0.46` | `0.030` |
| `DesktopSM6` | Base | `+4.65` | `+1.78` | `2.87` | `-0.46` | `0.039` |
| `DesktopSM6` | L1SH | `+3.61` | `+1.76` | `1.85` | `-0.65` | `0.033` |
| `DesktopSM6` | FullOpt | `+3.40` | `+1.78` | `1.62` | `-0.58` | `0.031` |

**结论：本测试未能证实 L1 SH 的方向性优势。** 两个原因：

1. **测试体分辨率不足**：球体可见半球在屏幕上跨越约 18 个 Screen Probe（`16 px` 间距），相邻探针法线夹角约 `10°`。标量探针在 `Integrate` 阶段用 `pow(dot(N_px, N_probe), 6)` 加权即可找到法线接近的探针（`10°` 偏差时权重仍有 `0.91`），已近似于"逐像素法线求值"，L1 SH 的逐像素旋转优势无从体现。L1 SH 的预期收益场景是**探针间距内法线剧烈变化**（法线贴图、倒角、小尺寸曲面），需要新增对应的测试体才能验证。
2. **量测尺度受限**：`DebugView 1` 中球体像素处于 `[~245, ~240, ~232]`，距 `255` 截断仅约 `5%`，8 bit 截图压缩了色差；绝对分离度仅为 `1 ~ 3 / 255` 量级。L1 SH 模式更亮（§4.4），进一步压缩了可测色差，这是其 `sep` 低于 Base 的直接原因之一。

可确认的收益仅有平滑度：L1 SH 的列剖面二阶差分比 Base 低 `13% ~ 16%`（`ES31 0.037 → 0.032`），半分辨率 FullOpt 降至 `0.030`。

### 4.4 L1 SH 的系统性辐照度偏移（新发现）

`L1SH = 1` 在 Zone 1 所有平面上都比标量基线偏亮，且蓝通道增幅最大（`DebugView 1` 区域均值）：

| 区域（`ES31`） | Base `[R, G, B]` | L1SH `[R, G, B]` | 相对变化 |
| :--- | :--- | :--- | :--- |
| 后墙 | `[215.8, 208.9, 185.9]` | `[222.1, 215.0, 199.3]` | `+2.9% / +2.9% / +7.2%` |
| 地板 | `[216.4, 212.7, 194.7]` | `[224.0, 220.6, 209.8]` | `+3.5% / +3.7% / +7.8%` |
| 红墙 | `[211.0, 190.3, 168.7]` | `[220.2, 200.4, 186.7]` | `+4.4% / +5.3% / +10.7%` |
| 绿墙 | `[197.2, 194.0, 164.9]` | `[201.1, 199.5, 176.4]` | `+2.0% / +2.8% / +7.0%` |

`SM6` 数值与之一致（各分量差异 `< 1`）。差异热力图（`ES31_Z1_FullOpt_vs_Base_DiffHeat.png`）显示该偏移在平面上均匀分布，不是噪声。

**原因分析（已数学验证）**：用 `analyze_brixelab.py --sh-check` 对 L1 SH 的辐照度核做 ground-truth 校验（与着色器相同的均匀半球采样与存储约定）：

| 辐照度分布（探针法线处） | `r = \|L1\| / 2L0` | 真值 | 线性 L1 SH | Geomerics 重建 | 线性 / 真值 | Geomerics / 真值 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 均匀半球 | `0.500` | `3.1415` | `3.142` | `3.141` | `1.000` | `1.000` |
| 正前方 `cos` 瓣 | `0.667` | `2.0944` | `1.833` | `2.007` | `0.875` | `0.958` |
| 正前方 `cos^4` 瓣 | `0.833` | `1.0475` | `0.838` | `1.013` | `0.800` | `0.967` |
| **掠射环（`cosθ < 0.3`）** | `0.309` | `0.8547` | `1.119` | `1.037` | `1.309` | **`1.213`** |
| 正前斑块（`cosθ > 0.8`） | `0.678` | `1.5336` | `1.332` | `1.469` | `0.869` | `0.958` |
| 倾斜瓣（`+X`） | `0.601` | `1.5705` | `1.570` | `1.559` | `1.000` | `0.993` |

- design.md 的 Geomerics 公式实现正确：球面积分能量守恒误差 `< 0.3%`，对正面/均匀分布的误差为 `-0.7% ~ -4.2%`。
- 但 L1 SH 本质上是用投影核 `0.25 + 0.5·cosθ` 替代真实核 `cosθ`，**掠射方向的权重被高估**。当入射辐射度集中在掠射方向时（上表第 4 行），重建值比真值高 `21%`。Cornell 盒内白墙/地板在掠射方向很亮、而正前方是较暗的开口，与该模式吻合，可解释观测到的 `+3% ~ +10%` 偏移；本次实验未对场景辐射度的方向分布做插桩，该归因为推断。
- 标量基线使用余弦重要性采样，其估计量对 `∫L·cosθ dω` 无偏，因此两者在平面上本就不应期望逐像素一致；Spec 002 的等价性阈值不适用于 `L1SH` 开关。该偏移是 **L1 阶近似的固有偏差**，不是实现缺陷，但应在启用 `L1SH` 前作为已知画质差异接受。

---

## 5. 本轮实现修正与架构决策补记（ADR-012 ~ ADR-014）

1. **ADR-012：RDG 资源绑定纪律（修复 `L1SH = 0` 下的 RDG ensure）**
   - 现象：`BrickGIComposite has a read dependency on BrickGI.ProbeSHFiltered_R, but it was never written to`（`RenderGraphValidation.cpp:653`），ES3_1 与 SM6 首轮运行均触发。
   - 根因：`L1SH = 0` 置换的着色器不引用 L1 SH 纹理，但 C++ 侧在 `Reproject / Trace / Filter / Mipmap / Integrate / Composite` 六个 Pass 中无条件绑定了全部 SH SRV/UAV，其中 `Composite` 读取的 `ProbeSHFiltered_*` 在该模式下没有有效的生产者语义。
   - 修正：`bUseL1SH == false` 时所有 L1 SH 参数传 `nullptr`（引擎对未绑定的松散参数直接跳过）；`L1SH = 1` 且无历史时仍绑定清零的占位纹理——直接传 `nullptr` 会触发 `EmitNullShaderParameterFatalError`（首轮修正时实测踩坑）。
   - 验证：双端 99 步全量重跑 `ensure = 0`、`Fatal = 0`、`LogShaderCompilers Error / Warning = 0`。
2. **ADR-013：A/B 序列补齐 Zone 4 四模式消融**
   - 原 harness 在 Zone 4 只采集 Base 与 FullOpt，无法按 AC-3 的定义分离半分辨率效果；已扩展为四模式 `ProfileGPU + Final + Indirect` 采集（`77 → 99` 步）。
3. **ADR-014：可复现的分析脚本**
   - `Scripts/analyze_brixelab.py`：解析 `BRIXEL_MARKER / BRIXEL_VRAM_MARKER` 日志、计算 MAE/RMSE/P99、曲面指标、导出归档截图与 `×12` 差异热力图、执行 L1 SH 核校验。报告中所有数字均可由该脚本重新生成。

---

## 6. 待决策项与后续 Backlog

| # | 事项 | 说明 |
| :--- | :--- | :--- |
| 1 | **默认值是否保持 `L1SH = 1, HalfRes = 1`** | 鉴于 AC-4 未证实、L1SH 存在 `+3% ~ +10%` 辐照度偏移且全分辨率 `Integrate` 增耗时 `+31% ~ +46%`，建议在补齐 AC-4 验证前将默认值改为 `L1SH = 0, HalfRes = 1`（保留半分辨率的显存收益）。需产品/渲染负责人确认。 |
| 2 | AC-4 补充验证 | 新增法线贴图平面或小于探针间距（`16 px`）的曲面/倒角测试体，并提供不截断的辐照度调试视图（如 `Indirect / 4`）后再量化方向分离度。 |
| 3 | `Composite` 增量优化 | `+0.012 ~ 0.020 ms` 占半分辨率收益的 `30% ~ 70%`；可评估把 2×2 历史采样改为 1 tap + 深度权重，或在半分辨率完成上采样后由 TAA 合并。 |
| 4 | 移动真机验证 | 本实验仅在 RTX 5080 上以 `ES3_1` 特征等级运行 FXC 着色器，未验证 Adreno / Mali 的实际带宽与耗时收益。 |
| 5 | L1 SH 偏差校正 | 若保留 `L1SH`，可评估对 `r < 0.5`（掠射主导）的探针做能量归一化，把 `+21%` 的掠射环偏差压到 `±5%` 以内。 |

---

## 7. 一键复现命令

```powershell
# 1. 编译插件与测试模块（零引擎源码修改）
F:\DCProject\DCEngine\Engine\Build\BatchFiles\Build.bat BrickGIProjectEditor Win64 Development `
  -Project="f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" `
  -Module=MobileBrickGI -Module=BrickGIProject -NoHotReloadFromIDE -WaitMutex -FromMsBuild

# 2. 运行 Mobile ES3_1 自动化 Brixelizer A/B（99 步）
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe `
  f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test `
  -game -featureleveles31 -ResX=1280 -ResY=720 -Windowed -BrickGIBrixelABTest -unattended -nosound -NoSplash `
  -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_BrixelAB_ES31.log

# 3. 运行 Desktop SM6 自动化 Brixelizer A/B（99 步）
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe `
  f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test `
  -game -ResX=1280 -ResY=720 -Windowed -BrickGIBrixelABTest -unattended -nosound -NoSplash `
  -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_BrixelAB_SM6.log

# 4. 生成报告数据、归档截图与 L1 SH 核校验
python Scripts\analyze_brixelab.py --assets
python Scripts\analyze_brixelab.py --sh-check
```

> 在 Git Bash 中运行第 2 / 3 步时须先 `export MSYS_NO_PATHCONV=1`，否则 `/Game/Maps/...` 会被改写为 `C:/Program Files/Git/Game/Maps/...` 而加载失败。

---

## 8. 归档截图（`./assets/`）

| 内容 | Mobile ES3_1 | Desktop SM6 |
| :--- | :--- | :--- |
| Zone 1 Base / Half / L1SH / FullOpt | ![ES31 Base](./assets/ES31_M0_Base_Z1_Final.png) ![ES31 Half](./assets/ES31_M2_Half_Z1_Final.png) ![ES31 L1SH](./assets/ES31_M1_L1SH_Z1_Final.png) ![ES31 FullOpt](./assets/ES31_M3_FullOpt_Z1_Final.png) | ![SM6 Base](./assets/SM6_M0_Base_Z1_Final.png) ![SM6 FullOpt](./assets/SM6_M3_FullOpt_Z1_Final.png) |
| Zone 1 HalfRes 差异热力图（`×12`，标量） | ![ES31 Z1 Heat](./assets/ES31_Z1_HalfRes_Scalar_DiffHeat.png) | ![SM6 Z1 Heat](./assets/SM6_Z1_HalfRes_Scalar_DiffHeat.png) |
| Zone 4 Base / Half / FullOpt | ![ES31 Z4 Base](./assets/ES31_M0_Base_Z4_Final.png) ![ES31 Z4 Half](./assets/ES31_M2_Half_Z4_Final.png) ![ES31 Z4 FullOpt](./assets/ES31_M3_FullOpt_Z4_Final.png) | — |
| Zone 4 HalfRes 差异热力图（`×12`） | ![ES31 Z4 Heat](./assets/ES31_Z4_HalfRes_Scalar_DiffHeat.png) | ![SM6 Z4 Heat](./assets/SM6_Z4_HalfRes_Scalar_DiffHeat.png) |
| 曲面测试 Base / L1SH / FullOpt（最终画面） | ![ES31 Curved Base](./assets/ES31_M0_Base_Curved_Final.png) ![ES31 Curved L1SH](./assets/ES31_M1_L1SH_Curved_Final.png) ![ES31 Curved FullOpt](./assets/ES31_M3_FullOpt_Curved_Final.png) | — |
| 曲面测试纯间接光 Base / L1SH / FullOpt | ![ES31 Curved Ind Base](./assets/ES31_M0_Base_Curved_Indirect.png) ![ES31 Curved Ind L1SH](./assets/ES31_M1_L1SH_Curved_Indirect.png) ![ES31 Curved Ind FullOpt](./assets/ES31_M3_FullOpt_Curved_Indirect.png) | ![SM6 Curved Ind FullOpt](./assets/SM6_M3_FullOpt_Curved_Indirect.png) |
| Zone 2 `0.5m` 薄墙暗室（FullOpt） | ![ES31 Z2](./assets/ES31_M3_FullOpt_Z2_AntiLeak.png) | ![SM6 Z2](./assets/SM6_M3_FullOpt_Z2_AntiLeak.png) |
| FullOpt 时域稳定性 T0（`DebugView 1`） | ![ES31 Stab](./assets/ES31_M3_Stab_T0.png) | — |
| 子探针起伏墙（v0.4.1 新增）：Base / L1SH / FullOpt | ![Relief Base](./assets/ES31_M0_Base_Relief_Final.png) ![Relief L1SH](./assets/ES31_M1_L1SH_Relief_Final.png) ![Relief FullOpt](./assets/ES31_M3_FullOpt_Relief_Final.png) | — |

---

## 9. v0.4.1 代码审查修正与子探针微面复测补遗

在 Spec 004 v2 重构期间，同步修复了本 Spec 审查中发现的 3 项实现问题，并补测了 115 步新增的子探针 `±45°` 起伏墙（单微面 `~6.9 px < 16 px` 探针间距，中灰反照率 `0.45`）：

1. **资源与着色器置换清理**：`!bUseL1SH` 下不再创建 12 张 `1×1` 无效 `ProbeSH` RDG 纹理；`ShouldCompilePermutation` 已裁剪互斥非法置换（`L1SH && Octa`、`Uniform && L1SH`）。
2. **`BrickGICompositePS` 性能与边缘安全修复**：
   - 新增 25% 偶像素锚点直接 1-tap 读取快路径，避免锚点像素二次模糊；
   - 在 `NormalDecodeMode == 1 | 2`（Desktop SM6 / Mobile Deferred）下移除 4 次冗余全分辨率 `SceneDepthTex.Load`；
   - 为 1-tap `ProbeSH` 全分辨率方向调制补齐深度与法线校验（`ProbeDRel < 0.08 && dot(FullNorm, ProbeNS) > 0.25`），防止轮廓误借背景探针；
   - 同机空闲态复测 `SM6 Z4` 实测确认：`M2_Half`（`Integrate 0.013 / Denoise 0.007 / Composite 0.023 = 0.043 ms`），`M3_FullOpt`（`0.014 / 0.008 / 0.025 = 0.047 ms`）。
3. **新增子探针高频起伏墙实测（`Relief_Final` / `Relief_Indirect`，`ES31`）**：
   - `Relief_Final` 微面红绿对比度（`P90-P10`）：`M0_Base 42.14` vs `M1_L1SH 40.05` vs `M3_FullOpt 27.16`；`Relief_Indirect`：`M0_Base 39.85` vs `M1_L1SH 33.91`（低于 Spec 004 v2 `M1_Octa` 的 `37.72`）。
   - **新发现视觉问题**：在 `ES31_M1_L1SH_Relief_Final.png` 中心拍频 Mipmap 回退带上，`L1SH` 因相邻正反 `±45°` 探针的 `L1` 向量在 `ProbeSHMip` 中相互抵消而出现可见暗灰小方格；同期 `Spec 004 v2 Octa` 无此暗块，且 Z1/Z4 平面误差仅为 L1 SH 的 `1/3 ~ 1/6`。因此进一步巩固了 §6 建议：**移动端默认推荐关闭 `L1SH`，仅保留 `HalfRes = 1`（`3.625 MB`）或按需选用 `Spec 004 v2 Octa`**。

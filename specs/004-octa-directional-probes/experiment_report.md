# Spec 004 实验报告：方向级八面体 Radiance 探针 A/B 实测对比

| 实验元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `004-octa-directional-probes` |
| **基线版本** | `v0.3.0-brixel-ab` (`7ed635b`，标量探针 `Octa = 0, L1SH = 0`) |
| **实验硬件** | Windows 11 · AMD Ryzen 9 9950X · NVIDIA RTX 5080 (D3D12) · `1280×720` |
| **测试管线** | **Mobile Deferred (`PCD3D_ES3_1`, FXC)** + **Desktop Deferred (`PCD3D_SM6`, DXC)** |
| **测试关卡 / 脚本** | `/Game/Maps/L_BrickGI_Test` · `-BrickGIOctaABTest`（99 步，每工况 3 次 `ProfileGPU` 取中位数） |
| **分析脚本** | `python Scripts/analyze_brixelab.py --suite octa` |
| **验收结论** | **AC-1 / AC-2 / AC-5 通过；AC-3（曲面方向细节优于标量）未达成；AC-4 成本已如实记录** |

---

## 1. 核心结论

1. **八面体方案在平面上与标量基线等价**：Zone 1 最终画面 `MAE 3.22 / 255`（`ES31`）、`3.64`（`SM6`），Zone 4 为 `1.95 / 2.42`；平面辐照度残差 `+0.3% ~ +4.4%`，明显小于 Spec 003 L1 SH 的 `+3% ~ +10%`。薄墙暗室无漏光。
2. **方向细节没有优于标量基线**：在测试球体上，八面体的左右红绿分离度为 `1.79`（`ES31`）/ `1.76`（`SM6`），标量基线为 `2.91` / `2.70`。两种方向性方案（L1 SH、八面体）在该测试上都低于标量基线，说明**这个测试体无法区分方向性方案的优劣**，需要更换测试方法（§4.3）。
3. **成本显著**：全分辨率 `IntegrateScreenProbes` 从 `0.029 ms` 升至 `0.089 ms`（约 3 倍）；新增 `OctaReproject`（`~0.009 ms`）与 `OctaFilter`（`~0.012 ms`）；显存增加 `2.64 MB`。半分辨率可把 `Integrate` 压回 `0.026 ms`。
4. **可见画质问题**：球面下部出现方向格量化造成的块状阴影（16 个采样点的余弦权重台阶），标量基线在同一位置是平滑的。

---

## 2. 显存与耗时

### 2.1 Screen Probe 屏幕缓冲池（双端一致）

| 配置 | `Octa` / `HalfRes` | 缓冲池 | 相对 Base |
| :--- | :---: | :--- | :--- |
| Base | `0 / 0` | `11.536 MB` | — |
| Octa | `1 / 0` | `14.172 MB` | `+2.636 MB`（`3 × 0.879 MB`：重投影 + 滤波 + 历史） |
| Half | `0 / 1` | `3.625 MB` | `-7.911 MB` |
| OctaHalf | `1 / 1` | `6.262 MB` | `-5.274 MB`（相对 Half `+2.637 MB`） |

### 2.2 Mobile Deferred (`PCD3D_ES3_1`) — 中位数 [原始 3 样本]

| 工况 | Pass | Base | Octa | Half | OctaHalf |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1`** | `OctaReproject` | — | `0.009` | — | `0.009` |
| | `OctaFilter` | — | `0.013` | — | `0.013` |
| | `IntegrateScreenProbes` | `0.029` `[0.029, 0.029, 0.027]` | **`0.089`** `[0.089, 0.885*, 0.089]` | `0.012` `[0.011, 0.012, 0.012]` | `0.026` `[0.026, 0.027, 0.026]` |
| | `TemporalDenoise` | `0.015` `[0.014, 0.015, 0.015]` | `0.015` `[0.015, 0.016, 0.015]` | `0.008` `[0.008, 0.009, 0.008]` | `0.007` `[0.007, 0.008, 0.006]` |
| | `BrickGIComposite` | `0.007` `[0.006, 0.007, 0.007]` | `0.007` `[0.007, 0.008, 0.007]` | `0.024` `[0.024, 0.024, 0.024]` | `0.023` `[0.023, 0.024, 0.023]` |
| | **后处理链合计**（上述四项） | `0.051` | **`0.133` (`+161%`)** | `0.044` | **`0.078` (`+77%` vs Half)** |
| | `MobileBrickGI` 总计（inclusive） | `0.301` `[0.301, 0.335, 0.257]` | `0.367` `[0.367, 1.204*, 0.345]` | `0.285` `[0.285, 0.306, 0.250]` | `0.298` `[0.298, 0.345, 0.287]` |
| **`Z4`** | `IntegrateScreenProbes` | `0.028` | **`0.088`** | `0.012` | `0.026` |
| | **后处理链合计** | `0.049` | `0.132` | `0.043` | `0.078` |
| | `MobileBrickGI` 总计（inclusive） | `0.295` | `0.361` | `0.306` | `0.315` |

### 2.3 Desktop Deferred (`PCD3D_SM6`)

| 工况 | Pass | Base | Octa | Half | OctaHalf |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Z1`** | `IntegrateScreenProbes` | `0.029` | **`0.089`** `+207%` | `0.012` | `0.027` |
| | `Integrate + Denoise` | `0.046` | `0.107` (`+133%`) | `0.020` (`-57%`) | `0.035` |
| | `MobileBrickGI` 总计（inclusive） | `0.333` | `0.397` | `0.309` | `0.345` |
| **`Z4`** | `IntegrateScreenProbes` | `0.029` | **`0.087`** `+200%` | `0.012` | `0.026` |
| | `Integrate + Denoise` | `0.045` | `0.105` (`+133%`) | `0.020` | `0.034` |

> `*` 为 D3D12 偶发抢占抖动样本，中位数已剔除。`OctaReproject` / `OctaFilter` 在 `SM6` 上分别为 `~0.008 ms` / `~0.011 ms`。

**解读**：`Integrate` 的增量来自每像素 `2×2` 探针 × `16` 个双线性采样点（共 64 次纹理采样），而标量路径每像素只有 9 次。`OctaReproject` 与 `OctaFilter` 合计约 `0.02 ms`，处于计时颗粒度边缘。整个 `MobileBrickGI` 仍由 `BrickRadiosity`（`~0.15 ms`）主导，八面体使其增加约 `20%`。

---

## 3. 画质等价性

### 3.1 最终画面（`DebugView 0`，`0–255`）

| 管线 | 对比 | MAE | MAE (%) | RMSE | P99 | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `MobileES31` | Octa vs Base，Zone 1 | **`3.220`** | `1.263%` | `5.203` | `12.7` | AC-1 PASS |
| `MobileES31` | Octa vs Base，Zone 4 | **`1.951`** | `0.765%` | `2.961` | `9.3` | AC-1 PASS |
| `MobileES31` | OctaHalf vs Base，Zone 1 / 4 | `3.300` / `1.953` | `1.29%` / `0.77%` | — | — | — |
| `MobileES31` | 半分辨率影响（Octa）Zone 1 / 4 | `0.697` / `0.515` | `0.27%` / `0.20%` | — | — | 低于标量的 `1.852` / `0.835` |
| `DesktopSM6` | Octa vs Base，Zone 1 / 4 | **`3.642` / `2.415`** | `1.43%` / `0.95%` | — | — | AC-1 PASS |
| `DesktopSM6` | 半分辨率影响（Octa）Zone 1 / 4 | `0.599` / `0.592` | `0.23%` | — | — | 低于标量的 `2.144` / `0.792` |

### 3.2 平面辐照度残差（`DebugView 1` 区域均值，`ES31`）

| 区域 | Base `[R, G, B]` | Octa `[R, G, B]` | 相对变化 |
| :--- | :--- | :--- | :--- |
| 后墙 | `[215.8, 209.1, 186.6]` | `[219.9, 212.8, 193.2]` | `+1.9% / +1.8% / +3.5%` |
| 地板 | `[215.8, 211.9, 194.1]` | `[221.0, 217.3, 202.7]` | `+2.4% / +2.6% / +4.4%` |
| 红墙 | `[210.5, 191.1, 170.1]` | `[217.7, 195.8, 177.0]` | `+3.4% / +2.5% / +4.1%` |
| 绿墙 | `[198.7, 195.0, 167.5]` | `[199.3, 197.3, 169.5]` | `+0.3% / +1.2% / +1.2%` |

残差为 `+0.3% ~ +4.4%`，蓝通道最大。理论上 `n = N_probe` 时八面体求和等于同一组样本的余弦加权估计，因此这部分残差**没有找到确定来源**。已排除的因素见 ADR-017。可确认的是它明显小于 L1 SH 模式的偏移。

### 3.3 薄墙防漏光与时域稳定性

| 检查项 | 结果 | 结论 |
| :--- | :--- | :--- |
| Zone 2 `0.5m` 薄墙暗室，`OctaHalf` 全屏均值 RGB | `ES31: [3.81, 6.98, 9.83]` · `SM6: [4.24, 7.68, 10.89]` | **零漏光**（基线 `[3.87, 7.17, 10.69]`） |
| `OctaHalf` 静止连续帧 `MAE` | `ES31: 0.183 ~ 0.189`（对 T0 最大 `0.328`）· `SM6: 0.248 ~ 0.257`（最大 `0.362`） | **PASS**（`< 0.5`） |
| 编译与运行时 | 双端着色器 `Error / Warning = 0`，`ensure = 0`，`Fatal = 0` | **PASS** |

---

## 4. 曲面方向细节（AC-3）

测试体与指标同 Spec 003：Zone 1 中央哑光白球（直径约 `1.35 m`，屏宽约 `285 px`），位于红墙与绿墙之间；在纯间接光视图上对三种模式共用的球体掩码（`104,060 px`）统计。`sep` = 左 1/3 列均值 `R-G` − 右 1/3 列均值 `R-G`；`rough` = 列剖面二阶差分均值。

| 管线 | 配置 | 左 1/3 `R-G` | 右 1/3 `R-G` | `sep` | `rough` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MobileES31` | Base | `+5.10` | `+2.19` | **`2.91`** | `0.035` |
| `MobileES31` | Octa | `+3.83` | `+2.04` | `1.79` | `0.035` |
| `MobileES31` | OctaHalf | `+3.65` | `+1.95` | `1.70` | `0.032` |
| `DesktopSM6` | Base | `+4.45` | `+1.75` | **`2.70`** | `0.039` |
| `DesktopSM6` | Octa | `+3.41` | `+1.65` | `1.76` | `0.034` |
| `DesktopSM6` | OctaHalf | `+3.42` | `+1.61` | `1.81` | `0.032` |

### 4.1 结论

**AC-3 未达成。** 八面体的红绿分离度比标量基线低 `35% ~ 38%`。

### 4.2 观察到的量化伪影

纯间接光视图中，八面体在球面下部出现块状阴影台阶，标量基线在同一位置平滑。原因在于求和时把 8×8 方向格合并成 4×4 个采样点，余弦权重只在这 16 个离散方向上取值；像素法线在球面上连续变化时，权重以台阶形式切换。消除该伪影需要逐纹素（64 点）求和，代价是 `Integrate` 采样数再翻两倍。

### 4.3 为什么两种方向性方案都测不出优势

L1 SH（Spec 003）与八面体（本 Spec）是两种完全不同的方向性表示，但在同一测试体上的分离度都低于标量基线（`1.70` / `1.79` vs `2.91`）。这更可能是**测试方法的问题**，而不是两种方案同时失效：

- 球体可见半球横跨约 18 个探针，相邻探针法线只差约 `10°`。标量路径在积分时用 `pow(dot(n_px, N_probe), 6)` 挑选法线最接近的探针，对光滑球面已经足够精确，方向性方案没有可改进的空间。
- 纯间接光视图中球体像素接近白色（约 `[245, 240, 232]`），8 bit 截图压缩了色差，分离度只有 `1 ~ 5 / 255` 量级，方向性方案略高的整体亮度会进一步压缩可测色差。

要区分方向性方案的优劣，需要满足两个条件：测试体的法线在**一个探针间距内**剧烈变化（法线贴图、小尺寸倒角或小于 `16 px` 的曲面），以及提供不会截断的辐照度输出（例如 `Indirect / 4` 的调试视图）。本次实验没有添加这两项。

---

## 5. 架构决策补记（ADR-015 ~ ADR-018）

1. **ADR-015：方向级方案选择「8×8 方向格 + 4×4 双线性求和」而非完整八面体参数化**
   - 论文的八面体映射用于在方向空间做紧凑的 2D 滤波。本实现沿用已有的 `ProbeRadianceAtlas`（线程 `x` = `cosθ` 分层，`y` = 方位角），每格立体角相等，可以直接做余弦加权求和，无需额外的方向解码。跨探针的滤波只在同索引格之间进行，依赖法线相似度权重控制误差。
2. **ADR-016：积分权重的两个实现错误**
   - 采样点位置：初版把采样点放在 `2k + 2` 处，最内圈会双线性混合到相邻探针图块的地平线方向格。修正为 `2k + 1`（该格 `2×2` 纹素的公共角点）。
   - 余弦权重：初版权重只有 `smoothstep(-0.13, 0.13, c)`，在地平线以上恒为 1，漏乘了余弦本身，权重之和为 16 而非 8，能量翻倍。症状为暗室亮度 `3.9 → 8.8`、墙面经色调映射 `+13%`、`MAE 25 / 255`。修正后 `MAE` 降至 `3.2 / 255`。
3. **ADR-017：用诊断开关隔离采样方式**
   - 两个方向性方案（L1 SH、八面体）最初都比基线亮，怀疑是它们共用的「均匀半球采样」导致。新增 `r.BrickGI.UniformSampling`，让标量探针也改用均匀采样 + 显式余弦权重：后墙 `203.6 → 203.1`、地板 `207.3 → 207.3`，亮度不变。结论：采样方式无偏，偏亮来自各自的重建路径。
4. **ADR-018：引擎 `BuildId` 变更后的项目同步**
   - 共享引擎 `DCEngine` 在实验期间重新编译了 `UnrealEditor-NetCore`，`UnrealEditor.version` 的 `BuildId` 由 `c7448b7c` 变为 `bd91cda1`，本项目插件清单仍是旧值，启动时被判为过期模块。UBT 在增量构建（`-Module=`）下会沿用项目回执文件中的旧 `BuildId`，需要删除 `Binaries/Win64/BrickGIProjectEditor.target` 后做一次完整目标构建才能同步。引擎自带的 `NNEDenoiser` 插件受同样影响，本实验的运行命令通过 `-DisablePlugins=NNEDenoiser` 绕过，未改动引擎目录。

---

## 6. 结论与后续建议

| # | 事项 | 说明 |
| :--- | :--- | :--- |
| 1 | **默认值** | `r.BrickGI.Octa` 保持 `0`。在方向性收益被证实之前，不建议用显存和耗时换取未验证的效果。 |
| 2 | **更换 AC-3 的测试方法** | 新增法线贴图平面或小于探针间距的曲面测试体，并提供不截断的辐照度调试视图。这是判断 L1 SH 与八面体是否值得保留的前提。 |
| 3 | **量化伪影** | 若要继续 Octa 方案，需要评估逐纹素（64 点）求和或更平滑的方向插值，以及随之而来的 `Integrate` 成本。 |
| 4 | **平面残差** | `+0.3% ~ +4.4%` 的来源未定位，可从 `OctaFilter` 的时域/空间权重与 `Integrate` 的 `2×2` 探针插值入手。 |
| 5 | **真机验证** | 本实验仅在 RTX 5080 上以 `ES3_1` 特征等级运行 FXC 着色器。 |

---

## 7. 一键复现命令

```powershell
# 1. 编译（完整目标构建，确保插件清单与引擎 BuildId 一致）
F:\DCProject\DCEngine\Engine\Build\BatchFiles\Build.bat BrickGIProjectEditor Win64 Development `
  -Project="f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject" -NoHotReloadFromIDE -WaitMutex -FromMsBuild

# 2. Mobile ES3_1
F:\DCProject\DCEngine\Engine\Binaries\Win64\UnrealEditor-Cmd.exe `
  f:\Workspace\GeminiTest\BrickGIProject\BrickGIProject.uproject /Game/Maps/L_BrickGI_Test `
  -game -featureleveles31 -ResX=1280 -ResY=720 -Windowed -BrickGIOctaABTest -unattended -nosound -NoSplash `
  -DisablePlugins=NNEDenoiser `
  -AbsLog=f:\Workspace\GeminiTest\BrickGIProject\Saved\Logs\BrickGI_OctaAB_ES31.log

# 3. Desktop SM6（去掉 -featureleveles31，日志名改为 _SM6）

# 4. 分析与归档
python Scripts\analyze_brixelab.py --suite octa
python Scripts\analyze_brixelab.py --suite octa --assets
```

> Git Bash 下运行第 2 / 3 步须先 `export MSYS_NO_PATHCONV=1`。`-DisablePlugins=NNEDenoiser` 仅在引擎 `BuildId` 变更后、该插件尚未重新编译时需要。

---

## 8. 归档截图（`./assets/`）

| 内容 | 截图 |
| :--- | :--- |
| Zone 1：Base / Octa / Half / OctaHalf | ![Base](./assets/ES31_M0_Base_Z1_Final.png) ![Octa](./assets/ES31_M1_Octa_Z1_Final.png) ![Half](./assets/ES31_M2_Half_Z1_Final.png) ![OctaHalf](./assets/ES31_M3_OctaHalf_Z1_Final.png) |
| Zone 1 Octa vs Base 差异热力图（`×12`） | ![Z1 Heat](./assets/ES31_Z1_M1_vs_Base_DiffHeat.png) |
| 曲面测试纯间接光：Base / Octa / OctaHalf | ![Curved Base](./assets/ES31_M0_Base_Curved_Indirect.png) ![Curved Octa](./assets/ES31_M1_Octa_Curved_Indirect.png) ![Curved OctaHalf](./assets/ES31_M3_OctaHalf_Curved_Indirect.png) |
| 曲面测试最终画面：Base / Octa / OctaHalf | ![Curved Base F](./assets/ES31_M0_Base_Curved_Final.png) ![Curved Octa F](./assets/ES31_M1_Octa_Curved_Final.png) ![Curved OctaHalf F](./assets/ES31_M3_OctaHalf_Curved_Final.png) |
| Zone 2 薄墙暗室（OctaHalf） | ![Z2](./assets/ES31_M3_FullOpt_Z2_AntiLeak.png) |
| Zone 4：Base / Octa / OctaHalf | ![Z4 Base](./assets/ES31_M0_Base_Z4_Final.png) ![Z4 Octa](./assets/ES31_M1_Octa_Z4_Final.png) ![Z4 OctaHalf](./assets/ES31_M3_OctaHalf_Z4_Final.png) |
| Desktop SM6：Base / OctaHalf / 曲面纯间接光 | ![SM6 Base](./assets/SM6_M0_Base_Z1_Final.png) ![SM6 OctaHalf](./assets/SM6_M3_OctaHalf_Z1_Final.png) ![SM6 Curved](./assets/SM6_M3_OctaHalf_Curved_Indirect.png) |

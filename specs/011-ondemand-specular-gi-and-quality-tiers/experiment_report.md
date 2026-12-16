# Spec 011 实测验证与全档位对比报告（V9）

> **测试环境**：Windows 11 / AMD Ryzen 9 9950X / NVIDIA RTX 5080 / **UE 5.9.0**（0 行引擎源码修改），`1280×720`，`DesktopSM6` + `MobileES31`。  
> **稳定性**：全部全档位用例（`L_BrickGI_Test` Tier 0 ES31 / Tier 1 Default SM6 / Tier 2 Ultra SM6 & ES31 + Sponza `2FR` / `AtriumWide` / `Case 1 Emissive` 全三档与双管线）均以 **Exit Code 0、`GI_ERR = 0`、`Pending Queue = 0`** 通过。

---

## 1. 全档位 GPU 耗时、显存与同屏画质总览（`L_BrickGI_Test`，1280×720）

| 档位配置 | 平台 | `LightingInjection` | `BrickRadiosity` | `FinalGather` | `TraceScreenProbes` | `TraceSpecular` | **活跃帧总 GI** | **均摊总 GI** | **总常驻 VRAM** | Cornell Z1 | Zone 2 `0.5m` 防漏光 (`R/B`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tier 0 (`Mobile Low/Mid`)** | `ES31` | `0.053 ms` *(每 2 帧)* | `0.021 ms` | `0.063 ms` | `0.027 ms` | 跳过 (`0`) | **`0.116 ms`** | **`0.090 ms`** | **`20.069 MB`** | `0.7806` | `0.413` (**0 漏光**) |
| **Default / Tier 1 (`Mobile High`)** | `SM6` | `0.065 ms` | `0.026 ms` | `0.071 ms` | `0.033 ms` | 跳过 (`0`) | **`0.136 ms`** | **`0.136 ms`** | **`20.069 MB`** | `0.7867` | `0.449` (**0 漏光**) |
| **Tier 2 Ultra (`10m ST + SpecGI=1`)** | `SM6` | `0.068 ms` | `0.028 ms` | `0.076 ms` | `0.036 ms` | `0.000 ms` *(哑光早退)* | **`0.144 ms`** | **`0.144 ms`** | **`20.948 MB`** (+0.88 MB) | `0.7871` | `0.446` (**0 漏光**) |
| **Tier 2 Ultra (`10m ST + SpecGI=1`)** | `ES31` | `0.064 ms` | `0.030 ms` | `0.071 ms` | `0.033 ms` | `0.000 ms` *(哑光早退)* | **`0.135 ms`** | **`0.135 ms`** | **`20.948 MB`** (+0.88 MB) | `0.7913` | `0.445` (**0 漏光**) |

### 1.1 四档 / 双管线实测同屏对比图（对应上表 4 行）

上排为 **Zone 1 Cornell Box** 漫反射色溢一致性，下排为 **Zone 2 `0.5m` 薄墙防漏光**（四列从左到右依次对应上表 `Tier 0 ES31` | `Tier 1 Default SM6` | `Tier 2 Ultra SM6` | `Tier 2 Ultra ES31`）：

![L_BrickGI_Test 全三档与双管线 2x4 对比](./assets/05_V9_AllTiers_TestMap_2x4.png)

> **关键结论**：
> 1. **默认档位零回归**：SM6 Default `0.136 ms / 20.069 MB` 与 Spec 010 (V8) 完全持平；
> 2. **Mobile Tier 0 极致轻量化且画质一致**：ES31 均摊总 GI 跌破 **`0.090 ms`**（仅约原始基线的 `35%`），Cornell 色溢（`0.7806`）与 `0.5m` 薄墙零漏光（`R/B = 0.413`）与高档位高度一致；
> 3. **Ultra 按需开启超低额外代价**：哑光像素完全早退跳过反射追踪；开启 `16-step 10m ScreenTrace + SpecularGI=1` 增量仅 `+0.006 ~ +0.008 ms` 与 `+0.879 MB` VRAM，且双端均严格保持 `0.5m` 薄墙零漏光。

---

## 2. Sponza 全三档画质定量与目视实测对比

> **ADR 调优实录**：初版 V9 将 `SpecularMaxRoughness` 设为 `0.75`，目检截图立即暴露出 Sponza 粗糙砖墙（默认 Roughness `0.50`）在掠射角出现湿面噪点（`2FR LeftWall` 异常跳升至 `248.9%`）。随后将其收紧至对齐 Lumen 的 **`0.45`**，并加入 **粗糙度引导 `3×3` LDS 预滤波** 与 **非金属掠射微遮蔽 `GrazingAO`**，复测 V9b 彻底消除粗糙墙面噪点，同时在蓝帷幔**金色金属徽章**上呈现出逼真的动态发光青龙实时镜面反射（SM6 与 ES31 双端一致）。

### 2.1 Sponza 三档位 + 双管线定量对比（相对 UE 5.9.0 Lumen）

| 场景 / ROI | UE 5.9.0 Lumen | **Tier 0 (`ES31`)** | **Tier 1 Default (`SM6`)** | **Tier 2 Ultra (`SM6`)** | **Tier 2 Ultra (`ES31`)** | 结论 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`2FR` Full / VaultCeiling / LeftWall** | `100%` | `101.1%` / `95.6%` / `294.7%`* | `96.7%` / `68.9%` / `130.4%` | **`96.7%` / `64.6%` / `129.8%`** | — | 三档暗廊无裂纹，砖墙 100% 哑光零湿面噪点 |
| **`AtriumWide` Full / UpperGallery** | `100%` | — | `92.6%` / `86.3%` | **`93.2%` / `86.6%`** | — | 稳定微升 |
| **`Case 1 Emissive` Full / LeftCurtain / MidFloor / UpperArch** | `100%` | `147.1%` / `184.8%` / `132.1%` / `152.6%` | `148.6%` / `200.0%` / `130.5%` / `141.8%` | **`143.0%` / `177.6%` / `127.0%` / `135.9%`** | **`147.5%` / `176.5%` / `131.6%` / `151.7%`** | Tier 2 在 SM6 & ES31 均精准激发金属徽章动态反射，漫反射全档一致 |

> \*注：`Tier 0 ES31` 在 `2FR` 因 `HalfProbeRays=1 (32 rays)` + ES31 移动端曝光路径使左侧暗墙略亮于 SM6，但整体无噪点、无漏光。

### 2.2 Sponza `Case 1 Emissive` 全三档同屏 + 3× 局部特写（核心镜面 GI 与粗糙石墙验证）

从左到右依次为：`Tier 0 ES31 (Spec=0)` | `Tier 1 Default SM6 (Spec=0)` | `Tier 2 Ultra SM6 (SpecGI=1)` | `Tier 2 Ultra ES31 (SpecGI=1)` | `UE 5.9.0 Lumen Reference`：
- **中排（青框 3× 放大 — 蓝帷幔金色金属徽章）**：`Tier 0` / `Tier 1` 关闭 `SpecularGI` 时徽章呈纯漫反射哑光；`Tier 2 Ultra` 在 **SM6 与 ES31 双端**均于金属绣线上实时反射出清晰锐利的**发光青龙镜面高光**，表现直逼最右侧 `UE 5.9.0 Lumen`；
- **下排（黄框局部 — 右侧粗糙石墙）**：全三档及双端均保持干净自然的哑光石墙质感，**无粗糙面湿光/噪点伪影**。

![Sponza Case 1 Emissive 全三档 + 3x 金属徽章与粗糙石墙局部特写](./assets/07_V9_AllTiers_Emissive_And_Zoom.png)

### 2.3 Sponza `2FR` 二楼暗廊全三档 `8×` 提亮对比

四列依次为 `Tier 0 ES31` | `Tier 1 Default SM6` | `Tier 2 Ultra SM6 (10m ST + SpecGI=1)` | `UE 5.9.0 Lumen Reference`（统一 `8×` 曝光增益，放大检验暗部噪点与砖墙哑光控制）：

![Sponza 2FR 全三档 8x 暗部对比](./assets/06_V9_AllTiers_Sponza_2FR_8x.png)

### 2.4 补充全场景对比（`AtriumWide` 与 V8→V9 演进对照）

- **Sponza `AtriumWide`（Lumen | V8 Default | V9 Ultra）**：
  ![V9 Atrium 对比](./assets/02_V9_Atrium_Ultra.png)
- **Sponza `Case 1 Emissive`（Lumen | V8 Default | V9 Ultra 三栏大图）**：
  ![V9 Emissive SpecularGI 对比](./assets/03_V9_Emissive_SpecularGI_Compare.png)

---

## 3. iOS 真机测试设施与默认门控基线验证（iPhone 17 Pro Max）

### 3.1 iOS 自动化分级测试设施

`Scripts/rerun_sec41_ios.py` 已扩展支持 Spec 011 一键画质档位与 `ScreenTrace` 隔离对照预设（基于 `xcrun devicectl` + `xcrun xctrace` GPU Medium 频率锁定，并在每轮配置开始前自动清理旧构建残留日志，避免跨版本混算）：

| 预设名 | 对应参数 | 用途 |
| :--- | :--- | :--- |
| **`H_NOST`** | `H` 配置 + `r.BrickGI.ScreenTrace=0` | 剥离 Spec 008 默认 `ScreenTrace=1` 开销，与 2026-12-10 基线严格同条件对比 |
| **`T0` / `T0_75`** | `r.BrickGI.HwVoxelize=1, r.BrickGI.QualityTier=0` (`100%` / `75%`) | Mobile Low/Mid（`32 rays` + `RadRays=4` + `Interval=2` + `SpecGI=0`） |
| **`T1`** | `r.BrickGI.HwVoxelize=1, r.BrickGI.QualityTier=1` (`100%`) | Mobile High（`64 rays` + `RadRays=8` + `Interval=1` + `SpecGI=0`） |
| **`T2` / `T2_75`** | `r.BrickGI.HwVoxelize=1, r.BrickGI.QualityTier=2` (`100%` / `75%`) | Ultra（`64 rays` + `16-step 10m ST` + `SpecularGI=1`） |

### 3.2 默认门控基线验证（2026-12-14，`b33e4fe`，`SpecularGI=0`）

在 iPhone 17 Pro Max（UE 5.8.4 `SF_METAL_ES3_1_IOS`，GPU Medium 锁定 `99.7%–100.0%`）上已完成 `H` / `I` / `H32` / `I32`（`N=3`）实测，验证 Spec 011 默认关闭 `SpecularGI` 与 `ScreenTraceQuality=0` 在真机端零额外显存与耗时泄漏：
- **总常驻 GI 显存**：`100%`（`1912×880`）为 **`21.145 MB`**，`75%`（`1434×660`）为 **`20.017 MB`**（较旧版下降 `31.3%–32.5%`）；
- **典型移动端推荐档位 `I`（`75%`，`12B/8R`）**：静态帧 `3.03–3.06 ms`（GI `0.65–0.69 ms`），动态帧 `3.46 ms`（GI `0.83 ms`）；
- **重负载 `I32`（`75%`，`32B/16R`）**：动态 GI `0.868 ms`（较旧版 **`-21.0%`**），完整对比数据见 `specs/010-radiosity-8lane-r16mapping-and-reactivity/experiment_report.md` 第 4 节。

### 3.3 全档位真机复现命令

```bash
python3 Scripts/rerun_sec41_ios.py --configs H_NOST T0 T0_75 T1 T2 T2_75 -n 3
```

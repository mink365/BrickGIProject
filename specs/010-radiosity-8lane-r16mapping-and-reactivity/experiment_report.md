# Spec 010 实测验证与效果对比报告（V7 vs V8 vs UE 5.9.0 Lumen）

> **测试环境**：Windows 11 / AMD Ryzen 9 9950X / NVIDIA RTX 5080 / **UE 5.9.0**（0 行引擎源码修改），`1280×720`，`DesktopSM6` + `MobileES31`。  
> **稳定性**：全部 6 组用例（`V8_2FR_HwVox0/1`, `V8_Atrium_HwVox1`, `V8_Emissive_HwVox1`, `V8_Test_SM6`, `V8_Test_ES31`）均以 **Exit Code 0、`GI_ERR = 0`、`Pending Queue = 0`** 通过。

---

## 1. GPU `ProfileGPU` 里程碑级跃升（`L_BrickGI_Test`，RTX 5080，1280×720）

| Render Pass | SM6 修复前 | SM6 V6 (008) | SM6 V7 (009) | **SM6 V8 (010)** | **V8 vs V7** | ES31 修复前 | ES31 V7 (009) | **ES31 V8 (010)** | **V8 vs V7** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`BrickGI.LightingInjection`** | `0.237 ms` | `0.161 ms` | `0.162 ms` | **`0.066 ms`** | **`-59.3%`** | `0.185 ms` | `0.131 ms` | **`0.064 ms`** | **`-51.1%`** |
| ├─ `BrickDirectLighting` | `0.021 ms` | `0.022 ms` | `0.024 ms` | **`0.022 ms`** | `-8.3%` | `0.017 ms` | `0.019 ms` | **`0.019 ms`** | `0.0%` |
| ├─ **`BrickRadiosity`** | `0.199 ms` | `0.122 ms` | `0.121 ms` | **`0.027 ms`** | **`-77.7% (4.48×)`** | `0.152 ms` | `0.097 ms` | **`0.030 ms`** | **`-69.1% (3.23×)`** |
| └─ `BrickRadiosityScatter` | — | `0.005 ms` | `0.005 ms` | **`0.004 ms`** | `-20.0%` | — | `0.003 ms` | `0.004 ms` | +0.001 ms |
| **`BrickGI.FinalGather`** | `0.079 ms` | `0.078 ms` | `0.069 ms` | **`0.070 ms`** | +0.001 ms | `0.071 ms` | `0.064 ms` | **`0.065 ms`** | +0.001 ms |
| ├─ `TraceScreenProbesHDDA` | — | `0.032 ms` | `0.031 ms` | `0.032 ms` | +0.001 ms | — | `0.028 ms` | `0.030 ms` | +0.002 ms |
| ├─ `IntegrateAndDenoise` | — | `0.019 ms` | `0.012 ms` | **`0.012 ms`** | `0.0%` | — | `0.011 ms` | **`0.011 ms`** | `0.0%` |
| └─ `BrickGIComposite_SkyCull` | — | `0.011 ms` | `0.011 ms` | **`0.011 ms`** | `0.0%` | — | `0.010 ms` | **`0.010 ms`** | `0.0%` |
| **BrickGI GPU 总耗时** | **`0.316 ms`** | **`0.239 ms`** | **`0.231 ms`** | **`0.136 ms`** | **`-41.1%`**（较修复前 **`-57.0%`**） | **`0.256 ms`** | **`0.195 ms`** | **`0.129 ms`** | **`-33.8%`**（较修复前 **`-49.6%`**） |

---

## 2. 常驻显存（VRAM）演进（`BrickGI.DumpStats`，1280×720）

| 显存分区 | 早期基线 (Pre-008) | Spec 008 (V6) | Spec 009 (V7) | **Spec 010 (V8)** | V7 → V8 变化 | 较早期基线 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `BrickMappingAtlas` | `8.000 MB` | `8.000 MB` | `8.000 MB` | **`4.000 MB`** (`R16_UINT`) | **`-4.000 MB`** | `-4.000 MB` |
| `BrickPageTableTex` | `0` | `0` | `0` | **`0.250 MB`** (`R16_UINT`) | `+0.250 MB` | `+0.250 MB` |
| **VoxelRT Core 净显存** | `32.344 MB` | `26.312 MB` | `22.312 MB` | **`18.562 MB`** | **`-3.750 MB`** | **`-13.782 MB`** |
| **Screen Probe History** | `1.696 MB` | `1.599 MB` | `1.507 MB` | **`1.507 MB`** | `0` | `-0.189 MB` |
| **总常驻显存 VRAM** | **`34.040 MB`** | **`27.911 MB`** | **`23.819 MB`** | **`20.069 MB`** | **`-3.750 MB (-15.7%)`** | **`-13.971 MB (-41.0%)`** |

---

## 3. 全场景画质定量与视觉对比（对标 UE 5.9.0 Lumen）

### 3.1 Crytek Sponza 二楼走廊 `2FR`（`gain=8x` 暗部对比）

| ROI 区域 | UE 5.9.0 Lumen | V7 HwVox=0 | V7 HwVox=1 | **V8 HwVox=0** | **V8 HwVox=1** | V8 vs V7 变化 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Full** | `0.02958` | 96.3% | 96.2% | 96.3% | **`96.7%`** | 历史最高匹配度 |
| **VaultCeiling（拱顶）** | `0.00281` | 25.3% | 58.3% | **`29.8%`** | **`68.8%`** | **再提 +18.0%（较修复前 V1 `+62×`）** |
| **LeftWall（左侧暗砖墙）** | `0.00085` | 51.1% | 105.6% | `56.9%` | `130.2%` | 砖缝与阴影过渡饱满 |
| **FarBackWall（远端墙）** | `0.03972` | 92.0% | 92.1% | 92.1% | **`92.3%`** | 稳定 |
| **CorridorFloor（地面）** | `0.00119` | 65.7% | 162.8% | **`80.7%`** | `193.3%` | `HwVox=0` 大幅提亮 |

![Sponza 2FR 8x 对比：UE 5.9.0 Lumen | V7 Spec009 | V8 Spec010 HwVox=0 | V8 Spec010 HwVox=1](./assets/01_V8_2FR_8x_Compare.png)

### 3.2 Sponza `AtriumWide` 与 `Case 1 Emissive`（ScreenTrace 自发光软钳位验收）

| 场景 / ROI | UE 5.9.0 Lumen | V7 HwVox=1 | **V8 HwVox=1** | 结论 |
| :--- | :---: | :---: | :---: | :--- |
| **Atrium Full / UpperGallery** | `0.03137` / `0.04682` | 92.6% / 86.3% | **`92.6%` / `86.3%`** | 零退化 |
| **Emissive Full** | `0.10139` | `179.4%` | **`148.5%`** | 软钳位显著向 Lumen 收敛 |
| **Emissive LeftCurtain** | `0.02261` | `244.4%` | **`200.0%`** | 暗部色彩与对比度更干净 |
| **Emissive MidFloor / UpperArch** | `0.34683` / `0.15080` | 149.4% / 166.2% | **`130.4%` / `141.9%`** | 消除地板与拱门泛白过曝 |

- **Sponza AtriumWide**：
  ![V8 Atrium 对比](./assets/02_V8_Atrium_Compare.png)
- **Sponza Case 1 Emissive（ScreenTrace 软钳位前后对比）**：
  ![V8 Emissive SoftClamp 对比](./assets/03_V8_Emissive_SoftClamp_Compare.png)

### 3.3 `L_BrickGI_Test`（Cornell Box Z1 色溢 & Zone 2 `0.5m` 薄墙防漏光）

| 平台 | Z1 BackWall 亮度 (R / G / B) | Zone 2 `0.5m` 薄墙 `R/B` | 结论 |
| :--- | :---: | :---: | :--- |
| **`DesktopSM6`** | **`0.7790`** (`0.798 / 0.781 / 0.701`) | **`0.449`** | 零漏光、多反弹色溢完整 |
| **`MobileES31`** | **`0.7786`** (`0.796 / 0.781 / 0.700`) | **`0.448`** | 与 SM6 仅差 **`0.05%`**、**零漏光** |

![L_BrickGI_Test V8 对比：SM6/ES31 Cornell Z1 & Zone 2 0.5m Anti-Leak](./assets/04_V8_TestMap_Cornell_AntiLeak.png)

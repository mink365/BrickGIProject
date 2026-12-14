# Spec 009 实测验证与对比报告（V6 vs V7 vs UE 5.9.0 Lumen）

> **测试环境**：Windows 11 / AMD Ryzen 9 9950X / NVIDIA RTX 5080 / **UE 5.9.0**（0 行引擎源码修改），`1280×720`，`DesktopSM6` + `MobileES31`。  
> **对标基准**：Spec 008（V6）与 UE 5.9.0 Lumen（同机位、同曝光、`IndirectIntensity=1.0, SkyIntensity=1.0`）。  
> **稳定性**：全部 6 组用例（`V7_2FR_HwVox0/1`, `V7_Atrium_HwVox1`, `V7_Emissive_HwVox1`, `V7_Test_SM6`, `V7_Test_ES31`）均以 **Exit Code 0、`GI_ERR = 0`、`Pending Queue = 0`** 通过。

---

## 1. 常驻显存（VRAM）对比（`BrickGI.DumpStats`，1280×720）

| 显存分区 | 早期基线 (Pre-008) | Spec 008 (V6) | **Spec 009 (V7)** | V6 → V7 变化 | 相对早期基线 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Core 纹理（`Core 9` 计数） | `32.094 MB` | `26.062 MB` | **`22.062 MB`** | **`-4.000 MB`** | **`-10.032 MB`** |
| **VoxelRT Core 净显存**（含 256 KB `VoxelBitMask`） | `32.344 MB` | `26.312 MB` | **`22.312 MB`** | **`-4.000 MB`** | **`-10.032 MB`** |
| **Screen Probe History**（HalfRes + L1SH） | `1.696 MB` | `1.599 MB` | **`1.507 MB`** | **`-0.092 MB`** | **`-0.189 MB`** |
| **总常驻显存 VRAM** | **`34.040 MB`** | **`27.911 MB`** | **`23.819 MB`** | **`-4.092 MB (-14.7%)`** | **`-10.221 MB (-30.0%)`** |

---

## 2. GPU `ProfileGPU` 分项耗时对比（`L_BrickGI_Test`，RTX 5080，1280×720）

| Render Pass | SM6 V6 | **SM6 V7** | SM6 变化 | ES31 V6 | **ES31 V7** | ES31 变化 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `BrickGI.LightingInjection` | `0.161 ms` | `0.162 ms` | +0.001 ms | `0.126 ms` | `0.131 ms` | +0.005 ms |
| ├─ `BrickDirectLighting` | `0.022 ms` | `0.024 ms` | +0.002 ms | `0.021 ms` | **`0.019 ms`** | **`-9.5%`** |
| └─ `BrickRadiosity` | `0.122 ms` | **`0.121 ms`** | -0.8% | `0.090 ms` | `0.097 ms` | +0.007 ms |
| **`BrickGI.FinalGather`** | **`0.078 ms`** | **`0.069 ms`** | **`-11.5%`** | **`0.072 ms`** | **`0.064 ms`** | **`-11.1%`** |
| ├─ `ReprojectScreenProbes` | `0.007 ms` | **`0.006 ms`** | **`-14.3%`** | `0.005 ms` | `0.005 ms` | 0.0% |
| ├─ `TraceScreenProbesHDDA` *(6→8 步 4.8m!)* | `0.032 ms` | **`0.031 ms`** | **`-3.1%`** | `0.028 ms` | **`0.028 ms`** | 0.0% |
| ├─ `FilterScreenProbes` | `0.005 ms` | `0.005 ms` | 0.0% | `0.006 ms` | **`0.005 ms`** | **`-16.7%`** |
| ├─ **`IntegrateAndDenoiseScreenProbes`** | **`0.019 ms`** | **`0.012 ms`** | **`-36.8%`** | **`0.018 ms`** | **`0.011 ms`** | **`-38.9%`** |
| └─ `BrickGIComposite_SkyCull` | `0.011 ms` | `0.011 ms` | 0.0% | `0.010 ms` | `0.010 ms` | 0.0% |
| **BrickGI GPU 总耗时** | **`0.239 ms`** | **`0.231 ms`** | **`-3.3%`** | **`0.198 ms`** | **`0.195 ms`** | **`-1.5%`** |

> **关键发现**：
> 1. `2×2` Bilinear + YCoCg Luma-L1SH 使 `IntegrateAndDenoiseScreenProbes` 耗时直降 **-36.8%（SM6）/ -38.9%（ES31）**；
> 2. `TraceScreenProbesHDDA` 在将 ScreenTrace 从 `6 步 1.8m` 升级到 **`8 步 4.8m`** 后，耗时反而保持持平/微降（`0.032 → 0.031 ms` SM6、`0.028 → 0.028 ms` ES31），因为 YCoCg 将 LDS/规约减半且 `4.8m` 屏幕命中提前终止了更多长距离 HDDA 光线。

---

## 3. 全场景画质定量与视觉对比

### 3.1 Crytek Sponza 二楼走廊 `2FR`（`-BrickGIHdrShots` EXR 线性亮度均值）

| ROI 区域 | UE 5.9.0 Lumen | V6 HwVox=0 | V6 HwVox=1 | **V7 HwVox=0** | **V7 HwVox=1** | V7 vs V6 关键提升 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Full** | `0.02958` | 96.2% | 96.4% | 96.3% | **`96.2%`** | 整体能量稳定对齐 Lumen |
| **VaultCeiling（拱顶）** | `0.00281` | 17.0% | 50.4% | **`25.3%`** | **`58.3%`** | `HwVox=1` **+15.7%** / `HwVox=0` **+48.8%** |
| **LeftWall（左侧暗砖墙）** | `0.00085` | 46.6% | 123.6% | **`51.1%`** | **`105.6%`** | 收敛至近 1:1 匹配 Lumen |
| **FarBackWall（远端墙）** | `0.03972` | 92.0% | 92.1% | 92.0% | **`92.1%`** | 稳定 |
| **CorridorFloor（地面）** | `0.00119` | 44.4% | 144.5% | **`65.7%`** | 162.8% | `HwVox=0` **+48.0%** |

![Sponza 2FR 8x 对比：UE 5.9.0 Lumen | V6 HwVox=1 | V7 HwVox=0 | V7 HwVox=1](./assets/01_V7_2FR_8x_Compare.png)

### 3.2 Sponza `AtriumWide` 与 `Case 1 Emissive`（20-bit HDR RGBE 压缩验收）

| 场景 / ROI | UE 5.9.0 Lumen | V6 HwVox=1 | **V7 HwVox=1** | 结论 |
| :--- | :---: | :---: | :---: | :--- |
| **Atrium Full / UpperGallery** | `0.03137` / `0.04682` | 92.6% / 85.8% | **`92.6%` / `86.3%`** | 与 V6 / Lumen 高度一致 |
| **Emissive Full / MidFloor / UpperArch** | `0.10139` / `0.34683` / `0.15080` | 159.1% / 146.7% / 140.5% | **`179.4%` / `149.4%` / `166.2%`** | 20-bit RGBE 零色带零截断，4.8m ScreenTrace 增强近中景自发光反弹 |

- **Sponza AtriumWide（UE 5.9.0 Lumen | V6 | V7）**：
  ![V7 Atrium 对比](./assets/02_V7_Atrium_Compare.png)
- **Sponza Case 1 Emissive（验证退役 4 MB Emissive Atlas 后的 20-bit RGBE 保真）**：
  ![V7 Emissive RGBE20 对比](./assets/03_V7_Emissive_RGBE20_Compare.png)

### 3.3 `L_BrickGI_Test`（Cornell Box Z1 色溢 & Zone 2 `0.5m` 薄墙防漏光）

| 平台 | Z1 BackWall 亮度 (R / G / B) | Zone 2 `0.5m` 薄墙 `R/B` | 结论 |
| :--- | :---: | :---: | :--- |
| **`DesktopSM6`** | **`0.7840`** (`0.802 / 0.787 / 0.706`) | **`0.440`** | 零 YCoCg 色偏、零 `2×2` 接缝、**零漏光** |
| **`MobileES31`** | **`0.7875`** (`0.806 / 0.790 / 0.709`) | **`0.439`** | 与 SM6 误差 `< 0.5%`，**零漏光** |

![L_BrickGI_Test V7 对比：SM6/ES31 Cornell Z1 & Zone 2 0.5m Anti-Leak](./assets/04_V7_TestMap_Cornell_AntiLeak.png)

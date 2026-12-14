# Spec 008 实测验证与效果对比报告（V6 + SSAO A/B）

> **测试环境**：Windows 11 / AMD Ryzen 9 9950X / NVIDIA RTX 5080 / **UE 5.9.0**（0 行引擎源码修改），`1280×720`，`DesktopSM6` + `MobileES31`。  
> **对标基准**：UE 5.9.0 Lumen（同机位、同曝光、`IndirectIntensity=1.0, SkyIntensity=1.0`）。  
> **稳定性**：全部 6 组场景与性能用例（`V6_2FR_HwVox0/1`, `V6_Atrium_HwVox1`, `V6_Emissive_HwVox1`, `V6_Test_SM6`, `V6_Test_ES31`）均以 **Exit Code 0、`GI_ERR = 0`、`Pending Queue = 0`** 通过。

---

## 1. GPU 性能与常驻显存演进（`L_BrickGI_Test`，1280×720 `ProfileGPU`）

| 指标 / GPU Pass | SM6 修复前 | SM6 V4 | SM6 V5 | **SM6 V6 (Spec 008)** | **V6 vs 修复前** | ES31 修复前 | ES31 V4 | ES31 V5 | **ES31 V6 (Spec 008)** | **V6 vs 修复前** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`BrickDirectLighting`** | `0.021 ms` | `0.053 ms` | `0.023 ms` | **`0.022 ms`** | +0.001 ms | `0.017 ms` | `0.042 ms` | `0.019 ms` | **`0.021 ms`** | +0.004 ms |
| **`BrickRadiosity`** | `0.199 ms` | `0.231 ms` | `0.222 ms` | **`0.122 ms`** | **-38.7%** | `0.152 ms` | `0.184 ms` | `0.182 ms` | **`0.090 ms`** | **-40.8%** |
| **`BrickGI.LightingInjection`** | `0.237 ms` | `0.300 ms` | `0.261 ms` | **`0.161 ms`** | **-32.1%** | `0.185 ms` | `0.241 ms` | `0.215 ms` | **`0.126 ms`** | **-31.9%** |
| **`BrickGI.FinalGather`** | `0.079 ms` | `0.075 ms` | `0.077 ms` | **`0.078 ms`** | **-1.3%** | `0.071 ms` | `0.069 ms` | `0.072 ms` | **`0.072 ms`** | +0.001 ms |
| **GI 稳态总 GPU 耗时** | `0.316 ms` | `0.375 ms` | `0.338 ms` | **`0.239 ms`** | **-24.4%** | `0.256 ms` | `0.310 ms` | `0.287 ms` | **`0.198 ms`** | **-22.7%** |
| **常驻总显存 VRAM** | `33.79 MB` | `33.79 MB` | `33.79 MB` | **`27.66 MB`** | **-6.13 MB (-18.1%)** | `33.79 MB` | `33.79 MB` | `33.79 MB` | **`27.66 MB`** | **-6.13 MB (-18.1%)** |

> 显存明细：修复前 = Core 9 (`28.094 MB`) + `VisFacesDirect` (`4.000 MB`) + ScreenProbe (`1.696 MB`) = `33.790 MB`；Spec 008 (V6) = Core (`26.062 MB`，Legacy 贴图 0 B) + `VisFacesDirect` (`0 MB`，Transient 144 KB) + ScreenProbe (`1.599 MB`) = **`27.661 MB`**（若计入 256 KB `BrickVoxelBitMask` 为 `27.911 MB`）。

---

## 2. 全场景画质定量与截图对比（对标 UE 5.9.0 Lumen）

### 2.1 Crytek Sponza 二楼走廊 `2FR`（`-BrickGIHdrShots` EXR 线性亮度均值）

| ROI 区域 | UE 5.9.0 Lumen | 修复前 V1 (`HwVox=0`) | V5 (`HwVox=1`) | **V6 (`HwVox=0`)** | **V6 (`HwVox=1`)** | V6 (`HwVox=1`) 较 V1 提升 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Full** | `0.02958` | `0.02728` (92.2%) | `0.02906` (98.3%) | `0.02846` (96.2%) | **`0.02850` (96.4%)** | +4.5% |
| **VaultCeiling（拱顶）** | `0.00281` | `0.00003` (1.1%) | `0.00065` (23.3%) | `0.00048` (17.0%) | **`0.00141` (50.4%)** | **+46×** |
| **LeftWall（左侧砖墙）** | `0.00085` | `0.00001` (1.1%) | `0.00051` (59.5%) | `0.00040` (46.6%) | **`0.00105` (123.6%)** | **+105×** |
| **CorridorFloor（地面）** | `0.00119` | `0.00001` (0.5%) | `0.00053` (44.5%) | `0.00053` (44.4%) | **`0.00172` (144.5%)** | **+172×** |
| **FarBackWall（远端墙）** | `0.03972` | `0.03523` (88.7%) | `0.03673` (92.5%) | `0.03656` (92.0%) | **`0.03657` (92.1%)** | +3.8% |
| **SunlitPillars（受光柱）** | `0.12779` | `0.12148` (95.1%) | `0.12653` (99.0%) | `0.12498` (97.8%) | **`0.12342` (96.6%)** | +1.6% |

1. **修复前基线（UE 5.9.0 Lumen vs V1 BrickGI，暗部几乎全黑）**：
   ![修复前 2FR 对比](./assets/01_V1_vs_Lumen_2FR_Before.png)
2. **修复后 V6（UE 5.9.0 Lumen | V5 HwVox=1 | V6 HwVox=0 | V6 HwVox=1，`gain=8x`）**：
   ![V6 2FR 8x 对比](./assets/02_V6_2FR_8x_Compare.png)

### 2.2 Sponza Case 1 Emissive / AtriumWide / `L_BrickGI_Test` 回归

| 测试场景 / 指标 | UE 5.9.0 Lumen | V4 (`HwVox=1`) | **V6 (`HwVox=1`)** | 结论 |
| :--- | :---: | :---: | :---: | :--- |
| **Sponza Emissive Full** | `0.10139` | `0.21441` (211.5%) | **`0.16131` (159.1%)** | 亚体素覆盖率守恒有效抑制过曝 |
| **Sponza Emissive LeftCurtain** | `0.02261` | `0.06977` (308.6%) | **`0.04827` (213.5%)** | 明显向 Lumen 收敛 |
| **Sponza Emissive UpperArch** | `0.15080` | `0.28414` (188.4%) | **`0.21182` (140.5%)** | 明显向 Lumen 收敛 |
| **Sponza AtriumWide Full / Gallery** | `0.03137` / `0.04682` | 101.1% / 96.2% | **`92.6%` / `85.8%`** | 与 Lumen 接近且接触阴影更锐利 |
| **Cornell Zone 1 BackWall (SM6 / ES31)** | `0.7058` | `0.758` / `0.760` | **`0.778` / `0.783`** | 双端高度一致 |
| **Zone 2 0.5m ThinWall Anti-Leak (SM6 / ES31)** | 无漏光 | `R/B = 0.487` / `0.487` | **`R/B = 0.437` / `0.434`** | **零漏光，较修复前更干净** |

- **Sponza Case 1 Emissive（UE 5.9.0 Lumen | V4 | V6）**：
  ![V6 Emissive 对比](./assets/03_V6_Emissive_Compare.png)
- **Sponza AtriumWide（UE 5.9.0 Lumen | V4 | V6）**：
  ![V6 Atrium 对比](./assets/04_V6_Atrium_Compare.png)
- **`L_BrickGI_Test`（SM6 / ES31 Cornell Z1 与 Zone 2 0.5m 防漏光）**：
  ![V6 TestMap 对比](./assets/05_V6_TestMap_Cornell_AntiLeak.png)

---

## 3. SSAO 必要性 A/B 验证（`r.AmbientOcclusionLevels=-1` vs `0`）

UE Deferred 的 `ScreenSpaceAO` 在 `MobileBrickGI` 之前运行，并不作用于 BrickGI 间接光；而 `r.BrickGI.ScreenTrace=1` 已提供物理接触遮蔽与色溢。实测关闭 SSAO 后的 GPU 节省与画质差异如下：

### 3.1 GPU 耗时节省（RTX 5080，1280×720，`DesktopSM6`）

| GPU Pass | SSAO ON (`-1`) | SSAO OFF (`0`) | 节省 |
| :--- | :---: | :---: | :---: |
| `AmbientOcclusionSetup 640×360` | `0.005 ms` | `0` | `-0.005 ms` |
| `AmbientOcclusionPS 640×360` | `0.020 ms` | `0` | `-0.020 ms` |
| `AmbientOcclusionPS 1280×720` | `0.026 ms` | `0` | `-0.026 ms` |
| `DiffuseIndirectComposite (ApplyAOToSceneColor)` | `0.009 ms` | `0` | `-0.009 ms` |
| **合计节省** | **`0.060 ms`** | **`0.000 ms`** | **`-0.060 ms`（= `FinalGather` 的 77%）** |

### 3.2 画质差异统计（SSAO OFF vs ON）

| 场景 | 平均亮度变化 | MAD | PSNR | 结论 |
| :--- | :---: | :---: | :---: | :--- |
| **Sponza `2FR`** | `-0.32%` | `0.00012` | **`65.95 dB`** | 肉眼完全一致 |
| **Sponza `AtriumWide`** | `+0.00%` | `0.00002` | **`69.54 dB`** | 像素级一致 |
| **Cornell Box Zone 1** | `-0.52%` | `0.00327` | **`45.22 dB`** | 方块落地接触缝无损失 |
| **Zone 4 Corridor** | `+0.19%` | `0.00141` | **`51.55 dB`** | 肉眼无差异 |

- **SSAO ON vs OFF — Sponza `2FR`**：
  ![SSAO AB Sponza 2FR](./assets/06_SSAO_AB_Sponza_2FR.png)
- **SSAO ON vs OFF — Cornell Box Zone 1**：
  ![SSAO AB Cornell Z1](./assets/07_SSAO_AB_Cornell_Z1.png)

已将 `r.AmbientOcclusionLevels=0` 与 `r.Mobile.AmbientOcclusion=0` 写入 `Config/DefaultEngine.ini`。

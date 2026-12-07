# Spec 003: Brixelizer GI 启发式 L1 SH 方向探针与半分辨率双边上采样优化

| 元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `003-brixelizer-l1sh-halfres` |
| **状态** | `Implemented & Verified`（A/B 完成：AC-1 / AC-2 / AC-5 通过，AC-3 部分通过，AC-4 未证实 — 详见 [实验报告](./experiment_report.md)） |
| **基准版本** | `v0.2.0-voxelrt-ab` (`1e6d911`) · 承接 [002-voxelrt-hdda-optimization](../002-voxelrt-hdda-optimization/spec.md) |
| **参考项目** | [`GPUOpen-LibrariesAndSDKs/FidelityFX-SDK`](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK)（`ffx_brixelizer_gi`：L1 SH 方向辐照度探针 + 半分辨率漫反射 GI + 联合双边上采样） |
| **创建日期** | `2026-12-07` |

---

## 1. 背景与优化目标

在 `v0.2.0-voxelrt-ab` 基线中，核心 HDDA 光线追踪与体素占据结构已优化至 5 级单循环位图（核心纹理池 `26.312 MB`）。但 **Stage 3（Screen Probe Final Gather 与屏幕后处理降噪）** 仍存在两大移动端瓶颈与画质短板：

1. **各向同性标量探针丢失法线细节**：当前每个 Screen Probe 仅存储 1 个标量 RGB 辐照度（`ProbeIrradiance`），丢失入射光方向分布。在曲面、倒角及高频法线贴图上，像素法线偏离探针法线时会因 `dot(N_px, N_probe)^6` 权重衰减导致法线方向色彩过渡生硬或退化为模糊 Mipmap。
2. **全分辨率后处理带宽与显存偏高**：`IntegrateScreenProbesCS`（每像素 3×3 探针采样）与 `TemporalDenoiseCS`（每像素 3×3 邻域统计 + 历史采样）均在全分辨率（`1280×720 = 921,600` 像素）执行，不仅屏幕缓冲显存占 **`11.536 MB`**，在移动端 TBDR GPU（Adreno/Mali）上更会消耗可观的 DDR 读写带宽。

借鉴 AMD FidelityFX `ffx_brixelizer_gi` 的生产级架构，本 Spec 引入两项可独立开关的优化，并通过编译期/运行时 A/B 开关严格量化其性能、显存与画质影响：

- **Opt-A（L1 SH 方向探针，`r.BrickGI.L1SH 0|1`）**：
  - 将每个 Screen Probe 的 64 条均匀半球 HDDA 光线投影为 **3 通道 L1 球谐系数**（`ProbeSH_R/G/B`，各 `80×45 RGBA16F`，合计仅 **`84.4 KB`**）。
  - 在 `Reproject` / `Trace` / `Filter` / `Mipmap` 全链路保持 L1 SH 空间滤波与时域累积；在着色重建阶段采用 **Geomerics 非线性无振铃能量守恒公式**，为任意逐像素法线（曲面/法线贴图）精确重建方向性漫反射色彩溢色，零负值振铃。
- **Opt-B（半分辨率后处理 + 全分辨率联合双边上采样，`r.BrickGI.HalfRes 0|1`）**：
  - 将 `IntegrateScreenProbesCS` 与 `TemporalDenoiseCS` 降至 **半分辨率（`ceil(W/2) × ceil(H/2)`，线程数与像素带宽直降 `75%`）**，采用精确偶像素锚点（`LocalFullPx = GIPx << 1`）与精确半像素对齐的时域重投影，消除静止帧漂移。
  - `IndirectDiffuse` 与 `IndirectHistory` 显存同步直降 **`75%`**（屏幕缓冲池从 `11.536 MB` 降至 `~3.9 MB`，净省 **`~7.6 MB`**）。
  - 在 `BrickGICompositePS`（全分辨率）执行 **2×2 深度 + 法线联合双边上采样**，保护几何轮廓与薄墙防漏光；当同时启用 `L1SH = 1` 时，对亚半分辨率法线突变像素追加 **1-tap L1 SH 方向调制比**，在半分辨率带宽下完整保留全分辨率逐像素法线贴图细节。

---

## 2. 验收与 A/B 实验对比标准

通过新增的自动化对比模式 `-BrickGIBrixelABTest` 在 `PCD3D_ES3_1`（Mobile Deferred）与 `PCD3D_SM6`（Desktop Deferred）下对比 4 组配置：
- `Base`：`L1SH = 0, HalfRes = 0`（`v0.2.0` 全分辨率标量探针基线）
- `L1SH`：`L1SH = 1, HalfRes = 0`（全分辨率 L1 SH 方向探针）
- `Half`：`L1SH = 0, HalfRes = 1`（半分辨率双边上采样，标量探针）
- `FullOpt`：`L1SH = 1, HalfRes = 1`（Brixelizer 完整组合方案）

| 验收项 | 指标与通过标准 |
| :--- | :--- |
| **AC-1 屏幕显存与带宽收益** | `HalfRes = 1` 使 `IndirectDiffuse` 与 `IndirectHistory` 显存降低 **`75%`**，总 Screen Probe 缓冲池净降 **`> 7.0 MB`（`11.536 MB → ~3.9 MB`）** |
| **AC-2 屏幕后处理 Pass 加速** | `ProfileGPU` 实测 `IntegrateScreenProbes` + `TemporalDenoise` 合并耗时在 `ES3_1` 与 `SM6` 上显著下降（验证 `-75%` 像素负载收益），并诚实记录 `BrickGIComposite` 的双边上采样增量开销与总净收益 |
| **AC-3 画质等价性与边缘防漏光** | `HalfRes = 1` vs `HalfRes = 0` 在 Zone 1（Cornell）与 Zone 4（多柱廊）最终画面 `MAE < 2.0 / 255`；Zone 2 `0.5m` 薄墙暗室保持零漏光 |
| **AC-4 L1 SH 曲面 / 法线方向细节实证** | 在 Zone 1 红绿墙中央放置多曲面测试体（球体/圆柱，单 Probe Tile 内法线跨度大），定量对比 `L1SH = 0` vs `L1SH = 1` 的左右红绿方向色差分离度与光滑度 |
| **AC-5 跨平台稳定性与编译合规** | `ES3_1`（`≤ 8 UAV`）与 `SM6` 均零警告编译通过；`FullOpt` 连续 8 帧静止时域稳定性 `MAE < 0.5 / 255` |

### 实测结果摘要（2026-12-07，详见 [实验报告](./experiment_report.md)）

| 验收项 | 实测 | 结论 |
| :--- | :--- | :--- |
| AC-1 | 缓冲池 `11.536 → 3.893 MB`（`-7.643 MB`） | PASS |
| AC-2 | `Integrate + Denoise` `-49% ~ -57%`；`Composite` `+0.012 ~ +0.020 ms`；三 Pass 合计净降 `0% ~ 25%` | PASS（Pass 级） |
| AC-3 | 标量半分辨率 `MAE`：`ES31 Z1 1.783`、`SM6 Z1 2.101`、`ES31 Z4 0.789`、`SM6 Z4 0.836`；Zone 2 零漏光 | 部分通过（3 / 4） |
| AC-4 | 光滑球体上 L1 SH 的红绿分离度未高于标量基线（`ES31 1.70 vs 2.92`），仅平滑度提升 `13% ~ 16%` | 未证实 |
| AC-5 | 双端零警告、零 `ensure`、零 `Fatal`；静止 8 帧 `MAE 0.153 ~ 0.237` | PASS |

> 已知差异：`L1SH = 1` 相对标量基线存在 `+3% ~ +10%` 的系统性辐照度偏移（L1 阶近似对掠射方向权重高估，属固有偏差）；当前 CVar 默认值为 `L1SH = 1, HalfRes = 1`，是否调整见实验报告 §6。

---

## 3. 关联文档

- [详细数学推导与架构设计](./design.md)
- [A/B 实测对比实验报告](./experiment_report.md)（实验完成后写入）
- [上级规格索引](../README.md)

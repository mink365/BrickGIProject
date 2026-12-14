# Spec 008：UE 5.9.0 暗部画质对齐 Lumen、VRAM/GPU 联合优化与 SSAO 冗余验证

> **编号说明**：因本仓库 `specs/007-macos-ios-metal-verification` 已被 macOS/iOS Metal 真机验证占用，本轮优化（原插件文档内称 `SPEC007` / `V6`）在主仓 `specs/` 中顺延归档为 **`Spec 008`**，与插件文档 [SPEC007_Quality_And_Perf_Optimization.md](../../Plugins/MobileBrickGI/Docs/SPEC007_Quality_And_Perf_Optimization.md) 对应。

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `008-quality-perf-and-screentrace` |
| **状态** | `Implemented & Verified`（AC 6 / 6 全部通过；`DesktopSM6` + `MobileES31` + Sponza 零错误通过） |
| **目标引擎** | UE 5.9.0（`PCD3D_SM6` + `PCD3D_ES3_1`，**0 行引擎源码修改**） |
| **新增/变更 CVar** | `r.BrickGI.ScreenTrace 1`（默认开启）、`r.BrickGI.RadiosityRays 8`（原 `16`）、`DefaultEngine.ini` 关闭冗余 SSAO（`r.AmbientOcclusionLevels=0`, `r.Mobile.AmbientOcclusion=0`） |
| **依赖前置** | Spec 001–007（VoxelRT 64-bit HDDA、L1 SH + HalfRes、3-Axis HW Voxelizer、Metal TBDR 优化） |

---

## 1. 背景与动机（Why）

升级至 **UE 5.9.0** 并在 Crytek Sponza 二楼背阴走廊（`2FR`）与自发光测试场景（`Case 1 Emissive`）对标 **UE 5.9.0 Lumen** 后，定位到以下四类核心问题：

1. **暗部多反弹能量偏低与缺失亚体素接触反弹**：早期基线（V1）在 Sponza `2FR` 暗走廊拱顶仅达 Lumen 的 `1.1%`；即便修复体素光照注入与自相交偏置（V4–V5）后，受限于 `25 cm` 体素粒度与缺失屏幕空间短距追踪，拱顶仍仅达 Lumen 的 `23.3%`，且 V4 阶段 GPU 耗时一度回退至 `0.375 ms`（SM6）。
2. **显存存在 6.03 MB 结构性冗余**：
   - `VisFacesDirect`（`1024×1024 R11G11B10F` = `4.000 MB`）仅在 Stage 2 `BrickDirectLighting → BrickRadiosity` 间短暂过渡，却被常驻持久化；
   - 默认 `r.BrickGI.HDDAOpt=1` 下，Legacy `BrickOpacityAtlas`（`2.000 MB`）与 `BrickBitMask`（`0.031 MB`）完全不被 HDDA 读取，却仍在体素化期间被分配与写入。
3. **计算调度浪费**：
   - `BrickRadiosityCS` 默认 16 射线采用正方形网格且无纯黑反照率早退；
   - `TraceScreenProbesHDDACS` 在 `QuarterRate=1` 下仍对 100% 探针网格发射线程组，约 75% 线程组仅做历史直通空转；
   - CPU 每帧 `BricksTable.GetKeys()` 堆分配与全图无优先级轮询导致转头受光更新慢。
4. **SSAO 冗余消耗**：UE Deferred 默认在 BasePass 后执行 4 个 `ScreenSpaceAO` Pass（RTX 5080 占 `0.060 ms`，移动端 GTAO 占 `0.6–1.5 ms`），且其结果并不作用于后置的 BrickGI 间接漫反射，需实测验证开启 `ScreenTrace=1` 后能否安全关闭 SSAO。

---

## 2. 目标与非目标（What）

### 2.1 目标
1. **常驻 VRAM 削减 `>= 6 MB`**：用 Transient 1D `LightingDirectBuf` 取代 4.000 MB `VisFacesDirect` Atlas；默认 `HDDAOpt=1` 时按需退役 `BrickOpacityAtlas + BrickBitMask`（-2.031 MB），同时保留切回 `HDDAOpt=0` 时的自动懒分配兼容性。
2. **稳态 GPU 耗时反超修复前基线**：通过 8-Ray 精确 `4×2` 分层 Radiosity + 零反照率早退 + 紧凑 Active-Probe `DispatchIndirect` + 持久化 `ZeroUintBuffer`，让 SM6/ES31 总 GI 耗时大幅低于修复前（`< 0.25 ms` SM6 / `< 0.21 ms` ES31）。
3. **画质大幅逼近 UE 5.9.0 Lumen 且 0 漏光**：引入 6-Step 短距 ScreenTrace（`10cm..~1.8m`，厚度严限 `<= 30 cm`）补齐亚体素接触 AO 与精细色溢；修复 `HwVox` 边缘投影剔除与亚体素 Emissive 面积覆盖率过曝，保证 `Zone 2 0.5m` 薄墙零漏光。
4. **量化验证 SSAO 必要性**：通过 `r.AmbientOcclusionLevels=-1` vs `0` 双端 A/B 实验，确认关闭冗余 SSAO 的画质损失（PSNR）与性能节省。

### 2.2 非目标
- 本期不修改 `F:\DCProject\DCEngine\` 任何引擎源码。
- 本期不改变 `VisFacesAlbedo / Normal / Emissive` 的贴图数量与 L1 SH 3 通道存储结构（留待 Spec 009 进一步压缩）。

---

## 3. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | 显存削减 | 常驻总 VRAM 较 `33.79 MB` 减少 `>= 6.0 MB` | **PASS**：降至 **`27.66 MB`**（净省 **-6.13 MB / -18.1%**；含 256 KB `VoxelBitMask` 为 `27.91 MB`） |
| **AC-2** | GPU 性能反超基线 | SM6/ES31 稳态总 GI 耗时低于修复前基线（`0.316 / 0.256 ms`） | **PASS**：SM6 **`0.239 ms` (-24.4%)**，ES31 **`0.198 ms` (-22.7%)** |
| **AC-3** | Sponza `2FR` 暗部画质 | `HwVox=1` 拱顶较 V5（`23.3%`）翻倍且无屋顶针孔漏光 | **PASS**：拱顶跃升 **`50.4%`**（较 V1 `+46×`），左墙 `123.6%`，地面 `144.5%`，屋顶 100% 密闭 |
| **AC-4** | Emissive 过曝抑制 | Sponza Case 1 Emissive 明显向 Lumen 收敛 | **PASS**：Full `211.5% → 159.1%`，LeftCurtain `308.6% → 213.5%` |
| **AC-5** | 薄墙防漏光与稳定性 | Zone 2 `0.5m` 薄墙零漏光，全部用例 `ERR_COUNT=0`、`Pending Queue=0` | **PASS**：SM6/ES31 `R/B = 0.437 / 0.434`（零漏光），6/6 运行 `GI_ERR=0` |
| **AC-6** | SSAO 冗余验证 | 关闭 SSAO 后 PSNR `> 45 dB` 且显著节省 GPU 耗时 | **PASS**：PSNR **`45.22–69.54 dB`**，SM6 省 **`0.060 ms`**（4 Pass 归零） |

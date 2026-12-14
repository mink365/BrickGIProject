# Spec 009：20-bit RGBE 显存再降 4 MB、YCoCg Luma-L1SH + `2×2` 探针、`4.8m` ScreenTrace 与大场景扩展优化

> **编号说明**：本轮优化对应插件文档 [SPEC008_Scale_VRAM_And_ScreenTrace.md](../../Plugins/MobileBrickGI/Docs/SPEC008_Scale_VRAM_And_ScreenTrace.md)（测试代号 `V7`），在主工程 `specs/` 目录中顺延编号为 **`Spec 009`**。

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `009-vram-ycocg-2x2-and-4m8-screentrace` |
| **状态** | `Implemented & Verified`（AC 6 / 6 全部通过；`DesktopSM6` + `MobileES31` + Sponza 零错误通过） |
| **目标引擎** | UE 5.9.0（`PCD3D_SM6` + `PCD3D_ES3_1`，**0 行引擎源码修改**） |
| **核心指标变化** | 总常驻 VRAM **`27.91 → 23.82 MB` (-4.09 MB)**；`IntegrateAndDenoise` **`-36.8% ~ -38.9%`**；`FinalGather` **`-11.1% ~ -11.5%`**；Sponza `2FR` 拱顶 **`50.4% → 58.3%`** |
| **依赖前置** | Spec 008（V6：Transient Direct Buffer、6-Step ScreenTrace、紧凑 Active-Probe `DispatchIndirect`） |

---

## 1. 背景与动机（Why）

在 Spec 008（V6）将常驻总显存压至 `27.91 MB`、稳态 GPU 耗时压至 `0.239 ms (SM6) / 0.198 ms (ES31)` 之后，我们对完整代码库进行了第二轮深度 Review，发现了 7 处极具性价比的工程与画质瓶颈：

1. **4.000 MB `VisFacesEmissiveAtlas` 存在巨大压缩空间**：`VisFacesAlbedo` (`R32_UINT`) 高 8 位 Alpha 闲置，`VisFacesNormal` (`R32_UINT`) 8-8-8 笛卡尔编码既浪费 8 位又精度偏低，完全可以改用 10+10-bit 八面体法线并腾出 `8 + 12 = 20 bit` 内联打包 **HDR RGBE (`R5G5B5E5`) Emissive**，直接砍掉整张 4 MB 贴图。
2. **L1 SH 3 通道存储与 `3×3` 探针采样的带宽瓶颈**：每像素 `3×3` 需读取 9 探针 × 5 纹理 = **45 次纹理加载**；同时 3×`RGBA16F`（24 B/probe）在移动端带宽与 `TraceScreenProbesHDDACS` LDS 占用偏高。
3. **Sponza `2FR` 暗走廊拱顶仍偏暗（50.4% Lumen）**：6-step `~1.8m` ScreenTrace 够不到 `3.2m×3.5m` 走廊对侧墙面与拱顶下方地面；扩展至 8-step `~4.8m` 可完整覆盖单跨走廊反弹。
4. **CPU 大场景扩展性**：`UBrickGISubsystem::Tick()` 与 `GatherSceneLights()` 每帧各执行一次全场景 `TActorIterator<AActor>`，在数千静态 Actor 的开放世界/关卡中会造成不必要的 GameThread 尖峰。
5. **硬件体素化高模开销**：`BrickHwVoxelizer.cpp` 在 `16×16` 体素化 RT 上默认提交 `LOD0`，高面数资产造成大量亚像素顶点着色与 FS 原子写争用。
6. **移动端 TBDR Pre-Lighting 缺失 ScreenTrace & 高光材质闪烁风险**：TBDR Pre-Lighting 下 `SceneColor` 尚未着色；同时 `BrickDirectLightingCS` 从 `SceneColor` 回读直射光时未过滤镜面/低粗糙度金属高光。
7. **跨 Brick 边界冗余可见面**：`BrickFixHolesCS` 仅剔除单 Brick `[0..7]` 内部遮挡面，跨 Brick 接缝处的贴合墙体/地面内部面仍会占用 VisFace 预算。

---

## 2. 目标与非目标（What）

### 2.1 目标（7 项一次性落地）
1. **彻底退役 4.000 MB `VisFacesEmissiveAtlas`**：20-bit HDR RGBE (`R5G5B5E5`) + 20-bit Oct10-10 Normal，法线精度高于旧 8-8-8，且 Case 1 Emissive 高动态彩色反弹无色带无截断。
2. **YCoCg Luma-L1SH + `2×2` 双线性探针插值**：SH 存储/LDS/带宽 **-50%**，像素级探针读取 **45 → 16 次 (-64%)**，`IntegrateAndDenoiseScreenProbes` 提速 **> 30%**，同时保留 `<1%` 细条纹 4-邻域抢救确保零接缝零色偏。
3. **8-Step `4.8m` 扩展距离 ScreenTrace**：覆盖 `0.1m..4.8m` 走廊跨度，提升 Sponza `2FR` 拱顶亮度且维持 `<= 30 cm` 厚度上限（Zone 2 `0.5m` 薄墙零漏光）。
4. **Mobile TBDR `PrevSceneColor` ScreenTrace (`HasScreenTrace == 2u`) + `GBufferB` Roughness 保护**。
5. **硬件体素化自动选用低模 LOD (`FirstLOD + 2`)**。
6. **`BrickFixHolesCS` 跨 Brick 边界内部面剔除**。
7. **Static vs Movable Actor & Light 缓存**（`59/60` 帧零 `TActorIterator<AActor>`）。

### 2.2 非目标
- 本期不修改任何 UE 5.9.0 引擎源码。
- 本期不改变 CPU 侧 VisFace Page 预分配策略（跨 Brick 剔除减少的是 GPU 实际写入面数，降低密集砖面溢出风险与 `CompactLightingFaces` 有效面数）。

---

## 3. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | 显存再降 `>= 4.0 MB` | Core + ScreenProbe 总显存 `< 24.0 MB` | **PASS**：**`23.819 MB`**（较 V6 再降 **-4.092 MB / -14.7%**，较早期 34.04 MB 累计 **-30.0%**） |
| **AC-2** | `Integrate` 与 `FinalGather` 提速 | `IntegrateAndDenoise` 提速 `>= 25%` 且 `FinalGather` 总耗时下降 | **PASS**：`Integrate` **-36.8% SM6 (`0.019→0.012 ms`) / -38.9% ES31 (`0.018→0.011 ms`)**；`FinalGather` **-11.5% SM6 / -11.1% ES31** |
| **AC-3** | Sponza `2FR` 拱顶再提升 | `HwVox=1` 拱顶高于 V6（`50.4%`）且无探针接缝/偏色 | **PASS**：拱顶 **`58.3%` (+15.7%)**，`HwVox=0` **`25.3%` (+48.8%)**，左墙收敛至 **`105.6%`** |
| **AC-4** | 20-bit RGBE 自发光保真 | Case 1 Emissive 彩色反弹平滑、无色带/钳位 | **PASS**：青色龙 / 金兔 / 蓝环 HDR 反弹完整平滑 |
| **AC-5** | Cornell 色溢与薄墙防漏光 | YCoCg 无色偏、Zone 2 `0.5m` 零漏光 | **PASS**：Cornell SM6/ES31 = `0.7840 / 0.7875`；Zone 2 `R/B = 0.440 / 0.439`（**零漏光**） |
| **AC-6** | 双端零错误稳定运行 | 6/6 用例 `GI_ERR = 0`、`Pending Queue = 0` | **PASS**：全部 6 项测试 Exit 0、`GI_ERR = 0` |

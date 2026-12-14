# Spec 010：`8-Lane/Face` 协作 Radiosity、`R16_UINT` 映射图集（-3.75 MB）、动态光照响应与自发光软钳位

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `010-radiosity-8lane-r16mapping-and-reactivity` |
| **状态** | `Implemented & Verified`（AC 5 / 5 全部通过；`DesktopSM6` + `MobileES31` + Sponza 零错误通过） |
| **目标引擎** | UE 5.9.0（`PCD3D_SM6` + `PCD3D_ES3_1`，**0 行引擎源码修改**） |
| **核心指标变化** | `BrickRadiosity` **-77.7% SM6 (`0.121→0.027 ms`) / -69.1% ES31 (`0.097→0.030 ms`)**；总 GI GPU **`0.136 ms SM6 / 0.129 ms ES31`**；总常驻 VRAM **`20.07 MB`**（Core **`18.56 MB`**，较原始基线 **-41.0%**）；Sponza `2FR` 拱顶 **`68.8%`** |
| **依赖前置** | Spec 009（V7：20-bit RGBE Emissive + Oct10-10、YCoCg Luma-L1SH + `2×2` Bilinear、8-Step `4.8m` ScreenTrace） |

---

## 1. 背景与动机（Why）

Spec 009 完成后，全链路剖析显示剩余瓶颈高度集中于 4 点：
1. **`BrickRadiosity` 独占 52% GPU 总耗时**（`0.121 / 0.231 ms` SM6、`0.097 / 0.195 ms` ES31）：因采用 `1 线程 = 1 Face` 串行循环 8 条 HDDA 射线，同 Warp 内不同朝向 Face 的长尾射线严重互相拖累且寄存器占用偏高。
2. **`BrickMappingAtlas` 独占 36% Core 显存（`8.000 MB`）**：`512×512×8 R32_UINT` 在每个体素重复存储全局 14-bit `PageXY`。
3. **动态光照/开关灯响应偏慢**：固定低 `TemporalAlpha=0.08` 与 `SHAlpha=0.14` 适合静态稳定，但光源突变时存在 0.3–0.5s 拖尾。
4. **Sponza `Case 1 Emissive` 受 `4.8m` ScreenTrace 影响偏亮（`179.4%`）**：屏幕命中极端自发光像素时缺少独立软钳位。

---

## 2. 目标（What）

1. **`BrickRadiosityCS` 8-Lane/Face 协作追踪**：改写为 `[numthreads(8, 8, 1)]`（8 Face × 8 Ray Lane/组），利用 `IndirectArgs` Slot 1 派发与单次 `768 B` LDS 归约，目标 `BrickRadiosity` 耗时下降 `>= 40%`。
2. **`BrickMappingAtlas` 压缩为 `PF_R16_UINT`（`4.000 MB`）+ `256 KB` 砖页表**：采用 2-slot 对齐的 10-bit 砖内偏移 + 6-bit FaceMask（支持每砖高达 `32 Page / 2048 槽`），净省 **`3.750 MB`** VRAM 且零碎片零截断。
3. **动态 GI 突变自适应 Alpha**：在探针时域累积（`> 35%` L0 变化）与像素时域降噪（`> 45%` 亮度变化）引入平滑反应增益，静态 0 抖动、开关灯 3–5 帧响应。
4. **ScreenTrace 高亮 Emissive 软钳位**：仅对超过 `6.0 * OneOverPreExposure` 的超亮自发光/高光命中施加软膝衰减，不影响任何阳光漫反射墙面（`<= 4.0`），收敛 `Case 1 Emissive` 亮度。

---

## 3. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | `BrickRadiosity` GPU 大幅提速 | SM6/ES31 降幅 `>= 40%` | **PASS（远超预期）**：SM6 **`0.121 → 0.027 ms` (-77.7%, 4.48×)**，ES31 **`0.097 → 0.030 ms` (-69.1%, 3.23×)**；总 GI 降至 **`0.136 / 0.129 ms`** |
| **AC-2** | 显存再降 `>= 3.7 MB` | Core VRAM `< 19.0 MB`，总 VRAM `~20 MB` | **PASS**：Core **`18.562 MB` (-3.750 MB)**，总常驻 VRAM **`20.069 MB`**（较原始 `34.04 MB` **-41.0%**） |
| **AC-3** | Sponza `2FR` 与 `Atrium` 零退化 | `2FR` 拱顶 `>= 58%`、`Atrium` 保持一致 | **PASS**：`2FR` 拱顶跃升至 **`68.8%`**（`Full = 96.7%`），`Atrium` `92.6% / 86.3%` 零退化 |
| **AC-4** | `Case 1 Emissive` 亮度向 Lumen 收敛 | Full 由 `179.4%` 明显下降且高动态色彩平滑 | **PASS**：Full **`179.4% → 148.5%`**，`MidFloor 130.4%`，`UpperArch 141.9%` |
| **AC-5** | 双端零错误 + 零漏光 | 6/6 用例 `GI_ERR = 0`，Zone 2 `0.5m` 零漏光 | **PASS**：6/6 `GI_ERR = 0`；Cornell SM6/ES31 = `0.7790 / 0.7786`；Zone 2 `R/B = 0.449 / 0.448`（**零漏光**） |
